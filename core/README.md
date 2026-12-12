# Harness core

This directory holds the parts of the agent harness that do not depend on this
repository's stack. It comes from the shared repository `trangdauedu/agent-harness`
(directory `core/`), pinned in `lock.json`, and every project carries the same files at the
same paths. Change it there and update here with `sync.py`; see [Sync](#sync).

- Core files (`agents/`, `checks/`, `evals/`, `hooks/`, `policy/`, `tests/`, `context.py`, `sync.py`, `verify.py`, `receipts.md`,
  `maintenance.md`, `manifest.json`) must be identical in every repository that carries them. `manifest.json` lists each
  with its SHA-256, so two repositories carry the same core exactly when their manifests match. They use the Python 3.10+ standard library only and import nothing from the
  repository.
- Repository files (`stale-refs.json`, `never-map.json`, `context.json`, `budget.json`, `lock.json`) hold this
  repository's scope, baseline, rule map, slice layout, context-budget exceptions and pinned core release.

## Checks

| Check | Command | What it guards |
| --- | --- | --- |
| Stale references | `python3 harness/checks/stale_refs.py` | Harness files (entry files, skills, protocol, workflows, templates) name no retired tool or command and no model by name; the terms and their fixes are in `checks/stale_refs.py`. |
| Never rules | `python3 harness/checks/never_map.py [--report]` | Every "Never" rule of the harness names the sensor that fails when it is broken (`policy:<id>`, a file, or `<path>::<symbol>`), or says why only review can catch it. |
| Protocol shape | `python3 harness/checks/protocol_shape.py` | `spdd/protocol.md` keeps the twelve shared `## Pnn` headings in order, the P04 table routes every phase to an existing `spdd/workflows/<phase>.md`, and each workflow links back to the protocol. `spdd/profile.md` has the shared item list, and the shared texts (interview workflow, "Direct entry", "Review by size") match the hashes in the check, so a change made in one repository only fails. |
| Command policy | `python3 harness/policy/generate.py --check` | `.claude/settings.json` and `.codex/rules/harness.rules` are generated from `policy/commands.json` and only restrict. |
| Eval cases | `python3 harness/checks/evals.py [--list]` | `evals/core-cases.json` (the shared stack-neutral cases) and the repository's `spdd/harness/eval-cases.json` keep one format, IDs do not clash, and no core case names a stack tool. Running the cases is a separate, owner-approved step. |
| Context budget | `python3 harness/checks/context_budget.py [--report]` | The files an agent loads stay small: root `AGENTS.md` ≤ 900 words, the `AGENTS.md` chain down to any directory ≤ 32 KiB (Codex stops there), each skill description ≤ 1,024 characters, each `SKILL.md` ≤ 500 lines, each `spdd/workflows/<phase>.md` ≤ 800 words. A file that cannot meet a limit yet is listed in `budget.json` with its size and reason; the size only goes down. The core tests run it on the repository. |
| Core manifest | `python3 harness/checks/manifest.py [--write \| --compare OTHER]` | Every core file matches its SHA-256 in `manifest.json`, none is missing or unlisted. `--compare` takes another repository's root or manifest and lists the files that differ; a matching `core_digest` means the same core. After an agreed core change, apply it in every repository and run `--write` in each. The core tests run the check. |
| Maintenance log | `python3 harness/checks/maintenance.py [--due]` | Each entry of `spdd/harness/maintenance-log.json` (one per review that [maintenance.md](maintenance.md) describes: on a model change, monthly, or after a core change) has its fields, known eval case IDs and dates in order. `--due` says when the next monthly review is due; the gate does not run it. |
| Receipts | `python3 harness/checks/receipts.py <evidence\|reference\|freshness\|gates> <file.json>` | A JSON receipt (evidence, test references, freshness fingerprints, action gates) is consistent with the [receipt contract](receipts.md). It checks one file a person or agent wrote; the gate does not run it on every change. |

## Sync

`lock.json` pins the core: the shared repository, the release tag and its commit, the
`core_digest` and every core file with its SHA-256.

    python3 harness/sync.py check                          # offline: the core matches the lock
    python3 harness/sync.py files [--json]                 # the core paths the lock manages
    python3 harness/sync.py update --source URL_OR_PATH --ref vX.Y.Z

`check` fails when a core file is missing or differs from the lock, or when the
manifest's `core_digest` differs from the lock's; the repository gate runs it. `update`
fetches the release, checks each file against the release's manifest, replaces the core,
removes files the release dropped, rewrites `manifest.json` and `lock.json`, then runs
the agent and policy generators (`--no-generate` skips them). It refuses to overwrite a
core file changed here; fix the change in the shared repository instead, or pass
`--force`.

A change that cannot wait for a release goes in `local_patches` in `lock.json`, with the
path and a reason. `check` accepts the patched file and fails once it matches the lock
again, so the list only shrinks; `update` keeps patched files as they are.

## Phase context

`python3 harness/context.py <slice> --phase generate|review|resume` prints what a new
session of that phase reads: the protocol sections and the phase workflow named in
`context.json`, then the whole Canvas (generate, review) or only the checkpoint of the
Review, or of the Canvas when there is no Review yet (resume). Each block carries its file,
lines and SHA-256, and the output says how many words it selected out of how many. The
review phase never opens the worker's Review, so a separate reviewer writes its findings
first (P09). A coordinator pastes the output into the brief of a worker or reviewer it
starts, or the session runs the command itself. Add `--format json` for a tool. It only
reads; it grants nothing and says nothing about whether evidence is fresh.

## Subagents

Two read-only subagents, the same in every repository, defined once in `agents/`:

- `spdd-explorer` (Read, Grep, Glob) searches the code and the SPDD sources and returns
  findings with file and line, so a broad search does not fill the caller's context.
- `spdd-reviewer` (Read, Grep, Glob, Bash; no Write or Edit) is the separate reviewer of
  P09: it reads the phase context, the diff and the gate output, and writes its findings
  before it reads the worker's Review.

Designing a Canvas and changing code are phases in `spdd/workflows/`, run by the session
itself, not subagents. `python3 harness/agents/generate.py` writes `.claude/agents/*.md`
and `.codex/agents/*.toml` from `agents/*.md`; the core tests fail when a generated file is
edited by hand. Codex cannot limit an agent's tools, so its instructions start with "Do not
edit, create or delete files". No agent pins a model: each runs on the model of the
session that calls it. A repository may name models for separate sessions elsewhere.

Run the core's own tests with `python3 -m unittest discover -s harness/tests -t .`.
The repository gate runs the tests and every check; see the repository's verification docs.

Exit codes: `0` clean, `1` findings, `2` configuration error. Each finding says how to fix it.

### Stale-reference baseline

`stale-refs.json` lists the findings that existed when the check was added. The
baseline only shrinks: a count above it fails as a new finding, and a count below it
fails until `python3 harness/checks/stale_refs.py --shrink-baseline` lowers it. Do not
add entries by hand; fix the reference instead. Historical records (slice reviews,
change logs, dated plans) stay outside `scope`.

## Command policy

`policy/commands.json` is the one source of the git commands an agent may not run
(`forbidden`) or must ask a person about (`prompt`). Each rule carries the Claude Code
patterns, the Codex prefix patterns, the reason the agent sees and example commands; the
`allowed` list holds commands no rule may block. After editing it, run
`python3 harness/policy/generate.py` and commit the two generated files with it.

The patterns match the command text an agent writes, so they are guidance, not a
security boundary; Codex matches only exact argument prefixes, so it catches fewer
spellings than Claude Code. Two layers do not depend on the agent tool:

- `hooks/pre_push.py`, run by the repository's pre-push hook, refuses a push that deletes
  or rewrites a branch in `protected_branches`.
- Branch protection on the hosting service, which also covers `--no-verify`.

Personal settings (`allow` rules, plugins to switch off) go in
`.claude/settings.local.json` or `~/.codex/`, which are not tracked.

## Local verification

For hand-back in a clean worktree, run `python3 scripts/worker_gate.py --profile local`.
Use the same non-secret profile label only for equivalent environments, flags, fixtures
and ignored inputs. Change the label when these change. Without a profile the command
only previews selection. Add `--details` for the native plan and log digests. The repository adapter supplies the commands. The shared
`verify.py` coordinates one wrapper at a time per POSIX checkout, recording commands,
start times, durations, exit codes and log digests under the Git directory in
`worker-verification/`. It cannot see runners started outside this wrapper.

- `LIGHT`, `STANDARD` or `FULL` names the coverage the repository selected.
  Use the printed command, including its mode. A preview has result `not-run`.
- `WAIT` means another wrapper holds the checkout. Do not start a second command.
- `REUSE` covers only the recorded checks for this snapshot and profile.
  `TARGETED` indicates the only remaining automatic step is supplemental.
- `BLOCKED` or a failed step requires diagnosis. Check the printed reason and logs.

Only the designated runner adds `--run` after checking existing evidence. It executes
the uncovered steps, stores local logs and emits a JSON result. Wait for completion.
Check the actual logs, outstanding task-specific requirements and P09 before hand-back.
Refresh the remote base before merge. Local records do not authorize any external action.
