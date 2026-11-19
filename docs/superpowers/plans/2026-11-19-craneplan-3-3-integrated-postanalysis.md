# CranePlan 3.3 Integrated Post-analysis Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Выпустить CranePlan 3.3.0, в котором техническая расстановка кранов не зависит от логистики, зоны предлагаются и редактируются после расчёта, а отдельный необязательный модуль честно оценивает устойчивость готовых вариантов без изменения ядра, ранжирования и базового ППРк.

**Architecture:** Поиск и единая публичная техническая проверка этапа 1 формируют неизменяемые проверенные варианты и инженерный fingerprint. От них независимо работают два постпроцессора: логистические предложения с последующим Canvas-редактированием и анализ устойчивости на глубоких копиях через ту же техническую проверку. Логистика хранится в совместимой схеме проекта, а устойчивость — в атомарно записываемом отдельном протоколе с собственным fingerprint и необязательным листом отчёта.

**Tech Stack:** Python 3, `dataclasses`, `Enum`, Tkinter Canvas/`ThreadPoolExecutor`, существующие `crane_plan.geometry` и V3 verification engine, `pytest`, `pypdf`; без новых зависимостей.

**Spec:** `docs/superpowers/specs/2026-11-19-craneplan-3-3-integrated-postanalysis-design.md`

## Global Constraints

- Целевая версия продукта — `3.3.0`; номер меняется только после полной приёмки.
- Обычный расчёт сначала ищет один кран и только при невозможности — два.
- Въезд, разгрузка, складирование и транспортный маршрут не являются условиями допустимости этапа 1 и никогда не создают `NO_FEASIBLE`.
- Охват, масса, оснастка, вылет, высота, `Q(R)`, площадка, здание, запретные зоны и взаимная безопасность двух кранов остаются обязательными.
- Обычный расчёт и анализ устойчивости используют одну публичную техническую проверку этапа 1; анализ не вызывает оптимизатор и не вызывает полную логистическую проверку напрямую.
- Паспортные модель, длина стрелы, конфигурация и `Q(R)` не возмущаются модулем устойчивости.
- Значения возможных изменений не являются нормативными defaults: активный параметр требует положительную величину, единицу, вид источника и пояснение/ссылку.
- Смещение оси проверяется по восьми направлениям `0°, 45°, …, 315°` и имеет уровень `SCENARIO_EVALUATED`; двухкрановый анализ первой версии всегда сценарный.
- Гарантированный уровень разрешён только для полного консервативного покрытия монотонного интервала.
- Результат предела хранит `last_pass_alpha`, `first_fail_alpha`, точность и число проверок; при отсутствии отказа показывается `ρ ≥ alpha_max`.
- Немонотонная последовательность не получает численный запас и возвращает `INDETERMINATE`.
- Анализ сравнивает все показанные проверенные варианты, но дополнительный лист ППРк использует только принятый вариант.
- Ошибка или отмена дополнительного анализа не удаляет обычные варианты и не блокирует базовый ППРк.
- Логистические зоны не входят в fingerprint технической устойчивости; их редактирование делает устаревшим только этап 2.
- Схема `project.json` повышается с `5` до `6` только для канонических логистических зон; протокол устойчивости не добавляется в проект.
- Протокол устойчивости сохраняется только в `reports/stability_analysis.json` атомарной заменой и принимается после проверки всех контрольных сумм.
- В пользовательском интерфейсе не используется слово «робастность».
- Исследовательский пакетный режим и код для фиксированного количества объектов в ядро CranePlan 3.3.0 не входят.

## Review Focus

1. Заведомо плохая разгрузка/маршрут не изменяют ни вариант этапа 1, ни его технический запас устойчивости — регрессия в Tasks 2, 3 и 7.
2. Протокол с прежним проектом, каталогом, вариантом или версией алгоритма после повторного открытия признаётся устаревшим и не попадает в ППРк — тест в Task 8.
3. Последовательность `PASS → FAIL → PASS` возвращает `INDETERMINATE` без `joint_alpha` и без ложной категории запаса — тест в Task 7.
4. Отмена, исключение или авария записи не оставляют частичный JSON, не меняют проект и не удаляют результаты других вариантов — тесты в Tasks 7, 8 и 11.
5. Два крана при дискретных направлениях всегда получают `SCENARIO_EVALUATED`, сохраняют назначения операций и указывают критический кран — тест в Task 7.

---

## File Structure

- `05_src/crane_plan/stage1_verification.py` — единая публичная граница обязательной технической проверки и классификация отложенных кодов этапа 2.
- `05_src/crane_plan/logistics_zones.py` — канонические зоны, миграция старых полей и подписи назначений.
- `05_src/crane_plan/zone_postprocessor.py` — детерминированные предложения зон для готового варианта.
- `05_src/crane_plan/zone_editing.py` — чистая геометрия переноса, изменения размера и валидации.
- `05_src/crane_plan/stability/domain.py` — неизменяемые настройки, статусы, интервальные результаты и источники.
- `05_src/crane_plan/stability/perturbations.py` — глубокие копии и неблагоприятные преобразования без изменения каталога.
- `05_src/crane_plan/stability/service.py` — кэшируемый интервальный поиск, проверка монотонности, отмена и изоляция вариантов.
- `05_src/crane_plan/stability/serialization.py` — детерминированный атомарный JSON, hashes и проверка актуальности.
- `05_src/crane_plan/app.py` — два независимых UI-потока: зоны и анализ устойчивости.
- Существующие `stage1_*`, `calculation_package.py`, `recalculation.py`, `report.py` и `pprk_*` остаются точками интеграции, но не поглощают чистую логику новых модулей.

### Task 1: Lock the 3.2.14 baseline and optional-feature boundary

**Files:**
- Create: `06_tests/test_v330_baseline_regression.py`
- Create: `06_tests/fixtures/v330_baseline/README.md`
- Modify: `CHANGELOG.md`

**Interfaces:**
- Consumes: существующие deterministic fixtures, `run_stage1`, `generate_report`, load/save project.
- Produces: регрессионные проверки, с которыми сравниваются все последующие задачи.

- [ ] **Step 1: Add passing characterization tests before product changes**

  Создать тесты `test_stage1_baseline_snapshot_without_postprocessors`, `test_base_report_page_count_without_optional_stability_sheet` и `test_schema5_project_round_trip_before_v330`. Зафиксировать hand-derived status, candidate count, crane/config IDs, coordinates rounded to existing protocol precision, page count and absence of `stability_analysis` in project JSON.

- [ ] **Step 2: Run the baseline tests**

  Run: `python -m pytest 06_tests/test_v330_baseline_regression.py -q`

  Expected: PASS on unmodified 3.2.14 behavior; record the canonical assertions in the fixture README.

- [ ] **Step 3: Document the optional boundary**

  Add an unreleased CHANGELOG entry: zones and stability are post-calculation, disabled features cannot alter normal variants, independent verification or base PPRk.

- [ ] **Step 4: Commit**

  ```bash
  git add 06_tests/test_v330_baseline_regression.py 06_tests/fixtures/v330_baseline/README.md CHANGELOG.md
  git commit -m "test: lock CranePlan 3.2.14 post-analysis baseline"
  ```

### Task 2: Shared Stage 1 fingerprint and public technical verifier

**Files:**
- Create: `05_src/crane_plan/stage1_verification.py`
- Modify: `05_src/crane_plan/calculation_package.py`
- Modify: `05_src/crane_plan/recalculation.py`
- Modify: `05_src/crane_plan/stage1_workflow.py`
- Create: `06_tests/test_stage1_verification_boundary.py`
- Modify: `06_tests/test_calculation_package.py`
- Modify: `06_tests/test_recalculation.py`

**Interfaces:**
- Consumes: `ProjectInput`, `ScenarioResult`, `CatalogBundle`, existing `verify_candidate`, `VerificationCheck`, `classify_stage1_readiness`.
- Produces: `Stage1TechnicalVerification`; `verify_stage1_candidate(project: ProjectInput, scenario: ScenarioResult, catalog: CatalogBundle) -> Stage1TechnicalVerification`; `canonical_stage1_input_snapshot(project: ProjectInput, settings: CalculationSettings, catalog_digest: str) -> dict[str, object]`; `stage1_engineering_sha256(project: ProjectInput, catalog_digest: str = "") -> str`.

- [ ] **Step 1: Write failing verifier-boundary tests**

  Проверить одинаковые `technical_feasible`, обязательные checks и fingerprint для одного варианта при пустой, корректной и заведомо недопустимой разгрузке/маршруте. Проверить, что обязательный провал `Q(R)`, высоты или tower envelope остаётся провалом.

- [ ] **Step 2: Write failing snapshot partition tests**

  Изменение площадки, здания, груза, высоты, настроек или каталога меняет snapshot/hash. Изменение entrance, unloading/storage, route confirmation, PPRk details и stability result не меняет его.

- [ ] **Step 3: Run tests and verify RED**

  Run: `python -m pytest 06_tests/test_stage1_verification_boundary.py 06_tests/test_recalculation.py -q`

  Expected: FAIL because the public verifier and logistics-neutral snapshot do not exist.

- [ ] **Step 4: Implement the technical-verification adapter**

  Перенести private logic из `stage1_workflow._verification_checks` в `stage1_verification.py`. `Stage1TechnicalVerification` — frozen dataclass с полями `raw_verification`, `checks: tuple[VerificationCheck, ...]`, `technical_feasible: bool`, `deferred_codes: tuple[str, ...]`, `messages: tuple[str, ...]`. Только коды, зарегистрированные существующим `is_deferred_stage1_check`, могут переводиться в условные этапа 2; неизвестный failed code остаётся обязательным.

- [ ] **Step 5: Implement the canonical Stage 1 snapshot**

  Исключить logistics/documentary fields before canonicalization and validation; keep source PDF hashes, calibration, site/building/restricted geometry, vertical inputs, active loads/work points, crane settings and catalog digest. Перевести package acceptance/currentness and `engineering_input_sha256` на этот контракт.

- [ ] **Step 6: Replace private verification calls**

  `run_stage1`, preview, acceptance and reopened accepted package call `verify_stage1_candidate`; remove the duplicate private classification path.

- [ ] **Step 7: Run boundary and existing Stage 1 tests**

  Run: `python -m pytest 06_tests/test_stage1_verification_boundary.py 06_tests/test_calculation_package.py 06_tests/test_recalculation.py 06_tests/test_stage1_workflow.py -q`

  Expected: PASS.

- [ ] **Step 8: Commit**

  ```bash
  git add 05_src/crane_plan/stage1_verification.py 05_src/crane_plan/calculation_package.py 05_src/crane_plan/recalculation.py 05_src/crane_plan/stage1_workflow.py 06_tests/test_stage1_verification_boundary.py 06_tests/test_calculation_package.py 06_tests/test_recalculation.py
  git commit -m "refactor: define technical Stage 1 verification boundary"
  ```

### Task 3: Decouple crane search from entrance and logistics

**Files:**
- Modify: `05_src/crane_plan/stage1_validation.py`
- Modify: `05_src/crane_plan/stage1_search.py`
- Modify: `05_src/crane_plan/optimizer.py`
- Modify: `05_src/crane_plan/engine/verification.py`
- Modify: `06_tests/test_stage1_validation.py`
- Modify: `06_tests/test_stage1_search.py`
- Modify: `06_tests/test_minimal_stage1.py`
- Modify: `06_tests/test_stage1_passport_ties.py`
- Modify: `06_tests/test_stage1_real_joint.py`

**Interfaces:**
- Consumes: Task 2 technical-verification boundary; current search/ranking contracts.
- Produces: unchanged public search signatures with the invariant that logistics never enters candidate generation, rejection or ranking.

- [ ] **Step 1: Write failing one-crane invariance test**

  `test_standard_area_candidates_are_identical_for_empty_invalid_and_valid_logistics` compares status, crane/config IDs, coordinates and jib lengths for three copies of one engineering project.

- [ ] **Step 2: Write failing explicit-load and two-crane regressions**

  Explicit work points retain operation assignments without unloading source. A known two-crane fixture retains lower/upper crane, vertical separation, tower envelopes, overlap, priority and schedule.

- [ ] **Step 3: Run tests and verify RED**

  Run: `python -m pytest 06_tests/test_stage1_validation.py 06_tests/test_stage1_search.py 06_tests/test_minimal_stage1.py 06_tests/test_stage1_passport_ties.py 06_tests/test_stage1_real_joint.py -q`

  Expected: the logistics invariance tests FAIL under the linked proposal search.

- [ ] **Step 4: Remove logistics requirements from Stage 1 validation**

  Entrance/unloading/storage are neither errors nor Stage 1 warnings. Retain validation of engineering polygons, calibration, loads, heights, restricted-zone confirmation and catalog data.

- [ ] **Step 5: Make search placement-only**

  Remove `resolve_unloading_sources` and proposal loops from `search_candidates`. Search one crane first; invoke two-crane search only when no release-ready one-crane candidate exists. Explicit-operation source routes remain deferred.

- [ ] **Step 6: Preserve mandatory pair safety**

  Do not defer tower/jib/load mutual checks. Only absent logistics evidence may be marked Stage 2; unknown or genuine collision codes stay rejecting.

- [ ] **Step 7: Run Stage 1 suite**

  Run: `python -m pytest 06_tests/test_stage1_validation.py 06_tests/test_stage1_search.py 06_tests/test_minimal_stage1.py 06_tests/test_stage1_passport_ties.py 06_tests/test_stage1_real_joint.py 06_tests/test_engine_verification.py -q`

  Expected: PASS.

- [ ] **Step 8: Commit**

  ```bash
  git add 05_src/crane_plan/stage1_validation.py 05_src/crane_plan/stage1_search.py 05_src/crane_plan/optimizer.py 05_src/crane_plan/engine/verification.py 06_tests/test_stage1_validation.py 06_tests/test_stage1_search.py 06_tests/test_minimal_stage1.py 06_tests/test_stage1_passport_ties.py 06_tests/test_stage1_real_joint.py
  git commit -m "fix: isolate crane placement from site logistics"
  ```

### Task 4: Canonical logistics zones and schema-6 migration

**Files:**
- Modify: `05_src/crane_plan/models.py`
- Create: `05_src/crane_plan/logistics_zones.py`
- Modify: `05_src/crane_plan/project_io.py`
- Create: `06_tests/test_logistics_zones.py`
- Modify: `06_tests/test_stage1_project_migration.py`

**Interfaces:**
- Produces: `LogisticsZoneKind(UNLOADING, STORAGE)`, `LogisticsZoneOrigin(GENERATED, USER_ADJUSTED, MANUAL, LEGACY)`, `LogisticsZoneState(PREVIEW, VALID, WARNING)`, `LogisticsZone`; `canonicalize_legacy_logistics(site: SiteInput) -> list[LogisticsZone]`; `sync_legacy_logistics(site: SiteInput) -> None`; `zone_assignment_label(zone: LogisticsZone) -> str`.

- [ ] **Step 1: Write failing model and schema-5 migration tests**

  Load one manual unloading and two storage polygons from schema 5; assert three `LEGACY` zones, unchanged coordinates, unique stable IDs, `schema_version == 6` on save and identical second load.

- [ ] **Step 2: Run tests and verify RED**

  Run: `python -m pytest 06_tests/test_logistics_zones.py 06_tests/test_stage1_project_migration.py -q`

  Expected: FAIL because canonical zones and schema 6 do not exist.

- [ ] **Step 3: Implement serializable zone contracts**

  `LogisticsZone` fields: `id`, `kind`, `polygon`, `assigned_crane_slots`, `stage1_variant_id`, `origin`, `profile_id`, `vehicle_polygon`, `orientation_deg`, `state`, `warnings`, `algorithm_version="LOGISTICS-POST-1.0"`. Add `SiteInput.logistics_zones` and `ScenarioResult.suggested_logistics_zones`.

- [ ] **Step 4: Implement migration and legacy projection**

  Migrate only when canonical list is absent; continue writing compatibility `unloading_zone` and `storage_zones` until every report consumer uses canonical zones.

- [ ] **Step 5: Run persistence tests**

  Run: `python -m pytest 06_tests/test_logistics_zones.py 06_tests/test_stage1_project_migration.py 06_tests/test_io_pdf_report.py -q`

  Expected: PASS.

- [ ] **Step 6: Commit**

  ```bash
  git add 05_src/crane_plan/models.py 05_src/crane_plan/logistics_zones.py 05_src/crane_plan/project_io.py 06_tests/test_logistics_zones.py 06_tests/test_stage1_project_migration.py
  git commit -m "feat: add canonical logistics zones"
  ```

### Task 5: Deterministic zone suggestions and variant lifecycle

**Files:**
- Create: `05_src/crane_plan/zone_postprocessor.py`
- Modify: `05_src/crane_plan/stage1_workflow.py`
- Modify: `05_src/crane_plan/app.py`
- Create: `06_tests/test_zone_postprocessor.py`
- Modify: `06_tests/test_stage1_workflow.py`
- Modify: `06_tests/test_stage1_gui.py`

**Interfaces:**
- Consumes: Task 4 zones and Task 3 verified placements.
- Produces: `LogisticsSuggestionSettings`; `suggest_logistics_zones(project: ProjectInput, variant_id: str, scenario: ScenarioResult, settings: LogisticsSuggestionSettings = DEFAULT_LOGISTICS_SETTINGS) -> tuple[LogisticsZone, ...]`; app acceptance persists only the selected candidate's suggestions.

- [ ] **Step 1: Write failing one-crane and deterministic tests**

  Assert unloading+storage are inside site, outside building/restrictions/tower envelope, within assigned radius, stable across repeated calls and tagged `[1]`, `GENERATED`, `PREVIEW`.

- [ ] **Step 2: Write failing two-crane common/fallback tests**

  Common fit returns `[1, 2]`; no common fit returns separate `[1]` and `[2]` without changing `ScenarioResult.status`, placements or joint plan.

- [ ] **Step 3: Write failing preview/acceptance tests**

  Switching variants replaces temporary suggestions and does not mutate project. Acceptance copies only selected suggestions, assigns stable IDs and `VALID`, then syncs legacy fields.

- [ ] **Step 4: Run tests and verify RED**

  Run: `python -m pytest 06_tests/test_zone_postprocessor.py 06_tests/test_stage1_workflow.py 06_tests/test_stage1_gui.py -q`

  Expected: FAIL because postprocessor and lifecycle are absent.

- [ ] **Step 5: Implement deterministic enumeration**

  Profiles: unloading `(22,7,A20)`, `(19,7,A16)`, `(14,6,RIGID)`; storage `(12,6)`, `(8,6)`; edge-aligned candidates, `2.0 m` sampling, `2.0 m` building offset. Rank by served building part, optional entrance distance, then stable ID.

- [ ] **Step 6: Attach suggestions after ranking, outside fingerprints**

  Use `dataclasses.replace`/deepcopy so candidate fingerprint and release status do not include suggestions. Absence of any suggested zone is a Stage 2 message only.

- [ ] **Step 7: Persist only on acceptance**

  Acceptance stores the selected set without modifying the accepted calculation package or Stage 1 hash.

- [ ] **Step 8: Run tests and commit**

  Run: `python -m pytest 06_tests/test_zone_postprocessor.py 06_tests/test_stage1_workflow.py 06_tests/test_stage1_gui.py -q`

  Expected: PASS.

  ```bash
  git add 05_src/crane_plan/zone_postprocessor.py 05_src/crane_plan/stage1_workflow.py 05_src/crane_plan/app.py 06_tests/test_zone_postprocessor.py 06_tests/test_stage1_workflow.py 06_tests/test_stage1_gui.py
  git commit -m "feat: propose logistics after crane placement"
  ```

### Task 6: Stability domain and immutable perturbations

**Files:**
- Create: `05_src/crane_plan/stability/__init__.py`
- Create: `05_src/crane_plan/stability/domain.py`
- Create: `05_src/crane_plan/stability/perturbations.py`
- Create: `06_tests/test_stability_domain.py`
- Create: `06_tests/test_stability_perturbations.py`

**Interfaces:**
- Produces: `StabilityParameter`, `StabilitySourceKind`, `GuaranteeLevel`, `AnalysisStatus`, `StabilityTolerance`, `StabilitySettings`, `StabilityLimit`, `VariantStabilityResult`, `PerturbedCase`; `build_perturbed_cases(project, scenario, tolerances, alpha) -> tuple[PerturbedCase, ...]`.

- [ ] **Step 1: Write failing domain tests**

  Active tolerance requires finite positive value, unit, source kind and note; duplicate parameters fail; `alpha_tolerance > 0`, `alpha_max > alpha_tolerance`, `max_iterations >= 1`; canonical serialization order is stable.

- [ ] **Step 2: Write failing immutability and direction tests**

  Assert original project/scenario/catalog snapshots stay byte-identical. Mass/rigging only increase; site erodes; building/restricted zones expand; height reserve decreases; scale uses calibration origin; axis cases use exactly eight direction IDs; Q(R), crane/config/jib are unchanged.

- [ ] **Step 3: Run tests and verify RED**

  Run: `python -m pytest 06_tests/test_stability_domain.py 06_tests/test_stability_perturbations.py -q`

  Expected: FAIL because `crane_plan.stability` does not exist.

- [ ] **Step 4: Implement immutable domain**

  Parameters: `AXIS_POSITION`, `LOAD_MASS`, `RIGGING_MASS`, `PLAN_SCALE`, `VERTICAL_INPUTS`, `SITE_BOUNDARY`, `BUILDING_CONTOUR`, `RESTRICTED_ZONES`, `PAIR_RELATIVE_POSITION`, `PAIR_VERTICAL_SEPARATION`. Source kinds: `PROJECT_DOCUMENT`, `MEASUREMENT`, `CALIBRATION`, `EXPERT_JUDGMENT`, `OTHER`. Statuses: `COMPLETE`, `BLOCKED`, `INDETERMINATE`, `CANCELLED`, `ERROR`. Guarantees: `CONSERVATIVE_INTERVAL`, `SCENARIO_EVALUATED`, `NOT_AVAILABLE`.

  Frozen dataclasses and exact fields:

  - `StabilityTolerance(parameter, value, unit, source_kind, source_note, enabled=True)`;
  - `StabilitySettings(tolerances, alpha_max=2.0, alpha_tolerance=0.01, max_iterations=24, axis_direction_count=8)`;
  - `StabilityLimit(parameter, last_pass_alpha, first_fail_alpha, accuracy_alpha, absolute_last_pass, absolute_first_fail, unit, lower_bound_only, critical_code, critical_operation_id, critical_crane_id, measured_value, limit_value, evaluation_count)`;
  - `VariantStabilityResult(variant_id, status, guarantee_level, joint_limit, individual_limits, messages, input_sha256, result_sha256, algorithm_version="STABILITY-1.0")`;
  - `PerturbedCase(project, scenario, parameter, alpha, direction_id, guarantee_level, issue_code=None)`.

- [ ] **Step 5: Implement pure perturbation builders**

  Use deep copies and existing geometry offset functions. `PerturbedCase` includes `direction_id`, guarantee level and any transformation issue. Degenerate/ambiguous geometry returns an issue for service classification, never a silently repaired polygon.

- [ ] **Step 6: Run tests and commit**

  Run: `python -m pytest 06_tests/test_stability_domain.py 06_tests/test_stability_perturbations.py -q`

  Expected: PASS.

  ```bash
  git add 05_src/crane_plan/stability 06_tests/test_stability_domain.py 06_tests/test_stability_perturbations.py
  git commit -m "feat: define immutable stability perturbations"
  ```

### Task 7: Stability interval service using only the Stage 1 verifier

**Files:**
- Create: `05_src/crane_plan/stability/service.py`
- Create: `06_tests/test_stability_service.py`
- Create: `06_tests/test_stability_two_cranes.py`
- Modify: `06_tests/test_stage1_verification_boundary.py`

**Interfaces:**
- Consumes: Task 2 `verify_stage1_candidate`, Task 6 domain/perturbations.
- Produces: `StabilityEvaluation`; `find_stability_limit(evaluate: Callable[[float], StabilityEvaluation], parameter: StabilityParameter, settings: StabilitySettings) -> StabilityLimit`; `analyse_variant_stability(project, scenario, catalog, settings, *, variant_id, cancelled=None, progress=None) -> VariantStabilityResult`; `analyse_variants_stability(project, variants, catalog, settings, *, cancelled=None, progress=None) -> tuple[VariantStabilityResult, ...]`.

- [ ] **Step 1: Write failing scalar interval tests**

  Pure `find_stability_limit` evaluations pin nominal invalid→`BLOCKED`, last pass/first fail interval, equality handling, critical code/operation/crane, lower bound `ρ ≥ alpha_max`, and joint alpha as non-compensatory minimum. Integration cases then exercise the real Task 2 verifier.

- [ ] **Step 2: Write failing non-monotone and error-isolation tests**

  `PASS→FAIL→PASS` yields `INDETERMINATE` and no numeric category. An exception for variant 2 yields `ERROR` only for variant 2 while variants 1/3 remain complete and base objects unchanged.

- [ ] **Step 3: Write failing logistics-independence and two-crane tests**

  Empty/bad/valid logistics produce identical limits. Directional single/two-crane cases are `SCENARIO_EVALUATED`; operation ownership is unchanged; pair result names critical crane and retains joint plan.

- [ ] **Step 4: Write failing cancellation/cache tests**

  Cancellation is observed between verifier calls and returns `CANCELLED`; duplicate canonical perturbed cases call the verifier once per hash.

- [ ] **Step 5: Run tests and verify RED**

  Run: `python -m pytest 06_tests/test_stability_service.py 06_tests/test_stability_two_cranes.py 06_tests/test_stage1_verification_boundary.py -q`

  Expected: FAIL because service functions do not exist.

- [ ] **Step 6: Implement bracket/bisection and monotonicity audit**

  Evaluate nominal first, bracket in `[0, alpha_max]`, bisect until `alpha_tolerance` or `max_iterations`, retain ordered evaluated points and detect any later pass after fail. Never invoke optimizer or mutate candidate.

- [ ] **Step 7: Implement batch isolation, cache and progress**

  Cache by canonical perturbed input hash. Catch exceptions per variant. Progress event fields: `variant_id`, `parameter`, `completed_checks`, `total_estimate`, `message`.

- [ ] **Step 8: Run stability and engine suites**

  Run: `python -m pytest 06_tests/test_stability_service.py 06_tests/test_stability_two_cranes.py 06_tests/test_stage1_verification_boundary.py 06_tests/test_engine_verification.py -q`

  Expected: PASS.

- [ ] **Step 9: Commit**

  ```bash
  git add 05_src/crane_plan/stability/service.py 06_tests/test_stability_service.py 06_tests/test_stability_two_cranes.py 06_tests/test_stage1_verification_boundary.py
  git commit -m "feat: calculate technical stability intervals"
  ```

### Task 8: Atomic stability protocol and freshness validation

**Files:**
- Create: `05_src/crane_plan/stability/serialization.py`
- Create: `06_tests/test_stability_serialization.py`
- Modify: `05_src/crane_plan/project_io.py`
- Modify: `05_src/crane_plan/recalculation.py`

**Interfaces:**
- Produces: `ProtocolFreshness(CURRENT, STALE, CORRUPT)`; `StabilityProtocolMetadata(stage1_sha256, catalog_digest, variant_fingerprints, algorithm_version, created_at)`; `StabilityProtocol(metadata, settings, results, input_sha256, result_sha256)`; `write_stability_protocol(path, settings, results, metadata) -> Path`; `read_stability_protocol(path) -> StabilityProtocol`; `validate_stability_protocol(protocol, *, stage1_sha256, catalog_digest, variant_fingerprints, algorithm_version) -> ProtocolFreshness`.

- [ ] **Step 1: Write failing deterministic round-trip tests**

  Assert UTF-8, stable keys/order, no NaN/Infinity, input/result SHA-256, caller-supplied UTC timestamp/version and no stability fields in `project.json`.

- [ ] **Step 2: Write failing stale/corrupt protocol tests**

  Change engineering hash, catalog digest, one variant fingerprint and algorithm version separately; each returns `STALE`. Invalid JSON/hash returns `CORRUPT`. Neither may be selected for report.

- [ ] **Step 3: Write failing atomic-write test**

  Inject failure before replace and assert previous valid file remains byte-identical and no temporary file is advertised as result.

- [ ] **Step 4: Run tests and verify RED**

  Run: `python -m pytest 06_tests/test_stability_serialization.py 06_tests/test_recalculation.py -q`

  Expected: FAIL because protocol functions do not exist.

- [ ] **Step 5: Implement canonical serialization and atomic replace**

  Write sibling temp file, flush/close, read and validate it, then `os.replace`. Remove temp on exception. Reader never mutates or auto-upgrades project.

- [ ] **Step 6: Integrate freshness without Stage 1 invalidation**

  Engineering change marks protocol stale; logistics-only change does not. Project loading may discover `reports/stability_analysis.json` but stores result only in app/runtime state.

- [ ] **Step 7: Run tests and commit**

  Run: `python -m pytest 06_tests/test_stability_serialization.py 06_tests/test_recalculation.py 06_tests/test_stage1_project_migration.py -q`

  Expected: PASS.

  ```bash
  git add 05_src/crane_plan/stability/serialization.py 05_src/crane_plan/project_io.py 05_src/crane_plan/recalculation.py 06_tests/test_stability_serialization.py
  git commit -m "feat: persist stability protocol atomically"
  ```

### Task 9: Pure zone-editing geometry and validation

**Files:**
- Create: `05_src/crane_plan/zone_editing.py`
- Create: `06_tests/test_zone_editing.py`
- Modify: `06_tests/test_zone_editor.py`

**Interfaces:**
- Produces: `ZoneEditFrame`, `ZoneEditValidation`; `editing_frame(zone)`, `translate_polygon(polygon, delta)`, `resize_zone_from_corner(zone, corner_index, target)`, `validate_zone_edit(project, zone, polygon, scenario)`.

- [ ] **Step 1: Write failing translation/resize tests**

  Translation preserves every edge vector. Rectangle keeps opposite corner and orientation. Legacy arbitrary storage polygon keeps vertex count and scales in its oriented frame.

- [ ] **Step 2: Write failing hard-error/warning tests**

  Hard: outside site, building/restricted/tower intersection, degenerate/self-intersection, unloading below vehicle size. Warning: outside assigned radius, logistics overlap, route missing. Codes are stable and disjoint.

- [ ] **Step 3: Run tests and verify RED**

  Run: `python -m pytest 06_tests/test_zone_editing.py -q`

  Expected: FAIL because pure editing module is absent.

- [ ] **Step 4: Implement transforms and validators**

  Work entirely in metres. No Canvas state or project mutation. Generated zone resize retains profile/orientation/assignment and recomputes vehicle/corridor geometry; invalid vehicle fit is hard error.

- [ ] **Step 5: Run geometry tests and commit**

  Run: `python -m pytest 06_tests/test_zone_editing.py 06_tests/test_zone_editor.py 06_tests/test_geometry_catalog_optimizer.py -q`

  Expected: PASS.

  ```bash
  git add 05_src/crane_plan/zone_editing.py 06_tests/test_zone_editing.py 06_tests/test_zone_editor.py
  git commit -m "feat: add logistics zone editing geometry"
  ```

### Task 10: Canvas preview and mouse editing of accepted zones

**Files:**
- Modify: `05_src/crane_plan/app.py`
- Modify: `05_src/crane_plan/sozr_canvas.py`
- Modify: `06_tests/test_app_engine_integration.py`
- Modify: `06_tests/test_sozr_canvas.py`
- Modify: `06_tests/test_section_viewport.py`

**Interfaces:**
- Consumes: Tasks 5 and 9.
- Produces: mode `zone_edit`; `_draw_logistics_zone(zone, *, preview, selected)`, `_hit_test_logistics_zone(canvas_point)`; existing plan press/drag/release dispatches to editing while mode active.

- [ ] **Step 1: Write failing preview and handle tests**

  Temporary suggestions show `предложение`, zone ID and `К1/К2/К1/К2`; selected accepted zone has one circular center and four square 8–10 px handles independent of zoom.

- [ ] **Step 2: Write failing drag/revert/cancel tests**

  Center moves; corner resizes; valid release stores; hard-invalid drag is red and reverts; warning is amber and stores; `Esc`/mode change restores original.

- [ ] **Step 3: Write failing redraw/hit-test regression**

  Zoom/crop/tab redraw preserves selected ID and handles. Overlap selects nearest boundary, then topmost/stable ID deterministically.

- [ ] **Step 4: Run tests and verify RED**

  Run: `python -m pytest 06_tests/test_app_engine_integration.py 06_tests/test_sozr_canvas.py 06_tests/test_section_viewport.py -q`

  Expected: FAIL because zone-edit Canvas state is absent.

- [ ] **Step 5: Implement UI state and event routing**

  Add `Переместить / изменить зоны`, selected ID, handle, original/preview geometry. Disable ordinary point input in mode. Release calls logistics-only invalidation, never `_reset_calculation_results`.

- [ ] **Step 6: Run Canvas tests and commit**

  Run: `python -m pytest 06_tests/test_app_engine_integration.py 06_tests/test_sozr_canvas.py 06_tests/test_section_viewport.py 06_tests/test_app_clipboard.py -q`

  Expected: PASS.

  ```bash
  git add 05_src/crane_plan/app.py 05_src/crane_plan/sozr_canvas.py 06_tests/test_app_engine_integration.py 06_tests/test_sozr_canvas.py 06_tests/test_section_viewport.py
  git commit -m "feat: edit logistics zones on the plan"
  ```

### Task 11: Optional stability UI, progress, cancellation, and categories

**Files:**
- Modify: `05_src/crane_plan/app.py`
- Create: `06_tests/test_app_stability.py`
- Modify: `06_tests/test_stage1_gui.py`

**Interfaces:**
- Consumes: Tasks 6–8 service/protocol and current verified `CalculationRun` variants.
- Produces: button `ОЦЕНИТЬ ЗАПАС УСТОЙЧИВОСТИ`, settings dialog, one background worker, result table and runtime protocol state.

- [ ] **Step 1: Write failing availability/source tests**

  Button disabled before current verified variants; missing value/unit/source/note blocks only analysis; opening dialog leaves project snapshot unchanged.

- [ ] **Step 2: Write failing worker isolation tests**

  Worker progress is marshalled through `after`; cancel event stops between checks; exception leaves base variants/accepted package intact; error in one variant still displays others.

- [ ] **Step 3: Write failing category/freshness tests**

  `BLOCKED`, `INDETERMINATE`, `ρ<1`, `1≤ρ<alpha_max`, and censored `ρ≥alpha_max` display the five approved Russian labels and numbers/intervals. Engineering edit clears runtime result; zone edit does not.

- [ ] **Step 4: Run tests and verify RED**

  Run: `python -m pytest 06_tests/test_app_stability.py 06_tests/test_stage1_gui.py -q`

  Expected: FAIL because stability UI is absent.

- [ ] **Step 5: Implement dialog and single-worker orchestration**

  Reuse the existing Stage 1 worker pattern with a separate revision/cancellation event. Never update Tk from worker thread. Reject stale completion by comparing Stage 1 hash, catalog digest and variant fingerprints.

- [ ] **Step 6: Implement table and protocol publishing**

  Show every verified variant, parameter limits, joint interval, critical operation/crane/code, guarantee level, algorithm version and messages. Write protocol only after all non-cancelled results are assembled and validated.

- [ ] **Step 7: Run UI tests and commit**

  Run: `python -m pytest 06_tests/test_app_stability.py 06_tests/test_stage1_gui.py 06_tests/test_recalculation.py -q`

  Expected: PASS.

  ```bash
  git add 05_src/crane_plan/app.py 06_tests/test_app_stability.py 06_tests/test_stage1_gui.py
  git commit -m "feat: add optional stability analysis UI"
  ```

### Task 12: Reports, optional stability sheet, and Stage 2 release gate

**Files:**
- Modify: `05_src/crane_plan/stage1_report.py`
- Modify: `05_src/crane_plan/report.py`
- Modify: `05_src/crane_plan/pprk_context.py`
- Modify: `05_src/crane_plan/pprk_sheets.py`
- Modify: `05_src/crane_plan/pprk_release_validation.py`
- Modify: `05_src/crane_plan/pprk_release_workflow.py`
- Modify: `06_tests/test_stage1_report.py`
- Create: `06_tests/test_report_stability.py`
- Modify: `06_tests/test_pprk_context.py`
- Modify: `06_tests/test_pprk_sheets.py`
- Modify: `06_tests/test_app_pprk_release.py`
- Modify: `06_tests/test_full_pprk_end_to_end.py`

**Interfaces:**
- Consumes: canonical zones, current validated stability protocol and accepted variant ID.
- Produces: Stage 1 narrative/preview, accepted zone drawings, optional stability sheet and Stage 2-only logistics blockers.

- [ ] **Step 1: Write failing Stage 1/logistics report tests**

  Assert text that zones did not participate in selection, provisional zone labels, accepted zone assignments and unchanged two-crane joint-work table.

- [ ] **Step 2: Write failing optional stability-sheet tests**

  Default/no/stale/corrupt protocol leaves base PDF page count and engineering text unchanged. Selecting current accepted result adds exactly one sheet; scenario result title says `Сценарная оценка устойчивости`; conservative may say `Область гарантированной допустимости`; interval, critical evidence, sources, version and limitations are present.

- [ ] **Step 3: Write failing release-gate separation tests**

  Missing/invalid/unconfirmed logistics block final PPRk but not Stage 1 or stability. Stability `BLOCKED/ERROR/INDETERMINATE` never blocks base release and never prints a false reserve.

- [ ] **Step 4: Run tests and verify RED**

  Run: `python -m pytest 06_tests/test_stage1_report.py 06_tests/test_report_stability.py 06_tests/test_pprk_context.py 06_tests/test_pprk_sheets.py 06_tests/test_app_pprk_release.py 06_tests/test_full_pprk_end_to_end.py -q`

  Expected: FAIL on new report behavior.

- [ ] **Step 5: Update report/context consumers**

  Use candidate suggestions for Stage 1 preview and canonical accepted zones for PPRk. Add keyword-only optional stability protocol defaulting to `None`; include sheet only when explicitly selected and freshness is current.

- [ ] **Step 6: Apply Stage 2-only logistics validation**

  Require accepted valid unloading/storage and resolved warnings only for full PPRk. Do not couple this validation to technical verifier or stability service.

- [ ] **Step 7: Run report/end-to-end tests and commit**

  Run: `python -m pytest 06_tests/test_stage1_report.py 06_tests/test_report_stability.py 06_tests/test_pprk_context.py 06_tests/test_pprk_sheets.py 06_tests/test_app_pprk_release.py 06_tests/test_full_pprk_end_to_end.py -q`

  Expected: PASS.

  ```bash
  git add 05_src/crane_plan/stage1_report.py 05_src/crane_plan/report.py 05_src/crane_plan/pprk_context.py 05_src/crane_plan/pprk_sheets.py 05_src/crane_plan/pprk_release_validation.py 05_src/crane_plan/pprk_release_workflow.py 06_tests/test_stage1_report.py 06_tests/test_report_stability.py 06_tests/test_pprk_context.py 06_tests/test_pprk_sheets.py 06_tests/test_app_pprk_release.py 06_tests/test_full_pprk_end_to_end.py
  git commit -m "feat: publish optional post-analysis sheets"
  ```

### Task 13: Documentation, full regression, and CranePlan 3.3.0 release

**Files:**
- Create: `07_docs/STABILITY_ANALYSIS.md`
- Modify: `07_docs/USER_GUIDE.md`
- Modify: `README.md`
- Modify: `CHANGELOG.md`
- Modify: `VERSION`
- Modify: `05_src/crane_plan/__init__.py`
- Modify: `06_tests/test_version_consistency.py`
- Modify: `06_tests/test_launcher_cli.py`
- Modify: `06_tests/test_runtime_paths.py`
- Modify: `06_tests/test_release_builder.py`

**Interfaces:**
- Consumes: completed Tasks 1–12.
- Produces: version `3.3.0`, complete user documentation, full verification evidence and portable package.

- [ ] **Step 1: Document the user workflow and limitations**

  Explain in Russian: zones after calculation, common/separate zones, mouse handles, sourced tolerances, guarantee vs scenario, interval/lower-bound results, no automatic reranking, no replacement for foundation/tie-in/PPRk design, cancellation and protocol location.

- [ ] **Step 2: Run all focused feature tests**

  Run: `python -m pytest 06_tests/test_stage1_verification_boundary.py 06_tests/test_stage1_search.py 06_tests/test_logistics_zones.py 06_tests/test_zone_postprocessor.py 06_tests/test_zone_editing.py 06_tests/test_stability_domain.py 06_tests/test_stability_perturbations.py 06_tests/test_stability_service.py 06_tests/test_stability_two_cranes.py 06_tests/test_stability_serialization.py 06_tests/test_app_stability.py 06_tests/test_report_stability.py 06_tests/test_full_pprk_end_to_end.py -q`

  Expected: PASS.

- [ ] **Step 3: Run the repository's complete partitioned suite**

  Use the current documented partition runner or equivalent isolated GUI/non-GUI commands. Save commands, pass counts, skips and environment failures; no focused subset may substitute for this gate.

- [ ] **Step 4: Compare the locked baseline with features disabled**

  Re-run Task 1 fixture and compare candidates, independent statuses and base report page/text hashes against the recorded 3.2.14 expectations. Expected: no engineering difference.

- [ ] **Step 5: Perform manual acceptance scenarios**

  Verify one-crane and two-crane calculation without zones; common and separate zone proposals; zone drag/resize/revert; stability complete/blocked/indeterminate/cancelled; reopen current/stale protocol; optional-sheet preview.

- [ ] **Step 6: Bump all version surfaces to 3.3.0**

  Only after Steps 2–5 pass, update `VERSION`, package/window version and release notes.

- [ ] **Step 7: Build and smoke-test portable release**

  Use the existing release builder; launch portable smoke mode, open a schema-5 project, calculate, accept, edit a zone, run/cancel stability, reopen, and render base plus optional preview.

- [ ] **Step 8: Run release tests**

  Run: `python -m pytest 06_tests/test_version_consistency.py 06_tests/test_launcher_cli.py 06_tests/test_runtime_paths.py 06_tests/test_release_builder.py -q`

  Expected: PASS.

- [ ] **Step 9: Commit release metadata**

  ```bash
  git add 07_docs/STABILITY_ANALYSIS.md 07_docs/USER_GUIDE.md README.md CHANGELOG.md VERSION 05_src/crane_plan/__init__.py 06_tests/test_version_consistency.py 06_tests/test_launcher_cli.py 06_tests/test_runtime_paths.py 06_tests/test_release_builder.py
  git commit -m "chore: release CranePlan 3.3.0"
  ```

## Final Acceptance Checklist

- [ ] Base calculation and PPRk match the locked 3.2.14 behavior when optional features are unused.
- [ ] One/two-crane Stage 1 works without entrance, unloading or storage.
- [ ] Logistics cannot change candidate generation, technical verification, ranking or stability reserve.
- [ ] Mandatory one/two-crane safety checks remain rejecting and visible.
- [ ] Suggested zones are deterministic, accepted explicitly and editable by center/corners.
- [ ] Zone hard errors revert; Stage 2 warnings do not invalidate Stage 1.
- [ ] Stability uses sourced tolerances, deep copies and the shared technical verifier only.
- [ ] Q(R), crane model, jib and accepted coordinates never change during analysis.
- [ ] Limits are intervals/lower bounds; non-monotone results have no fabricated number.
- [ ] Two-crane/directional results are explicitly scenario-evaluated.
- [ ] Cancellation/error/stale protocol cannot remove variants or corrupt project/report state.
- [ ] Stability JSON is deterministic, atomic and independent of project schema.
- [ ] Base report remains optional-feature-free; selected current result adds one honest sheet.
- [ ] В ядро и пользовательский интерфейс не добавлены посторонние пакетные сценарии.
- [ ] Full suite, baseline comparison, manual acceptance, independent review and portable smoke pass before release.
