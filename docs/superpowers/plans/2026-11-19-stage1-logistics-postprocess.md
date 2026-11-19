# Post-calculation Logistics Zones Implementation Plan

> **SUPERSEDED:** This plan is replaced by `docs/superpowers/plans/2026-11-19-craneplan-3-3-integrated-postanalysis.md`. Do not execute it independently.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Подбирать один или два крана независимо от въезда и логистических зон, затем предлагать, закреплять и редактировать мышью зоны разгрузки и складирования без автоматического пересчёта принятой расстановки.

**Architecture:** Этап 1 получает отдельный канонический снимок инженерных исходных данных и больше не материализует разгрузочные предложения внутри поиска. После ранжирования отдельный детерминированный `zone_postprocessor` создаёт временные предложения для каждого варианта; при принятии они переходят в каноническую модель `LogisticsZone`, а чистый модуль `zone_editing` обслуживает перенос, изменение размера и проверку. Этап 2 и выпуск ППРк используют закреплённые зоны и собственный статус актуальности.

**Tech Stack:** Python 3, `dataclasses`, Tkinter Canvas, существующая геометрия `crane_plan.geometry`, `pytest`, `pypdf`, текущий portable build.

**Spec:** `docs/superpowers/specs/2026-11-19-zone-drag-resize-design.md`

## Global Constraints

- Этап 1 сохраняет обязательными охват здания/операций, грузоподъёмность, высоту, допустимое положение башни, паспортные параметры, запретные зоны и взаимную безопасность двух кранов.
- Въезд, разгрузка, складирование и маршруты не являются обязательными данными этапа 1 и никогда не могут быть причиной `NO_FEASIBLE`.
- Стандартный расчётный случай остаётся `1600 + 200 кг`; явные особые грузы и точки подачи продолжают проверяться по вылету, высоте и грузовой характеристике.
- Для разгрузки используются редактируемые профили `22 × 7 м`, `19 × 7 м`, `14 × 6 м`; для предварительного складирования — `12 × 6 м` и `8 × 6 м`.
- Для двух кранов сначала предлагается общая зона, иначе отдельная зона каждому крану; отсутствие общей зоны не отклоняет вариант.
- Передача подвешенного груза между кранами не создаётся.
- Ручки Canvas имеют постоянный экранный размер `8–10 px`; перемещение и изменение размера фиксируются только при отпускании мыши.
- Поворот зоны мышью не добавляется; угол разгрузочной зоны остаётся в числовом редакторе.
- Жёстко недопустимое перетаскивание отменяется; предупреждение второго этапа сохраняет геометрию, но блокирует окончательный ППРк до исправления или допустимого инженерного подтверждения.
- Изменение логистики не перемещает краны, не аннулирует принятый этап 1 и не запускает подбор автоматически; оно делает устаревшим только этап 2.
- Схема проекта повышается с `5` до `6`, при этом проекты схем `1…5` продолжают загружаться без потери старых зон.
- Новые зависимости не добавляются; детерминированность обеспечивается сортировкой равных кандидатов по стабильному идентификатору.

## Review Focus

1. Проект схемы 5 с ручными `unloading_zone` и `storage_zones` загружается в схему 6 без потери геометрии и сохраняется повторно — тест в Task 1.
2. Пустая, заведомо недопустимая и корректная логистика дают одинаковый набор вариантов этапа 1 — тест в Task 2.
3. Для двух кранов отсутствие общей зоны создаёт две отдельные зоны, не меняя статус допустимого варианта — тест в Task 3.
4. Перенос закреплённой зоны после принятия варианта сохраняет `accepted_stage1_sha256` и размещения кранов, но делает комплект ППРк устаревшим — тест в Task 4.
5. После масштабирования/обрезки плана выбранная зона и её ручки восстанавливаются, а при наложении зон выбирается верхняя/ближайшая зона детерминированно — тест в Task 6.

---

## File Structure

- `05_src/crane_plan/logistics_zones.py` — каноническая миграция, синхронизация старых полей и подписи назначений зон.
- `05_src/crane_plan/zone_postprocessor.py` — детерминированные предложения разгрузки/складирования для готовых размещений кранов.
- `05_src/crane_plan/zone_editing.py` — чистая геометрия выбора, переноса, изменения размера и классификации ошибок/предупреждений.
- `05_src/crane_plan/models.py` — сериализуемые типы `LogisticsZone` и поля проекта/результата расчёта.
- `05_src/crane_plan/stage1_search.py`, `stage1_validation.py`, `stage1_workflow.py`, `calculation_package.py` — независимый этап 1, предложения вариантов и отдельная актуальность инженерного снимка.
- `05_src/crane_plan/app.py` — временный просмотр, принятие зон и Canvas-редактор.
- `05_src/crane_plan/stage1_report.py`, `report.py`, `pprk_context.py`, `pprk_sheets.py`, `pprk_release_validation.py`, `pprk_release_workflow.py` — отображение назначений и блокировка только этапа 2.
- `06_tests/test_logistics_zones.py`, `test_zone_postprocessor.py`, `test_zone_editing.py` — новые модульные тесты; существующие тесты этапа 1, GUI и ППРк получают регрессии интеграции.

### Task 1: Canonical logistics-zone model and schema-6 migration

**Files:**
- Modify: `05_src/crane_plan/models.py`
- Create: `05_src/crane_plan/logistics_zones.py`
- Modify: `05_src/crane_plan/project_io.py`
- Create: `06_tests/test_logistics_zones.py`
- Modify: `06_tests/test_stage1_project_migration.py`
- Modify: `06_tests/test_version_consistency.py`

**Interfaces:**
- Consumes: существующие `Point`, `SiteInput`, `ScenarioResult`, `UnloadingZoneProposal`.
- Produces: `LogisticsZoneKind`, `LogisticsZoneOrigin`, `LogisticsZoneState`, `LogisticsZone`; `canonicalize_legacy_logistics(site: SiteInput) -> list[LogisticsZone]`; `sync_legacy_logistics(site: SiteInput) -> None`; `zone_assignment_label(zone: LogisticsZone) -> str`.

- [ ] **Step 1: Write failing model and round-trip tests**

  В `test_logistics_zones.py` зафиксировать: `UNLOADING`/`STORAGE`, источники `GENERATED`/`USER_ADJUSTED`/`MANUAL`/`LEGACY`, состояния `PREVIEW`/`VALID`/`WARNING`, преобразование назначений `[1] -> "К1"`, `[1, 2] -> "К1/К2"`, уникальные непустые ID и нормализацию точек в tuple.

- [ ] **Step 2: Write the schema-5 migration regression**

  В `test_stage1_project_migration.py::test_schema5_manual_logistics_migrates_without_geometry_loss` загрузить fixture с одним `unloading_zone` и двумя `storage_zones`; проверить три `site.logistics_zones`, источник `LEGACY`, сохранение координат, запись `schema_version == 6` и повторную загрузку с той же геометрией.

- [ ] **Step 3: Run focused tests and verify failure**

  Run: `python -m pytest 06_tests/test_logistics_zones.py 06_tests/test_stage1_project_migration.py::test_schema5_manual_logistics_migrates_without_geometry_loss -q`

  Expected: FAIL because the canonical zone types and schema 6 do not exist.

- [ ] **Step 4: Add serializable model types**

  В `models.py` определить:

  - `LogisticsZoneKind(str, Enum)`: `UNLOADING`, `STORAGE`;
  - `LogisticsZoneOrigin(str, Enum)`: `GENERATED`, `USER_ADJUSTED`, `MANUAL`, `LEGACY`;
  - `LogisticsZoneState(str, Enum)`: `PREVIEW`, `VALID`, `WARNING`;
  - `LogisticsZone(id: str, kind: LogisticsZoneKind, polygon: list[Point], assigned_crane_slots: list[int], stage1_variant_id: str, origin: LogisticsZoneOrigin, profile_id: str = "", vehicle_polygon: list[Point] = [], orientation_deg: float = 0.0, state: LogisticsZoneState = VALID, warnings: list[str] = [], algorithm_version: str = "LOGISTICS-POST-1.0")`;
  - `SiteInput.logistics_zones: list[LogisticsZone]`;
  - `ScenarioResult.suggested_logistics_zones: list[LogisticsZone]`.

- [ ] **Step 5: Implement compatibility helpers**

  В `logistics_zones.py` реализовать точные публичные функции из Interfaces. `canonicalize_legacy_logistics` создаёт `LEGACY`-зоны только если канонический список пуст; `sync_legacy_logistics` проецирует первую разгрузку и все склады обратно в старые поля, пока старые отчётные потребители не переведены.

- [ ] **Step 6: Bump project schema to 6 and preserve readers 1…5**

  В `project_io.py` добавить сериализацию новых enum/dataclass полей, миграцию старых полей при чтении и проверку уникальности ID. Не удалять `unloading_zone`, `storage_zones`, `unloading_proposals` и `unloading_selection` из формата в этой версии.

- [ ] **Step 7: Run focused persistence tests**

  Run: `python -m pytest 06_tests/test_logistics_zones.py 06_tests/test_stage1_project_migration.py 06_tests/test_version_consistency.py -q`

  Expected: PASS.

- [ ] **Step 8: Commit**

  ```bash
  git add 05_src/crane_plan/models.py 05_src/crane_plan/logistics_zones.py 05_src/crane_plan/project_io.py 06_tests/test_logistics_zones.py 06_tests/test_stage1_project_migration.py 06_tests/test_version_consistency.py
  git commit -m "feat: add canonical logistics zone model"
  ```

### Task 2: Remove logistics and entrance from Stage 1 feasibility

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
- Consumes: существующие `search_candidates(project, catalog, settings)` и `validate_stage1_inputs(project, catalog)`.
- Produces: прежние сигнатуры, но с инвариантом: поиск расстановки не читает `entrances`, `unloading_zone`, `storage_zones`, `unloading_proposals`, `unloading_selection` или `logistics_zones` как ограничения допустимости.

- [ ] **Step 1: Write the Stage 1 invariance tests**

  Добавить `test_standard_area_candidates_are_identical_for_empty_invalid_and_valid_logistics`: построить один инженерный проект в трёх вариантах логистики, сравнить `(status, crane_id, x, y, jib_length_m)` всех ранжируемых кандидатов и убедиться, что ни один вариант не имеет причины `SITE_ENTRANCE_MISSING`, `DISCONNECTED_FROM_UNLOADING` или `SEARCH_GEOMETRY` из-за зоны.

- [ ] **Step 2: Add explicit-load and two-crane regressions**

  Зафиксировать, что явные точки подачи сохраняют назначения операций и паспортную проверку без источника разгрузки; существующий двухкрановый кейс по-прежнему формирует `joint_plan`, нижний/верхний кран, вертикальное разделение, общую зону и расписание.

- [ ] **Step 3: Run the focused tests and verify failure**

  Run: `python -m pytest 06_tests/test_stage1_validation.py 06_tests/test_stage1_search.py 06_tests/test_minimal_stage1.py 06_tests/test_stage1_passport_ties.py 06_tests/test_stage1_real_joint.py -q`

  Expected: at least the empty/invalid-logistics invariance test FAILS under the current linked unloading search.

- [ ] **Step 4: Make Stage 1 validation logistics-neutral**

  Удалить блокирующую ошибку отсутствующего въезда и любые обязательные проверки разгрузки/склада из `validate_stage1_inputs`. Оставить проверку самих инженерных входов и геометрии запретных зон.

- [ ] **Step 5: Replace linked unloading search with placement-only search**

  В `search_candidates` не вызывать `resolve_unloading_sources` и не перебирать предложения. Для стандартного площадного случая запускать `_search_fixed_unloading` с безусловно отложенной логистикой: сначала один кран, и только при отсутствии допустимого однокранового решения — два. Для явных операций сохранить цели подачи, массу, высоту и назначение, но не требовать source zone или маршрут этапа 2.

- [ ] **Step 6: Preserve mutual two-crane verification**

  В `optimizer.py` и `engine/verification.py` не отключать tower envelope, lower/upper selection, jib–tower, jib–jib, load–jib при существующем маршруте, overlap, priority и schedule. Изменить только то условие, которое превращает отсутствие логистического маршрута в отклонение этапа 1.

- [ ] **Step 7: Run Stage 1 regressions**

  Run: `python -m pytest 06_tests/test_stage1_validation.py 06_tests/test_stage1_search.py 06_tests/test_minimal_stage1.py 06_tests/test_stage1_passport_ties.py 06_tests/test_stage1_real_joint.py 06_tests/test_engine_verification.py -q`

  Expected: PASS; пустая/плохая/корректная логистика дают одинаковые варианты, двухкрановые проверки остаются активны.

- [ ] **Step 8: Commit**

  ```bash
  git add 05_src/crane_plan/stage1_validation.py 05_src/crane_plan/stage1_search.py 05_src/crane_plan/optimizer.py 05_src/crane_plan/engine/verification.py 06_tests/test_stage1_validation.py 06_tests/test_stage1_search.py 06_tests/test_minimal_stage1.py 06_tests/test_stage1_passport_ties.py 06_tests/test_stage1_real_joint.py
  git commit -m "fix: decouple crane search from logistics zones"
  ```

### Task 3: Deterministic postprocessor for unloading and storage suggestions

**Files:**
- Create: `05_src/crane_plan/zone_postprocessor.py`
- Create: `06_tests/test_zone_postprocessor.py`
- Modify: `06_tests/test_unloading_zones.py`

**Interfaces:**
- Consumes: `ProjectInput`, `ScenarioResult.placements`, `Placement`, `LogisticsZone` from Task 1 and existing polygon/distance helpers.
- Produces: `LogisticsSuggestionSettings`; `suggest_logistics_zones(project: ProjectInput, variant_id: str, scenario: ScenarioResult, settings: LogisticsSuggestionSettings = DEFAULT_LOGISTICS_SETTINGS) -> tuple[LogisticsZone, ...]`.

- [ ] **Step 1: Write one-crane suggestion tests**

  Проверить, что результат содержит `UNLOADING` и `STORAGE`, назначение `[1]`, `stage1_variant_id`, `GENERATED`, версию `LOGISTICS-POST-1.0`; каждая зона целиком внутри площадки, вне здания/ограничений/защитного габарита башни и всеми вершинами в радиусе стрелы.

- [ ] **Step 2: Write two-crane preference and fallback tests**

  Два fixture: в первом общая область даёт зоны с `[1, 2]`; во втором общей области нет, но для каждого крана есть локальная область — результат содержит отдельные `[1]` и `[2]`, не изменяет `scenario.status`, `placements` и `joint_plan`.

- [ ] **Step 3: Write determinism and no-fit tests**

  Два одинаковых вызова должны вернуть одинаковые ID/геометрию/порядок. Если ни один прямоугольник не помещается, вернуть пустой tuple или частичный набор с предупреждением уровня этапа 2, не мутируя и не отклоняя `ScenarioResult`.

- [ ] **Step 4: Run tests and verify failure**

  Run: `python -m pytest 06_tests/test_zone_postprocessor.py -q`

  Expected: FAIL because `zone_postprocessor` does not exist.

- [ ] **Step 5: Implement settings and candidate enumeration**

  `LogisticsSuggestionSettings` фиксирует профили разгрузки `((22.0, 7.0, "A20"), (19.0, 7.0, "A16"), (14.0, 6.0, "RIGID"))`, склады `((12.0, 6.0), (8.0, 6.0))`, шаг `2.0 м`, отступ от здания `2.0 м` и версию алгоритма. Генерировать прямоугольники вдоль рёбер здания в обе стороны, фильтровать жёсткие пересечения, ранжировать по близости к обслуживаемому участку, затем по въезду только при его наличии, затем по стабильному ID.

- [ ] **Step 6: Implement one/two-crane zone allocation**

  Для одного крана выбрать разгрузку и непересекающийся соседний склад. Для двух сначала искать кандидата, все вершины которого доступны обоим; если его нет — независимо искать для каждого слота. Назначения операций брать из `operation_assignment_slots`, стандартные участки — из `Placement.assigned_contour_indices`; передачу груза между кранами не создавать.

- [ ] **Step 7: Run module tests**

  Run: `python -m pytest 06_tests/test_zone_postprocessor.py 06_tests/test_unloading_zones.py -q`

  Expected: PASS.

- [ ] **Step 8: Commit**

  ```bash
  git add 05_src/crane_plan/zone_postprocessor.py 06_tests/test_zone_postprocessor.py 06_tests/test_unloading_zones.py
  git commit -m "feat: suggest logistics zones after crane placement"
  ```

### Task 4: Variant preview, acceptance, and separate freshness domains

**Files:**
- Modify: `05_src/crane_plan/stage1_workflow.py`
- Modify: `05_src/crane_plan/calculation_package.py`
- Modify: `05_src/crane_plan/recalculation.py`
- Modify: `05_src/crane_plan/app.py`
- Modify: `06_tests/test_stage1_workflow.py`
- Modify: `06_tests/test_stage1_gui.py`
- Modify: `06_tests/test_app_engine_integration.py`
- Modify: `06_tests/test_recalculation.py`

**Interfaces:**
- Consumes: `suggest_logistics_zones`, `ScenarioResult.suggested_logistics_zones`, `sync_legacy_logistics`.
- Produces: `canonical_stage1_input_snapshot(project: ProjectInput, settings: CalculationSettings, catalog_digest: str) -> dict[str, object]`; `stage1_engineering_sha256(project: ProjectInput) -> str`; app method `_mark_logistics_changed() -> None`.

- [ ] **Step 1: Write variant-lifecycle tests**

  Проверить: каждый ранжированный вариант получает собственные временные предложения; переключение combo меняет только отображаемый набор; `SiteInput.logistics_zones` до принятия пуст; принятие копирует только предложения выбранного варианта, переводит их из `PREVIEW` в `VALID` и синхронизирует legacy-поля.

- [ ] **Step 2: Write separate-freshness regression**

  Принять вариант, сохранить `accepted_stage1_sha256` и сериализованные placements, изменить координаты закреплённой зоны и вызвать `_mark_logistics_changed`; проверить неизменность hash/placements/accepted package и статус устаревшего этапа 2. Затем изменить границу площадки и проверить, что этап 1 действительно аннулирован.

- [ ] **Step 3: Run tests and verify failure**

  Run: `python -m pytest 06_tests/test_stage1_workflow.py 06_tests/test_stage1_gui.py 06_tests/test_app_engine_integration.py 06_tests/test_recalculation.py -q`

  Expected: FAIL because suggestions are not attached and current snapshots include logistics.

- [ ] **Step 4: Define the Stage 1 canonical snapshot**

  В `calculation_package.py` создать `canonical_stage1_input_snapshot` на базе текущего snapshot, но исключить `entrances`, `unloading_zone`, `storage_zones`, `unloading_proposals`, `unloading_selection`, `logistics_zones`, маршрутные подтверждения и данные выпуска этапа 2. Перевести `stage1_workflow` и принятие пакета на этот снимок; каталог и все инженерные поля оставить в hash.

- [ ] **Step 5: Attach suggestions after ranking**

  В `run_stage1_calculation` после независимой проверки и ранжирования вызвать постпроцессор для каждого допущенного кандидата и записать результат только в `candidate.suggested_logistics_zones`. Предложения не включать в fingerprint самого варианта и не позволять их отсутствию менять его статус.

- [ ] **Step 6: Persist suggestions only on acceptance**

  В `_accept_stage1_variant` после успешного `accept_stage1_variant` сделать глубокую копию предложений выбранного candidate в `project.site.logistics_zones`, дать стабильные ID, состояние `VALID`, вызвать `sync_legacy_logistics` и сохранить проект. Не менять placements или принятый Stage 1 package.

- [ ] **Step 7: Add logistics-only invalidation**

  `_mark_logistics_changed` очищает/помечает устаревшими preview и артефакты ППРк, обновляет release gate, но не вызывает `_reset_calculation_results`, не очищает `stage1_run`, `accepted_stage1_sha256`, variant/placements и не запускает расчёт. Инженерные изменения продолжают использовать `_mark_calculation_changed`.

- [ ] **Step 8: Run lifecycle tests**

  Run: `python -m pytest 06_tests/test_stage1_workflow.py 06_tests/test_stage1_gui.py 06_tests/test_app_engine_integration.py 06_tests/test_recalculation.py 06_tests/test_calculation_package.py -q`

  Expected: PASS.

- [ ] **Step 9: Commit**

  ```bash
  git add 05_src/crane_plan/stage1_workflow.py 05_src/crane_plan/calculation_package.py 05_src/crane_plan/recalculation.py 05_src/crane_plan/app.py 06_tests/test_stage1_workflow.py 06_tests/test_stage1_gui.py 06_tests/test_app_engine_integration.py 06_tests/test_recalculation.py
  git commit -m "feat: separate arrangement and logistics state"
  ```

### Task 5: Pure geometry engine for zone selection, move, resize, and validation

**Files:**
- Create: `05_src/crane_plan/zone_editing.py`
- Create: `06_tests/test_zone_editing.py`
- Modify: `06_tests/test_zone_editor.py`

**Interfaces:**
- Consumes: `Point`, `ProjectInput`, `ScenarioResult`, `LogisticsZone` and existing polygon predicates.
- Produces: `ZoneEditFrame(center: Point, corners: tuple[Point, Point, Point, Point], orientation_deg: float)`; `ZoneEditValidation(hard_errors: tuple[str, ...], warnings: tuple[str, ...])`; `editing_frame(zone: LogisticsZone) -> ZoneEditFrame`; `translate_polygon(polygon: list[Point], delta: Point) -> list[Point]`; `resize_zone_from_corner(zone: LogisticsZone, corner_index: int, target: Point) -> list[Point]`; `validate_zone_edit(project: ProjectInput, zone: LogisticsZone, polygon: list[Point], scenario: ScenarioResult) -> ZoneEditValidation`.

- [ ] **Step 1: Write movement and rectangular resize tests**

  Проверить одинаковый вектор всех точек при переносе; для прямоугольника противоположный угол остаётся неподвижным, ориентация сохраняется, длина/ширина меняются независимо.

- [ ] **Step 2: Write arbitrary storage-polygon test**

  Для legacy-многоугольника проверить перенос без изменения формы и масштабирование всех вершин в ориентированной bounding frame без преобразования в четырёхугольник.

- [ ] **Step 3: Write validation classification tests**

  Hard errors: outside site, building/restricted/danger/tower-envelope intersection, degenerate/self-intersection, unloading smaller than vehicle. Warnings: outside assigned jib radius, overlap with another logistics zone, missing/unconfirmed route. Проверить, что один и тот же результат не попадает одновременно в обе категории.

- [ ] **Step 4: Run tests and verify failure**

  Run: `python -m pytest 06_tests/test_zone_editing.py -q`

  Expected: FAIL because `zone_editing` does not exist.

- [ ] **Step 5: Implement frame and transformation functions**

  Все вычисления выполнять в метрах. `resize_zone_from_corner` для generated unloading/storage сохраняет прямоугольность и `orientation_deg`; для произвольного legacy storage пропорционально масштабирует исходные вершины относительно неподвижного противоположного угла.

- [ ] **Step 6: Implement hard-error and warning validators**

  Использовать принятые placements из `ScenarioResult` для радиуса и защитного габарита. Минимальный размер разгрузки вычислять из `vehicle_polygon`/профиля. Возвращать стабильные машинные коды, пригодные для UI и release gate, без мутации проекта.

- [ ] **Step 7: Run geometry tests**

  Run: `python -m pytest 06_tests/test_zone_editing.py 06_tests/test_zone_editor.py 06_tests/test_geometry_catalog_optimizer.py -q`

  Expected: PASS.

- [ ] **Step 8: Commit**

  ```bash
  git add 05_src/crane_plan/zone_editing.py 06_tests/test_zone_editing.py 06_tests/test_zone_editor.py
  git commit -m "feat: add logistics zone editing geometry"
  ```

### Task 6: Canvas preview and direct mouse editing

**Files:**
- Modify: `05_src/crane_plan/app.py`
- Modify: `05_src/crane_plan/sozr_canvas.py`
- Modify: `06_tests/test_app_engine_integration.py`
- Modify: `06_tests/test_sozr_canvas.py`
- Modify: `06_tests/test_section_viewport.py`

**Interfaces:**
- Consumes: Task 4 candidate suggestions and persistence; Task 5 frame/transform/validation API.
- Produces: app mode `zone_edit`; `_draw_logistics_zone(zone, *, preview: bool, selected: bool) -> None`; `_hit_test_logistics_zone(canvas_point: Point) -> tuple[str | None, str | int | None]`; existing `_on_plan_press`, `_on_plan_drag`, `_on_plan_release` route events to the zone editor while this mode is active.

- [ ] **Step 1: Write temporary-preview Canvas tests**

  Выбор рассчитанного варианта рисует полупрозрачные зоны с тегами `предложение`, номером и `К1`/`К2`/`К1/К2`; смена варианта удаляет старые preview items, но оставляет рабочие области, СОЗР и крановую графику.

- [ ] **Step 2: Write hit-test and handle tests**

  Проверить центральную круглую и четыре квадратные ручки размером 8–10 px независимо от zoom; click по зоне выбирает её, click по пустоте снимает выбор, наложенные зоны выбираются по ближайшему контуру и затем стабильному ID.

- [ ] **Step 3: Write drag/resize/revert/cancel tests**

  Центр переносит, угол изменяет размер, valid release сохраняет и вызывает `_mark_logistics_changed`; hard-invalid drag красный и release восстанавливает исходную геометрию; warning drag янтарный и сохраняется; `Esc`/смена режима отменяет незавершённую операцию.

- [ ] **Step 4: Write zoom/crop redraw regression**

  Выбрать зону, изменить zoom, выполнить crop/redraw, проверить тот же selected ID, корректное преобразование координат и восстановленные экранные ручки постоянного размера.

- [ ] **Step 5: Run tests and verify failure**

  Run: `python -m pytest 06_tests/test_app_engine_integration.py 06_tests/test_sozr_canvas.py 06_tests/test_section_viewport.py -q`

  Expected: FAIL because `zone_edit` mode and handles are absent.

- [ ] **Step 6: Add preview and editing state**

  В `app.py` добавить кнопку `Переместить / изменить зоны`, `mode == "zone_edit"`, selected zone ID, active handle, original polygon и drag preview. В `_on_release_variant_selected` больше не возвращаться до визуализации кандидата: рисовать placements/СОЗР и его временные suggestions.

- [ ] **Step 7: Integrate pointer handlers**

  В press выполнять hit test, в drag строить временную геометрию и цвет по `ZoneEditValidation`, в release либо откатывать hard error, либо сохранять polygon/origin `USER_ADJUSTED`/state/warnings и вызывать `_mark_logistics_changed`. В этом режиме не добавлять точки обычной разметки.

- [ ] **Step 8: Restore editing state on redraw**

  `_redraw_loaded_markup`, zoom, fit, crop и переключение вкладок должны повторно рисовать канонические зоны, подписи и ручки выбранной зоны. Экранный размер ручек задавать Canvas-пикселями, а не метрами.

- [ ] **Step 9: Run Canvas regressions**

  Run: `python -m pytest 06_tests/test_app_engine_integration.py 06_tests/test_sozr_canvas.py 06_tests/test_section_viewport.py 06_tests/test_app_clipboard.py -q`

  Expected: PASS.

- [ ] **Step 10: Commit**

  ```bash
  git add 05_src/crane_plan/app.py 05_src/crane_plan/sozr_canvas.py 06_tests/test_app_engine_integration.py 06_tests/test_sozr_canvas.py 06_tests/test_section_viewport.py
  git commit -m "feat: edit logistics zones on plan canvas"
  ```

### Task 7: Stage 1 preview, PPRk sheets, and release gating

**Files:**
- Modify: `05_src/crane_plan/stage1_report.py`
- Modify: `05_src/crane_plan/report.py`
- Modify: `05_src/crane_plan/pprk_context.py`
- Modify: `05_src/crane_plan/pprk_sheets.py`
- Modify: `05_src/crane_plan/pprk_release_validation.py`
- Modify: `05_src/crane_plan/pprk_release_workflow.py`
- Modify: `06_tests/test_stage1_report.py`
- Modify: `06_tests/test_pprk_context.py`
- Modify: `06_tests/test_pprk_sheets.py`
- Modify: `06_tests/test_app_pprk_release.py`
- Modify: `06_tests/test_full_pprk_end_to_end.py`

**Interfaces:**
- Consumes: candidate `suggested_logistics_zones`, accepted `site.logistics_zones`, `zone_assignment_label`, logistics warning codes, accepted two-crane `joint_plan`.
- Produces: Stage 1 sheets with provisional zone graphics and statement that zones did not participate in crane selection; Stage 2 sheets with accepted zones and crane bindings; release blockers for missing/invalid/unconfirmed logistics only at PPRk stage.

- [ ] **Step 1: Write Stage 1 report tests**

  Проверить текст `Зоны разгрузки и складирования не участвовали в подборе кранов`, полупрозрачные/штриховые предложения и подписи назначения. Для двух кранов сохранить таблицу расстояния осей, высотного разделения, общей зоны, приоритета и запрета двух одновременных грузов.

- [ ] **Step 2: Write Stage 2 and release-gate tests**

  Accepted valid zones должны войти в context/sheets. Missing zone, hard-invalid state или неподтверждённое предупреждение блокируют final release, но не Stage 1 preview/acceptance. Исправление либо предусмотренное подтверждение снимает только Stage 2 blocker.

- [ ] **Step 3: Run tests and verify failure**

  Run: `python -m pytest 06_tests/test_stage1_report.py 06_tests/test_pprk_context.py 06_tests/test_pprk_sheets.py 06_tests/test_app_pprk_release.py 06_tests/test_full_pprk_end_to_end.py -q`

  Expected: FAIL because report consumers still use only legacy zone fields and do not distinguish stages.

- [ ] **Step 4: Update Stage 1 drawing and narrative**

  Читать suggestions из выбранного candidate, рисовать их как предложения, не включать их в инженерные выводы допустимости. Сохранять существующую графику placements, рабочих радиусов, СОЗР и совместной работы.

- [ ] **Step 5: Update PPRk context and sheets**

  Перевести принятые графические/табличные данные на `site.logistics_zones`; отображать тип, ID, размер, `К1`/`К2`/`К1/К2`, origin и предупреждения. Compatibility fields использовать только для старых загруженных проектов после Task 1 migration.

- [ ] **Step 6: Apply Stage 2-only release validation**

  Release validation требует минимум одну допустимую разгрузочную и складскую зону для обслуживаемых кранов, отсутствие hard errors и разрешение warnings. Эти проверки не должны вызываться из Stage 1 search/acceptance.

- [ ] **Step 7: Run report and end-to-end tests**

  Run: `python -m pytest 06_tests/test_stage1_report.py 06_tests/test_pprk_context.py 06_tests/test_pprk_sheets.py 06_tests/test_app_pprk_release.py 06_tests/test_full_pprk_end_to_end.py -q`

  Expected: PASS.

- [ ] **Step 8: Commit**

  ```bash
  git add 05_src/crane_plan/stage1_report.py 05_src/crane_plan/report.py 05_src/crane_plan/pprk_context.py 05_src/crane_plan/pprk_sheets.py 05_src/crane_plan/pprk_release_validation.py 05_src/crane_plan/pprk_release_workflow.py 06_tests/test_stage1_report.py 06_tests/test_pprk_context.py 06_tests/test_pprk_sheets.py 06_tests/test_app_pprk_release.py 06_tests/test_full_pprk_end_to_end.py
  git commit -m "feat: publish post-calculation logistics zones"
  ```

### Task 8: Version 3.2.15, full regression, and portable verification

**Files:**
- Modify: `VERSION`
- Modify: `05_src/crane_plan/__init__.py`
- Modify: `CHANGELOG.md`
- Modify: `07_docs/USER_GUIDE.md`
- Modify: `06_tests/test_version_consistency.py`
- Modify: `06_tests/test_launcher_cli.py`
- Modify: `06_tests/test_runtime_paths.py`
- Modify: `06_tests/test_release_builder.py`

**Interfaces:**
- Consumes: completed Tasks 1–7.
- Produces: consistent version `3.2.15`, user instructions for post-calculation zones, verified source and portable launch.

- [ ] **Step 1: Add version/documentation assertions**

  Проверить согласованность `VERSION`, package version and window title at `3.2.15`; user guide must mention that Stage 1 ignores logistics, proposals appear after calculation, and editing happens with center/corner handles.

- [ ] **Step 2: Run focused complete feature suite**

  Run: `python -m pytest 06_tests/test_logistics_zones.py 06_tests/test_zone_postprocessor.py 06_tests/test_zone_editing.py 06_tests/test_stage1_validation.py 06_tests/test_stage1_search.py 06_tests/test_stage1_workflow.py 06_tests/test_stage1_gui.py 06_tests/test_stage1_report.py 06_tests/test_app_engine_integration.py 06_tests/test_app_pprk_release.py 06_tests/test_full_pprk_end_to_end.py -q`

  Expected: PASS.

- [ ] **Step 3: Run the full test suite in documented segments**

  Run the repository's normal segmented pytest commands so Tk/Tcl GUI tests remain isolated from non-GUI tests; record every command, pass/fail count and any environment-only skip. Do not treat a partial focused run as final verification.

- [ ] **Step 4: Bump release metadata and document behavior**

  Set all product version surfaces to `3.2.15`; add CHANGELOG and USER_GUIDE sections covering independent Stage 1, common/separate two-crane zones, preview/accept/edit flow, hard-error rollback and Stage 2 warnings.

- [ ] **Step 5: Build and smoke-test the portable package**

  Use the existing release builder; launch the produced package in smoke mode, verify title/version, create a minimal project without entrance/zones, calculate at least one variant, accept it, and confirm generated zones render after reopening.

- [ ] **Step 6: Run release tests**

  Run: `python -m pytest 06_tests/test_version_consistency.py 06_tests/test_launcher_cli.py 06_tests/test_runtime_paths.py 06_tests/test_release_builder.py -q`

  Expected: PASS.

- [ ] **Step 7: Inspect working tree and commit**

  Run: `git status --short`

  Expected: only intentional release/documentation changes before commit.

  ```bash
  git add VERSION 05_src/crane_plan/__init__.py CHANGELOG.md 07_docs/USER_GUIDE.md 06_tests/test_version_consistency.py 06_tests/test_launcher_cli.py 06_tests/test_runtime_paths.py 06_tests/test_release_builder.py
  git commit -m "chore: release KranPlan 3.2.15"
  ```

## Final Acceptance Checklist

- [ ] Один и два крана рассчитываются без въезда, разгрузки и складирования.
- [ ] Плохие логистические зоны не меняют варианты этапа 1.
- [ ] Все прежние двухкрановые взаимные проверки и таблица совместной работы сохранены.
- [ ] Выбранный вариант показывает временные зоны; принятие закрепляет только его предложения.
- [ ] Общая зона двух кранов предпочтительна, но отдельные зоны являются нормальным fallback.
- [ ] Закреплённые зоны переносятся за центр и изменяются четырьмя угловыми ручками.
- [ ] Жёсткая ошибка откатывается, предупреждение сохраняется и блокирует только окончательный ППРк.
- [ ] Изменение логистики не меняет принятую расстановку и не запускает подбор.
- [ ] Старые проекты мигрируют без потери зон; новый проект воспроизводимо сохраняется и открывается.
- [ ] Полный набор тестов, portable build и smoke-сценарий пройдены с зафиксированными результатами.
