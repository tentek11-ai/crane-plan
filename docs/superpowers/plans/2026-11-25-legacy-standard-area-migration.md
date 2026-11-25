# Legacy Standard-Area Migration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Старые проекты без точек подачи должны открываться в стандартном площадном режиме, а ошибка отсутствующей точки подачи должна объясняться по-русски.

**Architecture:** Правило совместимости остаётся в `project_io.load_project`: схемы 1–4 определяют режим по наличию сохранённых точек подачи. Слой публичной диагностики получает отдельное русское представление `POINT_LOAD_MISSING`; расчётное ядро и валидатор не меняются.

**Tech Stack:** Python 3.12, dataclasses, pytest, Tkinter presentation helpers, portable Windows packaging scripts.

**Spec:** `docs/superpowers/specs/2026-11-25-legacy-standard-area-migration-design.md`

## Global Constraints

- Старый проект с хотя бы одной точкой подачи остаётся `EXPLICIT_OPERATIONS`.
- Старый проект без точек подачи становится `STANDARD_AREA`, даже если грузы активны.
- Схемы 5–6 с явно сохранённым режимом не изменяются.
- Инженерная проверка `POINT_LOAD_MISSING` остаётся блокирующей в операционном режиме.
- Публичные сообщения полностью русские; внутренние коды остаются доступны в технических подробностях.
- Итоговая версия: 3.4.2.

## Review Focus

- Старый проект с пустым `work_points`, но активными грузами: ожидается стандартный режим и включённый стандартный случай.
- Старый проект с точкой подачи и неактивным назначенным грузом: ожидается операционный режим и прежняя блокировка валидатора.
- Новый проект с явно заданным `EXPLICIT_OPERATIONS`, но пустыми точками: явный режим не должен автоматически меняться.
- Новый проект с явно заданным `STANDARD_AREA` и историческими грузами: стандартный режим должен сохраниться.
- Неизвестная диагностика должна по-прежнему скрывать технические токены; новая локализация не должна ослабить фильтр.

---

### Task 1: Миграция режима старого проекта

**Files:**
- Modify: `05_src/crane_plan/project_io.py:236-252`
- Test: `06_tests/test_stage1_project_migration.py`
- Test: `06_tests/test_stage1_aprobation.py`

**Interfaces:**
- Consumes: `load_project(path: Path) -> ProjectInput`, `ProjectInput.work_points`, `CalculationInputMode`, `StandardAreaLoadCase`.
- Produces: миграционное правило для схем 1–4: точки есть → `EXPLICIT_OPERATIONS`; точек нет → `STANDARD_AREA`.

- [ ] **Step 1: Добавить падающий тест старого проекта без точек подачи**

Создать payload схемы 4 с активными грузами и `work_points=[]`; проверить `STANDARD_AREA` и `standard_area_case.enabled is True`.

- [ ] **Step 2: Добавить защитные проверки режимов**

Проверить старый проект с точкой подачи (`EXPLICIT_OPERATIONS`, standard case disabled) и проекты схемы 5 с обоими явно сохранёнными режимами.

- [ ] **Step 3: Запустить тесты и подтвердить RED**

Run: `python -m pytest -q 06_tests/test_stage1_project_migration.py 06_tests/test_stage1_aprobation.py`

Expected: новый тест без точек падает, потому что получает `EXPLICIT_OPERATIONS`.

- [ ] **Step 4: Реализовать минимальное правило миграции**

В ветке схем 1–4 выбирать режим по `bool(fields["work_points"])`; стандартный случай включать только при стандартном режиме.

- [ ] **Step 5: Запустить тесты и подтвердить GREEN**

Run: `python -m pytest -q 06_tests/test_stage1_project_migration.py 06_tests/test_stage1_aprobation.py`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add 05_src/crane_plan/project_io.py 06_tests/test_stage1_project_migration.py 06_tests/test_stage1_aprobation.py
git commit -m "fix: migrate empty legacy operations to standard area"
```

### Task 2: Русская диагностика отсутствующей точки подачи

**Files:**
- Modify: `05_src/crane_plan/diagnostic_presentation.py`
- Test: `06_tests/test_diagnostic_presentation.py`

**Interfaces:**
- Consumes: `public_diagnostic(code: str, fallback: str = "") -> str`.
- Produces: русское действие для кода `POINT_LOAD_MISSING` без показа внутреннего идентификатора.

- [ ] **Step 1: Добавить падающий тест локализации**

Проверить, что `public_diagnostic("POINT_LOAD_MISSING", english_fallback)` сообщает о точке подачи и активном грузе, не содержит `POINT_LOAD_MISSING` и английского fallback. Для уже существующей точки сохранить более конкретное безопасное русское сообщение валидатора о включении или переназначении груза.

- [ ] **Step 2: Запустить тест и подтвердить RED**

Run: `python -m pytest -q 06_tests/test_diagnostic_presentation.py`

Expected: FAIL на общей фразе «Проверка не выполнена».

- [ ] **Step 3: Добавить минимальное русское сопоставление**

Добавить `POINT_LOAD_MISSING` в `_DIAGNOSTICS`; фильтрацию неизвестных сообщений не изменять.

- [ ] **Step 4: Запустить тест и подтвердить GREEN**

Run: `python -m pytest -q 06_tests/test_diagnostic_presentation.py`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add 05_src/crane_plan/diagnostic_presentation.py 06_tests/test_diagnostic_presentation.py
git commit -m "fix: explain missing delivery point in Russian"
```

### Task 3: Версия 3.4.2, регрессия и переносимая сборка

**Files:**
- Modify: `VERSION`
- Modify: `05_src/crane_plan/__init__.py`
- Modify: `05_src/crane_plan/app.py:156`
- Modify: `README.md`
- Modify: `CHANGELOG.md`
- Modify: версия руководства пользователя в существующем файле документации
- Output: `10_exports/releases/release-<timestamp>/CranePlan_Portable_3.4.2_Windows.zip`

**Interfaces:**
- Consumes: исправления Tasks 1–2 и существующий скрипт переносимой сборки.
- Produces: согласованную версию 3.4.2 и проверенный ZIP для Windows.

- [ ] **Step 1: Обновить номер версии и журнал изменений**

Зафиксировать миграцию пустого старого операционного проекта и русскую диагностику.

- [ ] **Step 2: Запустить целевые и полные тесты**

Run: `python -m pytest -q 06_tests/test_stage1_project_migration.py 06_tests/test_stage1_aprobation.py 06_tests/test_diagnostic_presentation.py`

Run: штатная полная команда тестов репозитория.

Expected: все тесты PASS.

- [ ] **Step 3: Выполнить compileall и headless smoke**

Run: `python -m compileall -q 05_src`

Expected: exit code 0; стандартный проект без точек подачи проходит входную проверку.

- [ ] **Step 4: Собрать переносимую версию и проверить GUI**

Проверить заголовок 3.4.2, запуск из переносимой папки, загрузку старого проекта без точек и русский текст диагностики для явно операционного проекта.

- [ ] **Step 5: Посчитать SHA-256 ZIP**

Run: `Get-FileHash -Algorithm SHA256 <zip>`

Expected: 64-символьный SHA-256 для передачи пользователю.

- [ ] **Step 6: Commit**

```bash
git add VERSION 05_src/crane_plan/__init__.py 05_src/crane_plan/app.py README.md CHANGELOG.md
git commit -m "chore: release CranePlan 3.4.2"
```
