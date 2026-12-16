# prompt-snapshot

**Snapshot (golden-file) regression tests for LLM prompts: a pytest fixture, readable diffs and a token-budget CLI**

[![CI](https://github.com/GuiDobelin/prompt-snapshot/actions/workflows/ci.yml/badge.svg)](https://github.com/GuiDobelin/prompt-snapshot/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

Prompts are built by code: templates, retrieved chunks, few-shot examples, tool definitions. A
refactor that adds a stray space, drops a sentence or doubles the context changes what the model
sees, and nothing in a normal test suite notices. `prompt-snapshot` stores the exact prompt your
code builds in a readable text file next to the test, fails the test with a diff when it changes,
and lets you accept the change with one flag, so every prompt change shows up in code review.

It never calls a model: tests stay fast, offline and deterministic.

```text
E   prompt_snapshot.core.SnapshotMismatch: prompt snapshot 'test_rag_request' changed (__prompt_snapshots__/test_rag_prompt/test_rag_request.txt)
E   ~108 -> ~108 tokens (+0), 430 -> 432 chars
E
E   --- test_rag_request (snapshot)
E   +++ test_rag_request (actual)
E   @@ -1,6 +1,7 @@
E    --- system ---
E    You answer questions using only the numbered sources below.
E   -Cite every claim as [n]. If the sources do not contain the answer, say so.
E   +Cite every claim as [n].··
E   +If the sources do not contain the answer, say so.
E
E    --- messages[0] user ---
E    Sources:
E
E   Run pytest with --prompt-snapshot-update (or PROMPT_SNAPSHOT_UPDATE=1) to accept the new version.
```

Trailing whitespace on changed lines is shown as `·` (spaces) and `→` (tabs).

## Install

```bash
pip install "git+https://github.com/GuiDobelin/prompt-snapshot"
```

The pytest plugin registers itself; the core library and the CLI have no dependencies.

## Usage

### pytest

```python
# examples/test_rag_prompt.py
from rag_prompt import build_request

CHUNKS = [
    "citerag splits documents into chunks and stores their embeddings in Qdrant.",
    "Answers cite the chunks they used, with page numbers for PDFs.",
]


def test_rag_request(prompt_snapshot):
    prompt_snapshot(build_request("Where are embeddings stored?", CHUNKS))
```

The first run writes `__prompt_snapshots__/test_rag_prompt/test_rag_request.txt` next to the test
file. Commit it. A request dict (the kwargs you pass to `client.messages.create`) is stored as
readable sections, `system` and `messages` first and the other keys sorted:

```text
--- system ---
You answer questions using only the numbered sources below.
Cite every claim as [n]. If the sources do not contain the answer, say so.

--- messages[0] user ---
Sources:

[1] citerag splits documents into chunks and stores their embeddings in Qdrant.

[2] Answers cite the chunks they used, with page numbers for PDFs.

Question: Where are embeddings stored?

--- max_tokens ---
1024

--- model ---
claude-opus-5-5
```

When the prompt changes, the test fails with the diff above. If the change is intended:

```text
$ pytest --prompt-snapshot-update
..                                                                       [100%]
prompt snapshots: 2 updated
2 passed in 0.01s
```

and the updated `.txt` files show up in `git diff` for review.

What gets stored:

| Value | Snapshot |
|---|---|
| `str` | the string, byte for byte (CRLF normalized to LF) |
| list of `{"role", "content"}` messages | one `--- messages[i] role ---` section per message |
| dict with `system` / `messages` | `system`, each message, then the other keys sorted |
| anything else (dict, list, dataclass, pydantic model) | sorted, indented JSON |

Text content blocks (`{"type": "text", "text": ...}`) are shown as plain text; other blocks
(images, tool use, blocks with `cache_control`) as JSON.

Options:

- `prompt_snapshot(value, "name")` picks the snapshot name. By default it is the test id
  (`TestClass.test_name[param]`, made filesystem-safe); a second unnamed call in the same test gets
  `-2`. Two tests using the same name fail instead of overwriting each other.
- `prompt_snapshot(value, scrubbers=[ISO_DATE, UUID])` replaces volatile values before comparing.
  Built-ins: `UUID`, `ISO_DATETIME`, `ISO_DATE`; a scrubber can also be a `(regex, replacement)`
  pair or any `str -> str` callable.
- **CI:** when the `CI` environment variable is set (GitHub Actions, GitLab and most CI systems set
  it), a missing snapshot fails instead of being created, so a forgotten `git add` cannot pass.

### CLI

```text
$ prompt-snapshot --help
usage: prompt-snapshot [-h] [--version] {list,diff} ...

Snapshot (golden-file) regression tests for LLM prompts: a pytest fixture,
readable diffs and a token-budget CLI.

positional arguments:
  {list,diff}
    list       list snapshots with their size and approximate tokens
    diff       diff two prompt files with the token delta
```

`list` finds every `__prompt_snapshots__` folder (skipping `.git`, virtualenvs and
`node_modules`). With `--max-tokens` it is a prompt-size budget for CI:

```text
$ prompt-snapshot list --max-tokens 100
snapshot                                                                    lines     chars   ~tokens
__prompt_snapshots__/test_rag_prompt/test_rag_request.txt                      19       432       108  over budget
__prompt_snapshots__/test_rag_prompt/test_rag_request_without_sources.txt      17       285        72
2 snapshots, ~180 tokens in total
1 snapshot is over --max-tokens 100
$ echo $?
1
```

Token counts are an estimate (about 4 characters per token), good for budgets and deltas, not for
billing. `--json` prints the same data as JSON.

`prompt-snapshot diff OLD NEW` compares two prompt files, for example a snapshot against
`git show main:path/to/snapshot.txt > old.txt`. It exits 0 if they are identical and 1 if not.

### Python

```python
from prompt_snapshot import ISO_DATE, SnapshotMismatch, SnapshotStore

store = SnapshotStore("snapshots", scrubbers=[ISO_DATE])
store.assert_match({"system": "Today is 2026-12-16.", "messages": []}, "system-prompt")
# -> Outcome.CREATED the first time, Outcome.MATCHED after that;
#    raises SnapshotMismatch (an AssertionError) with the diff when it changes.
```

`SnapshotStore(update=True)` (or `PROMPT_SNAPSHOT_UPDATE=1`) overwrites changed snapshots;
`serialize(value)` returns the text that would be stored.

## Caveats

- Snapshots are compared byte for byte, so tools that rewrite text files will break them. Exclude
  the folders from pre-commit hooks such as `end-of-file-fixer` and `trailing-whitespace`:
  `exclude: __prompt_snapshots__/`.
- Snapshot names that differ only in case (`Prompt` / `prompt`) share one file on macOS and
  Windows. Keep names lowercase if your team uses those systems.
- With `pytest-xdist`, two tests that use the same explicit name in different workers are not
  detected as a clash, and the `prompt snapshots: ...` summary line is not printed (the counts
  live in the workers). Updating with `-n` works; check `git status` for the changed files.

## Development

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check . && ruff format --check .
```

## Ecosystem

Part of a set of small tools around [citerag](https://github.com/GuiDobelin/citerag), a self-hostable
RAG API that answers questions about your documents with verifiable citations.

## License

[MIT](LICENSE)
