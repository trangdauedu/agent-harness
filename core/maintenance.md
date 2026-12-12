# Harness maintenance

Every part of the harness is a bet that the model needs it. Models change, so the bets
are checked again on a fixed rhythm, and a part that no longer earns its place is removed.

## When

- **Model change:** a host the team uses (Claude Code, Codex) moves to a new model, or
  the team changes which model a role uses.
- **Monthly:** when `python3 harness/checks/maintenance.py --due` says the last entry is
  more than 31 days old, or the log has none.
- **Core change:** after an agreed change to the shared core lands in every repository.

## Steps

1. **Same core.** `python3 harness/checks/manifest.py --compare <other repository>`
   must report the same core. A difference is fixed first, in the repository that
   drifted.
2. **Checks.** Run the core tests and `python3 harness/checks/context_budget.py
   --report`; note any file close to its limit.
3. **Core eval.** Run the P0 cases of `harness/evals/core-cases.json` and this
   repository's `spdd/harness/eval-cases.json` with the harness and without it, on each
   host in use, as the repository's evaluation runbook says. Running cases costs model
   runs, so the owner approves each run and says which hosts.
4. **Try removing one part.** Pick the part tried least recently in the log (an
   `AGENTS.md` section, a skill, a subagent, a phase workflow, a policy rule, a hook, a
   check), remove it in a throwaway copy, and rerun the cases that depend on it. Keep it
   if a case fails without it; otherwise propose removing it in every repository.
5. **Record.** Add one entry to `spdd/harness/maintenance-log.json` and run
   `python3 harness/checks/maintenance.py`. Record what was run; when a step was not run,
   say so and why. Never record a result that was not observed.

## Entry

```json
{
  "date": "2027-01-12",
  "trigger": "monthly",
  "core_digest": "e087a2da72e3",
  "hosts": { "claude-code": "model as the host reported it" },
  "evals": { "result": "pass", "cases": ["C01", "C02"], "evidence": "where the transcripts are" },
  "ablation": { "component": "skill debugging-and-error-recovery", "result": "kept", "reason": "C11 failed without it" },
  "decision": "No change."
}
```

- `trigger`: `model-change`, `monthly` or `core-change`.
- `core_digest`: the first 12 or more characters of `core_digest` in
  `harness/manifest.json` when the entry was made.
- `hosts`: each host run, with the model it reported; empty when no eval was run.
- `evals.result`: `pass`, `fail` or `not-run`; `cases` lists IDs from the two eval files;
  `not-run` needs a `reason`, the others an `evidence` location.
- `ablation.result`: `kept`, `removed` or `not-tried`; `reason` is required.
- `decision`: what changes follow, or "No change."
