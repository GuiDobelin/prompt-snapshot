"""Serialize prompts to stable text and compare them with snapshot files on disk."""

from __future__ import annotations

import dataclasses
import difflib
import enum
import hashlib
import json
import math
import os
import re
import secrets
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

SUFFIX = ".txt"
DIRNAME = "__prompt_snapshots__"
UPDATE_ENV = "PROMPT_SNAPSHOT_UPDATE"
DEFAULT_HINT = f"Set {UPDATE_ENV}=1 to accept the new version."

_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_UNSAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")
_MAX_NAME = 120

Scrubber = tuple[str | re.Pattern[str], str] | Callable[[str], str]

#: Opt-in scrubbers for values that change on every run.
UUID: Scrubber = (
    re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"),
    "<uuid>",
)
ISO_DATETIME: Scrubber = (
    re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?"),
    "<datetime>",
)
ISO_DATE: Scrubber = (re.compile(r"\b\d{4}-\d{2}-\d{2}\b"), "<date>")


class Outcome(enum.StrEnum):
    MATCHED = "matched"
    CREATED = "created"
    UPDATED = "updated"


class SnapshotError(AssertionError):
    """Base class for snapshot failures; an AssertionError so test runners report it as a fail."""


class SnapshotMissing(SnapshotError):
    pass


class SnapshotMismatch(SnapshotError):
    def __init__(self, message: str, *, name: str, path: Path, expected: str, actual: str):
        super().__init__(message)
        self.name = name
        self.path = path
        self.expected = expected
        self.actual = actual


# --------------------------------------------------------------------------- serialization


def serialize(value: Any) -> str:
    """Turn a prompt into the text stored in its snapshot.

    - ``str`` is kept as is.
    - A list of chat messages (mappings with a ``role``) becomes one section per message.
    - A request mapping with ``system`` and/or ``messages`` (e.g. the kwargs passed to
      ``client.messages.create``) becomes sections: ``system``, each message, then the other keys
      in sorted order.
    - Anything else (dicts, lists, dataclasses, pydantic models) becomes sorted, indented JSON.

    Line endings are normalized to ``\\n`` so snapshots survive Git's ``autocrlf``.
    """
    if isinstance(value, str):
        text = value
    elif _is_messages(value):
        text = _sections(_message_sections(value, "messages"))
    elif isinstance(value, Mapping) and ("messages" in value or "system" in value):
        text = _sections(_request_sections(value))
    else:
        text = _to_json(value)
    return text.replace("\r\n", "\n")


def _is_messages(value: Any) -> bool:
    return (
        isinstance(value, Sequence)
        and not isinstance(value, str | bytes)
        and len(value) > 0
        and all(isinstance(m, Mapping) and "role" in m for m in value)
    )


def _request_sections(request: Mapping[str, Any]) -> list[tuple[str, str]]:
    sections: list[tuple[str, str]] = []
    if "system" in request:
        sections.append(("system", _content(request["system"])))
    if "messages" in request:
        messages = request["messages"]
        if _is_messages(messages):
            sections.extend(_message_sections(messages, "messages"))
        else:
            sections.append(("messages", _to_json(messages)))
    for key in sorted((k for k in request if k not in ("system", "messages")), key=str):
        value = request[key]
        sections.append((str(key), value if isinstance(value, str) else _to_json(value)))
    return sections


def _message_sections(messages: Sequence[Mapping[str, Any]], label: str) -> list[tuple[str, str]]:
    sections = []
    for i, message in enumerate(messages):
        extra = {k: v for k, v in message.items() if k not in ("role", "content")}
        body = _content(message.get("content", ""))
        if extra:
            body = f"{body}\n{_to_json(extra)}" if body else _to_json(extra)
        sections.append((f"{label}[{i}] {message['role']}", body))
    return sections


def _content(content: Any) -> str:
    """Render message content: a string, or a list of blocks where text blocks stay readable."""
    if isinstance(content, str):
        return content
    if isinstance(content, Sequence) and not isinstance(content, bytes):
        parts = []
        for block in content:
            block = _plain(block)
            if (
                isinstance(block, Mapping)
                and block.get("type") == "text"
                and set(block)
                <= {
                    "type",
                    "text",
                }
            ):
                parts.append(str(block.get("text", "")))
            elif isinstance(block, str):
                parts.append(block)
            else:
                parts.append(_to_json(block))
        return "\n\n".join(parts)
    return _to_json(content)


def _sections(sections: Iterable[tuple[str, str]]) -> str:
    return "\n\n".join(f"--- {title} ---\n{body}" for title, body in sections) + "\n"


def _plain(value: Any) -> Any:
    if hasattr(value, "model_dump") and callable(value.model_dump):
        return value.model_dump(mode="json")
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    return value


def _json_default(value: Any) -> Any:
    plain = _plain(value)
    if plain is not value:
        return plain
    if isinstance(value, set | frozenset):
        return sorted(value, key=repr)
    if isinstance(value, Path):
        return str(value)
    raise TypeError(f"cannot snapshot a value of type {type(value).__name__}")


def _to_json(value: Any) -> str:
    return json.dumps(
        _plain(value), indent=2, sort_keys=True, ensure_ascii=False, default=_json_default
    )


# ------------------------------------------------------------------------------- helpers


def scrub(text: str, scrubbers: Iterable[Scrubber]) -> str:
    """Apply scrubbers in order: ``(pattern, replacement)`` pairs or ``str -> str`` callables."""
    for scrubber in scrubbers:
        if callable(scrubber):
            text = scrubber(text)
        else:
            pattern, replacement = scrubber
            text = re.sub(pattern, replacement, text)
    return text


def estimate_tokens(text: str) -> int:
    """Rough token count (about 4 characters per token for English). Good for deltas, not bills."""
    return math.ceil(len(text) / 4)


def validate_name(name: str) -> str:
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name) or name.endswith("."):
        raise ValueError(
            f"invalid snapshot name {name!r}: use letters, digits, '.', '_' and '-', "
            "starting with a letter or digit"
        )
    if len(name) > _MAX_NAME:
        raise ValueError(f"snapshot name is longer than {_MAX_NAME} characters: {name!r}")
    return name


def safe_name(raw: str) -> str:
    """Turn any string (e.g. a pytest node name) into a valid, collision-resistant name.

    Valid names are returned unchanged. Otherwise unsafe characters become ``_`` and a short hash
    of the original is appended, so ``test[a b]`` and ``test[a_b]`` do not share a file.
    """
    try:
        return validate_name(raw)
    except ValueError:
        pass
    digest = hashlib.sha1(raw.encode("utf-8", "surrogatepass")).hexdigest()[:8]
    base = _UNSAFE_RE.sub("_", raw).strip("._-")[: _MAX_NAME - 9] or "snapshot"
    return validate_name(f"{base}-{digest}")


def _visible(line: str) -> str:
    stripped = line.rstrip("\n")
    body = stripped.rstrip(" \t")
    tail = stripped[len(body) :].replace(" ", "·").replace("\t", "→")
    return body + tail + line[len(stripped) :]


def format_diff(
    expected: str, actual: str, *, fromfile: str = "snapshot", tofile: str = "actual"
) -> str:
    """Unified diff where trailing whitespace on changed lines is shown as ``·``/``→``."""
    old = expected.splitlines(keepends=True)
    new = actual.splitlines(keepends=True)
    out = []
    for line in difflib.unified_diff(old, new, fromfile=fromfile, tofile=tofile):
        if line[:1] in "+-" and not line.startswith(("+++", "---")):
            line = _visible(line)
        if not line.endswith("\n"):
            line += "\n\\ No newline at end of file\n"
        out.append(line)
    return "".join(out)


def _ci() -> bool:
    return os.environ.get("CI", "").strip().lower() not in ("", "0", "false", "no")


def update_requested() -> bool:
    """True when the ``PROMPT_SNAPSHOT_UPDATE`` env var asks to accept changed snapshots."""
    return os.environ.get(UPDATE_ENV, "").strip().lower() in ("1", "true", "yes")


def read_snapshot(path: str | os.PathLike[str]) -> str:
    """Read a snapshot file the way it is compared: UTF-8, CRLF normalized to LF."""
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read().replace("\r\n", "\n")


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Not mkstemp: its 0600 mode would need os.umask() to undo, which is process-wide and racy.
    # Creating with 0666 lets the kernel apply the umask, like a plain open() would.
    tmp = path.parent / f".{path.name}.{secrets.token_hex(8)}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


# --------------------------------------------------------------------------------- store


class SnapshotStore:
    """A directory of ``<name>.txt`` snapshot files.

    ``update``: overwrite snapshots that differ (default: the ``PROMPT_SNAPSHOT_UPDATE`` env var).
    ``create_missing``: write snapshots that do not exist yet (default: yes, except when the
    ``CI`` env var is set, so a forgotten snapshot fails the build instead of passing silently).
    """

    def __init__(
        self,
        directory: str | os.PathLike[str],
        *,
        update: bool | None = None,
        create_missing: bool | None = None,
        scrubbers: Iterable[Scrubber] = (),
        hint: str = DEFAULT_HINT,
    ) -> None:
        self.directory = Path(directory)
        self.update = update_requested() if update is None else update
        self.create_missing = (not _ci()) if create_missing is None else create_missing
        self.scrubbers = list(scrubbers)
        self.hint = hint
        self.results: list[tuple[str, Outcome]] = []

    def path_for(self, name: str) -> Path:
        return self.directory / f"{validate_name(name)}{SUFFIX}"

    def read(self, name: str) -> str | None:
        path = self.path_for(name)
        try:
            return read_snapshot(path)
        except FileNotFoundError:
            return None
        except UnicodeDecodeError as exc:
            raise SnapshotError(f"prompt snapshot {path} is not valid UTF-8: {exc}") from None

    def render(self, value: Any, scrubbers: Iterable[Scrubber] = ()) -> str:
        return scrub(serialize(value), [*self.scrubbers, *scrubbers])

    def assert_match(self, value: Any, name: str, *, scrubbers: Iterable[Scrubber] = ()) -> Outcome:
        """Compare ``value`` with snapshot ``name``; raise :class:`SnapshotError` if it differs."""
        __tracebackhide__ = True  # pytest: show the diff, not this function's source
        path = self.path_for(name)
        actual = self.render(value, scrubbers)
        expected = self.read(name)
        if expected == actual:
            outcome = Outcome.MATCHED
        elif expected is None:
            if not (self.create_missing or self.update):
                raise SnapshotMissing(
                    f"prompt snapshot {name!r} does not exist ({_display(path)}). {self.hint}"
                )
            _write_atomic(path, actual)
            outcome = Outcome.CREATED
        elif self.update:
            _write_atomic(path, actual)
            outcome = Outcome.UPDATED
        else:
            raise SnapshotMismatch(
                _mismatch_message(name, path, expected, actual, self.hint),
                name=name,
                path=path,
                expected=expected,
                actual=actual,
            )
        self.results.append((name, outcome))
        return outcome


def _display(path: Path) -> str:
    """The path relative to the working directory when it is inside it (shorter test output)."""
    try:
        return str(path.resolve().relative_to(Path.cwd().resolve()))
    except (ValueError, OSError):
        return str(path)


def _mismatch_message(name: str, path: Path, expected: str, actual: str, hint: str) -> str:
    before, after = estimate_tokens(expected), estimate_tokens(actual)
    diff = format_diff(expected, actual, fromfile=f"{name} (snapshot)", tofile=f"{name} (actual)")
    return (
        f"prompt snapshot {name!r} changed ({_display(path)})\n"
        f"~{before} -> ~{after} tokens ({after - before:+d}), "
        f"{len(expected)} -> {len(actual)} chars\n\n{diff}\n{hint}"
    )
