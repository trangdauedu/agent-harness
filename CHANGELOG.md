# Changelog

## Unreleased

## v0.1.0

The core as enterprise-iam and fe-remix carried it on 2026-12-12 (both `core_digest`
232709a79c59), plus:

- `sync.py`: `check`, `files` and `update` to pin a project's core to a release through
  `harness/lock.json`, with `local_patches` that only shrink. Tests in `tests/test_sync.py`.
- `checks/manifest.py`: `lock.json` is a repository file, not a core file.
- `README.md`: a Sync section.

A project adopting v0.1.0 runs `sync.py update --source ... --ref v0.1.0`, commits the new
`harness/lock.json`, `harness/sync.py`, `harness/tests/test_sync.py` and the changed
files, adds `python3 harness/sync.py check` to its gate, and reads its list of core files
from the lock (`python3 harness/sync.py files --json`) instead of keeping its own copy.
