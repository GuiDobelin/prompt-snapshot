# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-12-16

### Added

- `SnapshotStore` and `serialize()`: prompts (strings, chat message lists, request kwargs, JSON-able
  objects) stored as readable `<name>.txt` files and compared exactly.
- Failure messages with a unified diff, visible trailing whitespace and the approximate token delta.
- Missing snapshots are created locally and fail when `CI` is set.
- Opt-in scrubbers for volatile values (`UUID`, `ISO_DATETIME`, `ISO_DATE`, custom regex or callable).
- pytest plugin: `prompt_snapshot` fixture, `--prompt-snapshot-update` / `PROMPT_SNAPSHOT_UPDATE=1`,
  names derived from test ids, clash detection and a summary line.
- CLI: `prompt-snapshot list` (size, approximate tokens, `--max-tokens` budget, `--json`) and
  `prompt-snapshot diff`.
