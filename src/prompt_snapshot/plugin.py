"""pytest plugin: the ``prompt_snapshot`` fixture and the ``--prompt-snapshot-update`` option.

Snapshots live next to the test file, in ``__prompt_snapshots__/<test module>/<name>.txt``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

from prompt_snapshot.core import (
    DIRNAME,
    UPDATE_ENV,
    Outcome,
    Scrubber,
    SnapshotError,
    SnapshotStore,
    safe_name,
    update_requested,
)

HINT = f"Run pytest with --prompt-snapshot-update (or {UPDATE_ENV}=1) to accept the new version."

_session_key = pytest.StashKey["_Session"]()


class _Session:
    def __init__(self, update: bool) -> None:
        self.update = update
        self.stores: dict[Path, SnapshotStore] = {}
        self.owners: dict[Path, str] = {}

    def store(self, directory: Path) -> SnapshotStore:
        if directory not in self.stores:
            self.stores[directory] = SnapshotStore(directory, update=self.update, hint=HINT)
        return self.stores[directory]

    def counts(self) -> Counter[Outcome]:
        return Counter(outcome for s in self.stores.values() for _, outcome in s.results)


class PromptSnapshot:
    """Callable fixture value: ``prompt_snapshot(value, name=None, scrubbers=())``.

    Without ``name`` the test's own name is used; a second unnamed call in the same test gets
    ``-2``, a third ``-3``, and so on.
    """

    def __init__(self, session: _Session, directory: Path, test_id: str, nodeid: str) -> None:
        self._session = session
        self._store = session.store(directory)
        self._test_id = test_id
        self._nodeid = nodeid
        self._unnamed = 0

    @property
    def directory(self) -> Path:
        return self._store.directory

    def __call__(
        self, value: Any, name: str | None = None, *, scrubbers: Iterable[Scrubber] = ()
    ) -> Outcome:
        __tracebackhide__ = True
        if name is None:
            self._unnamed += 1
            raw = self._test_id if self._unnamed == 1 else f"{self._test_id}-{self._unnamed}"
            name = safe_name(raw)
        path = self._store.path_for(name)
        owner = self._session.owners.setdefault(path, self._nodeid)
        if owner != self._nodeid:
            raise SnapshotError(
                f"prompt snapshot {name!r} is already used by {owner}; "
                "give each test its own snapshot name"
            )
        return self._store.assert_match(value, name, scrubbers=scrubbers)

    assert_match = __call__


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("prompt-snapshot")
    group.addoption(
        "--prompt-snapshot-update",
        action="store_true",
        default=False,
        help="write changed and missing prompt snapshots instead of failing",
    )


def pytest_configure(config: pytest.Config) -> None:
    update = config.getoption("--prompt-snapshot-update") or update_requested()
    config.stash[_session_key] = _Session(update)


@pytest.fixture
def prompt_snapshot(request: pytest.FixtureRequest) -> PromptSnapshot:
    """Compare a prompt with its snapshot: ``prompt_snapshot(build_prompt(...))``."""
    session = request.config.stash[_session_key]
    test_file = Path(request.node.path)
    directory = test_file.parent / DIRNAME / test_file.stem
    # nodeid "tests/test_x.py::TestA::test_b[p]" -> "TestA.test_b[p]": classes stay distinct.
    local_id = request.node.nodeid.split("::", 1)[-1].replace("::", ".")
    return PromptSnapshot(session, directory, local_id, request.node.nodeid)


def pytest_terminal_summary(terminalreporter: Any, config: pytest.Config) -> None:
    session = config.stash.get(_session_key, None)
    if session is None:
        return
    counts = session.counts()
    if not counts:
        return
    parts = [f"{counts[o]} {o.value}" for o in Outcome if counts[o]]
    terminalreporter.write_line(f"prompt snapshots: {', '.join(parts)}")
