# CranePlan 3.3 Usability and Preliminary Release Follow-up Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Исправить принятие рассчитанного варианта, разрешить безопасный предварительный полный ППРк без административных реквизитов, завершить русское представление и сделать работу с логистическими зонами однозначной.

**Architecture:** Расчётное ядро и обязательные инженерные проверки остаются неизменными. Изменения сосредоточены в валидаторе расчётного пакета, общей границе предварительного выпуска, слое пользовательского представления и транзакционном состоянии редактора зон. Внутренние коды сохраняются для протоколов, а пользователь получает русские подписи и действия.

**Tech Stack:** Python, Tkinter/ttk, ReportLab, pypdf, pytest/unittest, PyInstaller portable build.

**Spec:** `docs/superpowers/specs/2026-11-24-craneplan-usability-release-followup-design.md`

## Global Constraints

- Не изменять оптимизатор, ранжирование вариантов, паспортные кривые и обязательные инженерные ограничения.
- Предварительный выпуск разрешать только для актуального принятого технически допустимого варианта с каноническим протоколом.
- Незаполненные административные поля не блокируют `PRELIMINARY`, но строгие требования `APPROVED` и `PRODUCTION` сохраняются.
- В PDF использовать серое «Не заполнено»; красный предварительный статус выводить только на титульном листе.
- В основном интерфейсе показывать только русские названия; внутренние коды доступны в «Технических подробностях».
- Не изменять сохраняемые идентификаторы `UNLOAD-*`, значения enum и схему совместимости проектов.
- Оценка устойчивости остаётся необязательной и не влияет на базовый расчёт и выпуск.
- Ручное рисование зоны не уничтожает ранее выбранную зону до успешного замыкания нового контура.
- Все изменения выполнять TDD, отдельными коммитами, с полной финальной регрессией и portable smoke.

## Review Focus

- Вариант с текстовым `TIE_PLAN_VERIFIED` принимается, но неизвестный текстовый код и `NaN` по-прежнему отклоняются — Task 1.
- Пустые реквизиты разрешают только предварительный выпуск; отклонённый, повреждённый или устаревший расчёт остаётся заблокирован — Task 2.
- Красный статус не проникает на второй и последующие листы объединённого PDF, включая приложения — Task 2.
- Отмена ручного рисования после одной или нескольких точек полностью восстанавливает выбранную автоматическую зону — Task 5.
- Несколько въездов, одинаковых профилей и изменённые зоны получают уникальные понятные подписи без изменения внутренних ID — Task 6.

---

### Task 1: Исправить принятие варианта с проверенным планом креплений

**Files:**
- Modify: `05_src/crane_plan/calculation_package.py:542-577`
- Modify: `06_tests/test_calculation_package.py`
- Modify: `06_tests/test_stage1_workflow.py`

**Interfaces:**
- Consumes: `_check_snapshot(check: VerificationCheck) -> dict[str, object]`.
- Produces: `_validate_checks()` принимает структурированные `measured_value` и `limit` для `TIE_PLAN_VERIFIED`, не ослабляя остальные проверки.

- [ ] **Step 1: Написать регрессию валидатора**

Добавить тест `test_tie_plan_verified_allows_structured_text_but_unknown_text_code_does_not`, который подтверждает принятие строк `height=...; levels=...; sections=...`, отказ для неизвестного строкового кода и отказ для `NaN`.

- [ ] **Step 2: Запустить тест и подтвердить текущее падение**

Run: `& .\.superpowers\ascii-runtime\runtime\python.exe -m pytest 06_tests/test_calculation_package.py -k tie_plan_verified -q`

Expected: FAIL с `checks[...].measured_value must be a finite number or allowed structured text`.

- [ ] **Step 3: Добавить `TIE_PLAN_VERIFIED` в закрытый реестр структурированных проверок**

Не разрешать произвольные строки по общему префиксу; сохранить существующую конечность чисел и каноническую сериализацию.

- [ ] **Step 4: Добавить интеграционную регрессию принятия**

Добавить `test_accept_stage1_variant_persists_verified_tie_plan` в `test_stage1_workflow.py`: пакет создаётся, сохраняется, повторно загружается, а проверка остаётся в протоколе.

- [ ] **Step 5: Запустить целевые тесты**

Run: `& .\.superpowers\ascii-runtime\runtime\python.exe -m pytest 06_tests/test_calculation_package.py 06_tests/test_stage1_workflow.py 06_tests/test_stage1_passport_ties.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

`git commit -m "fix: accept verified tie plan evidence"`

---

### Task 2: Закрепить предварительный полный ППРк без административных реквизитов

**Files:**
- Modify: `05_src/crane_plan/pprk_release_workflow.py`
- Modify: `05_src/crane_plan/pprk_composer.py`
- Modify: `05_src/crane_plan/pprk_text_report.py`
- Modify: `05_src/crane_plan/report.py`
- Modify: `05_src/crane_plan/app.py:1760-1900, 4510-4600`
- Modify: `06_tests/test_app_pprk_release.py`
- Modify: `06_tests/test_full_pprk_end_to_end.py`
- Modify: `06_tests/test_io_pdf_report.py`

**Interfaces:**
- Consumes: `resolve_accepted_release_inputs(...)`, `prepare_accepted_release(...)`, канонический протокол принятого этапа 1.
- Produces: один и тот же `ReleaseView` для комплектности, предпросмотра и сохранения; явное действие «Сформировать предварительный комплект».

- [ ] **Step 1: Написать GUI-регрессию доступности предварительного выпуска**

Тест должен принять технически допустимый вариант с пустыми названием, адресом, организацией, шифром и подписями и проверить, что предпросмотр и «Сохранить проект и PDF» активны для `PRELIMINARY`.

- [ ] **Step 2: Написать PDF-регрессию полного комплекта**

Проверить наличие пояснительной записки, расчётных/графических листов и серого текста «Не заполнено» во всех пустых административных полях.

- [ ] **Step 3: Написать регрессию водяного знака**

Объединённый предварительный PDF должен содержать красный статус только на странице 1; страницы 2..N не должны содержать красный предварительный или экспертный водяной знак.

- [ ] **Step 4: Написать отрицательные проверки**

Проверить, что отсутствие принятого пакета, устаревший инженерный хэш, повреждённый протокол и реальный обязательный технический отказ блокируют и просмотр, и сохранение.

- [ ] **Step 5: Запустить новые тесты и зафиксировать падения**

Run: `& .\.superpowers\ascii-runtime\runtime\python.exe -m pytest 06_tests/test_app_pprk_release.py 06_tests/test_full_pprk_end_to_end.py 06_tests/test_io_pdf_report.py -q`

Expected: новые регрессии FAIL только в местах фактического расхождения.

- [ ] **Step 6: Свести интерфейс к общей границе принятого расчёта**

Удалить из пути предварительного выпуска повторные проверки пустого GUI-снимка. Административные и логистические пропуски оставить замечаниями для `PRELIMINARY`; инженерные блокировки не менять.

- [ ] **Step 7: Обеспечить единый серый placeholder и титульный watermark**

Использовать существующий `MISSING_VALUE_TEMPLATE` и общую отрисовку placeholder; не добавлять статусные штампы на нетитульные листы и приложения.

- [ ] **Step 8: Запустить целевые тесты**

Expected: все три файла тестов PASS.

- [ ] **Step 9: Commit**

`git commit -m "fix: allow complete preliminary PPRk drafts"`

---

### Task 3: Завершить русское пользовательское представление

**Files:**
- Create: `05_src/crane_plan/diagnostic_presentation.py`
- Modify: `05_src/crane_plan/release_presentation.py`
- Modify: `05_src/crane_plan/app.py`
- Modify: `05_src/crane_plan/engine/integration.py`
- Modify: `06_tests/test_stage1_gui.py`
- Create: `06_tests/test_diagnostic_presentation.py`

**Interfaces:**
- Produces: `public_diagnostic(code: str, fallback: str = "") -> str`, `public_exception_message(exc: Exception, action: str) -> str`, `technical_exception_details(exc: Exception) -> str`.
- Consumes: стабильные внутренние коды расчёта и исключения; внутренние значения не изменяет.

- [ ] **Step 1: Написать тесты отображения статусов и диагностик**

Проверить русские подписи всех статусов выпуска/поиска/проверки, отсутствие `SEARCH_*`, `checks[...]`, `measured_value` и путей полей в основном сообщении, сохранение исходных данных в технических подробностях.

- [ ] **Step 2: Написать тест кнопок ленты**

Ожидать «Загрузить план» и «Загрузить разрез» вместо «План PDF» и «Разрез PDF».

- [ ] **Step 3: Написать тест окончательного сообщения поиска**

После завершённой проверки одно- и двухкрановых схем сообщение не должно утверждать, что выполняется будущий двухкрановый поиск.

- [ ] **Step 4: Запустить тесты и подтвердить падения**

Run: `& .\.superpowers\ascii-runtime\runtime\python.exe -m pytest 06_tests/test_diagnostic_presentation.py 06_tests/test_stage1_gui.py -q`

- [ ] **Step 5: Реализовать слой представления и подключить верхнеуровневые диалоги**

Показывать короткое русское объяснение и рекомендуемое действие; записывать необработанное исключение в «Технические подробности». Не менять тексты протокола и внутренние коды.

- [ ] **Step 6: Провести аудит всех `messagebox.*(..., str(exc))`**

Перевести пользовательские пути через общий слой. Для неизвестного исключения показывать безопасное русское сообщение, сохраняя исходный текст только в подробностях.

- [ ] **Step 7: Запустить тесты и Commit**

`git commit -m "fix: present diagnostics and actions in Russian"`

---

### Task 4: Упростить необязательную оценку запаса устойчивости

**Files:**
- Create: `05_src/crane_plan/stability/presentation.py`
- Modify: `05_src/crane_plan/app.py:240-350`
- Modify: `06_tests/test_stability_domain.py`
- Modify: `06_tests/test_stability_service.py`
- Create: `06_tests/test_stability_presentation.py`

**Interfaces:**
- Produces: `stability_source_label(kind: StabilitySourceKind) -> str`, `stability_source_from_label(label: str) -> StabilitySourceKind`.
- Consumes: существующие `StabilitySettings` и `StabilityTolerance`; формат сохранения enum не меняется.

- [ ] **Step 1: Написать тесты русских источников и обратного преобразования**

Проверить «Проектная документация», «Измерение», «Калибровка», «Экспертная оценка», «Другой источник» и стабильное сохранение внутренних enum.

- [ ] **Step 2: Написать тест структуры диалога**

Проверить заголовок, вкладки «Исходные данные»/«Геометрия и ограничения», действия «Запустить оценку»/«Отмена» и отсутствие обязательного запуска анализа.

- [ ] **Step 3: Реализовать presentation-модуль и обновить диалог**

Единицы сделать неизменяемыми метками. Настройки `alpha_max`, `alpha_tolerance`, `max_iterations` разместить в скрываемом блоке «Дополнительные настройки» с прежними значениями по умолчанию.

- [ ] **Step 4: Проверить изоляцию анализа**

Тестом подтвердить, что отмена и ошибка исходного диапазона не меняют расчёт, вариант и возможность предварительного выпуска.

- [ ] **Step 5: Запустить тесты и Commit**

Run: `& .\.superpowers\ascii-runtime\runtime\python.exe -m pytest 06_tests/test_stability_domain.py 06_tests/test_stability_service.py 06_tests/test_stability_presentation.py -q`

`git commit -m "feat: clarify optional stability inputs"`

---

### Task 5: Сделать ручное рисование зоны транзакционным

**Files:**
- Modify: `05_src/crane_plan/app.py:520-710, 2940-3070`
- Modify: `06_tests/test_app_engine_integration.py`
- Modify: `06_tests/test_stage1_gui.py`

**Interfaces:**
- Produces: `CranePlanApp._start_manual_unloading_zone()`, `_cancel_manual_unloading_zone()`, `_commit_manual_unloading_zone()`.
- Consumes: текущие `unloading_points`, `contour_pixels["unloading"]`, `closed_contours`, выбранный proposal и режим.

- [ ] **Step 1: Написать регрессию первой точки**

При наличии автоматической зоны вызов `_start_manual_unloading_zone()` должен создать пустой draft; первый щелчок даёт ровно одну мировую и одну экранную точку без линии к старому контуру.

- [ ] **Step 2: Написать регрессию отмены**

После одной/нескольких точек отмена восстанавливает геометрию, выбранный ID, флаг принятия и автоматический режим без изменения расчётного состояния.

- [ ] **Step 3: Написать регрессию успешного замыкания**

Новый контур становится активным только после трёх уникальных точек и замыкания; режим становится `MANUAL`, старая автоматическая зона остаётся доступной для повторного выбора.

- [ ] **Step 4: Запустить тесты и подтвердить текущее падение**

Run: `& .\.superpowers\ascii-runtime\runtime\python.exe -m pytest 06_tests/test_app_engine_integration.py 06_tests/test_stage1_gui.py -k "manual_unloading or first_point or cancel_manual" -q`

- [ ] **Step 5: Реализовать отдельное состояние draft и команды отмены**

Не очищать сохранённую зону до commit. «Отменить последнюю точку» работает только с draft; «Отменить рисование» полностью откатывает snapshot.

- [ ] **Step 6: Запустить тесты и Commit**

`git commit -m "fix: start manual unloading zones from an empty draft"`

---

### Task 6: Ввести понятные названия и выбор зон

**Files:**
- Create: `05_src/crane_plan/unloading_zone_presentation.py`
- Modify: `05_src/crane_plan/app.py:640-710, 1488-1510, 2275-2310`
- Modify: `06_tests/test_unloading_zones.py`
- Modify: `06_tests/test_app_engine_integration.py`
- Create: `06_tests/test_unloading_zone_presentation.py`

**Interfaces:**
- Produces: `UnloadingZoneChoice(key: str, label: str, proposal_id: str | None, polygon: tuple[Point, ...], origin: ProposalOrigin)` и `build_unloading_zone_choices(proposals, manual_polygon, entrances) -> tuple[UnloadingZoneChoice, ...]`.
- Consumes: `DEFAULT_VEHICLE_PROFILES`, `ProposalOrigin`, неизменные внутренние proposal ID.

- [ ] **Step 1: Написать тесты названий**

Проверить автоматическую, изменённую и активную ручную зоны; профили A20/A16/RIGID; несколько вариантов одного профиля; несколько въездов; отсутствие `UNLOAD-`, `A20`, `RIGID` в пользовательской подписи. Ручная зона добавляется в список как presentation-only choice и не подменяет сохранённый proposal ID.

- [ ] **Step 2: Написать тест стабильности ID**

Выбор автоматической/изменённой зоны по `UnloadingZoneChoice.key` должен возвращать исходный proposal ID; выбор ручной зоны возвращает её polygon без вымышленного сохраняемого proposal ID. Сохранение/повторное открытие не меняет ID и геометрию.

- [ ] **Step 3: Обновить кнопки**

Использовать «Нарисовать зону разгрузки», «Выбрать автоматическую зону», «Редактировать зоны мышью», «Нарисовать зону складирования».

- [ ] **Step 4: Обновить диалог выбора**

Показывать понятные подписи, размеры и происхождение; «Применить» заменить на «Выбрать эту зону». Выбранную строку сразу подсвечивать на плане, не закрепляя её до подтверждения.

- [ ] **Step 5: Запустить тесты и Commit**

Run: `& .\.superpowers\ascii-runtime\runtime\python.exe -m pytest 06_tests/test_unloading_zones.py 06_tests/test_unloading_zone_presentation.py 06_tests/test_app_engine_integration.py -q`

`git commit -m "feat: clarify unloading zone origins and choices"`

---

### Task 7: Сквозная проверка пользовательского процесса

**Files:**
- Modify: `05_src/crane_plan/portable_smoke.py`
- Modify: `06_tests/test_full_pprk_end_to_end.py`
- Modify: `06_tests/test_version_consistency.py`

**Interfaces:**
- Consumes: результаты Tasks 1–6.
- Produces: воспроизводимый smoke-процесс «расчёт → принятие → зона → предварительный полный PDF → повторное открытие».

- [ ] **Step 1: Добавить сквозной тест**

Сценарий должен принять вариант с креплениями, оставить административные поля пустыми, сформировать полный предварительный PDF, проверить placeholder/watermark, переключить автоматическую и ручную зоны и повторно открыть проект.

- [ ] **Step 2: Добавить отрицательный сквозной тест**

Отклонённый или устаревший расчёт не должен выпускаться даже при запросе предварительного статуса.

- [ ] **Step 3: Запустить целевой smoke**

Run: `$env:PYTHONPATH=(Resolve-Path '.\05_src').Path; & .\.superpowers\ascii-runtime\runtime\python.exe -m pytest 06_tests/test_full_pprk_end_to_end.py 06_tests/test_version_consistency.py -q`

- [ ] **Step 4: Commit**

`git commit -m "test: cover preliminary PPRk usability workflow"`

---

### Task 8: Полная регрессия, review и portable-сборка

**Files:**
- Modify only if verification exposes a regression.
- Output: new portable folder and ZIP after all tests pass.

**Interfaces:**
- Consumes: completed branch from Tasks 1–7.
- Produces: verified commit, review report and portable build for user testing.

- [ ] **Step 1: Запустить compileall**

Run: `& .\.superpowers\ascii-runtime\runtime\python.exe -m compileall 05_src\crane_plan`

Expected: PASS.

- [ ] **Step 2: Запустить полную partitioned suite**

Run: `$logs = ".craneplan-temp\usability-$(Get-Date -Format yyyyMMdd-HHmmss)"; & .\.superpowers\ascii-runtime\runtime\python.exe tools\run_partitioned_tests.py --logs $logs --timeout 900 --workers 3`

Expected: все разделы PASS, ни один `06_tests/test_*.py` не пропущен и не запущен дважды.

- [ ] **Step 3: Выполнить независимый whole-branch review**

Проверить инженерные границы, предварительный выпуск, совместимость проектов, русское представление и откат ручного draft.

- [ ] **Step 4: Собрать portable и проверить целостность**

Run: `& .\.superpowers\ascii-runtime\runtime\python.exe tools\build_portable_release.py`

Затем запустить `--headless-smoke` из собранной папки и проверить запуск GUI.

- [ ] **Step 5: Провести ручную приёмку**

Проверить на 17- и 27-дюймовом экранах: кнопки, русские сообщения, принятие варианта, предварительный PDF, диалог устойчивости, автоматическую/ручную зону и отмену рисования.

- [ ] **Step 6: Финальный Commit**

`git commit -m "release: finalize CranePlan usability follow-up"`

