# Harness receipt contract — version 1

Markdown Canvas/Review remains sufficient. This JSON interface is for repeatable
consistency checks, not a new lifecycle database, proof of authority or execution
engine. A checker never runs commands/URLs from data, writes files, contacts a
service or grants permission. A valid FAIL receipt is still a failure.

The contract is part of the shared harness core and is identical in every
repository that uses it. `harness/checks/receipts.py` is the reference checker
(Python standard library); a repository may add its own checker, which must pass
the shared cases in `harness/tests/receipt-cases.json`. Run from the repository root:

```bash
python3 harness/checks/receipts.py evidence path/to/receipt.json
python3 harness/checks/receipts.py reference path/to/references.json
python3 harness/checks/receipts.py freshness path/to/fingerprints.json
python3 harness/checks/receipts.py gates path/to/action.json
```

All documents have `schema_version: 1`. Unknown fields, wrong types, invalid enums,
empty identifiers and malformed JSON are rejected. Exit 0 means consistent input,
1 means a semantic inconsistency, 2 means invalid shape/usage/input. JSON output
contains `consistent` and `errors`; it must not say an action is authorized.

Paths are repository-relative files, without traversal, URL, absolute path or
escaping symlinks. A reference cannot point to a directory. Missing planned NEW
files are permitted only by reference mode at the planning stage; existing
ancestors must still stay inside the repository. Fragments/line suffixes belong
in Markdown, not machine path fields. References prove existence, not content truth.

## Evidence

Required shared fields:

- `id`, `revision`, `runtime`, `timestamp` (ISO date-time with timezone).
- `kind`: `automated` or `manual`.
- `command_or_procedure`: exact executed command or inspection procedure (data only).
- `result`: `PASS`, `FAIL`, `BLOCKED`, `NOT_RUN`, `WAIVED`, `NOT_APPLICABLE`.
- `ready`: actual boolean; true only with PASS and no incomplete required selection.
- `limitation`: string; explain every non-PASS result.
- `evidence_ref`: required existing file for PASS/FAIL; optional otherwise.
- `waiver`: required exactly for WAIVED, with nonempty `authority_ref`,
  `gate`, `scope_revision`, `profile`, `reason`, `risk`, `follow_up` (P09).
  scope_revision must equal revision; gate must equal the evidence id and profile
  must equal runtime. Use runtime to identify the actual named execution profile.
  authority_ref is a descriptive reference, not authenticated by this tool.

Automated evidence additionally has `collector`, `counts: {executed, skipped}`
(nonnegative safe integers), and `selection: {required, executed, skipped}`
(arrays of unique nonempty IDs). IDs may name tests or explicitly described
selections such as a spec/project. The required list cannot be empty. Executed
and skipped IDs must not overlap; counts cannot be less than listed IDs. PASS
needs a nonzero executed count and all required IDs executed without a required
skip. Tests outside the required selection may skip, with a limitation. Other
results may record incomplete/zero counts. This checks reported selection, not
runner collection itself; retain the actual collector log.

Manual evidence has `observation` (nonempty for PASS/FAIL). It has no collector,
counts or selection fields. Coverage/performance claims retain instrumentation
provenance in the referenced evidence; numeric test counts alone are not coverage.

## Test references

Fields: `stage` (`plan` or `evidence`) and nonempty `entries`. Each entry has
`path` (covered source file), `disposition` (`REUSE`, `EXTEND`, `NEW`, `NOT_NEEDED`),
`owner`, and optional `test_ref`, `collector`, `reason`.

REUSE/EXTEND need an existing test_ref and collector at both stages. NEW needs
reason, test_ref and collector; source/test paths may be missing at plan stage,
but must exist at evidence stage. NOT_NEEDED needs a reason. All other source
paths must exist. This does not override colocation rules or prove assertions
exercise the claimed behavior; reviewers inspect that relationship.

## Freshness

Fields: `recorded` and `current`, each with the five nonempty fingerprints
`design`, `contract`, `source`, `runtime`, `policy`. Use immutable identity/hash
strings; an inapplicable dimension is `n/a:<reason>` in both snapshots. Every
dimension is required and compared exactly. A mismatch means affected evidence
needs review/refresh; it does not prescribe replaying every test. The caller
supplies fingerprints; the checker does not infer relevant change scope.

## Action gates

Fields: `action`, `revision`, optional `authority`, `gates`, `independent_review`.
Actions: `read`, `edit`, `push`, `create_pr`, `merge`, `publish`, `deploy`,
`live_write`. `authority` has `status` (`GRANTED` or `MISSING`), `action`,
`revision`, `reference`. Non-read actions need a GRANTED record matching that
action and revision. This is declared consistency only: consult the real user
instruction/approval and host controls before acting.

Each gate has `id`, `required_for` (unique action array), `result`, optional
`evidence_ref` and `waiver`. Result vocabulary and waiver shape are as above;
WAIVED always needs full metadata, even for a gate not required for this action.
PASS/FAIL require an existing evidence_ref. Waiver scope must match revision and
gate must match the gate id. Profile and follow_up must be explicit; the checker
cannot verify that the declared profile or follow-up is appropriate to that gate.
Required gates permit PASS or a fully recorded WAIVED result only. Gate IDs are
unique. Applicability comes from P08/P09 and the reviewed Canvas; callers cannot
use this tool to discover or omit policy gates.

`independent_review` has `required` (boolean), `result`, optional `evidence_ref`
and `waiver`, using the same result rules (`waiver.gate` is `independent_review`). If required, it must PASS or have a
fully recorded waiver. The checker cannot establish reviewer independence.

A blocked LIVE gate required for merge/deploy does not prohibit creating an
otherwise authorized PR that clearly reports the gap. Changing action to merge
checks those merge gates. There is no universal ready flag for all actions.
