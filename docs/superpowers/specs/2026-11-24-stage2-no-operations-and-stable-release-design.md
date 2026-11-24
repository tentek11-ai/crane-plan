# Stage 2 Without Operations and Stable Release Design

## Intent

CranePlan must let a user issue a preliminary PPRk after accepting a standard-area Stage 1 result even when there are no explicit lifting operations. A report generated without user edits must not be rejected as changed during generation.

## Goals

- Treat an accepted scenario with no operation assignments and no routes as “routes are not required”, without asking for a confirmer name.
- Keep route confirmation strict whenever at least one operation or route exists.
- Exclude nondeterministic verification runtime from the release fingerprint while retaining all engineering values, checks, source hashes, scenario values, and editable project/release data.
- Preserve the existing protection against actual edits or source-file changes during PDF generation.

## Non-goals

- Do not allow a partially routed operational scenario to bypass Stage 2 confirmation.
- Do not remove the publication fingerprint guard.
- Do not change approval/status completeness rules beyond the no-operation case.

## Approaches

1. Disable the publication guard. Rejected because it would permit real mid-generation changes.
2. Reuse only the initial fingerprint. Rejected because external source files could change during generation.
3. Canonicalize volatile verification timing and explicitly classify the empty-operation Stage 2 case. Selected because it fixes both root causes while preserving engineering and source-file integrity checks.

## Behavior

- If both `operation_assignment_slots` and `routes` are empty, the Stage 2 confirmation action displays: “Для принятого варианта отдельные подъёмные операции не заданы. Подтверждение маршрутов не требуется.” It does not ask for a user name and does not create a misleading confirmation record.
- If either operations or routes exist, the existing confirmation validation remains in force.
- `release_fingerprint` ignores only `duration_seconds` in duplicated verification protocol data. All other protocol fields continue to affect the fingerprint.

