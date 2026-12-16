import argparse
import json
import os
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

import prompt_snapshot
from prompt_snapshot import __version__
from prompt_snapshot.core import DIRNAME, SUFFIX, estimate_tokens, format_diff, read_snapshot

_SKIP_DIRS = {"node_modules", "__pycache__", "site-packages"}


class CliError(Exception):
    pass


def _read(path: Path) -> str:
    try:
        return read_snapshot(path)
    except UnicodeDecodeError:
        raise CliError(f"{path}: not valid UTF-8") from None
    except OSError as exc:
        raise CliError(f"{path}: {exc.strerror or exc}") from None


def find_snapshots(paths: Sequence[Path]) -> list[Path]:
    """Snapshot files under ``paths``: files given directly, or ``*.txt`` in snapshot folders."""
    found: list[Path] = []
    for path in paths:
        if path.is_file():
            found.append(path)
        elif path.is_dir():
            found.extend(_walk(path, inside=DIRNAME in path.resolve().parts))
        else:
            raise CliError(f"{path}: no such file or directory")
    return sorted(dict.fromkeys(found))


def _skip(directory: Path) -> bool:
    name = directory.name
    if name.startswith(".") or name in _SKIP_DIRS:
        return True
    # any virtualenv, whatever it is called
    return (directory / "pyvenv.cfg").is_file()


def _line_count(text: str) -> int:
    # not splitlines(): it also breaks on form feeds, U+2028 and friends
    return text.count("\n") + (1 if text and not text.endswith("\n") else 0)


def _walk(root: Path, inside: bool) -> Iterator[Path]:
    for dirpath, dirnames, filenames in os.walk(root):
        here = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if not _skip(here / d))
        if inside or DIRNAME in here.relative_to(root).parts:
            for name in sorted(filenames):
                if name.endswith(SUFFIX) and not name.startswith("."):
                    yield here / name


def _list(args: argparse.Namespace) -> int:
    rows = []
    for path in find_snapshots(args.paths or [Path(".")]):
        text = _read(path)
        tokens = estimate_tokens(text)
        rows.append(
            {
                "path": str(path),
                "lines": _line_count(text),
                "chars": len(text),
                "tokens": tokens,
                "over_budget": args.max_tokens is not None and tokens > args.max_tokens,
            }
        )
    over = [r for r in rows if r["over_budget"]]
    if args.json:
        print(json.dumps(rows, indent=2))
    elif not rows:
        print("no prompt snapshots found", file=sys.stderr)
    else:
        width = max(len(r["path"]) for r in rows)
        print(f"{'snapshot':<{width}}  {'lines':>6}  {'chars':>8}  {'~tokens':>8}")
        for r in rows:
            mark = "  over budget" if r["over_budget"] else ""
            print(f"{r['path']:<{width}}  {r['lines']:>6}  {r['chars']:>8}  {r['tokens']:>8}{mark}")
        total = sum(r["tokens"] for r in rows)
        noun = "snapshot" if len(rows) == 1 else "snapshots"
        print(f"{len(rows)} {noun}, ~{total} tokens in total")
    if over:
        noun = "snapshot is" if len(over) == 1 else "snapshots are"
        print(f"{len(over)} {noun} over --max-tokens {args.max_tokens}", file=sys.stderr)
        return 1
    return 0


def _diff(args: argparse.Namespace) -> int:
    old, new = _read(args.old), _read(args.new)
    if old == new:
        print("no differences")
        return 0
    before, after = estimate_tokens(old), estimate_tokens(new)
    print(f"~{before} -> ~{after} tokens ({after - before:+d}), {len(old)} -> {len(new)} chars")
    sys.stdout.write(format_diff(old, new, fromfile=str(args.old), tofile=str(args.new)))
    return 1


def _non_negative(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an integer: {value!r}") from None
    if number < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="prompt-snapshot",
        description=prompt_snapshot.__doc__,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    ls = sub.add_parser(
        "list",
        help="list snapshots with their size and approximate tokens",
        description=f"List prompt snapshots (*{SUFFIX} under {DIRNAME}/ folders) with their size. "
        "Token counts are a ~4 chars/token estimate.",
    )
    ls.add_argument("paths", nargs="*", type=Path, help="files or folders (default: .)")
    ls.add_argument(
        "--max-tokens",
        type=_non_negative,
        metavar="N",
        help="exit 1 if any snapshot is estimated above N tokens (a prompt-size budget for CI)",
    )
    ls.add_argument("--json", action="store_true", help="print JSON instead of a table")
    ls.set_defaults(func=_list)

    diff = sub.add_parser(
        "diff",
        help="diff two prompt files with the token delta",
        description="Show a unified diff of two prompt files and the token delta. "
        "Exit 0 if they are identical, 1 if they differ.",
    )
    diff.add_argument("old", type=Path)
    diff.add_argument("new", type=Path)
    diff.set_defaults(func=_diff)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except CliError as exc:
        print(f"prompt-snapshot: error: {exc}", file=sys.stderr)
        return 2
    except BrokenPipeError:
        # e.g. `prompt-snapshot list | head`: silence the flush error at interpreter exit
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
