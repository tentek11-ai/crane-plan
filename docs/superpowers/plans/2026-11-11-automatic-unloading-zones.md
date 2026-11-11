# Automatic Unloading Zones Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace mandatory manual unloading-zone drawing with deterministic entrance-based zone proposals evaluated together with one-crane-first crane placement, while retaining manual zones and old projects.

**Architecture:** Add persistent entrance/proposal models and a pure geometry generator in a focused `unloading_zones.py` module.  Stage 1 resolves either the authoritative manual polygon or bounded automatic proposals, searches all one-crane combinations first, and only then evaluates two-crane combinations when no technically feasible one-crane result exists.  The GUI and report consume the same persisted proposal geometry; no drawing-layer coordinates enter the calculation.

**Tech Stack:** Python 3.12, dataclasses/enums, Tkinter/ttk, existing CranePlan geometry and optimizer modules, ReportLab/PyPDF, pytest.

**Spec:** `docs/superpowers/specs/2026-11-11-automatic-unloading-zone-design.md`

## Global Constraints

- Automatic mode requires at least one enabled entrance; every marker is an independent alternative entrance.
- Vehicle profiles are tried in this order: A20 `22.0 x 7.0 m`, A16 `19.0 x 7.0 m`, rigid truck `14.0 x 6.0 m`.
- Vehicle display footprints are A20 `20.0 x 2.6 m`, A16 `16.5 x 2.6 m`, rigid truck `12.0 x 2.6 m`.
- Default entrance width is `6.0 m`, editable and strictly positive.
- Manual/legacy unloading geometry remains authoritative until the user explicitly switches to automatic mode.
- One-crane combinations must complete before two-crane fallback starts; evidence/release incompleteness alone cannot trigger fallback.
- Automatic proposal edits must retain and contain the associated oriented vehicle footprint.
- The access corridor is always labelled `PRELIMINARY`; this version does not claim swept-path verification.
- No cab model, no suspended-load-over-vehicle constraint, and no direct suspended crane-to-crane handoff.
- Search, IDs, ranking and diagnostic ordering must be deterministic for the same project snapshot and settings.
- Do not add a new third-party geometry dependency.

## Review Focus

- Concave site boundary or entrance at a polygon vertex: snap to one stable segment and never generate an outside working rectangle (Task 2 tests).
- Many entrances and no fitting rectangle: respect the single Stage 1 deadline/cancellation callback and return bounded grouped diagnostics (Task 5 tests).
- Edited proposal smaller than its vehicle footprint: reject the edit without corrupting the last valid selection (Tasks 3 and 7 tests).
- Old project with a manual polygon plus newly added entrance markers: keep manual mode authoritative through load/save/recalculation (Tasks 1 and 3 tests).
- Technically feasible one-crane result with missing evidence: return the one-crane preliminary result and never invoke two-crane fallback (Task 5 test).

---

### Task 1: Persistent entrance and unloading-proposal model

**Files:**
- Modify: `05_src/crane_plan/models.py`
- Modify: `05_src/crane_plan/project_io.py`
- Modify: `06_tests/test_stage1_project_migration.py`

**Interfaces:**
- Produces: `UnloadingMode`, `ProposalOrigin`, `AccessCheckStatus`, `SiteEntrance`, `UnloadingZoneProposal`, `UnloadingZoneSelection` in `crane_plan.models`.
- Produces: `SiteInput.entrances`, `SiteInput.unloading_mode`, `SiteInput.unloading_proposals`, `SiteInput.unloading_selection`.
- Produces: project schema version `5`; versions `1` through `4` remain readable.

- [ ] **Step 1: Write failing model and migration tests**

```python
def test_schema5_round_trip_preserves_entrance_proposal_and_selection(tmp_path):
    assert loaded.site.entrances[0].id == "ENT-1"
    assert loaded.site.unloading_proposals[0].working_polygon == proposal.working_polygon
    assert loaded.site.unloading_selection.selected_proposal_ids == ["UNLOAD-ENT-1-A20-001"]

def test_schema4_manual_zone_remains_authoritative_when_loaded(tmp_path):
    assert loaded.site.unloading_mode is UnloadingMode.MANUAL
    assert loaded.site.unloading_zone == legacy_polygon
    assert loaded.site.entrances == []

def test_duplicate_entrance_or_proposal_ids_are_rejected():
    with pytest.raises(ValueError, match="идентификатор"):
        SiteInput(...duplicate IDs...)
```

- [ ] **Step 2: Run migration tests and verify the missing types/fields fail**

Run: `python -m pytest 06_tests/test_stage1_project_migration.py -q`

Expected: FAIL on missing model imports or fields.

- [ ] **Step 3: Add the exact persistent contracts**

Add to `models.py`:

```python
class UnloadingMode(str, Enum):
    MANUAL = "MANUAL"
    AUTOMATIC = "AUTOMATIC"

class ProposalOrigin(str, Enum):
    GENERATED = "GENERATED"
    USER_ADJUSTED = "USER_ADJUSTED"
    MANUAL_LEGACY = "MANUAL_LEGACY"

class AccessCheckStatus(str, Enum):
    PRELIMINARY = "PRELIMINARY"
    FAILED = "FAILED"

@dataclass
class SiteEntrance:
    id: str
    point: Point
    boundary_segment_index: int
    opening_width_m: float = 6.0
    enabled: bool = True
    label: str = ""

@dataclass
class UnloadingZoneProposal:
    id: str
    entrance_id: str
    profile_id: str
    working_polygon: list[Point]
    vehicle_polygon: list[Point]
    access_corridor: list[Point]
    orientation_deg: float
    vehicle_length_m: float
    vehicle_width_m: float
    working_length_m: float
    working_width_m: float
    access_status: AccessCheckStatus = AccessCheckStatus.PRELIMINARY
    origin: ProposalOrigin = ProposalOrigin.GENERATED
    diagnostics: list[str] = field(default_factory=list)

@dataclass
class UnloadingZoneSelection:
    selected_proposal_ids: list[str]
    accepted: bool = False
    user_adjusted: bool = False
    warning_comment: str = ""
```

Append new fields to `SiteInput` after existing fields to preserve positional call compatibility.  Normalize tuples/enums and enforce unique nonblank IDs, finite coordinates, positive dimensions and referential integrity in `SiteInput.__post_init__`.

- [ ] **Step 4: Upgrade project serialization to schema 5**

Teach `load_project()` to parse the new nested dataclasses and enums, accept schemas `1..5`, default old projects to `MANUAL` when `unloading_zone` is non-empty, and never discard the manual polygon when automatic fields exist.

- [ ] **Step 5: Run migration and core model tests**

Run: `python -m pytest 06_tests/test_stage1_project_migration.py 06_tests/test_restricted_zone_model.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add 05_src/crane_plan/models.py 05_src/crane_plan/project_io.py 06_tests/test_stage1_project_migration.py
git commit -m "feat: persist unloading entrances and proposals"
```

### Task 2: Deterministic unloading-zone geometry generator

**Files:**
- Create: `05_src/crane_plan/unloading_zones.py`
- Create: `06_tests/test_unloading_zones.py`
- Modify: `05_src/crane_plan/geometry.py`

**Interfaces:**
- Consumes: Task 1 model types.
- Produces: `VehicleProfile`, `ProposalGenerationSettings`, `ProposalRejection`, `ProposalGenerationResult`.
- Produces: `DEFAULT_VEHICLE_PROFILES`, `snap_entrance_to_boundary(...)`, `generate_unloading_proposals(...)`, `proposal_contains_vehicle(...)`.

- [ ] **Step 1: Write failing profile and snapping tests**

```python
def test_default_profiles_have_fixed_order_and_dimensions():
    assert [(p.id, p.working_length_m, p.working_width_m) for p in DEFAULT_VEHICLE_PROFILES] == [
        ("A20", 22.0, 7.0), ("A16", 19.0, 7.0), ("RIGID", 14.0, 6.0),
    ]

def test_snap_at_concave_vertex_uses_lowest_stable_segment_index():
    snapped = snap_entrance_to_boundary((...), concave_boundary, "ENT-1")
    assert snapped.boundary_segment_index == expected_index
    assert snapped.point == pytest.approx(expected_point)

def test_snap_rejects_empty_or_degenerate_boundary():
    with pytest.raises(ValueError, match="границ"):
        snap_entrance_to_boundary((0, 0), [], "ENT-1")
```

- [ ] **Step 2: Run generator tests and verify failure**

Run: `python -m pytest 06_tests/test_unloading_zones.py -q`

Expected: FAIL because `crane_plan.unloading_zones` does not exist.

- [ ] **Step 3: Implement geometry contracts and fixed candidate settings**

```python
@dataclass(frozen=True)
class VehicleProfile:
    id: str
    name: str
    vehicle_length_m: float
    vehicle_width_m: float
    working_length_m: float
    working_width_m: float

@dataclass(frozen=True)
class ProposalGenerationSettings:
    longitudinal_offsets_m: tuple[float, ...] = (-10.0, -5.0, 0.0, 5.0, 10.0)
    angle_offsets_deg: tuple[float, ...] = (-15.0, 0.0, 15.0)
    boundary_clearance_m: float = 0.5
    max_proposals_per_profile: int = 30

def snap_entrance_to_boundary(point: Point, boundary: list[Point], entrance_id: str,
                              opening_width_m: float = 6.0) -> SiteEntrance: ...

def proposal_contains_vehicle(proposal: UnloadingZoneProposal, tolerance_m: float = 1e-6) -> bool: ...

def generate_unloading_proposals(site: SiteInput, entrance: SiteEntrance,
                                 profiles: tuple[VehicleProfile, ...] = DEFAULT_VEHICLE_PROFILES,
                                 settings: ProposalGenerationSettings = ProposalGenerationSettings()) -> ProposalGenerationResult: ...
```

Generate tangent and inward-normal families, then the fixed offsets/angles.  IDs use `UNLOAD-{entrance.id}-{profile.id}-{ordinal:03d}` after deterministic sorting.  Add only narrowly reusable oriented-rectangle/polygon-overlap helpers to `geometry.py`.

- [ ] **Step 4: Add failing filtering and bounded-generation tests**

```python
def test_generation_never_returns_rectangle_outside_concave_site():
    result = generate_unloading_proposals(site, entrance)
    assert result.proposals
    assert all(polygon_inside_polygon(p.working_polygon, site.boundary) for p in result.proposals)

def test_working_zone_rejects_every_restricted_zone_kind():
    assert {r.code for r in result.rejections} >= {"UNLOAD_ZONE_RESTRICTED"}

def test_load_prohibited_zone_blocks_working_zone_but_not_vehicle_only_corridor():
    assert expected_pose.id in {p.id for p in result.proposals}

def test_generation_is_deterministic_and_capped_at_90_per_entrance():
    assert first == second
    assert len(first.proposals) <= 90
```

- [ ] **Step 5: Implement filtering and preliminary corridor construction**

Working polygons must be inside `site.boundary` and disjoint from the building and every restricted-zone polygon.  Access corridors must be inside the site and disjoint from building, `FULL_EXCLUSION`, and `HEIGHT_OBSTACLE`; `LOAD_PROHIBITED` only blocks the working zone.  Record structured rejection code, entrance ID, profile ID and pose ID rather than free text alone.

- [ ] **Step 6: Run geometry tests**

Run: `python -m pytest 06_tests/test_unloading_zones.py 06_tests/test_restricted_zone_geometry.py -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add 05_src/crane_plan/unloading_zones.py 05_src/crane_plan/geometry.py 06_tests/test_unloading_zones.py
git commit -m "feat: generate deterministic unloading zones"
```

### Task 3: Mode resolution, validation and safe proposal editing

**Files:**
- Modify: `05_src/crane_plan/unloading_zones.py`
- Modify: `05_src/crane_plan/stage1_validation.py`
- Modify: `06_tests/test_stage1_validation.py`
- Modify: `06_tests/test_unloading_zones.py`

**Interfaces:**
- Consumes: Task 2 proposals.
- Produces: `resolve_unloading_sources(project) -> tuple[UnloadingZoneProposal, ...]`.
- Produces: `validate_adjusted_proposal(proposal) -> tuple[Stage1Issue, ...]`.
- Produces: `adjust_proposal(proposal, working_polygon, orientation_deg) -> UnloadingZoneProposal`.

- [ ] **Step 1: Write failing mode-authority tests**

```python
def test_manual_polygon_wins_even_when_entrances_exist():
    project.site.unloading_mode = UnloadingMode.MANUAL
    assert resolve_unloading_sources(project)[0].origin is ProposalOrigin.MANUAL_LEGACY

def test_automatic_mode_requires_enabled_entrance_not_manual_polygon():
    issues = validate_stage1_inputs(project, catalog)
    assert [i.code for i in issues] == ["SITE_ENTRANCE_MISSING"]

def test_invalid_selected_id_is_reported_without_key_error():
    assert "UNLOAD_SELECTION_INVALID" in {i.code for i in issues}
```

- [ ] **Step 2: Run tests and verify they fail**

Run: `python -m pytest 06_tests/test_stage1_validation.py 06_tests/test_unloading_zones.py -q`

Expected: FAIL on old unconditional `UNLOAD_ZONE_MISSING` behavior.

- [ ] **Step 3: Implement authoritative mode resolution and diagnostic codes**

Manual mode returns exactly one synthetic legacy proposal from `site.unloading_zone`. Automatic mode uses a valid persisted selection or regenerates proposals from enabled entrances. Add codes `SITE_ENTRANCE_MISSING`, `ENTRANCE_NOT_ON_BOUNDARY`, `UNLOAD_PROFILE_NO_FIT`, `UNLOAD_ACCESS_PRECHECK_FAILED`, `UNLOAD_SELECTION_INVALID`, and `UNLOAD_CANDIDATES_EXHAUSTED` with Russian messages.

- [ ] **Step 4: Write and implement edit-containment tests**

```python
def test_resize_below_vehicle_footprint_is_atomic():
    original = proposal
    with pytest.raises(ValueError, match="автомобил"):
        adjust_proposal(proposal, too_small_polygon, 0.0)
    assert proposal == original

def test_valid_move_rotate_resize_marks_user_adjusted():
    adjusted = adjust_proposal(proposal, valid_polygon, 90.0)
    assert adjusted.origin is ProposalOrigin.USER_ADJUSTED
    assert proposal_contains_vehicle(adjusted)
```

- [ ] **Step 5: Run validation tests**

Run: `python -m pytest 06_tests/test_stage1_validation.py 06_tests/test_unloading_zones.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add 05_src/crane_plan/unloading_zones.py 05_src/crane_plan/stage1_validation.py 06_tests/test_stage1_validation.py 06_tests/test_unloading_zones.py
git commit -m "feat: validate automatic unloading selections"
```

### Task 4: Explicit one-crane and two-crane optimizer phases

**Files:**
- Modify: `05_src/crane_plan/calculation_models.py`
- Modify: `05_src/crane_plan/optimizer.py`
- Modify: `05_src/crane_plan/stage1_search.py`
- Modify: `06_tests/test_geometry_catalog_optimizer.py`
- Modify: `06_tests/test_stage1_search.py`

**Interfaces:**
- Produces: `optimize(..., allowed_crane_counts: tuple[int, ...] = (1, 2)) -> list[ScenarioResult]`.
- Produces: `_search_fixed_unloading(project, catalog, settings, allowed_crane_counts, deadline, ...) -> SearchOutcome` in `stage1_search.py`.
- Produces: `Stage1Readiness` and `classify_stage1_readiness(verification) -> Stage1Readiness`; `_candidate_is_technically_feasible(verification) -> bool` returns its `technical_feasible` property.

- [ ] **Step 1: Write failing optimizer phase tests**

```python
def test_optimizer_one_crane_phase_never_enters_pair_loop(monkeypatch):
    result = optimize(project, configs, allowed_crane_counts=(1,))
    assert all(len(item.placements) == 1 for item in result if item.status.startswith("PASS"))
    assert pair_counter == 0

def test_optimizer_two_crane_phase_returns_no_single_crane_scenario():
    result = optimize(project, configs, allowed_crane_counts=(2,))
    assert all(len(item.placements) == 2 for item in result if item.status.startswith("PASS"))

def test_invalid_allowed_crane_counts_is_rejected():
    with pytest.raises(ValueError, match="allowed_crane_counts"):
        optimize(project, configs, allowed_crane_counts=())
```

- [ ] **Step 2: Run focused optimizer tests and verify failure**

Run: `python -m pytest 06_tests/test_geometry_catalog_optimizer.py 06_tests/test_stage1_search.py -q`

Expected: FAIL because `allowed_crane_counts` is not accepted.

- [ ] **Step 3: Gate existing single and pair loops without changing their engineering checks**

Validate the tuple as a non-empty subset of `{1, 2}`. Execute the current single loop only for `1`, the pair loop only for `2`, and apply pair-injection diversity logic only when both counts were requested.

- [ ] **Step 4: Extract the fixed-zone search with a shared absolute deadline**

```python
def _search_fixed_unloading(project: ProjectInput, catalog: CatalogBundle,
                            settings: CalculationSettings, *,
                            allowed_crane_counts: tuple[int, ...],
                            deadline: float,
                            progress: Callable[[SearchProgress], None] | None,
                            cancelled: Callable[[], bool] | None) -> SearchOutcome: ...
```

The extracted function must preserve global/local refinement, exact verification, cancellation and diagnostics while forwarding `allowed_crane_counts` to both optimizer batches.

- [ ] **Step 5: Test preliminary evidence does not erase technical feasibility**

```python
def test_evidence_only_review_is_technically_feasible():
    verification = verification_with_only_load_evidence_review()
    assert _candidate_is_technically_feasible(verification)

def test_capacity_or_route_failure_is_not_technically_feasible():
    assert not _candidate_is_technically_feasible(capacity_failure)
    assert not _candidate_is_technically_feasible(route_failure)
```

Add this exact contract to `calculation_models.py`:

```python
@dataclass(frozen=True)
class Stage1Readiness:
    geometry_ok: bool
    capacity_ok: bool
    routes_ok: bool
    evidence_ok: bool

    @property
    def technical_feasible(self) -> bool:
        return self.geometry_ok and self.capacity_ok and self.routes_ok
```

Classify from structured verification checks, not message text.  Failed or
review-required `SOURCE_EVIDENCE`, `LOAD_DATA_EVIDENCE`, and
`RIGGING_EVIDENCE` affect only `evidence_ok`; every other failed hard check,
missing engine verification, or adapter incompleteness makes the corresponding
technical dimension false.  Preserve the full check list for release gating.

- [ ] **Step 6: Run optimizer/search regression tests**

Run: `python -m pytest 06_tests/test_geometry_catalog_optimizer.py 06_tests/test_stage1_search.py 06_tests/test_optimizer_routes.py -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add 05_src/crane_plan/calculation_models.py 05_src/crane_plan/optimizer.py 05_src/crane_plan/stage1_search.py 06_tests/test_geometry_catalog_optimizer.py 06_tests/test_stage1_search.py
git commit -m "refactor: separate one and two crane search phases"
```

### Task 5: Linked entrance-zone-crane one-crane search

**Files:**
- Modify: `05_src/crane_plan/models.py`
- Modify: `05_src/crane_plan/stage1_search.py`
- Modify: `05_src/crane_plan/stage1_workflow.py`
- Modify: `05_src/crane_plan/variant_ranking.py`
- Modify: `06_tests/test_stage1_search.py`
- Modify: `06_tests/test_stage1_workflow.py`
- Modify: `06_tests/test_variant_ranking.py`

**Interfaces:**
- Consumes: `resolve_unloading_sources()` and `_search_fixed_unloading()`.
- Produces: `ScenarioResult.unloading_proposal_ids: list[str]` and `ScenarioResult.operation_source_zone_ids: dict[str, str]`.
- Produces: public `search_candidates()` that orchestrates every proposal under one deadline.

- [ ] **Step 1: Write failing linked-search tests**

```python
def test_each_one_crane_search_uses_its_own_materialized_zone(monkeypatch):
    outcome = search_candidates(project_with_two_proposals, catalog, settings)
    assert seen_centroids == [proposal_1_centroid, proposal_2_centroid]
    assert all(len(c.placements) == 1 for c in outcome.candidates)

def test_one_feasible_crane_prevents_two_crane_fallback_even_with_evidence_warning(monkeypatch):
    outcome = search_candidates(project, catalog, settings)
    assert two_crane_calls == 0
    assert len(outcome.candidates[0].placements) == 1

def test_many_entrances_share_one_deadline_and_cancellation(monkeypatch):
    outcome = search_candidates(project_with_many_entrances, catalog, short_settings)
    assert outcome.status is SearchStatus.TIME_LIMITED
    assert elapsed_calls_stop_at_shared_deadline
```

- [ ] **Step 2: Run search tests and verify failure**

Run: `python -m pytest 06_tests/test_stage1_search.py -q`

Expected: FAIL because search still accepts one fixed polygon only.

- [ ] **Step 3: Implement one-crane linked orchestration**

For every resolved proposal, `deepcopy`/`replace` the project with `site.unloading_zone = proposal.working_polygon`, call `_search_fixed_unloading(... allowed_crane_counts=(1,))`, attach the proposal ID and every operation's source-zone ID, and deduplicate by crane placement plus proposal ID.  Preserve one monotonic deadline and one cancellation callback across all proposals.

- [ ] **Step 4: Add deterministic ranking terms**

Extend ranking snapshots/metrics so feasibility and safety remain first, then existing user priority, then crane count, unloading-zone count, transfer count, vehicle-profile preference `A20 < A16 < RIGID`, access distance, crane route length, capacity reserve, and stable IDs.

- [ ] **Step 5: Add grouped rejection diagnostics tests and implementation**

```python
def test_exhausted_proposals_group_reasons_by_entrance_and_profile():
    issues = outcome.issues
    assert [(i.code, i.object_ref) for i in issues] == [
        ("UNLOAD_PROFILE_NO_FIT", "entrance[ENT-1].profile[A20]"),
        ("UNLOAD_CRANE_UNREACHABLE", "entrance[ENT-2].profile[A16]"),
    ]
```

Do not put the full repeated list in a modal-facing summary; retain full witnesses in structured diagnostics.

- [ ] **Step 6: Run Stage 1 and ranking tests**

Run: `python -m pytest 06_tests/test_stage1_search.py 06_tests/test_stage1_workflow.py 06_tests/test_variant_ranking.py -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add 05_src/crane_plan/models.py 05_src/crane_plan/stage1_search.py 05_src/crane_plan/stage1_workflow.py 05_src/crane_plan/variant_ranking.py 06_tests/test_stage1_search.py 06_tests/test_stage1_workflow.py 06_tests/test_variant_ranking.py
git commit -m "feat: search linked unloading and crane candidates"
```

### Task 6: Two-crane fallback with common-zone-first and explicit source assignments

**Files:**
- Modify: `05_src/crane_plan/stage1_search.py`
- Modify: `05_src/crane_plan/optimizer.py`
- Modify: `05_src/crane_plan/engine/operations.py`
- Modify: `05_src/crane_plan/engine/verification.py`
- Modify: `06_tests/test_stage1_operations.py`
- Modify: `06_tests/test_stage1_search.py`
- Modify: `06_tests/test_engine_operations.py`

**Interfaces:**
- Consumes: Task 5 linked candidates.
- Produces: `expand_stage1_operations(project, unloading_sources) -> tuple[OperationRequest, ...]` with stable source-zone IDs.
- Produces: exact `operation_source_zone_ids` and existing one-based `operation_assignment_slots` for every operation.
- Produces: `OperationRequest.source_role`, `destination_role`, `source_zone_id`, `destination_zone_id`, and `predecessor_request_id` with backward-compatible defaults.

- [ ] **Step 1: Write failing fallback-order tests**

```python
def test_two_crane_search_starts_only_after_all_one_crane_proposals_fail(monkeypatch):
    search_candidates(project, catalog, settings)
    assert phase_log == ["one:all-proposals", "two:common-zone"]

def test_common_zone_two_crane_result_suppresses_two_zone_search(monkeypatch):
    assert two_zone_calls == 0
    assert result.unloading_proposal_ids == ["COMMON"]

def test_two_zones_are_used_only_after_common_zone_failure(monkeypatch):
    assert result.unloading_proposal_ids == ["ZONE-K1", "ZONE-K2"]
```

- [ ] **Step 2: Run operation/search tests and verify failure**

Run: `python -m pytest 06_tests/test_stage1_operations.py 06_tests/test_stage1_search.py -q`

Expected: FAIL because operations have one implicit unloading centroid.

- [ ] **Step 3: Generalize operation expansion to explicit unloading sources**

```python
def expand_stage1_operations(project: ProjectInput,
                             unloading_sources: tuple[UnloadingZoneProposal, ...] | None = None
                             ) -> tuple[OperationRequest, ...]: ...
```

Extend `OperationRequest` with these defaulted fields so current callers remain valid:

```python
source_role: str = "unloading"
destination_role: str = "workpoint"
source_zone_id: str = ""
destination_zone_id: str = ""
predecessor_request_id: str | None = None
```

Include them in the canonical operation ID. One-zone operation IDs retain
compatibility at the Stage 1 request-name level. Two-zone requests include a
stable source suffix, and every request carries its proposal ID in both the
structured field and `SourceLocator`. Verification must reject missing,
duplicate or mismatched source/crane assignments and invalid predecessor links.

- [ ] **Step 4: Implement common-zone-first two-crane orchestration**

Call `_search_fixed_unloading(... allowed_crane_counts=(2,))` for each single proposal.  Only if all common-zone candidates are technically infeasible, enumerate bounded ordered pairs of proposals.  Bind one proposal to each crane slot, partition active point/load operations by exact reach/capacity/route feasibility, and reject any operation without exactly one source and owner.

- [ ] **Step 5: Test storage transfer and direct-handoff prohibition**

```python
def test_storage_transfer_is_two_landed_operations_with_independent_cranes():
    assert [(op.source_role, op.destination_role, owner[op.request_id]) for op in operations] == [
        ("unloading", "storage", 1), ("storage", "workpoint", 2),
    ]
    assert operations[1].predecessor_request_id == operations[0].request_id

def test_no_operation_represents_suspended_crane_to_crane_handoff():
    assert all("crane" not in {op.source_role, op.destination_role} for op in operations)
```

- [ ] **Step 6: Run two-crane and engine regressions**

Run: `python -m pytest 06_tests/test_stage1_operations.py 06_tests/test_stage1_search.py 06_tests/test_engine_operations.py 06_tests/test_engine_verification.py 06_tests/test_stage1_real_joint.py -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add 05_src/crane_plan/stage1_search.py 05_src/crane_plan/optimizer.py 05_src/crane_plan/engine/operations.py 05_src/crane_plan/engine/verification.py 06_tests/test_stage1_operations.py 06_tests/test_stage1_search.py 06_tests/test_engine_operations.py
git commit -m "feat: add common-first two-zone crane fallback"
```

### Task 7: Plan-view entrance and proposal editing UI

**Files:**
- Modify: `05_src/crane_plan/app.py`
- Modify: `06_tests/test_stage1_gui.py`
- Modify: `06_tests/test_app_engine_integration.py`
- Modify: `06_tests/test_recalculation.py`

**Interfaces:**
- Consumes: Tasks 1-6 domain/search interfaces.
- Produces: plan modes `entrance` and retained `unloading` manual mode.
- Produces: `_draw_site_entrances()`, `_draw_unloading_proposals()`, `_propose_unloading_zones()`, `_apply_unloading_edit()` methods on `CranePlanApp`.

- [ ] **Step 1: Write failing GUI state tests without opening a real display**

```python
def test_one_plan_click_creates_boundary_snapped_numbered_entrance(app):
    app.set_mode("entrance")
    app._on_plan_click(fake_event)
    assert app.site_entrances[0].id == "ENT-1"
    assert app.site_entrances[0].opening_width_m == 6.0

def test_multiple_clicks_create_independent_entrances(app):
    assert [e.id for e in app.site_entrances] == ["ENT-1", "ENT-2", "ENT-3"]

def test_zoom_redraw_preserves_world_geometry_for_entrances_and_proposals(app):
    before = app._project(require_geometry=False).site
    app._zoom_plan(1.25)
    after = app._project(require_geometry=False).site
    assert after.entrances == before.entrances
    assert after.unloading_proposals == before.unloading_proposals
```

- [ ] **Step 2: Run GUI tests and verify failure**

Run: `python -m pytest 06_tests/test_stage1_gui.py 06_tests/test_app_engine_integration.py -q`

Expected: FAIL because entrance mode and draw methods do not exist.

- [ ] **Step 3: Add controls and world-coordinate drawing**

Add `Въезд`, `Предложить разгрузку`, and explicit `Нарисовать вручную` actions. Draw `В-1` labels/inward arrows, dashed vehicle footprints, orange working rectangles and pale access corridors with `предварительно`. Store only model/world coordinates and regenerate all canvas items after zoom/crop/fit.

- [ ] **Step 4: Add entrance/proposal property editing and automatic recalculation invalidation**

Allow entrance enable/delete/move-along-boundary/opening-width edits and proposal select/move/rotate/resize. Route proposal changes through `adjust_proposal()`; on failure show a short Russian message and keep the previous object. Any accepted edit clears current calculation fingerprints and schedules the existing automatic recalculation path.

- [ ] **Step 5: Test invalid edit atomicity and mode switching**

```python
def test_too_small_gui_resize_keeps_previous_proposal(app):
    previous = deepcopy(app.site_unloading_proposals[0])
    app._apply_unloading_edit(too_small_edit)
    assert app.site_unloading_proposals[0] == previous

def test_switching_to_automatic_keeps_manual_polygon_for_switch_back(app):
    app._set_unloading_mode(UnloadingMode.AUTOMATIC)
    app._set_unloading_mode(UnloadingMode.MANUAL)
    assert app.unloading_points == original_manual_polygon
```

- [ ] **Step 6: Run GUI/recalculation tests**

Run: `python -m pytest 06_tests/test_stage1_gui.py 06_tests/test_app_engine_integration.py 06_tests/test_recalculation.py -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add 05_src/crane_plan/app.py 06_tests/test_stage1_gui.py 06_tests/test_app_engine_integration.py 06_tests/test_recalculation.py
git commit -m "feat: edit automatic unloading zones on plan"
```

### Task 8: Calculation package, PDF output, diagnostics and release verification

**Files:**
- Modify: `05_src/crane_plan/calculation_package.py`
- Modify: `05_src/crane_plan/pprk_context.py`
- Modify: `05_src/crane_plan/report.py`
- Modify: `05_src/crane_plan/stage1_report.py`
- Modify: `05_src/crane_plan/portable_smoke.py`
- Modify: `06_tests/test_calculation_package.py`
- Modify: `06_tests/test_stage1_report.py`
- Modify: `06_tests/test_io_pdf_report.py`
- Modify: `06_tests/test_stage1_aprobation.py`
- Modify: `06_tests/test_version_consistency.py`

**Interfaces:**
- Consumes: selected proposal IDs, source assignments and geometry from prior tasks.
- Produces: canonical snapshot evidence and visible Stage 1/PPRk plan graphics for entrances, proposals and preliminary access status.

- [ ] **Step 1: Write failing canonical snapshot tests**

```python
def test_snapshot_hash_changes_when_selected_zone_or_entrance_changes():
    assert snapshot_hash(project_a) != snapshot_hash(project_b)

def test_snapshot_ignores_unselected_generated_proposal_order():
    assert snapshot_hash(project_a) == snapshot_hash(project_with_reordered_unselected_proposals)

def test_package_preserves_operation_source_zone_assignment():
    assert package.ranked_variants[0]["operation_source_zone_ids"] == expected
```

- [ ] **Step 2: Run package tests and verify failure**

Run: `python -m pytest 06_tests/test_calculation_package.py -q`

Expected: FAIL because unloading provenance is absent from the package.

- [ ] **Step 3: Add canonical selected-unloading evidence**

Include mode, selected entrance/profile, working and vehicle polygons, access status, origin, dimensions, selected proposal IDs and per-operation source-zone assignments.  Sort by stable ID.  Exclude unselected generated proposals so regenerating equivalent alternatives does not invalidate an accepted package.

- [ ] **Step 4: Write failing PDF content/layout tests**

```python
def test_stage1_plan_draws_gate_zone_vehicle_dimensions_and_preliminary_label(tmp_path):
    text = extract_text(rendered_plan_pdf)
    assert "В-1" in text
    assert "РП-1" in text
    assert "22,0 x 7,0 м" in text
    assert "проезд предварительно" in text.lower()

def test_two_zone_report_lists_source_zone_and_crane_for_every_operation(tmp_path):
    assert "РП-1 — К1" in text
    assert "РП-2 — К2" in text
```

- [ ] **Step 5: Render proposal graphics and comparison data**

Draw selected entrances, working rectangles, dashed vehicle footprints, orientation arrows and access corridors on the Stage 1 plan using existing transforms. Add profile, dimensions, entrance, crane count, unloading-zone count and warning status to comparison/details. State that dimensions are CranePlan engineering defaults, not mandatory normative dimensions.

- [ ] **Step 6: Run focused report and approbation tests**

Run: `python -m pytest 06_tests/test_calculation_package.py 06_tests/test_stage1_report.py 06_tests/test_io_pdf_report.py 06_tests/test_stage1_aprobation.py -q`

Expected: PASS.

- [ ] **Step 7: Run the complete suite and portable smoke test**

Run: `python -m pytest 06_tests -q`

Expected: all tests PASS.

Run: `python -m crane_plan.portable_smoke`

Expected: exit code `0` and successful calculation/report smoke summary.

- [ ] **Step 8: Bump the application patch/minor version consistently and rebuild the portable folder only after all checks pass**

Update the version sources covered by `06_tests/test_version_consistency.py`, rebuild with the repository's existing portable build command, then run the built launcher's smoke scenario from a path containing Cyrillic characters and spaces.

- [ ] **Step 9: Commit**

```bash
git add 05_src/crane_plan/calculation_package.py 05_src/crane_plan/pprk_context.py 05_src/crane_plan/report.py 05_src/crane_plan/stage1_report.py 05_src/crane_plan/portable_smoke.py 06_tests/test_calculation_package.py 06_tests/test_stage1_report.py 06_tests/test_io_pdf_report.py 06_tests/test_stage1_aprobation.py 06_tests/test_version_consistency.py
git commit -m "release: add automatic unloading zone workflow"
```

## Self-review record

- Spec coverage: data, legacy authority, generation, one-before-two search, two-zone assignment, GUI, diagnostics, report and backward compatibility each map to a task.
- Step scan: each task follows a failing-test, minimal implementation, focused verification and commit cycle.
- Type consistency: the persistent types originate in Task 1; all later modules consume those exact names. `ScenarioResult` source/proposal fields originate in Task 5 and are consumed unchanged by Tasks 6 and 8.
- Review focus: all five high-risk inputs have explicit tests in Tasks 1-5 and 7.
- Proportion: algorithm bodies remain with the implementer; the plan fixes interfaces, defaults, ordering and evidence required by the approved design.
