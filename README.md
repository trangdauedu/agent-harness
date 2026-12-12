# agent-harness

The shared agent harness for trangdauedu projects. `core/` is the stack-neutral part every
project carries in its `harness/` directory: checks, the command policy, the two read-only
subagents, the phase-context tool, the verification wrapper, eval cases and their tests.
It uses the Python 3.10+ standard library only.

Projects do not depend on this repository at run time. Each one vendors a tagged release
into `harness/` and pins it in `harness/lock.json`, so its gate runs offline and a core
change reaches a project only through a reviewed pull request there.

## Layout

| Path | What it holds |
| --- | --- |
| `core/` | The files that become a project's `harness/`, with `manifest.json` listing each file's SHA-256 |
| `core/sync.py` | The command a project uses to check, list and update its pinned core |
| `fixtures/sample-project/` | A minimal project the core's tests run against |
| `scripts/selftest.py` | Builds a throwaway project from the fixture and the core, then runs every test and check |
| `CHANGELOG.md` | What changed in each release, and what a project must do when it updates |

Stack profiles (protocol and workflow text per stack) and a starter for new projects come
in later releases; see `CHANGELOG.md`.

## Use in a project

First time, from the project root, with a checkout of this repository next to it:

    python3 ../agent-harness/core/sync.py update --source ../agent-harness --ref v0.1.0

Later updates use the copy the project already has:

    python3 harness/sync.py update --source ../agent-harness --ref vX.Y.Z

`--source` also takes the repository's git URL. Then run the project's gate, review the
diff and open a pull request. The project's gate runs `python3 harness/sync.py check`,
which fails when a core file no longer matches the lock. See `core/README.md` for every
check and for `local_patches`.

## Change the core

1. Change files under `core/` on a branch.
2. Run `python3 scripts/selftest.py --write-manifest`. It rewrites `core/manifest.json` and
   runs the tests and checks; commit the manifest with the change.
3. Add the change to `CHANGELOG.md` under "Unreleased", with any step a project must take.
4. After the pull request merges, the owner tags the release (`vMAJOR.MINOR.PATCH`).

Versions follow SemVer: a patch fixes without changing what a project must provide, a
minor adds something a project may adopt, a major changes what a project must provide
(a repository file's format, a required protocol section).

A text shared word for word between projects (the interview workflow, the "Direct entry"
and "Review by size" subsections) is hash-locked in `core/checks/protocol_shape.py`.
Change the hash there and the fixture together.
