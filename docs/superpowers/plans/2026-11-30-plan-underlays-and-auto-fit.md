# Plan Underlays And Auto Fit Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Automatically fit oversized plan graphics and show the calibrated source-plan underlay on every plan-based PPRk sheet.

**Architecture:** A shared viewport contract owns world-to-paper transformation, source-plan placement and actual scale. Sheet planning chooses the smallest nominal format and falls back to auto-fit A1 instead of producing a pending sheet. Existing renderers consume the shared contract without changing engineering geometry.

**Tech Stack:** Python 3.11, ReportLab, pypdf, pypdfium2, Pillow, unittest/pytest.

**Spec:** `docs/superpowers/specs/2026-11-30-plan-underlays-and-auto-fit-design.md`

## Global Constraints

- Preserve calculation results and project schema compatibility.
- Draw engineering overlays above the source-plan underlay.
- Keep no-underlay projects working.
- Release version is 3.4.5.

## Review Focus

- Cropped and rotated plan calibration must stay aligned with overlays.
- Scanned PDF and faded underlay must use a readable raster fallback.
- Missing underlay must not shift engineering geometry.
- Very large extents must fit A1 without clipping or a pending page.
- Table bands on СОЗР/route sheets must not overlap the plan viewport.

---

### Task 1: Shared plan viewport and automatic fit

**Files:**
- Create: `05_src/crane_plan/plan_viewport.py`
- Modify: `05_src/crane_plan/pprk_sheets.py`
- Test: `06_tests/test_pprk_sheets.py`

**Interfaces:**
- Produces: `PlanViewport`, `build_plan_viewport(project, page_size, drawing_rect, world_bounds)` and `actual_scale_denominator`.
- Consumes: project calibration/crop fields and calculated world bounds.

- [ ] Write failing tests proving a plan larger than nominal A1 selects A1 with auto-fit instead of raising or becoming pending, and the actual scale is finite and printed.
- [ ] Run the focused tests and verify the expected A1/pending failure.
- [ ] Implement the shared viewport and replace the fixed-scale hard failure for plan-based sheets.
- [ ] Run `test_pprk_sheets.py` and verify it passes.
- [ ] Commit the task.

### Task 2: Underlay on every plan-based graphical sheet

**Files:**
- Modify: `05_src/crane_plan/report.py`
- Modify: `05_src/crane_plan/sozr_report.py`
- Modify: `05_src/crane_plan/pprk_sheets.py`
- Test: `06_tests/test_pprk_sheets.py`
- Test: `06_tests/test_full_pprk_end_to_end.py`

**Interfaces:**
- Consumes: `build_plan_viewport(...)` from Task 1.
- Produces: aligned underlay rendering for site, СОЗР, route and joint-work sheets.

- [ ] Write failing visual tests using a colored calibrated PDF underlay and assert visible underlay pixels on all four sheet kinds, with overlay geometry still present.
- [ ] Run tests and verify the existing СОЗР/route/joint sheets fail the underlay assertion.
- [ ] Apply the shared viewport to `_plan_page`, `draw_sozr_sheet` and `_coordination_page`; keep the table region clear.
- [ ] Run focused PDF/sheet tests and verify they pass.
- [ ] Commit the task.

### Task 3: Release, real-project verification and portable build

**Files:**
- Modify: `VERSION`
- Modify: version references selected by `test_version_consistency.py`
- Test: `06_tests/test_version_consistency.py`

**Interfaces:**
- Consumes: finished sheet renderers.
- Produces: verified CranePlan Portable 3.4.5.

- [ ] Write/update the version consistency expectation and verify it fails on 3.4.4.
- [ ] Set version 3.4.5 and pass version consistency tests.
- [ ] Run focused tests, then the complete partitioned suite.
- [ ] Generate RCP-01 PPRk and visually inspect the former pending sheet plus all underlay sheets.
- [ ] Build and smoke-test the portable ZIP; verify archive integrity and SHA-256.
- [ ] Commit release metadata and report evidence.
