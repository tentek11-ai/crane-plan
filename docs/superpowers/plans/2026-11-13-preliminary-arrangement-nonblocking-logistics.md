# Preliminary Arrangement Nonblocking Logistics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restore Stage 1 crane arrangement when logistics evidence is incomplete while preserving strict engineering and final-release gates.

**Architecture:** Separate arrangement feasibility from logistics readiness at the Stage 1 verification boundary. Keep all verification messages, downgrade only route/source/logistics incompleteness to candidate conditions, and retain hard rejection for geometry, reach, capacity, height, service coverage and crane collision failures.

**Tech Stack:** Python 3.12, dataclasses, pytest, existing CranePlan optimizer and verification engine.

**Spec:** `docs/superpowers/specs/2026-11-13-preliminary-arrangement-nonblocking-logistics-design.md`

## Global Constraints

- One- and two-crane search order remains unchanged.
- Final PPRk release gates remain strict.
- No synthetic unloading zone or route may be persisted as user input.
- Existing schema 1-5 projects remain readable.

## Review Focus

- Missing unloading polygon with otherwise feasible legacy operations returns a conditional candidate.
- A real capacity failure remains rejected.
- A real height failure remains rejected.
- A continuous-service-region failure remains rejected.
- An unverified migrated restricted-zone contour remains enforced geometrically and is reported as a warning.

---

### Task 1: Pin the regression and classify Stage 1 checks

**Files:**
- Modify: `05_src/crane_plan/stage1_search.py`
- Test: `06_tests/test_stage1_search.py`
- Test: `06_tests/test_stage1_project_migration.py`

**Interfaces:**
- Consumes: `classify_stage1_readiness(verification)` and `ScenarioVerificationV21`.
- Produces: arrangement feasibility that distinguishes hard engineering failures from conditional logistics/evidence failures.

- [ ] Add a failing regression test for route-only verification failure returning `PASS_WITH_CONDITIONS`.
- [ ] Add a failing migration test for an unverified legacy zone remaining geometrically active without blocking Stage 1 solely for missing confirmation.
- [ ] Run both tests and confirm the expected failures.
- [ ] Implement the minimal classification change and warning propagation.
- [ ] Run the focused tests and confirm PASS.

### Task 2: Reproduce the saved project and preserve final-release strictness

**Files:**
- Modify: `06_tests/test_stage1_aprobation.py`
- Modify only if required: `05_src/crane_plan/stage1_workflow.py`
- Test: `06_tests/test_app_pprk_release.py`

**Interfaces:**
- Consumes: Stage 1 conditional candidates.
- Produces: accepted preliminary arrangement while final PPRk completeness remains strict.

- [ ] Add an anonymized fixture matching the saved project's old schema, missing unloading logistics and multiple operations.
- [ ] Verify RED: no Stage 1 candidate is currently returned.
- [ ] Implement only the orchestration change required for the fixture to return at least one candidate.
- [ ] Assert final PPRk release still rejects missing mandatory logistics.
- [ ] Run focused approbation and release tests.

### Task 3: Regression suite and portable build

**Files:**
- Modify: version/release files only if the patch version changes.
- Build: portable folder and ZIP.

**Interfaces:**
- Consumes: Tasks 1-2.
- Produces: verified local release for user testing.

- [ ] Run Stage 1, migration, release and real-project regression tests.
- [ ] Run the complete partitioned suite.
- [ ] Build a new portable release in a separate folder.
- [ ] Run `python -m crane_plan.portable_smoke` from the built folder.
- [ ] Commit and report the exact path.

