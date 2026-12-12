# SPDD protocol — sample project

A shortened protocol with the twelve shared headings. Real projects keep their full text here.

## P01 — Authority and task entry

The owner decides intent and scope. Never start work the owner has not asked for.

### Direct entry

Choose Direct when the outcome is already clear, the affected area is bounded, the change and
its rollback are straightforward, and the checks are known. Small or moderate describes
complexity and impact, not a count of files or lines. Direct never covers a new or changed
contract, a schema or data migration, authentication or authorization logic, a change to gate
selection or pass criteria, an unresolved design or owner decision, or anything the
[profile](profile.md) lists under Not Direct. If the work turns out to cross one of these,
reclassify before going further and say why.

Direct work reads P01 and P03 of this protocol and the sources the profile names for the task,
and searches the decision record the profile names; an undecided entry it depends on stops it
as it stops any other work. It records the intended change, the affected files and the checks
briefly in chat, implements, verifies, and reports the diff and the actual results in chat or
the pull request. It creates no Canvas, Review file or slice ID, and runs no readiness, worker
or reviewer phase only for the process. An explicit implementation request already authorizes
that bounded work, with no pre-flight summary or renewed confirmation; ask only for missing
information or a decision the owner reserves.

### Review by size

Every pull request, Direct included, is reviewed before merge; only the owner waives the
review. For a small change with clear evidence, the coordinator reads the diff and the evidence
itself. A separate review session, with fresh context, is opened when the change is large: new
logic or design, a change to gate or CI pass criteria, to the root instructions or to protocol
rules, or anything in a risk zone the [profile](profile.md) lists. Whoever reviews follows
[review](workflows/review.md). A review grants no permission to merge or publish (P01).

## P02 — Source ownership and context

Read the sources the [profile](profile.md) names.

## P03 — Track and slice size

Direct, Focused or Full, by risk and size.

## P04 — Phase contracts

| Phase | Shared workflow | Input → output |
|---|---|---|
| interview | [interview](./workflows/interview.md) | Owner points → dated decisions |
| generate | [generate](./workflows/generate.md) | Ready Canvas → code and tests |
| verify | [verify](./workflows/verify.md) | Implementation → evidence |
| review | [review](./workflows/review.md) | Diff and evidence → findings |

## P05 — Canvas execution contract

A Canvas states the slice, its operations and its tests.

## P06 — Architecture and transport norms

Follow the project's architecture notes.

## P07 — Operation groups and amendments

Group operations; record amendments in the Canvas.

## P08 — Tests and gates

Run the gate the profile names.

## P09 — Evidence, review and readiness

Readiness needs evidence, including failures.

## P10 — Identity, history and commits

One slice per branch.

## P11 — Reuse, resume and collaboration

### Checkpoint

Record where work stopped.

## P12 — Adoption

Adopt the protocol one slice at a time.
