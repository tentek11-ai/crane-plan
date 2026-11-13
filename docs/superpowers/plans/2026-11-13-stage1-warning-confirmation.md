# Stage 1 Warning Confirmation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace raw Stage 1 warning-code prompts with one understandable Russian confirmation dialog while preserving auditable acknowledgement.

**Architecture:** Add a pure warning-description mapper and a small modal dialog boundary in `app.py`. Acceptance continues to pass the exact original codes to `WarningAcknowledgement` and the protected workflow service.

**Tech Stack:** Python 3.12, Tkinter, pytest.

**Spec:** `docs/superpowers/specs/2026-11-13-stage1-warning-confirmation-design.md`

## Global Constraints

- Warning acknowledgement remains mandatory when codes exist.
- Exact warning codes remain in the calculation package.
- Dialog text and buttons are Russian.

## Review Focus

- Candidate warning hashes must resolve to the actual candidate warning.
- Validation issue codes must resolve to their issue message.
- Unknown codes must remain visible instead of disappearing.
- Cancellation must not accept the variant.
- Blank responsible person or comment must remain invalid.

---

### Task 1: Warning descriptions

**Files:**
- Modify: `05_src/crane_plan/app.py`
- Test: `06_tests/test_stage1_gui.py`

**Interfaces:**
- Produces: `_stage1_warning_descriptions(run, variant_id) -> tuple[str, ...]`

- [ ] Write failing tests for candidate, validation, and unknown warning codes.
- [ ] Run the focused tests and verify the missing mapper causes failure.
- [ ] Implement the pure mapper.
- [ ] Run the focused tests and verify they pass.

### Task 2: Single confirmation dialog

**Files:**
- Modify: `05_src/crane_plan/app.py`
- Test: `06_tests/test_stage1_gui.py`

**Interfaces:**
- Produces: `_request_stage1_warning_acknowledgement(variant_id, codes)` returning `WarningAcknowledgement | None`.

- [ ] Write failing tests for populated acknowledgement and cancellation.
- [ ] Run the focused tests and verify failure against the old two-prompt flow.
- [ ] Implement the Russian modal dialog and connect acceptance to it.
- [ ] Run focused and full relevant tests.
- [ ] Bump the patch version, build the portable release, and run its smoke test.
