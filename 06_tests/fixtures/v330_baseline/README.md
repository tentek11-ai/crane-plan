# CranePlan 3.2.14 baseline for the 3.3 post-analysis work

The assertions in `test_v330_baseline_regression.py` were measured before any
3.3 product-code changes.

- Stage 1 status: `COMPLETE`.
- Ranked variants: 3.
- `VAR-2A85E41B39C65BC1`: `CFG`, `(18.0, 6.5)`, jib `20.0 m`.
- `VAR-72E1E5CAB5877DA9`: `CFG`, `(6.0, 11.0)`, jib `20.0 m`.
- `VAR-E8D6462AE18A4B61`: `CFG`, `(15.0, 9.0)`, jib `15.0 m`.
- Base report: 16 pages with the optional stability feature absent.
- Project persistence: schema 5 round-trip with no `stability_analysis` field.

These are hand-recorded observable values. They must remain unchanged whenever
the optional 3.3 postprocessors are not used, except for the intentional schema
5 to schema 6 migration introduced by the canonical logistics-zone task.
