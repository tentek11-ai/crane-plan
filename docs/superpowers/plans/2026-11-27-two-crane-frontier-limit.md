# Wider Two-Crane Frontier Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Исключить ложный отказ двухкранового расчёта RCP-01, сохранив все инженерные ограничения и ограниченность поиска.

**Architecture:** Покрытие стандартного контура заранее учитывает паспортную грузоподъёмность Q(R), после чего существующий детерминированный `_pair_frontier` увеличивается со 128 до 1024 позиций. Регрессионный тест использует фактические контуры RCP-01 и проверяет результат через публичный `optimize`, поэтому фиксирует поведение всего двухкранового пути, а не внутреннюю реализацию.

**Tech Stack:** Python 3.12, dataclasses, pytest, Tkinter portable Windows release.

**Spec:** `docs/superpowers/specs/2026-11-27-two-crane-frontier-limit-design.md`

## Global Constraints

- Инженерные ограничения, грузовые характеристики, противоколлизионная схема и проверка высот не ослабляются.
- Однокрановый поиск не меняется.
- Формат проекта и сохранение черновиков не меняются.
- Лимит времени расчёта, отмена пользователем и предел `5_000_000` пар сохраняются.
- Итоговая версия переносимой сборки: 3.4.3.

## Review Focus

- Фактический контур RCP-01 без специальных грузов должен выдавать двухкрановый результат, а не `BLOCKED` — закрепить в Task 1.
- Набор из 1024 позиций должен оставаться детерминированным и ограниченным — проверить повторным вызовом `_pair_frontier` в Task 1.
- Проект без допустимой пары должен по-прежнему возвращать инженерный отказ — прогнать существующие отрицательные тесты оптимизатора в Task 1.
- Однокрановые проекты не должны замедлиться или перейти на два крана — прогнать существующие Stage 1 и smoke-тесты в Task 2.
- Отмена и лимит времени должны оставаться действующими на расширенном наборе — прогнать существующие тесты поиска и полный комплект в Task 2.

---

### Task 1: Расширить доказательный набор двухкрановых позиций

**Files:**
- Modify: `05_src/crane_plan/optimizer.py:587`
- Test: `06_tests/test_geometry_catalog_optimizer.py`

**Interfaces:**
- Consumes: `_pair_frontier(candidates, limit: int = 128)` и публичный `optimize(...) -> list[ScenarioResult]`.
- Produces: грузоподъёмностно корректное покрытие стандартного контура и `_pair_frontier(candidates, limit: int = 1024)`; двухкрановый поиск RCP-01 получает пространственно разнесённые взаимодополняющие позиции.

- [ ] **Step 1: Добавить падающий регрессионный тест RCP-01**

Добавить `test_standard_area_keeps_spatially_separated_pair_for_rcp01_geometry` в `OptimizerTests`. Создать `ProjectInput` с фактическими `boundary`, `building`, высотной привязкой и параметрами пристёжек из сохранённого RCP-01, пустыми `loads/work_points`, режимом `STANDARD_AREA` и расстояниями 1–25 м. Использовать конфигурацию 130 EC-B 6 со стрелой 60 м, свободной высотой 44,4 м и паспортными габаритами `(1.8, 2.1)`. Вызвать `optimize(..., step_m=1, allowed_crane_counts=(2,), defer_logistics=True)` и проверить допустимый результат с двумя кранами и расстоянием между осями более 60 м.

- [ ] **Step 2: Проверить RED**

Run: `python -m pytest -q 06_tests/test_geometry_catalog_optimizer.py::OptimizerTests::test_standard_area_keeps_spatially_separated_pair_for_rcp01_geometry`

Expected: FAIL — текущий предел 128 возвращает `BLOCKED`.

- [ ] **Step 3: Уточнить покрытие и расширить штатный предел `_pair_frontier`**

В `05_src/crane_plan/optimizer.py` учитывать `standard_area_case.total_kg` по `allowed_capacity_kg` при формировании `_contour_coverage`, затем изменить сигнатуру на `_pair_frontier(candidates, limit: int = 1024)`. Не менять порядок отбора, `_prepare_joint_plan`, инженерные проверки, `pair_limit` и остановку по времени.

- [ ] **Step 4: Добавить проверку детерминированности и ограничения**

Добавить `test_pair_frontier_is_deterministic_and_bounded_at_1024`: создать 1100 различных `Placement` с разными сигнатурами покрытия, дважды вызвать `_pair_frontier` и проверить одинаковый порядок и длину 1024.

- [ ] **Step 5: Проверить GREEN и соседние сценарии**

Run: `python -m pytest -q 06_tests/test_geometry_catalog_optimizer.py 06_tests/test_stage1_real_joint.py 06_tests/test_stage1_search.py`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add 05_src/crane_plan/optimizer.py 06_tests/test_geometry_catalog_optimizer.py
git commit -m "fix: retain spatially separated crane pairs"
```

### Task 2: Выпустить и проверить КранПлан 3.4.3

**Files:**
- Modify: `VERSION`
- Modify: `05_src/crane_plan/__init__.py`
- Modify: `05_src/crane_plan/app.py`
- Modify: `06_tests/test_version_consistency.py`
- Modify: `README.md`
- Modify: `07_docs/USER_GUIDE.md`
- Modify: `CHANGELOG.md`
- Output: `10_exports/releases/2026-11-27-3.4.3-final/CranePlan_Portable_3.4.3_Windows.zip`

**Interfaces:**
- Consumes: исправленный оптимизатор из Task 1 и `tools/build_portable_release.py`.
- Produces: согласованную переносимую версию 3.4.3 и SHA-256 готового ZIP.

- [ ] **Step 1: Добавить ожидаемую версию 3.4.3 в тест согласованности**

Изменить ожидание `release_version` на `3.4.3` и запустить тест до изменения файлов версии.

- [ ] **Step 2: Проверить RED версии**

Run: `python -m pytest -q 06_tests/test_version_consistency.py`

Expected: FAIL — текущая версия 3.4.2.

- [ ] **Step 3: Обновить версию и документацию**

Согласованно заменить 3.4.2 на 3.4.3 в `VERSION`, пакете, заголовке приложения, README и руководстве; в CHANGELOG описать устранение ложного отказа двухкранового поиска без ослабления инженерных ограничений.

- [ ] **Step 4: Выполнить проверку исходников**

Run: целевые тесты Task 1, `06_tests/test_version_consistency.py`, затем полный штатный комплект тестов и `python -m compileall -q 05_src`.

Expected: PASS без новых отказов; тяжёлые PDF-модули при параллельном тайм-ауте перепроверять отдельно.

- [ ] **Step 5: Собрать точный переносимый пакет**

Run: `python tools/build_portable_release.py --runtime <verified-runtime> --output 10_exports/releases/2026-11-27-3.4.3-final`.

Expected: новая папка и ZIP без перезаписи прежних релизов.

- [ ] **Step 6: Проверить пакет**

Из короткого пути Windows выполнить `python -m crane_plan.portable_smoke --output <new-output>` и `run_gui_smoke(...)`; проверить версию внутри ZIP и вычислить SHA-256.

Expected: headless `status: PASS`, GUI `status: PASS`, версия 3.4.3.

- [ ] **Step 7: Commit**

```bash
git add VERSION 05_src/crane_plan/__init__.py 05_src/crane_plan/app.py \
  06_tests/test_version_consistency.py README.md 07_docs/USER_GUIDE.md CHANGELOG.md
git commit -m "chore: release CranePlan 3.4.3"
```
