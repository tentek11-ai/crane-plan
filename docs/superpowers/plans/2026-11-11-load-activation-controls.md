# Load Activation Controls Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Добавить на вкладку «4. Грузы» прямое групповое включение и исключение грузов из расчёта.

**Architecture:** Состояние продолжает храниться в восьмой колонке существующего `Treeview`; новый метод меняет только эту колонку у выделенных строк и вызывает существующую инвалидацию расчёта. Две кнопки вызывают метод с `active=True` или `active=False`, поэтому логика не дублируется.

**Tech Stack:** Python 3.12, Tkinter/ttk, pytest/unittest, существующий portable-release builder.

**Spec:** `docs/superpowers/specs/2026-11-11-load-activation-controls-design.md`

## Global Constraints

- Не изменять массу, габариты, оснастку и количество подъёмов при переключении активности.
- Поддерживать одну и несколько выделенных строк.
- При отсутствии выделения показывать понятное сообщение и не менять таблицу.
- После реального изменения сбрасывать подтверждение грузов и результаты устаревшего расчёта.
- Окно точки подачи должно по-прежнему показывать только активные грузы.
- Выпустить исправление как КранПлан 3.1.2 в отдельной видимой папке и ZIP.

## Review Focus

- Пустое выделение: предупреждение без изменения строк и без сброса расчёта.
- Смешанное выделение активных и неактивных строк: всем присваивается запрошенное состояние, остальные поля сохраняются.
- Повторное включение уже активной строки: данные строки не повреждаются; статус остаётся корректным.
- Групповое исключение груза, назначенного существующей точке: следующая проверка исходных данных должна блокировать расчёт понятным сообщением.
- Новые кнопки должны быть видимы на вкладке при стандартном размере окна и иметь однозначные подписи.

---

### Task 1: Прямое управление активностью грузов

**Files:**
- Modify: `05_src/crane_plan/app.py:980-1020, 2020-2080`
- Modify: `06_tests/test_app_workpoint_dialog.py`

**Interfaces:**
- Consumes: `self.load_tree.selection()`, восьмую колонку строки и существующий `self._invalidate_load_confirmation()`.
- Produces: `CranePlanApp.set_selected_loads_active(active: bool) -> None` и две кнопки вкладки грузов.

- [ ] **Step 1: Написать падающие GUI-тесты**

Добавить тесты, которые проверяют:

- наличие кнопок «Включить выбранные в проект» и «Исключить выбранные из проекта»;
- включение двух выделенных строк с сохранением колонок `0:7` и `8:`;
- групповое исключение;
- предупреждение и отсутствие изменений без выделения;
- вызов инвалидации ровно один раз на пользовательскую операцию.

- [ ] **Step 2: Подтвердить RED**

Run: `python -m pytest 06_tests/test_app_workpoint_dialog.py -q`

Expected: FAIL, потому что кнопок и `set_selected_loads_active` ещё нет.

- [ ] **Step 3: Реализовать `set_selected_loads_active(active: bool) -> None`**

Метод меняет только `values[7]` на `"да"`/`"нет"`, обрабатывает все выделенные строки, при пустом выделении показывает предупреждение, а после изменения вызывает `_invalidate_load_confirmation()` и записывает количество строк в `self.status`.

- [ ] **Step 4: Добавить две кнопки под таблицей**

Кнопки вызывают `set_selected_loads_active(True)` и `set_selected_loads_active(False)`; существующие кнопки редактирования, добавления и удаления сохраняются.

- [ ] **Step 5: Подтвердить GREEN и связанные проверки**

Run: `python -m pytest 06_tests/test_app_workpoint_dialog.py 06_tests/test_stage1_validation.py 06_tests/test_stage1_catalog_integration.py -q`

Expected: все тесты PASS.

- [ ] **Step 6: Commit**

```bash
git add 05_src/crane_plan/app.py 06_tests/test_app_workpoint_dialog.py
git commit -m "feat: add direct load activation controls"
```

### Task 2: Версия 3.1.2 и переносимая сборка

**Files:**
- Modify: `VERSION`
- Modify: `05_src/crane_plan/app.py`
- Modify: `05_src/crane_plan/engine/service.py`
- Modify: `07_docs/USER_GUIDE.md`
- Test: `06_tests/test_version_consistency.py`

**Interfaces:**
- Consumes: результат Task 1 и `tools/build_portable_release.py`.
- Produces: `CranePlan_Portable_3.1.2`, ZIP и видимую папку `CranePlan_3.1.2_ГОТОВАЯ_ПРОГРАММА` в каталоге документов пользователя.

- [ ] **Step 1: Обновить версию до 3.1.2**

Согласованно изменить `VERSION`, `APP_VERSION`, `ENGINE_VERSION` и название папки в руководстве.

- [ ] **Step 2: Выполнить целевые и полные тесты**

Run: `python -m pytest 06_tests/test_app_workpoint_dialog.py 06_tests/test_version_consistency.py -q`

Run: `python tools/run_partitioned_tests.py --logs <new-log-dir> --timeout 900 --workers 3`

Expected: полный уникальный список тестовых файлов, 0 failed, 0 timeout.

- [ ] **Step 3: Собрать и проверить portable release**

Собрать версию 3.1.2 в новый каталог, выполнить `--headless-smoke` и `--gui-smoke`, затем проверить запуск из видимой копии.

- [ ] **Step 4: Проверить исходный пользовательский сценарий**

В готовой сборке выбрать две строки, включить их прямой кнопкой и подтвердить, что окно точки подачи показывает обе активные позиции без окна редактирования.

- [ ] **Step 5: Commit**

```bash
git add VERSION 05_src/crane_plan/app.py 05_src/crane_plan/engine/service.py 07_docs/USER_GUIDE.md 06_tests/test_version_consistency.py
git commit -m "release: prepare CranePlan 3.1.2"
```

