# Minimal Stage 1 Workflow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a new project calculate and print preliminary crane-arrangement sheets from calibrated plan/section geometry and an entrance, using a standard monolithic 1800 kg continuous-area load case before any PPRk passport data is entered.

**Architecture:** Add an explicit standard-area requirement beside the existing point-operation model, prove final building coverage with deterministic analytic geometry, and keep sampled points only for candidate generation/display.  Stage 1 combines that requirement with automatic unloading proposals, runs a one-crane phase before any two-crane phase, and produces an immutable accepted calculation package.  Stage 2 edits documentary data freely but invalidates the package whenever an engineering input changes.

**Tech Stack:** Python 3.12, dataclasses/enums, existing CranePlan geometry/optimizer/engine, Tkinter/ttk, ReportLab/PyPDF, pytest. No new third-party geometry dependency.

**Specs:**
- `docs/superpowers/specs/2026-11-11-minimal-stage1-workflow-design.md`
- `docs/superpowers/specs/2026-11-11-automatic-unloading-zone-design.md`
- `docs/superpowers/specs/2026-11-11-stage1-preliminary-review-logistics-design.md`

**Supersedes for execution:** `docs/superpowers/plans/2026-11-11-automatic-unloading-zones.md`; reusable unloading model/generator details are incorporated below, but this integrated plan controls ordering and acceptance.

## Global Constraints

- Minimal Stage 1 requires calibrated plan/section PDFs, site/building plan contours, one external section contour, height references, storey count, and either one enabled entrance or an explicit manual unloading polygon.
- Project name, address, city, author, organization, project code, approval data, manual standard-load confirmation and manual delivery points are not Stage 1 prerequisites.
- Default monolithic case is `1600 kg` load plus `200 kg` rigging, total `1800 kg`.
- Default required hook elevation is upper installation horizon plus `6.8 m` (`2.3 m` clearance + `3.0 m` conditional element + `1.5 m` short rigging).
- Final area/service coverage proof must not rely on a sampling grid.
- Candidate generation may sample, but every accepted scenario must pass analytic continuous-coverage verification.
- One-crane technical search completes across all unloading candidates before two-crane fallback begins.
- Missing evidence or unconfirmed restricted zones may produce a preliminary result but cannot cause an otherwise valid one-crane solution to become a two-crane solution.
- Without a lift schedule, Stage 1 must not claim calendar duration, utilization, speed ranking or commercial cost.
- Existing explicit-load/work-point projects retain compatible behavior and are never silently migrated to the standard-area case.
- Final PPRk release gates remain strict.

## Review Focus

- A narrow building projection lying between search samples must be rejected if it is outside the exact admissible service region (Task 2).
- Building points inside crane radius but disconnected from unloading by a restricted zone must fail route-region proof (Task 3).
- A technically feasible one-crane result with only evidence warnings must suppress two-crane fallback (Task 5).
- A section-contour/reference-height mismatch over `0.5 m` must warn, use reference height and avoid the old false blocking error (Task 4).
- Documentary Stage 2 edits must preserve the accepted calculation hash, while one engineering edit must make it stale immediately (Task 8).

---

### Task 1: Workflow and standard-area domain model

**Files:**
- Modify: `05_src/crane_plan/models.py`
- Modify: `05_src/crane_plan/project_io.py`
- Modify: `05_src/crane_plan/calculation_models.py`
- Modify: `06_tests/test_stage1_project_migration.py`
- Create: `06_tests/test_standard_area_case.py`

**Interfaces:**
- Produces: `WorkflowStage`, `CalculationInputMode`, `StandardAreaLoadCase`, `AreaCoverageRequirement`.
- Produces: `ProjectInput.workflow_stage`, `ProjectInput.calculation_input_mode`, `ProjectInput.standard_area_case`, `ProjectInput.accepted_stage1_sha256`.
- Produces: schema version `5`, reading versions `1..5`.

- [ ] **Step 1: Write failing defaults and migration tests**

```python
def test_new_minimal_project_has_versioned_monolithic_defaults():
    case = StandardAreaLoadCase()
    assert (case.load_kg, case.rigging_kg, case.total_kg) == (1600.0, 200.0, 1800.0)
    assert (case.clearance_m, case.element_height_m, case.rigging_height_m) == (2.3, 3.0, 1.5)
    assert case.hook_allowance_m == 6.8
    assert case.version == "MONOLITHIC-1800-V1"

def test_legacy_explicit_project_does_not_enable_standard_case_on_load(tmp_path):
    loaded = load_project(schema4_project)
    assert loaded.calculation_input_mode is CalculationInputMode.EXPLICIT_OPERATIONS
    assert not loaded.standard_area_case.enabled
```

- [ ] **Step 2: Run tests to verify failure**

Run: `python -m pytest 06_tests/test_standard_area_case.py 06_tests/test_stage1_project_migration.py -q`

Expected: FAIL on missing domain types/fields.

- [ ] **Step 3: Add exact domain contracts**

```python
class WorkflowStage(str, Enum):
    ARRANGEMENT = "ARRANGEMENT"
    PPRK = "PPRK"

class CalculationInputMode(str, Enum):
    STANDARD_AREA = "STANDARD_AREA"
    EXPLICIT_OPERATIONS = "EXPLICIT_OPERATIONS"

@dataclass
class StandardAreaLoadCase:
    enabled: bool = True
    load_kg: float = 1600.0
    rigging_kg: float = 200.0
    clearance_m: float = 2.3
    element_height_m: float = 3.0
    rigging_height_m: float = 1.5
    version: str = "MONOLITHIC-1800-V1"

    @property
    def total_kg(self) -> float: ...
    @property
    def hook_allowance_m(self) -> float: ...

@dataclass(frozen=True)
class AreaCoverageRequirement:
    id: str
    polygon: tuple[Point, ...]
    level_m: float
    total_kg: float
    source_version: str
```

Validate finite nonnegative values, exactly `6.8` for current defaults within floating tolerance, and a valid closed building polygon when materializing a requirement.

- [ ] **Step 4: Persist schema 5 without breaking positional `SiteInput` callers**

Append project fields with defaults, parse enums/nested case, and map schema `<=4` projects with loads/work points to `EXPLICIT_OPERATIONS`.  A newly created empty project starts in `STANDARD_AREA` and `ARRANGEMENT`.

- [ ] **Step 5: Run model/migration tests**

Run: `python -m pytest 06_tests/test_standard_area_case.py 06_tests/test_stage1_project_migration.py 06_tests/test_io_pdf_report.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add 05_src/crane_plan/models.py 05_src/crane_plan/project_io.py 05_src/crane_plan/calculation_models.py 06_tests/test_standard_area_case.py 06_tests/test_stage1_project_migration.py
git commit -m "feat: add standard area calculation mode"
```

### Task 2: Exact continuous capacity coverage

**Files:**
- Create: `05_src/crane_plan/area_coverage.py`
- Modify: `05_src/crane_plan/geometry.py`
- Modify: `05_src/crane_plan/optimizer.py`
- Create: `06_tests/test_area_coverage.py`
- Modify: `06_tests/test_geometry_catalog_optimizer.py`

**Interfaces:**
- Consumes: `AreaCoverageRequirement`, `ScenarioResult`, verified crane configurations.
- Produces: `CapacityRegion`, `CoverageWitness`, `AreaCoverageProof`.
- Produces: `maximum_verified_radius(config, total_kg) -> float | None`.
- Produces: `verify_capacity_coverage(requirement, scenario, verified_catalog) -> AreaCoverageProof`.

- [ ] **Step 1: Write failing chart-radius tests**

```python
def test_maximum_radius_interpolates_exact_verified_chart_for_1800kg():
    assert maximum_verified_radius(config, 1800.0) == pytest.approx(expected_radius)

def test_no_radius_when_load_exceeds_chart_at_minimum_radius():
    assert maximum_verified_radius(config, excessive_mass) is None
```

- [ ] **Step 2: Write failing continuous-coverage tests**

```python
def test_one_crane_covers_entire_polygon_not_only_vertices():
    proof = verify_capacity_coverage(requirement, scenario, catalog)
    assert proof.covered
    assert proof.uncovered_witnesses == ()

def test_narrow_projection_between_search_samples_is_detected():
    proof = verify_capacity_coverage(narrow_projection_requirement, scenario, catalog)
    assert not proof.covered
    assert proof.uncovered_witnesses[0].reason == "OUTSIDE_CAPACITY_REGION"

def test_two_crane_union_covers_polygon_when_neither_crane_does_alone():
    assert verify_capacity_coverage(requirement, two_crane_scenario, catalog).covered
```

- [ ] **Step 3: Run tests to verify failure**

Run: `python -m pytest 06_tests/test_area_coverage.py -q`

Expected: FAIL because `area_coverage` does not exist.

- [ ] **Step 4: Implement analytic coverage contracts**

```python
@dataclass(frozen=True)
class CapacityRegion:
    crane_slot: int
    center: Point
    radius_m: float

@dataclass(frozen=True)
class CoverageWitness:
    point: Point
    reason: str
    source_edge_index: int | None = None

@dataclass(frozen=True)
class AreaCoverageProof:
    covered: bool
    regions: tuple[CapacityRegion, ...]
    uncovered_witnesses: tuple[CoverageWitness, ...]
    algorithm_version: str
```

Use exact chart interpolation and deterministic circle/polygon arrangement checks.  Candidate sampling may remain in `_sample_building_contour`; an accepted result must call this proof.  Verify polygon vertices, complete edge intervals and interior critical cells so boundary sampling cannot certify coverage.

- [ ] **Step 5: Integrate standard-area coverage into optimizer candidate acceptance**

Generate crane candidates using existing bounded sampling, but replace `all_contour` as the final proof in `STANDARD_AREA` mode.  Keep existing point-operation coverage for `EXPLICIT_OPERATIONS` and for optional special loads.

- [ ] **Step 6: Run coverage and optimizer regressions**

Run: `python -m pytest 06_tests/test_area_coverage.py 06_tests/test_geometry_catalog_optimizer.py -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add 05_src/crane_plan/area_coverage.py 05_src/crane_plan/geometry.py 05_src/crane_plan/optimizer.py 06_tests/test_area_coverage.py 06_tests/test_geometry_catalog_optimizer.py
git commit -m "feat: verify continuous building capacity coverage"
```

### Task 3: Connected safe service-region proof

**Files:**
- Create: `05_src/crane_plan/service_region.py`
- Modify: `05_src/crane_plan/route_planner.py`
- Modify: `05_src/crane_plan/sozr.py`
- Modify: `05_src/crane_plan/engine/verification.py`
- Create: `06_tests/test_service_region.py`
- Modify: `06_tests/test_route_planner.py`
- Modify: `06_tests/test_sozr.py`

**Interfaces:**
- Consumes: capacity regions, unloading source, site boundary, restricted zones and crane SOZR limits.
- Produces: `ServiceRegionProof` and `verify_service_region_coverage(...)`.
- Produces: verification code `CONTINUOUS_SERVICE_REGION`.

- [ ] **Step 1: Write failing connected-region tests**

```python
def test_radius_coverage_fails_when_obstacle_disconnects_building_from_unloading():
    proof = verify_service_region_coverage(...)
    assert not proof.covered
    assert proof.witness.reason == "DISCONNECTED_FROM_UNLOADING"

def test_route_around_polygon_obstacle_can_connect_full_building_region():
    assert verify_service_region_coverage(...).covered

def test_unconfirmed_restricted_zones_make_proof_conditional_not_false():
    assert proof.covered
    assert proof.preliminary
    assert "RESTRICTED_ZONES_UNCONFIRMED" in proof.warning_codes
```

- [ ] **Step 2: Run tests to verify failure**

Run: `python -m pytest 06_tests/test_service_region.py -q`

Expected: FAIL because `service_region` does not exist.

- [ ] **Step 3: Add exact proof contract**

```python
@dataclass(frozen=True)
class ServiceRegionProof:
    covered: bool
    preliminary: bool
    crane_region_contours: tuple[tuple[Point, ...], ...]
    uncovered_witnesses: tuple[CoverageWitness, ...]
    warning_codes: tuple[str, ...]
    algorithm_version: str

def verify_service_region_coverage(project: ProjectInput,
                                   requirement: AreaCoverageRequirement,
                                   scenario: ScenarioResult,
                                   capacity_proof: AreaCoverageProof,
                                   unloading_sources: tuple[Point, ...]) -> ServiceRegionProof: ...
```

Build the connected component reachable from each unloading source within the crane's admissible radial/sector/site region after subtracting blocking polygons.  Prove containment of the required building polygon in the assigned connected component/union using analytic boundary and critical-cell geometry; display contours may be tessellated but cannot be the proof basis.

- [ ] **Step 4: Integrate the proof into independent verification and protocol**

`CONTINUOUS_SERVICE_REGION` passes only when continuous capacity and connected-route coverage both pass.  A missing restricted-zone confirmation sets `review_required=True` with a preliminary warning, not a technical failure.  A supplied blocking zone is a hard route failure.

- [ ] **Step 5: Run service/route/SOZR tests**

Run: `python -m pytest 06_tests/test_service_region.py 06_tests/test_route_planner.py 06_tests/test_sozr.py 06_tests/test_engine_verification.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add 05_src/crane_plan/service_region.py 05_src/crane_plan/route_planner.py 05_src/crane_plan/sozr.py 05_src/crane_plan/engine/verification.py 06_tests/test_service_region.py 06_tests/test_route_planner.py 06_tests/test_sozr.py
git commit -m "feat: prove connected continuous crane service regions"
```

### Task 4: Minimal-input validation and standard-case operation boundary

**Files:**
- Modify: `05_src/crane_plan/stage1_validation.py`
- Modify: `05_src/crane_plan/stage1_search.py`
- Modify: `05_src/crane_plan/stage1_workflow.py`
- Modify: `05_src/crane_plan/engine/gui_adapter.py`
- Modify: `06_tests/test_stage1_validation.py`
- Modify: `06_tests/test_stage1_operations.py`
- Create: `06_tests/test_minimal_stage1.py`

**Interfaces:**
- Produces: `build_standard_area_requirement(project) -> AreaCoverageRequirement`.
- Produces: optional special `OperationRequest`s beside the continuous requirement.
- Produces: warning `SECTION_REFERENCE_CONTOUR_MISMATCH` and preliminary warning `RESTRICTED_ZONES_UNCONFIRMED`.

- [ ] **Step 1: Write the minimal-input acceptance test**

```python
def test_minimal_project_validates_without_identity_load_rows_or_workpoints():
    project.name = project.city = project.author = project.email = ""
    project.loads = []
    project.work_points = []
    assert validate_stage1_inputs(project, catalog) == (
        Stage1Issue("RESTRICTED_ZONES_UNCONFIRMED", ..., severity="warning"),
    )
```

- [ ] **Step 2: Write height-authority tests**

```python
def test_standard_hook_level_is_top_reference_plus_6_8m():
    requirement = build_standard_area_requirement(project)
    assert requirement.level_m == pytest.approx(project.parapet_m + 6.8)

def test_section_contour_mismatch_warns_and_uses_reference_height():
    assert issue.code == "SECTION_REFERENCE_CONTOUR_MISMATCH"
    assert issue.severity == "warning"
    assert build_standard_area_requirement(project).level_m == pytest.approx(reference_top + 6.8)
```

- [ ] **Step 3: Run tests to verify old blockers fail**

Run: `python -m pytest 06_tests/test_minimal_stage1.py 06_tests/test_stage1_validation.py 06_tests/test_stage1_operations.py -q`

Expected: FAIL on `POINT_LOAD_MISSING`, identity or unloading blockers.

- [ ] **Step 4: Branch validation by calculation mode**

`STANDARD_AREA` requires calibrated plan/section, plan/section contours, reference height, floors, site boundary and automatic entrance or manual unloading polygon.  `EXPLICIT_OPERATIONS` retains current active-load/work-point checks.  Missing restricted confirmation is a warning retained in output, not an early return blocker.

Split validation results in `run_stage1()` by severity: only `error` issues
return before search; `warning` issues are carried into `CalculationRun`, report
metadata and readiness without preventing candidate generation.

- [ ] **Step 5: Build the requirement and optional special operations**

Do not synthesize fake work points.  Pass the continuous requirement through Stage 1 search/verification separately.  Existing user-added loads/work points become special operations checked in addition to the standard requirement.  Add an explicit recorded reason before allowing `standard_area_case.enabled=False` in standard mode.

- [ ] **Step 6: Run minimal and legacy tests**

Run: `python -m pytest 06_tests/test_minimal_stage1.py 06_tests/test_stage1_validation.py 06_tests/test_stage1_operations.py 06_tests/test_engine_gui_adapter.py -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add 05_src/crane_plan/stage1_validation.py 05_src/crane_plan/stage1_search.py 05_src/crane_plan/stage1_workflow.py 05_src/crane_plan/engine/gui_adapter.py 06_tests/test_minimal_stage1.py 06_tests/test_stage1_validation.py 06_tests/test_stage1_operations.py
git commit -m "feat: validate minimal stage1 projects"
```

### Task 5: Automatic unloading and one-before-two linked search

**Files:**
- Create: `05_src/crane_plan/unloading_zones.py`
- Modify: `05_src/crane_plan/models.py`
- Modify: `05_src/crane_plan/project_io.py`
- Modify: `05_src/crane_plan/optimizer.py`
- Modify: `05_src/crane_plan/stage1_search.py`
- Modify: `05_src/crane_plan/variant_ranking.py`
- Create: `06_tests/test_unloading_zones.py`
- Modify: `06_tests/test_stage1_search.py`
- Modify: `06_tests/test_variant_ranking.py`

**Interfaces:**
- Implements the persistent/generator contracts from `2026-11-11-automatic-unloading-zones.md` Tasks 1-3.
- Produces: `optimize(..., allowed_crane_counts: tuple[int, ...])`.
- Produces: one shared-deadline linked entrance/unloading/crane orchestration.

- [ ] **Step 1: Implement the TDD cycles for unloading models, schema 5 merge and deterministic proposal generation**

Follow Tasks 1-3 of `docs/superpowers/plans/2026-11-11-automatic-unloading-zones.md`, merging schema changes with Task 1 of this plan.  Required profile order/dimensions remain A20 `22x7`, A16 `19x7`, rigid `14x6`; manual mode waives entrance and remains authoritative.

- [ ] **Step 2: Add failing one-before-two phase tests**

```python
def test_all_linked_one_crane_candidates_finish_before_pair_phase(monkeypatch):
    search_candidates(project, catalog, settings)
    assert phase_log == ["one:ENT-1", "one:ENT-2"]

def test_evidence_warning_does_not_trigger_pair_phase(monkeypatch):
    assert result.readiness.technical_feasible
    assert pair_calls == 0

def test_pair_phase_runs_after_every_one_crane_candidate_is_technically_infeasible(monkeypatch):
    assert phase_log[-1] == "two:common-zone"
```

- [ ] **Step 3: Separate optimizer crane-count phases and technical readiness**

Implement `allowed_crane_counts` and `Stage1Readiness` exactly as defined in Tasks 4-5 of the superseded unloading plan.  Classify from structured checks; evidence-only codes affect `evidence_ok`, while capacity/height/coverage/service-region/route failures make `technical_feasible=False`.

- [ ] **Step 4: Orchestrate common-zone then two-zone fallback**

For one crane, evaluate every surviving unloading proposal with the standard continuous requirement and optional special operations.  If none is technically feasible, run two cranes with one common proposal first; only then allow two proposals with explicit source/crane assignments and landed storage transfer, never suspended handoff.

- [ ] **Step 5: Disable unsupported productivity claims in minimal mode**

In `variant_ranking.py`, minimal mode ranks safety/readiness, crane count, unloading-zone count, capacity/height reserve, jib length, safe-route length and deterministic IDs.  Set time/cost fields to unavailable with Russian explanation rather than deriving them from a fictitious lift count.

- [ ] **Step 6: Run linked-search tests**

Run: `python -m pytest 06_tests/test_unloading_zones.py 06_tests/test_stage1_search.py 06_tests/test_variant_ranking.py 06_tests/test_optimizer_routes.py 06_tests/test_stage1_real_joint.py -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add 05_src/crane_plan/unloading_zones.py 05_src/crane_plan/models.py 05_src/crane_plan/project_io.py 05_src/crane_plan/optimizer.py 05_src/crane_plan/stage1_search.py 05_src/crane_plan/variant_ranking.py 06_tests/test_unloading_zones.py 06_tests/test_stage1_search.py 06_tests/test_variant_ranking.py
git commit -m "feat: link unloading zones with phased crane search"
```

### Task 6: Two-stage desktop workflow

**Files:**
- Modify: `05_src/crane_plan/app.py`
- Modify: `06_tests/test_stage1_gui.py`
- Modify: `06_tests/test_app_engine_integration.py`
- Modify: `06_tests/test_app_workpoint_dialog.py`
- Modify: `06_tests/test_recalculation.py`

**Interfaces:**
- Consumes: Tasks 1-5.
- Produces: top-level UI stages `Этап 1. Расстановка кранов` and `Этап 2. Комплект ППРк`.
- Produces: `Добавить особый груз`, `Перейти к комплекту ППРк`, entrance/proposal editing and advanced-controls collapse.

- [ ] **Step 1: Write failing initial-state tests**

```python
def test_new_project_opens_minimal_arrangement_stage(app):
    assert app.workflow_stage is WorkflowStage.ARRANGEMENT
    assert app.pprk_stage_locked
    assert not app.project_identity_required_for_calculation

def test_default_path_does_not_show_mandatory_load_register_or_delivery_points(app):
    assert app.standard_case_summary == "1600 + 200 = 1800 кг; высота +6,8 м"
```

- [ ] **Step 2: Run GUI tests to verify failure**

Run: `python -m pytest 06_tests/test_stage1_gui.py 06_tests/test_app_engine_integration.py -q`

Expected: FAIL on missing stage state/controls.

- [ ] **Step 3: Restructure navigation without deleting legacy editors**

Stage 1 guides Plan → Section → optional special loads → Calculation → Results/Preview.  Hide passport/full load controls from the default path but retain them under advanced/Stage 2.  Reuse existing plan/section crop, calibration and contour world-coordinate tools.

- [ ] **Step 4: Add entrance/unloading controls and zoom-safe drawing**

Implement the UI cycle from Task 7 of `2026-11-11-automatic-unloading-zones.md`: one-click boundary-snapped entrances, numbered alternatives, proposal generation, world-coordinate move/rotate/resize, manual fallback and recalculation invalidation.

- [ ] **Step 5: Add special-load opt-in and accepted-variant transition**

`Добавить особый груз` opens the existing editor only on demand and requires its point/height.  `Перейти к комплекту ППРк` remains disabled until a Stage 1 variant/package is accepted.  Missing restricted-zone confirmation shows a preliminary warning and remains a final-readiness gate.

- [ ] **Step 6: Run GUI/recalculation tests**

Run: `python -m pytest 06_tests/test_stage1_gui.py 06_tests/test_app_engine_integration.py 06_tests/test_app_workpoint_dialog.py 06_tests/test_recalculation.py -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add 05_src/crane_plan/app.py 06_tests/test_stage1_gui.py 06_tests/test_app_engine_integration.py 06_tests/test_app_workpoint_dialog.py 06_tests/test_recalculation.py
git commit -m "feat: add two-stage crane planning workflow"
```

### Task 7: Preliminary Stage 1 sheets and audit package

**Files:**
- Modify: `05_src/crane_plan/calculation_package.py`
- Modify: `05_src/crane_plan/stage1_report.py`
- Modify: `05_src/crane_plan/report.py`
- Modify: `05_src/crane_plan/pprk_context.py`
- Modify: `06_tests/test_calculation_package.py`
- Modify: `06_tests/test_stage1_report.py`
- Modify: `06_tests/test_io_pdf_report.py`

**Interfaces:**
- Consumes: standard-area, coverage/service-region, unloading and readiness evidence.
- Produces: immutable calculation snapshot/hash and 2-sheet/3-sheet preliminary PDFs.

- [ ] **Step 1: Write failing snapshot tests**

```python
def test_minimal_snapshot_contains_standard_case_and_geometry_not_blank_passport():
    assert snapshot["standard_area_case"]["total_kg"] == 1800.0
    assert snapshot["standard_area_case"]["hook_allowance_m"] == 6.8
    assert "author" not in snapshot["engineering_inputs"]

def test_coverage_or_unloading_change_changes_hash():
    assert engineering_hash(project_a) != engineering_hash(project_b)
```

- [ ] **Step 2: Run package tests to verify failure**

Run: `python -m pytest 06_tests/test_calculation_package.py -q`

Expected: FAIL on absent standard-area proof data.

- [ ] **Step 3: Canonicalize all engineering evidence**

Record PDF/crop/calibration identities, contours, reference height, floors, standard-case version/values, optional special operations, entrances, selected unloading proposal, restricted confirmation, exact crane catalog digest, coverage/service-region proof, settings and selected variant.  Exclude unselected generated proposals and blank Stage 2 identity fields.

- [ ] **Step 4: Write failing two/three-sheet tests**

```python
def test_one_crane_minimal_report_has_plan_and_section_only(tmp_path):
    assert len(PdfReader(path).pages) == 2

def test_two_crane_minimal_report_adds_joint_schedule(tmp_path):
    assert len(PdfReader(path).pages) == 3

def test_unconfirmed_zones_warning_is_on_every_sheet(tmp_path):
    assert all("ЗАПРЕТНЫЕ И ОПАСНЫЕ ЗОНЫ НЕ ПОДТВЕРЖДЕНЫ" in text for text in page_texts)
```

- [ ] **Step 5: Render preliminary graphics/title block**

Plan: underlay, boundary/building, entrances, unloading/vehicle/corridor, cranes, exact admissible/service-region contours and warnings. Section: reference height, hook `+6.8 m` decomposition, cranes, jib levels and tie-ins. Use blank passport fields plus stable calculation ID and `ПРЕДВАРИТЕЛЬНО` status.

- [ ] **Step 6: Run package/report tests**

Run: `python -m pytest 06_tests/test_calculation_package.py 06_tests/test_stage1_report.py 06_tests/test_io_pdf_report.py -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add 05_src/crane_plan/calculation_package.py 05_src/crane_plan/stage1_report.py 05_src/crane_plan/report.py 05_src/crane_plan/pprk_context.py 06_tests/test_calculation_package.py 06_tests/test_stage1_report.py 06_tests/test_io_pdf_report.py
git commit -m "feat: generate minimal preliminary crane sheets"
```

### Task 8: Stage 2 transition and engineering staleness

**Files:**
- Modify: `05_src/crane_plan/recalculation.py`
- Modify: `05_src/crane_plan/stage1_workflow.py`
- Modify: `05_src/crane_plan/pprk_release_workflow.py`
- Modify: `05_src/crane_plan/app.py`
- Modify: `06_tests/test_recalculation.py`
- Modify: `06_tests/test_stage1_workflow.py`
- Modify: `06_tests/test_app_pprk_release.py`

**Interfaces:**
- Produces: `canonical_engineering_snapshot(project)`, `engineering_input_sha256(project)`.
- Produces: `accept_stage1_variant(...)` storing the accepted engineering hash/package.
- Produces: `classify_project_change(before, after) -> DOCUMENTARY | ENGINEERING`.

- [ ] **Step 1: Write failing change-classification tests**

```python
@pytest.mark.parametrize("field", ["name", "city", "author", "organization", "checked_by", "approved_by"])
def test_documentary_edits_preserve_stage1_acceptance(field):
    assert classify_project_change(before, changed(field)) == "DOCUMENTARY"

@pytest.mark.parametrize("field", ["parapet_m", "site", "standard_area_case", "work_points", "loads"])
def test_engineering_edits_invalidate_stage1_acceptance(field):
    assert classify_project_change(before, changed(field)) == "ENGINEERING"
```

- [ ] **Step 2: Run workflow tests to verify failure**

Run: `python -m pytest 06_tests/test_recalculation.py 06_tests/test_stage1_workflow.py 06_tests/test_app_pprk_release.py -q`

Expected: FAIL because current snapshot treats identity/project data together.

- [ ] **Step 3: Implement engineering-only hash and accepted-package transition**

On acceptance, persist the immutable calculation package and its engineering hash, set `workflow_stage=PPRK`, and unlock Stage 2.  Documentary edits do not change that hash.  Engineering edits mark the package stale, return to `ARRANGEMENT`, disable final release and require recalculation/re-acceptance.

- [ ] **Step 4: Require restricted-zone confirmation before final readiness**

Stage 2 permits drawing zones or explicitly confirming none exist.  Either action is engineering input and therefore forces recalculation.  A preliminary warning acceptance cannot bypass this final gate.

- [ ] **Step 5: Run transition/release tests**

Run: `python -m pytest 06_tests/test_recalculation.py 06_tests/test_stage1_workflow.py 06_tests/test_app_pprk_release.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add 05_src/crane_plan/recalculation.py 05_src/crane_plan/stage1_workflow.py 05_src/crane_plan/pprk_release_workflow.py 05_src/crane_plan/app.py 06_tests/test_recalculation.py 06_tests/test_stage1_workflow.py 06_tests/test_app_pprk_release.py
git commit -m "feat: separate calculation acceptance from pprk passport"
```

### Task 9: End-to-end approbation, compatibility and portable release

**Files:**
- Modify: `05_src/crane_plan/portable_smoke.py`
- Modify: `06_tests/test_stage1_aprobation.py`
- Modify: `06_tests/test_full_pprk_end_to_end.py`
- Modify: `06_tests/test_version_consistency.py`
- Modify: release/version files identified by `test_version_consistency.py`

**Interfaces:**
- Consumes: all prior tasks.
- Produces: one minimal reference fixture, one legacy explicit-operation fixture and the next portable CranePlan build.

- [ ] **Step 1: Add a minimal approbation fixture and expected invariants**

The fixture contains blank identity fields, calibrated plan/section metadata, simple external building/site contours, one entrance, floors, no loads/work points, and no restricted-zone confirmation.  Assert standard `1800 kg`, hook `+6.8 m`, one-before-two phase order, deterministic chosen variant and preliminary two/three-sheet output.

- [ ] **Step 2: Add legacy compatibility fixture assertions**

Load an existing schema-4 explicit-operation project, assert `EXPLICIT_OPERATIONS`, unchanged loads/work points/manual unloading behavior, and no silent standard-area requirement.

- [ ] **Step 3: Run focused end-to-end tests**

Run: `python -m pytest 06_tests/test_stage1_aprobation.py 06_tests/test_full_pprk_end_to_end.py -q`

Expected: PASS.

- [ ] **Step 4: Run the complete suite**

Run: `python -m pytest 06_tests -q`

Expected: all tests PASS with no skipped new minimal-workflow tests.

- [ ] **Step 5: Run portable smoke and version consistency**

Run: `python -m pytest 06_tests/test_version_consistency.py -q`

Run: `python -m crane_plan.portable_smoke`

Expected: PASS/exit code `0`, including calculation and preliminary report generation from minimal inputs.

- [ ] **Step 6: Bump version, build portable folder/ZIP and smoke from a Cyrillic path**

Use the repository's existing portable build process.  Launch the built program from a path containing Cyrillic characters and spaces, run the minimal fixture, open the generated report, and verify the program folder contains no user project data.

- [ ] **Step 7: Commit**

```bash
git add 05_src/crane_plan/portable_smoke.py 06_tests/test_stage1_aprobation.py 06_tests/test_full_pprk_end_to_end.py 06_tests/test_version_consistency.py
git commit -m "release: ship minimal crane arrangement workflow"
```

## Self-review record

- Spec coverage: minimal inputs, 1800 kg defaults, +6.8 m hook allowance, continuous capacity/service coverage, phased crane search, unloading, preliminary sheets, Stage 2 transition and migration each have an owning task.
- Step scan: every task has a failing test, focused implementation, verification command and commit; referenced unloading details are exact in the existing subplan and constrained by this plan.
- Type consistency: Tasks 2-5 consume `AreaCoverageRequirement`; Task 3 consumes Task 2's proof; Tasks 5-8 carry the same selected unloading/coverage evidence into snapshot and release.
- Review focus: all five high-risk cases have named tests in Tasks 2-5 and 8.
- Proportion: the plan fixes public types, formulas, phase order and evidence; algorithm bodies remain implementation work.
