# prompt-snapshot

**Snapshot (golden-file) regression tests for LLM prompts: a pytest fixture, readable diffs and a token-budget CLI**

[![CI](https://github.com/GuiDobelin/prompt-snapshot/actions/workflows/ci.yml/badge.svg)](https://github.com/GuiDobelin/prompt-snapshot/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

<!-- TODO: one paragraph on the problem this solves and who it is for. -->

```text
$ prompt-snapshot --help
```

## Install

```bash
pip install "git+https://github.com/GuiDobelin/prompt-snapshot"
```

## Usage

### CLI

```bash
prompt-snapshot ...
```

### Python

```python
import prompt_snapshot
```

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
