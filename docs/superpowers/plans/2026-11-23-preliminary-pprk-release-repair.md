# CranePlan 3.3 Preliminary PPRk Release Repair Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** После принятия актуального технического варианта этапа 1 разрешить единообразный предварительный выпуск ППРк, не смешивая его с готовностью реквизитов и логистики для официальных статусов.

**Architecture:** Ввести единую неизменяемую границу данных принятого расчёта, которая возвращает нормализованный протокол этапа 1 всем потребителям выпуска. Состояние технического расчёта, подтверждение логистики этапа 2 и зрелость документа хранить и проверять независимо; PDF и интерфейс используют одну матрицу готовности и русское представление внутренних кодов.

**Tech Stack:** Python 3, dataclasses, Tkinter/ttk, ReportLab, pypdf, pytest/unittest.

**Spec:** `docs/superpowers/specs/2026-11-23-preliminary-pprk-release-repair-design.md`

## Global Constraints

- Не менять алгоритм поиска позиций кранов, грузовые характеристики и обязательные инженерные ограничения.
- Предварительный выпуск блокируется только при отсутствии актуального принятого расчёта, обязательном техническом отказе или повреждении защищённого расчётного пакета.
- Стандартный монолитный случай равен `1600 + 200 = 1800 кг`; ручная проверка `loads_verified` относится только к особым грузам.
- Логистика этапа 2 не входит в инженерный хэш этапа 1 и не запускает повторный подбор крана.
- Основной интерфейс использует русские названия; внутренние коды доступны только в окне «Технические подробности».
- Красная пометка предварительного статуса допускается только на титульном листе; пустые выводимые поля показывают серое «Не заполнено».
- Предпросмотр и сохранение обязаны принимать одинаковое решение для одного состояния проекта.
- Недоступный запрошенный статус не понижается автоматически; переход к предварительному комплекту выполняется только явным действием пользователя.
- Старые PDF доступны для просмотра, но новый выпуск из старого проекта требует проверяемого защищённого пакета этапа 1.

## Review Focus

- Повторное открытие проекта с принятым пакетом этапа 1, но без legacy `calculation_input_snapshot`: предварительный выпуск должен остаться доступным; закрепляется в Task 2.
- Стандартный случай вместе с особыми грузами: строка 1800 кг сохраняется, особые грузы добавляются и только они требуют `loads_verified`; закрепляется в Task 3.
- Перемещение зоны после подтверждения маршрутов: этап 1 остаётся актуальным, этап 2 становится устаревшим, предварительный выпуск доступен; закрепляется в Task 4.
- Запрос недоступного официального статуса: предпросмотр и сохранение одинаково блокируют его и не меняют выбор без подтверждения; закрепляется в Task 5.
- Проект 3.2.x без полного защищённого пакета: старый PDF открывается, но новый выпуск требует перерасчёта; закрепляется в Task 7.

---

### Task 1: Нормализованный протокол принятого этапа 1

**Files:**
- Modify: `05_src/crane_plan/stage1_verification.py`
- Modify: `05_src/crane_plan/stage1_workflow.py`
- Test: `06_tests/test_stage1_verification_boundary.py`
- Test: `06_tests/test_stage1_workflow.py`

**Interfaces:**
- Consumes: `Stage1TechnicalVerification`, `ScenarioVerificationV21`, `VerificationReport`, `CalculationProtocolV3`.
- Produces: `normalized_stage1_release_verification(result: Stage1TechnicalVerification) -> ScenarioVerificationV21`; `accepted_stage1_release_inputs(...)` and `load_accepted_stage1_release_inputs(...)` return the scenario plus this normalized verification.

- [ ] **Step 1: Write failing normalization tests**

Add tests proving that a raw `CONTINUOUS_SERVICE_REGION / UNLOADING_SOURCE_MISSING` failure becomes a passed conditional `STAGE2_LOGISTICS_REQUIRED:CONTINUOUS_SERVICE_REGION` check in both `engine_result.verification` and `protocol.verification`, that `release_allowed` is true, and that a capacity/height/collision failure remains rejected.

- [ ] **Step 2: Run the focused tests and verify failure**

Run: `python -m pytest 06_tests/test_stage1_verification_boundary.py -q`

Expected: FAIL because accepted release inputs still expose `raw_verification` with `REJECTED` status.

- [ ] **Step 3: Implement `normalized_stage1_release_verification`**

Build a new immutable `ScenarioVerificationV21` by replacing the raw report and canonical protocol report with `Stage1TechnicalVerification.checks`. Recompute `CalculationProtocolV3.result_sha256` from the canonical payload `{placement_evaluations, solution, verification}` so the protected protocol remains internally consistent. Set `VERIFIED` when every normalized check is unconditional, otherwise `VERIFIED_WITH_CONDITIONS`; keep the raw result traceable through the prefixed check codes and existing messages. Never convert an unregistered failed check into a warning.

- [ ] **Step 4: Route both acceptance paths through the normalized result**

Update `accepted_stage1_release_inputs()` and `load_accepted_stage1_release_inputs()` so fresh and reopened projects return identical normalized verification evidence instead of `verification.raw_verification`.

- [ ] **Step 5: Run Stage 1 verification and workflow tests**

Run: `python -m pytest 06_tests/test_stage1_verification_boundary.py 06_tests/test_stage1_workflow.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add 05_src/crane_plan/stage1_verification.py 05_src/crane_plan/stage1_workflow.py 06_tests/test_stage1_verification_boundary.py 06_tests/test_stage1_workflow.py
git commit -m "fix: normalize accepted stage1 verification"
```

### Task 2: Единая граница данных выпуска

**Files:**
- Create: `05_src/crane_plan/accepted_release.py`
- Modify: `05_src/crane_plan/app.py`
- Modify: `05_src/crane_plan/pprk_release_workflow.py`
- Test: `06_tests/test_app_pprk_release.py`
- Test: `06_tests/test_full_pprk_end_to_end.py`

**Interfaces:**
- Consumes: normalized verification from Task 1, accepted calculation package, current `ProjectInput`, selected variant ID and engineering SHA-256.
- Produces: immutable `AcceptedReleaseInputs(project: ProjectInput, scenario: ScenarioResult, verification: ScenarioVerificationV21, scenario_index: int, variant_id: str, engineering_sha256: str)` and `resolve_accepted_release_inputs(project_dir: Path, project: ProjectInput, catalog: CatalogBundle) -> AcceptedReleaseInputs`.

- [ ] **Step 1: Write failing boundary tests**

Cover fresh acceptance, reopening from a valid package, absent package, damaged selected variant, engineering hash mismatch, and the Review Focus case where `calculation_input_snapshot` is absent but the protected accepted package is current.

- [ ] **Step 2: Run the focused tests and verify failure**

Run: `python -m pytest 06_tests/test_app_pprk_release.py -q`

Expected: FAIL because `_refresh_completeness()` still constructs an empty rejected scenario from the legacy snapshot path.

- [ ] **Step 3: Implement the accepted-release resolver**

Keep package loading, variant identity, normalized protocol, and freshness checks in `accepted_release.py`. Return a Russian `ValueError` naming the missing or damaged object; do not fabricate an empty scenario and do not recalculate engineering data inside the resolver.

- [ ] **Step 4: Replace parallel GUI release paths**

Change `_current_release_inputs()`, `_refresh_completeness()`, `preview_report_pages()`, `save_and_report()`, and `_current_release_fingerprint()` to consume `AcceptedReleaseInputs`. Remove readiness decisions based on `calculation_input_snapshot` from the report tab while retaining that legacy field only for the old calculation flow that still owns it.

- [ ] **Step 5: Make `prepare_release` consume the same accepted inputs**

Add `prepare_accepted_release(inputs: AcceptedReleaseInputs, *, stability_protocol=None, stability_variant_id="") -> ReleaseView` as the application boundary; keep the existing lower-level `prepare_release(project, scenario, verification, ...)` for focused renderer tests.

- [ ] **Step 6: Run release-boundary regressions**

Run: `python -m pytest 06_tests/test_app_pprk_release.py 06_tests/test_full_pprk_end_to_end.py -q`

Expected: PASS, including identical decisions from completeness, preview, and save.

- [ ] **Step 7: Commit**

```bash
git add 05_src/crane_plan/accepted_release.py 05_src/crane_plan/app.py 05_src/crane_plan/pprk_release_workflow.py 06_tests/test_app_pprk_release.py 06_tests/test_full_pprk_end_to_end.py
git commit -m "refactor: unify accepted PPRk release inputs"
```

### Task 3: Стандартный и особые грузы в контексте ППРк

**Files:**
- Modify: `05_src/crane_plan/pprk_context.py`
- Modify: `05_src/crane_plan/pprk_sheets.py`
- Test: `06_tests/test_pprk_context.py`
- Test: `06_tests/test_pprk_sheets.py`

**Interfaces:**
- Consumes: `ProjectInput.standard_area_case`, active `ProjectInput.loads`, normalized accepted verification.
- Produces: `PPRKActiveLoad` rows for the standard case and each active special load; trace source `ProjectInput.standard_area_case` for the 1800 kg row.

- [ ] **Step 1: Write failing load-context tests**

Add cases for standard-only, standard plus one active special load, inactive special loads, and `loads_verified=False`. Assert the standard row is `1600`, `200`, `1800`, applies to the whole building, and is verified by the accepted Stage 1 protocol; only active special rows produce `PPRK_LOADS_UNVERIFIED`.

- [ ] **Step 2: Run the focused tests and verify failure**

Run: `python -m pytest 06_tests/test_pprk_context.py 06_tests/test_pprk_sheets.py -q`

Expected: FAIL because the context currently reads only `project.loads` and applies `loads_verified` globally.

- [ ] **Step 3: Add the standard calculation row**

Create the row without mutating `project.loads`. Preserve its source version and use the normalized protocol as evidence. Append active special loads after the standard row and leave their existing operation trace mapping intact.

- [ ] **Step 4: Narrow manual verification checks**

Emit `PPRK_LOADS_UNVERIFIED` only when at least one active special load exists and manual verification is false. Keep missing/invalid standard-case evidence as a technical calculation issue, not a manual-load issue.

- [ ] **Step 5: Run load and sheet tests**

Run: `python -m pytest 06_tests/test_standard_area_case.py 06_tests/test_pprk_context.py 06_tests/test_pprk_sheets.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add 05_src/crane_plan/pprk_context.py 05_src/crane_plan/pprk_sheets.py 06_tests/test_pprk_context.py 06_tests/test_pprk_sheets.py
git commit -m "feat: report standard and special PPRk loads"
```

### Task 4: Отдельное подтверждение логистики этапа 2

**Files:**
- Modify: `05_src/crane_plan/pprk_models.py`
- Create: `05_src/crane_plan/stage2_logistics.py`
- Modify: `05_src/crane_plan/project_io.py`
- Modify: `05_src/crane_plan/app.py`
- Modify: `05_src/crane_plan/pprk_release_validation.py`
- Modify: `05_src/crane_plan/pprk_sheets.py`
- Test: `06_tests/test_pprk_models.py`
- Test: `06_tests/test_app_pprk_release.py`
- Test: `06_tests/test_logistics_zones.py`
- Test: `06_tests/test_pprk_sheets.py`

**Interfaces:**
- Consumes: accepted Stage 1 variant ID/SHA-256, crane IDs, valid logistics zones, operation assignments and routes.
- Produces: `Stage2LogisticsConfirmation(stage1_variant_id: str, stage1_sha256: str, zone_geometry_sha256: str, crane_ids: tuple[str, ...], operation_ids: tuple[str, ...], route_sha256: str, confirmed_by: str, confirmed_at: str)` stored in `PPRKReleaseConfig`; `build_stage2_logistics_confirmation(project: ProjectInput, scenario: ScenarioResult, *, variant_id: str, stage1_sha256: str, confirmed_by: str, confirmed_at: str) -> Stage2LogisticsConfirmation`; `stage2_confirmation_state(project: ProjectInput, scenario: ScenarioResult, *, variant_id: str, stage1_sha256: str) -> "MISSING" | "CURRENT" | "STALE"`.

- [ ] **Step 1: Write failing serialization and freshness tests**

Assert round-trip compatibility with missing legacy data, deterministic zone/route hashes, `CURRENT` for unchanged zones, and `STALE` after moving, resizing, deleting, or replacing a zone while Stage 1 SHA-256 remains unchanged.

- [ ] **Step 2: Run the focused tests and verify failure**

Run: `python -m pytest 06_tests/test_pprk_models.py 06_tests/test_logistics_zones.py -q`

Expected: FAIL because no separate Stage 2 confirmation record exists.

- [ ] **Step 3: Implement the confirmation record and hashes**

Use canonical JSON and SHA-256 over sorted zone IDs/polygons and route/assignment identities. Do not write routes back into the accepted `ScenarioResult`; legacy routes may seed suggestions but never count as confirmation for changed geometry.

- [ ] **Step 4: Add explicit route confirmation in the report workflow**

Add a GUI action «Подтвердить маршруты этапа 2» that calls `build_stage2_logistics_confirmation` only after all required operations have an assigned crane and a valid route. Store the current user and timestamp in the record; show failed route/assignment checks as Russian remarks and leave the previous confirmation unchanged on failure.

- [ ] **Step 5: Invalidate only Stage 2 on zone edits**

Update `_mark_logistics_changed()` and the zone editor save path to mark the confirmation stale, leave `accepted_stage1_sha256` and accepted scenario untouched, and refresh completeness without invoking Stage 1 calculation.

- [ ] **Step 6: Apply the status matrix and drawing policy**

For `PRELIMINARY` and `REVIEW`, missing/stale confirmation is a nonblocking Russian remark. For `COORDINATION`, `APPROVED`, and `PRODUCTION`, require current confirmation. Hard-invalid/out-of-site zones are omitted from the graphical output with a warning; valid unconfirmed zones remain visible as dashed «Предложение — не подтверждено».

- [ ] **Step 7: Run Stage 2 and release tests**

Run: `python -m pytest 06_tests/test_logistics_zones.py 06_tests/test_zone_editing.py 06_tests/test_app_pprk_release.py 06_tests/test_pprk_sheets.py -q`

Expected: PASS, including one- and two-crane zones and the Review Focus edit-after-confirmation case.

- [ ] **Step 8: Commit**

```bash
git add 05_src/crane_plan/pprk_models.py 05_src/crane_plan/stage2_logistics.py 05_src/crane_plan/project_io.py 05_src/crane_plan/app.py 05_src/crane_plan/pprk_release_validation.py 05_src/crane_plan/pprk_sheets.py 06_tests/test_pprk_models.py 06_tests/test_app_pprk_release.py 06_tests/test_logistics_zones.py 06_tests/test_pprk_sheets.py
git commit -m "feat: persist stage2 logistics confirmation"
```

### Task 5: Русская матрица комплектности и явный выбор предварительного выпуска

**Files:**
- Create: `05_src/crane_plan/release_presentation.py`
- Modify: `05_src/crane_plan/pprk_composer.py`
- Modify: `05_src/crane_plan/pprk_release_workflow.py`
- Modify: `05_src/crane_plan/app.py`
- Test: `06_tests/test_pprk_composer.py`
- Test: `06_tests/test_app_pprk_release.py`
- Test: `06_tests/test_stage1_gui.py`

**Interfaces:**
- Consumes: `ReleaseStatus`, `CompletenessIssue`, accepted-release state, Stage 2 confirmation state.
- Produces: `release_status_label(status: ReleaseStatus) -> str`, `issue_group(issue: CompletenessIssue) -> str`, `issue_level(issue, requested_status) -> "BLOCKING" | "LATER" | "READY"`, and Russian presentation rows with optional technical details.

- [ ] **Step 1: Write failing presentation tests**

Assert exact labels: `Предварительный`, `На проверке`, `На согласовании`, `Утверждён`, `Для производства работ`, and `Актуально`. Assert the ordinary summary contains no `CURRENT`, `PRELIMINARY`, `verification.protocol`, `object_address`, `project_code`, `cranes`, or `loads`.

- [ ] **Step 2: Write the no-silent-downgrade regression**

Request `APPROVED` with missing metadata. Assert completeness, preview, and save all reject `APPROVED`, leave the combobox unchanged, and expose an explicit `Сформировать предварительный комплект` action. Assert only invoking that action changes the requested status to `PRELIMINARY`.

- [ ] **Step 3: Run the focused tests and verify failure**

Run: `python -m pytest 06_tests/test_pprk_composer.py 06_tests/test_app_pprk_release.py 06_tests/test_stage1_gui.py -q`

Expected: FAIL because raw enum values and field IDs are shown and `_effective_status()` silently lowers the effective status.

- [ ] **Step 4: Implement Russian presentation mapping**

Group rows as «Расчёт», «Грузы», «Логистика», «Реквизиты», «Согласования», «Документы», «Оформление листов». Keep internal codes in the model but expose them only through a new «Технические подробности» dialog.

- [ ] **Step 5: Make requested-status failure explicit**

Stop treating a lower `effective_status` as an implicit successful request. Preserve the requested value, block both preview and save with the same `ReleaseView.require_requested_status()` decision, and add the explicit preliminary action to the report tab.

- [ ] **Step 6: Preserve existing later-status rules**

Retain the existing `REVIEW`/`COORDINATION` field scopes and approval requirements; change only presentation, the preliminary classification, and the explicit transition behavior.

- [ ] **Step 7: Run UI and composer tests**

Run: `python -m pytest 06_tests/test_pprk_composer.py 06_tests/test_app_pprk_release.py 06_tests/test_stage1_gui.py -q`

Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add 05_src/crane_plan/release_presentation.py 05_src/crane_plan/pprk_composer.py 05_src/crane_plan/pprk_release_workflow.py 05_src/crane_plan/app.py 06_tests/test_pprk_composer.py 06_tests/test_app_pprk_release.py 06_tests/test_stage1_gui.py
git commit -m "feat: present PPRk readiness in Russian"
```

### Task 6: Чистое оформление предварительного PDF

**Files:**
- Modify: `05_src/crane_plan/pprk_text_report.py`
- Modify: `05_src/crane_plan/pprk_templates.py`
- Modify: `05_src/crane_plan/report.py`
- Modify: `05_src/crane_plan/pprk_sheets.py`
- Test: `06_tests/test_pprk_text_report.py`
- Test: `06_tests/test_pprk_templates.py`
- Test: `06_tests/test_io_pdf_report.py`
- Test: `06_tests/test_pprk_sheets.py`
- Test: `06_tests/test_full_pprk_end_to_end.py`

**Interfaces:**
- Consumes: requested/effective Russian release status and composed `PPRKBundle`.
- Produces: `_field_text(value: object) -> tuple[str, bool]` returning `("Не заполнено", True)` for empty output; `document_status_text(status: ReleaseStatus) -> str | None`; title-only preliminary watermark; compact status in non-title sheet stamps.

- [ ] **Step 1: Write failing placeholder tests**

Render the title page, approval sheet, dates, signatures, graphical stamps and tabular fields with empty values. Assert extracted text contains `Не заполнено` and placeholder drawing uses gray `#808080`, never red.

- [ ] **Step 2: Write failing watermark-scope tests**

Generate a multi-page preliminary PPRk. Assert the red `ПРЕДВАРИТЕЛЬНО — НЕ ДЛЯ ПРОИЗВОДСТВА РАБОТ` overlay exists only on physical page 1, is absent from every other page, and later statuses contain no preliminary overlay.

- [ ] **Step 3: Run the focused tests and verify failure**

Run: `python -m pytest 06_tests/test_pprk_text_report.py 06_tests/test_pprk_templates.py 06_tests/test_io_pdf_report.py -q`

Expected: FAIL because empty values use underscores/red placeholders and `_apply_document_status()` overlays every page.

- [ ] **Step 4: Implement consistent gray placeholders**

Change `_field_text`, `_draw_wrapped`, `_draw_cell_text`, `MISSING_VALUE_TEMPLATE`, title city/date drawing, approval cells and sheet/stamp fallbacks to the exact visible text `Не заполнено` with gray styling. Keep field IDs in `CompletenessIssue`/technical details instead of embedding them in visible placeholders. Use `Не применяется` only for fields explicitly marked inapplicable.

- [ ] **Step 5: Restrict the preliminary watermark to the title**

Make `prepare_release()` set the exact preliminary status text for every `PRELIMINARY` bundle, not only expert drafts. Change `_apply_document_status()` to accept a page scope or structured status and apply the red overlay only to page 1. Render a compact non-red status line in the stamp/footer of remaining generated sheets without covering geometry.

- [ ] **Step 6: Lock A1 fit behavior**

Add a regression with extreme but valid plan/section bounds asserting all calculated drawing primitives stay inside the frame/strike zone; if the readable scale floor is exceeded, assert an additional sheet or explicit Russian split warning instead of clipping.

- [ ] **Step 7: Run PDF and layout tests**

Run: `python -m pytest 06_tests/test_pprk_text_report.py 06_tests/test_pprk_templates.py 06_tests/test_io_pdf_report.py 06_tests/test_pprk_sheets.py 06_tests/test_full_pprk_end_to_end.py -q`

Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add 05_src/crane_plan/pprk_text_report.py 05_src/crane_plan/pprk_templates.py 05_src/crane_plan/report.py 05_src/crane_plan/pprk_sheets.py 06_tests/test_pprk_text_report.py 06_tests/test_pprk_templates.py 06_tests/test_io_pdf_report.py 06_tests/test_pprk_sheets.py 06_tests/test_full_pprk_end_to_end.py
git commit -m "fix: clean preliminary PPRk PDF presentation"
```

### Task 7: Отпечаток официальной редакции и совместимость старых проектов

**Files:**
- Modify: `05_src/crane_plan/pprk_models.py`
- Modify: `05_src/crane_plan/pprk_release_workflow.py`
- Modify: `05_src/crane_plan/project_io.py`
- Test: `06_tests/test_pprk_models.py`
- Test: `06_tests/test_app_pprk_release.py`
- Test: `06_tests/test_stage1_project_migration.py`

**Interfaces:**
- Consumes: release fingerprint, accepted Stage 1 SHA-256, document fields, sheet composition, current Stage 2 confirmation and approvals.
- Produces: persisted `approved_release_sha256: str`, `approved_at: str`, `approved_by: str`; `release_revision_fingerprint(project: ProjectInput, scenario: ScenarioResult, verification: ScenarioVerificationV21, index: int) -> str`; `bind_approved_revision(config: PPRKReleaseConfig, *, fingerprint: str, approved_by: str, approved_at: str) -> PPRKReleaseConfig`; `official_revision_state(config: PPRKReleaseConfig, current_sha256: str) -> "UNAPPROVED" | "CURRENT" | "STALE"`.

- [ ] **Step 1: Write failing revision-state tests**

Assert an approved fingerprint survives reopening and the status transition from `APPROVED` to `PRODUCTION` unchanged. Assert engineering changes require a new Stage 1 calculation; metadata, sheet, approval or logistics changes preserve Stage 1 but make the official revision stale and reduce the available official maturity to «На согласовании».

- [ ] **Step 2: Write legacy compatibility tests**

Load representative 3.2.x/3.3.0 payloads with unknown fields, valid protected packages, incomplete packages and old PDF paths. Assert old reports remain addressable, valid packages can produce a new preliminary release, and incomplete evidence produces a Russian recalculation requirement without synthesizing approval from the PDF.

- [ ] **Step 3: Run the focused tests and verify failure**

Run: `python -m pytest 06_tests/test_pprk_models.py 06_tests/test_stage1_project_migration.py 06_tests/test_app_pprk_release.py -q`

Expected: FAIL because approval is not bound to a persisted release revision.

- [ ] **Step 4: Implement a non-circular revision fingerprint**

Derive `release_revision_fingerprint` from the accepted calculation, document fields, sheet composition, Stage 2 confirmation, approvals and source bytes, but exclude `PPRKReleaseConfig.status`, `approved_release_sha256`, `approved_at` and `approved_by`. Keep the existing transient `release_fingerprint` for atomic preview/save change detection.

- [ ] **Step 5: Persist and validate the official revision**

Store the fingerprint only after a successful `APPROVED` publication. Require the same fingerprint before `PRODUCTION`; invalidate it according to the spec without deleting the accepted Stage 1 package.

- [ ] **Step 6: Add conservative migration behavior**

Default absent new fields safely. Normalize valid accepted 3.3.0 evidence only at the release boundary and write the migrated shape only on explicit save. Never infer approval or current routes from a legacy PDF or mutable `ScenarioResult.routes`.

- [ ] **Step 7: Run model, migration and release tests**

Run: `python -m pytest 06_tests/test_pprk_models.py 06_tests/test_stage1_project_migration.py 06_tests/test_app_pprk_release.py -q`

Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add 05_src/crane_plan/pprk_models.py 05_src/crane_plan/pprk_release_workflow.py 05_src/crane_plan/project_io.py 06_tests/test_pprk_models.py 06_tests/test_app_pprk_release.py 06_tests/test_stage1_project_migration.py
git commit -m "feat: bind official PPRk status to revision"
```

### Task 8: Сквозная регрессия пользовательского процесса

**Files:**
- Modify: `06_tests/test_full_pprk_end_to_end.py`
- Modify: `06_tests/test_v330_baseline_regression.py`
- Modify: `07_docs/USER_GUIDE.md`
- Modify: `CHANGELOG.md`

**Interfaces:**
- Consumes: all interfaces from Tasks 1–7.
- Produces: one executable regression for the accepted user flow and updated user-facing documentation.

- [ ] **Step 1: Add the complete standard-case regression**

Exercise: load plan/section → calculate one crane (and a separate two-crane fixture) → accept Stage 1 → leave metadata and logistics incomplete → preview/save preliminary PDF → move zones → confirm Stage 2 → request later statuses. Assert no manual loads are required, the accepted crane/protocol/1800 kg row are present, and preliminary output remains available until an engineering input changes.

- [ ] **Step 2: Add parity and corruption regressions**

For each state (`CURRENT`, stale engineering input, missing package, damaged protocol, stale Stage 2, missing metadata), assert completeness, preview and save return the same blocking classification and Russian recommendation.

- [ ] **Step 3: Run the end-to-end tests**

Run: `python -m pytest 06_tests/test_full_pprk_end_to_end.py 06_tests/test_v330_baseline_regression.py -q`

Expected: PASS.

- [ ] **Step 4: Update the user guide and changelog**

Document the two independent states, the explicit preliminary action, where technical details live, the Stage 2 confirmation lifecycle, the standard 1800 kg case, and the title-only preliminary watermark.

- [ ] **Step 5: Run the complete partitioned suite**

Run: `$testLogs = ".craneplan-temp/pprk-release-$(Get-Date -Format yyyyMMdd-HHmmss)"; python tools/run_partitioned_tests.py --logs $testLogs --timeout 900 --workers 3`

Expected: all partitions PASS with no unexpected skips or new warnings.

- [ ] **Step 6: Verify the portable launch smoke test**

Run: `$env:PYTHONPATH=(Resolve-Path '.\05_src').Path; python -m crane_plan.portable_smoke`

Expected: exit code 0 and a successful Stage 1 acceptance plus preliminary-release check.

- [ ] **Step 7: Check repository hygiene**

Run: `git diff --check && git status --short`

Expected: no whitespace errors; only the intended implementation/documentation changes are present.

- [ ] **Step 8: Commit**

```bash
git add 06_tests/test_full_pprk_end_to_end.py 06_tests/test_v330_baseline_regression.py 07_docs/USER_GUIDE.md CHANGELOG.md
git commit -m "test: cover preliminary PPRk release workflow"
```
