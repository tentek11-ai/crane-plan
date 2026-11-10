# Stage 1 Calculation Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a testable first-stage workflow that selects and ranks up to three safe one- or two-crane arrangements, produces the required calculation sheets, and freezes the accepted result for later PPRk preparation.

**Architecture:** Keep the existing geometry and engine modules, but place a focused stage-1 application service above them. The service validates only engineering inputs, expands every work-point/load assignment into a checked operation, ranks diverse feasible scenarios, and writes a canonical immutable calculation package. The existing PPRk workflow is not rewritten in this plan; it only receives a gate that requires a current accepted package.

**Tech Stack:** Python 3, Tkinter, existing CranePlan domain/optimizer/engine modules, ReportLab/PyMuPDF PDF pipeline, JSON + SHA-256, pytest, PyInstaller portable Windows build.

**Spec:** `docs/superpowers/specs/2026-11-09-two-stage-calculation-and-pprk-design.md`

## Global Constraints

- One fully offline portable Windows application; do not create a second executable or service.
- Stage 1 must not require author, organisation, project code, approvals, explanatory-note text, or external PPRk attachments.
- Reuse existing verified geometry and calculation functions; do not rewrite mathematical functions without a failing test that requires it.
- New projects start with standard catalogue loads inactive; migrated projects preserve their saved activity flags.
- Each delivery point has one or more critical loads and passes only when every assigned load passes.
- Generate one- and two-crane candidates; include at least one feasible two-crane result in the final set when one exists.
- Search defaults: 1 m placement grid, local refinement, 5 m jib increments, 120 s limit, deterministic ordering and seed.
- Initial balanced weights are duration `0.35`, cost/complexity `0.35`, and technical reserve plus route complexity `0.30`; every component is recorded.
- A unique variant differs by crane count, crane configuration, jib length, height/tie scheme, or an axis shift of at least 5 m.
- A one-crane result has two PDF pages; a two-crane result has three, including the joint-work schedule.
- Safety numbers must come from a verified Russian normative record or verified manufacturer record; an unverified rule cannot yield a final pass.
- Stage 2 consumes the accepted placement and must never rerun or silently change it.
- Any change to engineering inputs, algorithm version, or used catalogue records invalidates acceptance; formatting-only changes do not.
- Generated documents remain subject to review by the responsible engineering specialist.

## Review Focus

- A migrated project containing an active legacy load must stay active, while a brand-new project must not activate the full reference catalogue.
- A point assigned three loads must fail when only the third load fails; no “representative load” shortcut is allowed.
- A timeout or user cancellation must preserve only already proven feasible results and must never be labelled as a complete search.
- Two nearly identical arrangements with axes less than 5 m apart must collapse to one result unless another engineering attribute differs.
- Editing an author or approval field must keep the package current, while moving a work point by any amount must mark it stale.

---

## File Structure

- `05_src/crane_plan/calculation_models.py` — immutable stage-1 settings, issues, metrics, ranked variants, run result, and package references.
- `05_src/crane_plan/stage1_validation.py` — engineering-only readiness and source-verification checks.
- `05_src/crane_plan/stage1_search.py` — deterministic search orchestration, progress, cancellation, timeout, and operation expansion.
- `05_src/crane_plan/variant_ranking.py` — metric normalization, balanced score, uniqueness filtering, and two-crane inclusion.
- `05_src/crane_plan/calculation_package.py` — canonical snapshots, SHA-256, package persistence, integrity, and staleness.
- `05_src/crane_plan/stage1_report.py` — two- or three-page calculation PDF.
- `05_src/crane_plan/stage1_workflow.py` — public application service joining validation, search, ranking, report, and acceptance.
- `05_src/crane_plan/app.py` — stage navigation, progress/cancel, variant comparison, acceptance, and Stage 2 gate only.
- Existing `models.py`, `project_io.py`, `optimizer.py`, and `engine/*` change only at explicit integration points below.

### Task 1: Multi-load delivery points and inactive reference loads

**Files:**
- Modify: `05_src/crane_plan/models.py`
- Modify: `05_src/crane_plan/project_io.py`
- Modify: `05_src/crane_plan/app.py` (`App._default_loads` only)
- Test: `06_tests/test_stage1_project_migration.py`

**Interfaces:**
- Produces: `WorkPoint.assigned_load_indices() -> tuple[int, ...]`
- Changes: `App._default_loads() -> list[Load]` creates catalogue rows with `active=False` for a new project.
- Preserves: legacy `WorkPoint.load_index` and existing serialized project fields.

- [ ] **Step 1: Write failing migration and assignment tests**

Add tests proving: a legacy point with only `load_index=2` returns `(2,)`; a point with `critical_load_indices=[1, 3, 4]` returns `(1, 3, 4)` without duplicates; invalid indices are reported by validation rather than silently discarded; a new project has no active reference loads; a loaded legacy project preserves every stored `Load.active` value.

- [ ] **Step 2: Run the focused test**

Run: `python -m pytest 06_tests/test_stage1_project_migration.py -q`
Expected: FAIL because `critical_load_indices` and `assigned_load_indices` do not exist.

- [ ] **Step 3: Add the backward-compatible model and JSON migration**

Append `critical_load_indices: list[int] = field(default_factory=list)` without changing positional fields. Implement `assigned_load_indices()` to prefer the explicit list and otherwise return the legacy index. Update loading so missing new fields use legacy behaviour; do not alter saved activity values.

- [ ] **Step 4: Run model, I/O, and migration tests**

Run: `python -m pytest 06_tests/test_stage1_project_migration.py 06_tests/test_io_pdf_report.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add 05_src/crane_plan/models.py 05_src/crane_plan/project_io.py 05_src/crane_plan/app.py 06_tests/test_stage1_project_migration.py
git commit -m "feat: support critical loads per delivery point"
```

### Task 2: Engineering-only readiness validation

**Files:**
- Create: `05_src/crane_plan/calculation_models.py`
- Create: `05_src/crane_plan/stage1_validation.py`
- Test: `06_tests/test_stage1_validation.py`

**Interfaces:**
- Produces: `Stage1Issue(code: str, message: str, object_ref: str | None, severity: Literal["error", "warning"])`.
- Produces: `CatalogBundle(optimizer: tuple[CraneConfiguration, ...], verified: tuple[CraneConfigurationV3, ...], digest: str, normative_sources: tuple[SourceLocator, ...] = ())`; IDs in both crane tuples must map one-to-one before a configuration may receive final PASS. Every normative source used for Stage 1 must have kind `NORMATIVE` and nonblank document ID, locator and SHA-256; otherwise validation emits `RULE_SOURCE_UNVERIFIED`.
- Produces: `validate_stage1_inputs(project: ProjectInput, catalog: CatalogBundle) -> tuple[Stage1Issue, ...]`.
- Consumes: `WorkPoint.assigned_load_indices()` from Task 1.

- [ ] **Step 1: Write failing readiness tests**

Assert that blank author, organisation, project code and approvals do not block Stage 1; missing calibrated plan/section, site/building geometry, unload zone, delivery point height, assigned active load, or verified crane record does block it; all invalid load indices are named. Add the Review Focus case where the third assigned load alone is invalid.

- [ ] **Step 2: Verify the tests fail**

Run: `python -m pytest 06_tests/test_stage1_validation.py -q`
Expected: FAIL because `validate_stage1_inputs` is missing.

- [ ] **Step 3: Implement validation with stable issue codes**

Use codes `PLAN_SCALE_MISSING`, `SECTION_SCALE_MISSING`, `SITE_BOUNDARY_MISSING`, `BUILDING_CONTOUR_MISSING`, `UNLOAD_ZONE_MISSING`, `POINT_HEIGHT_MISSING`, `POINT_LOAD_MISSING`, `LOAD_INDEX_INVALID`, `CRANE_SOURCE_UNVERIFIED`, and `RULE_SOURCE_UNVERIFIED`. Return all issues in deterministic object/code order.

- [ ] **Step 4: Run focused and existing validation tests**

Run: `python -m pytest 06_tests/test_stage1_validation.py 06_tests/test_engine_constraints.py 06_tests/test_engine_domain.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add 05_src/crane_plan/calculation_models.py 05_src/crane_plan/stage1_validation.py 06_tests/test_stage1_validation.py
git commit -m "feat: separate calculation readiness from pprk completeness"
```

### Task 3: Operation expansion and hard-feasibility verification

**Files:**
- Create: `05_src/crane_plan/stage1_search.py`
- Modify: `05_src/crane_plan/engine/operations.py`
- Modify: `05_src/crane_plan/engine/integration.py`
- Test: `06_tests/test_stage1_operations.py`

**Interfaces:**
- Produces: `expand_stage1_operations(project: ProjectInput) -> tuple[OperationRequest, ...]`.
- Produces: `verify_candidate(project: ProjectInput, scenario: ScenarioResult, operations: Sequence[OperationRequest], catalog: CatalogBundle) -> ScenarioVerificationV21`.
- Every operation identity is stable: `point_id + load_id + source_id`.

- [ ] **Step 1: Write failing operation tests**

Cover one point/one load, one point/three loads, unload-to-point, unload-to-storage-to-point, manual source lock, and a load that fails only on route height. Pin the 3 m clearance rule: a restricted-zone top at 10.00 m passes when the bottom of the load or empty boom is at 13.00 m and fails at 12.99 m. Assert each point/load pair is verified by at least one crane and never assumed to be served by both. Add focused checks that the tower axis cannot lie in any restricted zone, the lower crane is shortened when its maximum jib would hit the upper crane, passport boom/tower dimensions are used for separation, and the first tie is no higher than `Hfree - 6 m` with additional 5 m sections limited to five per tie stage.

- [ ] **Step 2: Verify the tests fail**

Run: `python -m pytest 06_tests/test_stage1_operations.py -q`
Expected: FAIL because stage-1 operation expansion is missing or still chooses one representative load.

- [ ] **Step 3: Implement expansion and reuse engine verification**

Build one `OperationRequest` per assigned point/load pair. Feed existing 3D route, load-chart, hook-height, prohibited-zone, SOZR, tie, and two-crane collision checks; do not duplicate their mathematics in `stage1_search.py`. Use the verified source record for the hook allowance (including the proposed 1.5 m short-sling value) and never turn an unverified value into PASS. Persist measured value, limit, source ID and failure code for every mandatory check.

- [ ] **Step 4: Run operation and engine suites**

Run: `python -m pytest 06_tests/test_stage1_operations.py 06_tests/test_engine_operations.py 06_tests/test_engine_integration.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add 05_src/crane_plan/stage1_search.py 05_src/crane_plan/engine/operations.py 05_src/crane_plan/engine/integration.py 06_tests/test_stage1_operations.py
git commit -m "feat: verify every critical lifting operation"
```

### Task 4: Deterministic bounded one- and two-crane search

**Files:**
- Modify: `05_src/crane_plan/calculation_models.py`
- Modify: `05_src/crane_plan/stage1_search.py`
- Modify: `05_src/crane_plan/optimizer.py`
- Test: `06_tests/test_stage1_search.py`

**Interfaces:**
- Produces: `CalculationSettings(grid_step_m=1.0, local_step_m=0.25, jib_step_m=5.0, time_limit_s=120.0, seed=0, priority="balanced", fixed_assignments=())`.
- Produces: `SearchProgress(phase: str, checked: int, feasible: int, elapsed_s: float)`.
- Produces: `search_candidates(project, catalog, settings, *, progress=None, cancelled=None) -> SearchOutcome`.
- `SearchOutcome.status` is one of `COMPLETE`, `TIME_LIMITED`, `CANCELLED`, `NO_FEASIBLE`.

- [ ] **Step 1: Write failing deterministic-search tests**

Assert identical inputs produce identical ordered candidates; one- and two-crane searches run even when one-crane succeeds; only passport jib lengths in 5 m increments are tried; progress is monotonic; a user-fixed point/load-to-crane assignment is honoured; timeout/cancellation returns only fully verified candidates and the correct incomplete status.

- [ ] **Step 2: Verify the tests fail**

Run: `python -m pytest 06_tests/test_stage1_search.py -q`
Expected: FAIL because bounded search orchestration does not exist.

- [ ] **Step 3: Add orchestration around the existing optimizer**

Expose candidate iteration/checkpoints from `optimizer.py` without changing existing feasibility formulas. Use a monotonic clock, fixed iteration ordering and seed, cancellation checks between candidate batches, 1 m global placement then 0.25 m refinement around the best feasible cells.

- [ ] **Step 4: Run search and optimizer regression tests**

Run: `python -m pytest 06_tests/test_stage1_search.py 06_tests/test_geometry_catalog_optimizer.py 06_tests/test_optimizer_routes.py 06_tests/test_engine_solution.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add 05_src/crane_plan/calculation_models.py 05_src/crane_plan/stage1_search.py 05_src/crane_plan/optimizer.py 06_tests/test_stage1_search.py
git commit -m "feat: add bounded deterministic crane search"
```

### Task 5: Balanced ranking and engineering uniqueness

**Files:**
- Create: `05_src/crane_plan/variant_ranking.py`
- Modify: `05_src/crane_plan/calculation_models.py`
- Test: `06_tests/test_variant_ranking.py`

**Interfaces:**
- Produces: `VariantMetrics` with raw, normalized, weighted values and `total_score`.
- Produces: `rank_balanced(project, candidates, settings, commercial_costs=None) -> tuple[RankedVariant, ...]`.
- Produces: `select_diverse(ranked, limit=3, min_axis_shift_m=5.0, require_two_crane=True) -> tuple[RankedVariant, ...]`.

- [ ] **Step 1: Write failing score and diversity tests**

Assert the `0.35/0.35/0.30` balanced weights, the speed preset `0.55/0.20/0.25`, the cost preset `0.20/0.55/0.25`, observed-set normalization to `0..1`, organisational complexity substitution when costs are absent, duration use of lifts/operation times/hours-per-day/utilisation coefficient, full score breakdown, stable tie-breaking, fewer than three results with an explanation, forced inclusion of the best feasible two-crane result, and Review Focus collapse of axes shifted by less than 5 m.

- [ ] **Step 2: Verify the tests fail**

Run: `python -m pytest 06_tests/test_variant_ranking.py -q`
Expected: FAIL because ranking functions are missing.

- [ ] **Step 3: Implement pure ranking functions**

Lower total score is better. Normalize duration and cost/complexity as minimization metrics; invert technical reserve so the smallest score remains best. Select the exact preset from `CalculationSettings.priority` (`balanced`, `speed`, or `cost`) and store it with all components. Include route length, turns, storage transfer and restricted sectors inside the technical/route component. Never rank an infeasible candidate.

- [ ] **Step 4: Run ranking tests**

Run: `python -m pytest 06_tests/test_variant_ranking.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add 05_src/crane_plan/variant_ranking.py 05_src/crane_plan/calculation_models.py 06_tests/test_variant_ranking.py
git commit -m "feat: rank diverse crane arrangements"
```

### Task 6: Canonical immutable calculation package

**Files:**
- Create: `05_src/crane_plan/calculation_package.py`
- Modify: `05_src/crane_plan/calculation_models.py`
- Modify: `05_src/crane_plan/project_io.py`
- Test: `06_tests/test_calculation_package.py`

**Interfaces:**
- Produces: `canonical_input_snapshot(project, settings, catalog_digest) -> dict[str, object]`.
- Produces: `build_calculation_package(snapshot, ranked, selected_id, checks, sheet_files, algorithm_version) -> CalculationPackage`.
- Produces: `save_calculation_package(path: Path, package: CalculationPackage) -> None` and `load_calculation_package(path: Path) -> CalculationPackage`.
- Produces: `package_status(package, project, settings, catalog_digest, algorithm_version) -> Literal["CURRENT", "STALE", "CORRUPT"]`.

- [ ] **Step 1: Write failing canonicalization and staleness tests**

Assert dates, absolute paths, temp names, author and approvals do not affect the canonical digest; geometry, load, point, zone, settings, algorithm version and used catalogue digest do. Assert each sheet has its own SHA-256 and tampering yields `CORRUPT`. Add Review Focus tests for author edit versus a moved work point.

- [ ] **Step 2: Verify the tests fail**

Run: `python -m pytest 06_tests/test_calculation_package.py -q`
Expected: FAIL because package functions do not exist.

- [ ] **Step 3: Implement canonical JSON and atomic persistence**

Serialize sorted UTF-8 JSON with stable decimal representation. Keep envelope metadata separate from the canonical block. Write through a sibling temporary file and `Path.replace`; preserve previous packages as archive files rather than overwriting them.

- [ ] **Step 4: Run package and I/O tests**

Run: `python -m pytest 06_tests/test_calculation_package.py 06_tests/test_io_pdf_report.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add 05_src/crane_plan/calculation_package.py 05_src/crane_plan/calculation_models.py 05_src/crane_plan/project_io.py 06_tests/test_calculation_package.py
git commit -m "feat: freeze accepted calculation packages"
```

### Task 7: Two- or three-page Stage 1 calculation PDF

**Files:**
- Create: `05_src/crane_plan/stage1_report.py`
- Modify: `05_src/crane_plan/report.py`
- Test: `06_tests/test_stage1_report.py`

**Interfaces:**
- Produces: `generate_stage1_report(path: Path, project: ProjectInput, variant: RankedVariant, protocol: Sequence[VerificationCheck]) -> Path`.
- Consumes: selected `RankedVariant` from Task 5 and `VerificationCheck` records from Task 3.

- [ ] **Step 1: Write failing PDF tests**

Assert one crane produces exactly two pages labelled plan and section; two cranes produce exactly three pages with a joint-work schedule; plan shows axes, jibs, working radii, routes, delivery points, and the working-radius circle with restricted SOZR sectors subtracted; every SOZR boundary point is numbered and repeated in the written restriction table. Section shows building, hook/boom heights and ties; PDF text contains variant ID, catalogue/algorithm versions and `TIME_LIMITED` when applicable.

- [ ] **Step 2: Verify the tests fail**

Run: `python -m pytest 06_tests/test_stage1_report.py -q`
Expected: FAIL because the dedicated report generator is missing.

- [ ] **Step 3: Implement the report using existing drawing primitives**

Reuse background crop/fade, plan, section, crane symbol, tie and schedule drawing helpers. Do not invoke full-PPRk completeness checks, stamps, explanatory-note assembly or attachments.

- [ ] **Step 4: Run PDF and visual regression checks**

Run: `python -m pytest 06_tests/test_stage1_report.py 06_tests/test_io_pdf_report.py 06_tests/test_sozr_report.py -q`
Expected: PASS and generated fixtures open with the expected page count.

- [ ] **Step 5: Commit**

```bash
git add 05_src/crane_plan/stage1_report.py 05_src/crane_plan/report.py 06_tests/test_stage1_report.py
git commit -m "feat: generate stage one calculation sheets"
```

### Task 8: Stage 1 application service and acceptance gate

**Files:**
- Create: `05_src/crane_plan/stage1_workflow.py`
- Modify: `05_src/crane_plan/project_io.py`
- Test: `06_tests/test_stage1_workflow.py`

**Interfaces:**
- Produces: `run_stage1(project: ProjectInput, catalog: CatalogBundle, settings: CalculationSettings, *, progress=None, cancelled=None) -> CalculationRun`.
- Produces: `WarningAcknowledgement(user_name: str, comment: str, warning_codes: tuple[str, ...])`.
- Produces: `accept_stage1_variant(run, variant_id: str, report_path: Path, project_dir: Path, warning_ack: WarningAcknowledgement | None = None) -> CalculationPackage`.
- Produces: `stage2_gate(project_dir, project, settings, catalog_digest, algorithm_version) -> Stage2Gate`.

- [ ] **Step 1: Write failing end-to-end service tests**

Assert Stage 1 runs with an empty PPRk passport, blocks on engineering errors only, returns at most three ranked variants, refuses acceptance of a rejected variant, never allows a critical failure to be overridden, requires user name and comment for acknowledged expert warnings, persists that acknowledgement, unlocks Stage 2 only for `CURRENT`, and reports a concise five-item summary plus a full issue list.

- [ ] **Step 2: Verify the tests fail**

Run: `python -m pytest 06_tests/test_stage1_workflow.py -q`
Expected: FAIL because the application service is missing.

- [ ] **Step 3: Implement orchestration without UI dependencies**

Call Tasks 2–7 in order. Keep `tkinter`, message boxes and widget state out of this module so the same service can be used by automated dissertation/aprobation runs.

- [ ] **Step 4: Run service and engine regressions**

Run: `python -m pytest 06_tests/test_stage1_workflow.py 06_tests/test_engine_service.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add 05_src/crane_plan/stage1_workflow.py 05_src/crane_plan/project_io.py 06_tests/test_stage1_workflow.py
git commit -m "feat: orchestrate stage one calculation workflow"
```

### Task 9: Two-stage desktop interface

**Files:**
- Modify: `05_src/crane_plan/app.py`
- Test: `06_tests/test_stage1_gui.py`
- Test: `06_tests/test_app_pprk_release.py`

**Interfaces:**
- Consumes: `run_stage1`, `accept_stage1_variant`, and `stage2_gate` from Task 8.
- Adds app methods: `_run_stage1_calculation()`, `_cancel_stage1_calculation()`, `_render_stage1_results(run)`, `_accept_stage1_variant(variant_id)`, `_refresh_stage2_gate()`.

- [ ] **Step 1: Write failing GUI integration tests**

Assert Stage 2 is visible but locked before acceptance; the Calculate action does not call PPRk completeness validation; load activation and multi-load point assignment reach the service; progress and cancel controls reflect run state; up to three result cards show score components and page count; acceptance unlocks Stage 2; engineering edits relock it while author edits do not.

- [ ] **Step 2: Verify the tests fail**

Run: `python -m pytest 06_tests/test_stage1_gui.py -q`
Expected: FAIL because stage navigation and handlers are missing.

- [ ] **Step 3: Add the minimal UI integration**

Keep the existing Revit-style visual system. Run the calculation worker outside the Tk event loop and marshal progress/results back through `after`; never mutate project engineering data in the worker. Error dialogs show count and at most five grouped reasons, with full details in the calculation panel.

- [ ] **Step 4: Run GUI regression tests**

Run: `python -m pytest 06_tests/test_stage1_gui.py 06_tests/test_app_pprk_release.py 06_tests/test_app_engine_integration.py 06_tests/test_app_workpoint_dialog.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add 05_src/crane_plan/app.py 06_tests/test_stage1_gui.py 06_tests/test_app_pprk_release.py
git commit -m "feat: expose two-stage desktop workflow"
```

### Task 10: Aprobation fixtures, full verification, and portable release candidate

**Files:**
- Create: `06_tests/fixtures/aprobation/README.md`
- Create: `06_tests/test_stage1_aprobation.py`
- Modify: `README.md`
- Modify: `VERSION`
- Modify: portable build metadata used by the repository.

**Interfaces:**
- Consumes all prior tasks.
- Produces one anonymized fixture for the Truzhennikov reference project plus existing synthetic fixtures, without embedding copyrighted reference PDFs in Git unless already licensed and tracked.

- [ ] **Step 1: Add failing reproducibility and reference-case tests**

For each fixture assert full operation coverage, no critical violations, identical ordered variant IDs and canonical SHA across two runs, two/three report pages as appropriate, measurable rejection reasons for a deliberately impossible case, and correct `TIME_LIMITED` labelling. Record comparison fields without requiring literal equality to the designer's coordinates.

- [ ] **Step 2: Run the focused acceptance suite**

Run: `python -m pytest 06_tests/test_stage1_aprobation.py -q`
Expected: FAIL until fixtures and any uncovered integration defects are completed.

- [ ] **Step 3: Complete fixtures, documentation, and version metadata**

Document the two stages, required Stage 1 inputs, interpretation of the three variants, acceptance/staleness rules, algorithm limits, and responsible-specialist review requirement. Increment the version according to the repository's existing convention.

- [ ] **Step 4: Run the complete partitioned test suite**

Run the repository's existing partition commands so every `06_tests/test_*.py` file is collected exactly once, then run `python -m compileall 05_src/crane_plan`.
Expected: all partitions PASS, no uncollected or duplicate test file, compileall PASS.

- [ ] **Step 5: Build and smoke-test the portable folder**

Run the existing portable build script, launch the built executable with the smoke-test fixture, perform Stage 1 without passport data, generate a two-page report, accept it, reopen the project offline, and verify Stage 2 remains unlocked with a current hash.
Expected: executable starts without installation; no network access; report/package integrity passes.

- [ ] **Step 6: Commit**

```bash
git add 06_tests/fixtures/aprobation 06_tests/test_stage1_aprobation.py README.md VERSION
git commit -m "test: validate stage one release candidate"
```

### Task 11: Independent safety and branch review

**Files:**
- Review all commits from Task 1 through Task 10.
- Fix only defects found by review, each with a regression test.

**Interfaces:**
- Produces: review record covering calculation correctness, package integrity, GUI boundary, PDF output, migration, and portable execution.

- [ ] **Step 1: Request an independent whole-branch review**

Use `superpowers:requesting-code-review` with the approved spec and this plan. Require explicit inspection of all five Review Focus cases and confirmation that Stage 2 cannot mutate accepted engineering fields.

- [ ] **Step 2: Classify findings**

For each finding, reproduce it with a focused failing test before changing production code. Reject suggestions that expand scope into full explanatory-note/PPRk redesign; record those for the separate Stage 2 plan.

- [ ] **Step 3: Fix confirmed defects and rerun affected suites**

Expected: every confirmed defect has a regression test and all focused suites PASS.

- [ ] **Step 4: Run final verification before completion**

Use `superpowers:verification-before-completion`; rerun the complete partitioned suite, compileall, portable build, package-integrity check, and one- and two-crane PDF page-count smoke tests.

- [ ] **Step 5: Commit review fixes**

```bash
git add 05_src 06_tests README.md VERSION
git commit -m "fix: address stage one release review"
```

## Deferred to the separate Stage 2 plan

- Full project passport, approval table and organisation requisites.
- Assembly and editing of the complete explanatory note.
- Typical rigging, fencing, fire-safety and labour-safety appendices.
- External-document completeness and final issue statuses.
- Full PPRk sheet preview, print package and archive presentation.

Those functions may continue to exist during this plan, but they must consume the accepted package and must not block, recalculate, or mutate Stage 1.
