# Selected Stage 1 Variant to PPRk Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Сделать выбор конкретной карточки варианта единым действием, которое принимает и сохраняет этот вариант, переносит известные реквизиты и формирует предварительный PDF ППРк.

**Architecture:** Чистая функция в `pprk_release_workflow.py` заполняет только пустые реквизиты из карточки проекта и выбранных кранов. `CranePlanApp` принимает вариант в уже открытой папке проекта, сохраняет защищённый пакет и проект до формирования PDF, затем переводит интерфейс на этап 2 и вызывает существующий выпуск предварительного комплекта. Инженерные проверки и правила статусов выше предварительного не меняются.

**Tech Stack:** Python 3.12+, Tkinter/ttk, dataclasses, pypdf/reportlab, pytest, существующие `stage1_workflow`, `project_io` и `pprk_release_workflow`.

**Spec:** `docs/superpowers/specs/2026-11-27-stage1-variant-to-pprk-flow-design.md`

## Global Constraints

- Первый рассчитанный вариант никогда не принимается автоматически.
- Нажатие относится только к карточке, на которой расположена кнопка.
- Ручные значения ППРк не перезаписываются автоматически.
- Адрес, даты, подписи и должности не выдумываются; отсутствующее остаётся пустым в данных и отображается серым «Не заполнено» в предварительном PDF.
- Подтверждение инженерных предупреждений сохраняет действующий обязательный диалог; отмена не принимает вариант.
- Утверждённый и производственный выпуск сохраняют существующие строгие блокировки.
- Итоговая переносимая версия: 3.4.4.

## Review Focus

- Отмена диалога инженерных условий: проект, пакет и PDF не должны измениться — покрывает Task 3.
- Ручное значение любого реквизита ППРк: автозаполнение обязано его сохранить — покрывает Task 1.
- Проект открыт из пользовательской папки вне стандартного `project_root`: принятый пакет и `project.json` сохраняются именно рядом с открытым проектом — покрывает Task 2.
- Ошибка генерации PDF после успешного принятия: принятое состояние остаётся восстанавливаемым, а ошибка показывается пользователю — покрывает Task 3.
- Повторное нажатие на другую карточку: сохраняется именно новый явно выбранный вариант, без смешения сценариев — покрывает Task 3.

---

### Task 1: Автозаполнение известных реквизитов ППРк

**Files:**
- Modify: `05_src/crane_plan/pprk_release_workflow.py`
- Test: `06_tests/test_app_pprk_release.py`

**Interfaces:**
- Consumes: `ProjectInput`, существующий `project.pprk_release`, последовательность моделей выбранных кранов.
- Produces: `prefill_preliminary_release(project: ProjectInput, crane_models: tuple[str, ...]) -> PPRKReleaseConfig`.

- [ ] **Step 1: Write failing tests for blank-only mapping**

Добавить тесты `test_prefill_preliminary_release_maps_project_identity_and_selected_cranes` и `test_prefill_preliminary_release_preserves_manual_values`. Проверить отображение `name`, `author`, `organization`, `project_code`, `city`, `year` и уникальных моделей кранов; отдельно проверить сохранение вручную заполненных значений и пустого адреса.

- [ ] **Step 2: Run tests to verify RED**

Run: `python -m pytest -q 06_tests/test_app_pprk_release.py -k prefill_preliminary_release`

Expected: FAIL because `prefill_preliminary_release` does not exist.

- [ ] **Step 3: Implement the pure mapping function**

В `05_src/crane_plan/pprk_release_workflow.py` добавить точную сигнатуру из Interfaces. Использовать `replace`; для каждого поля выбирать существующее непустое значение, иначе значение карточки. `lifting_equipment_type` формировать из уникальных непустых моделей в исходном порядке.

- [ ] **Step 4: Verify GREEN and commit**

Run: `python -m pytest -q 06_tests/test_app_pprk_release.py -k prefill_preliminary_release`

Expected: 2 passed.

Commit: `feat: prefill preliminary PPRk identity`

---

### Task 2: Сохранение принятого варианта в папке открытого проекта

**Files:**
- Modify: `05_src/crane_plan/app.py:4264-4270,4359-4400`
- Test: `06_tests/test_stage1_gui.py`

**Interfaces:**
- Consumes: принятый `CalculationPackage`, `accepted_stage1_release_inputs`, `save_project`, текущие `scenarios` и `scenario_verifications`.
- Produces: `_persist_accepted_stage1_project(self, project_dir: Path) -> Path`; `_stage1_accept_paths` предпочитает `_current_project_folder` и только для нового проекта создаёт папку в `project_root`.

- [ ] **Step 1: Write failing destination and restoration tests**

Добавить `test_stage1_accept_paths_use_opened_project_folder` и `test_accepted_variant_is_persisted_with_selected_scenario`. Проверить путь отчёта внутри открытой папки, `workflow_stage=PPRK`, непустой `accepted_stage1_sha256`, один выбранный сценарий, одну проверку и `selected_scenario_index=0` в сохранённом `project.json`.

- [ ] **Step 2: Run tests to verify RED**

Run: `python -m pytest -q 06_tests/test_stage1_gui.py -k "accept_paths_use or persisted_with_selected"`

Expected: FAIL because the current path ignores `_current_project_folder` and acceptance does not save `project.json`.

- [ ] **Step 3: Implement destination selection and persistence**

Изменить `_stage1_accept_paths`; добавить `_persist_accepted_stage1_project`. Сначала завершить существующую транзакцию `accept_stage1_variant`, затем обновить состояние приложения и атомарно вызвать `save_project` с текущим проектом, выбранным сценарием и проверкой. Защищённый каталог `calculation` должен оставаться в той же папке.

- [ ] **Step 4: Verify restore behavior and commit**

Run: `python -m pytest -q 06_tests/test_stage1_gui.py -k "accept_paths_use or persisted_with_selected or accepted_package_is_recovered"`

Expected: selected tests pass.

Commit: `fix: persist accepted stage 1 selection`

---

### Task 3: Одна кнопка выбора и автоматического предварительного выпуска

**Files:**
- Modify: `05_src/crane_plan/app.py:4180-4220,4359-4400,5124-5190`
- Test: `06_tests/test_stage1_gui.py`
- Test: `06_tests/test_app_pprk_release.py`

**Interfaces:**
- Consumes: `prefill_preliminary_release`, `_persist_accepted_stage1_project`, существующие `save_and_report()` и `_show_tab(5)`.
- Produces: карточка с кнопкой «Выбрать вариант и сформировать ППРк»; успешное принятие вызывает автозаполнение, сохранение, переход на этап 2 и предварительный выпуск.

- [ ] **Step 1: Write failing flow tests**

Добавить тесты:

- `test_variant_card_uses_explicit_select_and_build_pprk_label`;
- `test_selecting_second_card_accepts_only_second_variant_and_builds_release`;
- `test_cancelled_warning_acknowledgement_does_not_persist_or_publish`;
- `test_publish_failure_keeps_accepted_project_recoverable`;
- `test_reaccepting_another_card_replaces_only_explicit_selection`.

Проверять порядок: подтверждение предупреждений → принятие пакета → автозаполнение → сохранение проекта → вкладка 6 → `save_and_report`. При ошибке PDF сохранённое принятие не откатывается.

- [ ] **Step 2: Run tests to verify RED**

Run: `python -m pytest -q 06_tests/test_stage1_gui.py 06_tests/test_app_pprk_release.py -k "build_pprk or selecting_second or cancelled_warning or publish_failure or reaccepting"`

Expected: new tests fail against the current two-step flow.

- [ ] **Step 3: Implement the orchestrated UI flow**

Переименовать обе кнопки принятия, но сохранить передачу точного `variant_id`. После принятия получить модели из выбранного `RankedVariant`, применить `prefill_preliminary_release`, обновить редактор через `_load_release_config`, сохранить принятое состояние, вызвать `_show_tab(5)` и `save_and_report()`. Не открывать промежуточный расчётный PDF вместо полного комплекта.

- [ ] **Step 4: Verify focused and neighboring GUI behavior**

Run: `python -m pytest -q 06_tests/test_stage1_gui.py 06_tests/test_app_pprk_release.py`

Expected: all tests pass.

Commit: `feat: build preliminary PPRk from selected variant`

---

### Task 4: Версия 3.4.4, полный контроль и переносимая сборка

**Files:**
- Modify: `VERSION`
- Modify: `05_src/crane_plan/__init__.py`
- Modify: `05_src/crane_plan/app.py`
- Modify: `README.md`
- Modify: `07_docs/USER_GUIDE.md`
- Modify: `CHANGELOG.md`
- Modify: `06_tests/test_version_consistency.py`
- Build: `10_exports/releases/2026-11-27-3.4.4-final/`

**Interfaces:**
- Consumes: завершённый поток Tasks 1–3.
- Produces: согласованную переносимую сборку КранПлан 3.4.4 и ZIP с контрольной суммой SHA-256.

- [ ] **Step 1: Write the expected version test and verify RED**

Изменить ожидаемую версию на `3.4.4` и запустить:

Run: `python -m pytest -q 06_tests/test_version_consistency.py`

Expected: FAIL until every public version marker is updated.

- [ ] **Step 2: Update version and release notes**

Согласованно заменить маркеры версии, описать выбор конкретной карточки, сохранение принятого состояния, автозаполнение и предварительный выпуск.

- [ ] **Step 3: Run complete verification**

Run: `python -m compileall -q 05_src 06_tests`

Run: `python tools/run_partitioned_tests.py --logs .superpowers/test-tmp/ci344-final --timeout 900 --workers 3`

Expected: `partition_count=96`, `passed=96`, `failed=0` или обновлённое фактическое число файлов без пропусков.

- [ ] **Step 4: Verify the real RCP-01 workflow**

Открыть сохранённый RCP-01 через сервисы приложения, рассчитать варианты, принять второй вариант в временной копии проекта, проверить восстановление после загрузки и наличие полного предварительного PDF с серыми «Не заполнено».

- [ ] **Step 5: Build and smoke-test the portable package**

Собрать `CranePlan_Portable_3.4.4_Windows.zip`, выполнить headless smoke и GUI smoke из короткого пути Windows, сверить исходники внутри пакета и зафиксировать SHA-256.

- [ ] **Step 6: Commit**

Commit: `chore: release CranePlan 3.4.4`
