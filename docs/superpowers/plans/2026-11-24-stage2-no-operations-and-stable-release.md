# Stage 2 Without Operations and Stable Release Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Allow no-operation preliminary PPRk publication and prevent false fingerprint changes caused by verification runtime.

**Architecture:** Add an explicit no-operation branch at the Stage 2 UI boundary. Add a release-identity normalization function that removes only volatile protocol duration before hashing, leaving the underlying verification object and persisted protocol unchanged.

**Tech Stack:** Python 3, Tkinter, pytest, dataclasses.

**Spec:** `docs/superpowers/specs/2026-11-24-stage2-no-operations-and-stable-release-design.md`

## Global Constraints

- Preserve the fingerprint guard against real project, scenario, verification, resource, and source-PDF changes.
- Operational scenarios must still require valid assignments, routes, and logistics zones.
- User-facing messages remain Russian.

## Review Focus

- A scenario with assignments but no routes must remain blocked by route validation.
- A scenario with routes but no assignments must not be classified as “routes not required”.
- A changed verification check must still change the release fingerprint.
- A changed source PDF at the same path must still change the release fingerprint.
- Normalization must not mutate the verification object saved into the project protocol.

---

### Task 1: Stable Release Fingerprint

**Files:**
- Modify: `05_src/crane_plan/pprk_release_workflow.py`
- Test: `06_tests/test_app_pprk_release.py`

**Interfaces:**
- Produces: stable `release_fingerprint(project, scenario, verification, index) -> str` that ignores only protocol runtime duration.

- [ ] Write tests proving different `duration_seconds` values produce the same fingerprint, while a changed verification check still changes it and normalization does not mutate inputs.
- [ ] Run the focused tests and verify the runtime test fails against the current code.
- [ ] Implement private verification canonicalization used only by `release_fingerprint`.
- [ ] Run the focused tests and verify they pass.
- [ ] Commit the task.

### Task 2: No-operation Stage 2 Confirmation

**Files:**
- Modify: `05_src/crane_plan/app.py`
- Test: `06_tests/test_app_pprk_release.py`

**Interfaces:**
- Consumes: accepted release inputs from `_current_release_inputs()`.
- Produces: `_confirm_stage2_logistics()` early success-information branch only when both assignments and routes are empty.

- [ ] Write a GUI-boundary test proving the action does not request a name and shows “Подтверждение маршрутов не требуется” for a no-operation scenario.
- [ ] Add tests proving assignments-only and routes-only cases do not enter the no-operation branch.
- [ ] Run the focused tests and verify the no-operation test fails against the current code.
- [ ] Implement the minimal no-operation branch before `askstring`.
- [ ] Run the focused tests and verify they pass.
- [ ] Commit the task.

### Task 3: Regression Verification and Patch Release

**Files:**
- Modify version/release files only if the repository release convention requires a patch increment.
- Test: full repository suite and portable launcher smoke tests.

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces: tested patch release artifact.

- [ ] Run focused Stage 2, release workflow, and end-to-end publication tests.
- [ ] Run the full partitioned test suite.
- [ ] Increment to version 3.4.1 and build the portable package.
- [ ] Run launcher/headless and GUI smoke tests against the exact portable artifact.
- [ ] Commit release metadata and report artifact paths and SHA-256.

