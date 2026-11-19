# Stage 1 Responsive Scroll Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Сделать вкладку «5. Расчёт» доступной на экранах с малой рабочей высотой и уменьшить высоту верхней ленты команд вдвое.

**Architecture:** Переиспользовать существующий Tkinter-помощник `_scrollable_tab_body` для вкладки расчёта, сохранив текущую вложенную компоновку. Уменьшить фиксированную высоту ribbon и её вертикальные отступы; не затрагивать расчётные модули.

**Tech Stack:** Python 3.11, Tkinter/ttk, pytest, PyInstaller portable release builder.

**Spec:** `docs/superpowers/specs/2026-11-18-stage1-responsive-scroll-design.md`

## Global Constraints

- Высота ленты: 46 пикселей вместо 91.
- Все текущие команды ленты и подписи групп сохраняются.
- Вкладка «5. Расчёт» прокручивается только по вертикали; её внутреннее содержимое всегда следует за шириной вкладки.
- Колёсико мыши действует над прокручиваемой областью.
- Логика расчёта, данные проекта и остальные вкладки не меняются.

## Review Focus

- Небольшая высота окна: нижние карточки остаются доступны через scrollregion.
- Изменение ширины окна: Canvas window синхронизируется с шириной Canvas.
- Колёсико мыши: привязка активна только пока указатель над областью.
- Лента 46 px: кнопки и подписи групп не обрезаны.
- Полный расчёт с тремя карточками: вывод и выбор варианта не меняются.

---

### Task 1: Responsive calculation view and compact ribbon

**Files:**
- Modify: `05_src/crane_plan/app.py:797-863, 1425-1514`
- Test: `06_tests/test_stage1_gui.py`

**Interfaces:**
- Consumes: `CranePlanApp._scrollable_tab_body(frame) -> ttk.Frame`
- Produces: `_build_calculation_tab()` using the scrollable body; ribbon frame height `46` with compact group padding.

- [ ] **Step 1: Write failing GUI structure tests**

Add tests named `test_calculation_tab_uses_scrollable_body` and `test_ribbon_uses_compact_height` that patch the relevant Tkinter constructors/helpers and assert `_build_calculation_tab` requests `_scrollable_tab_body(self.tabs["5. Расчёт"])`, while `_build_title_and_ribbon` creates the ribbon with `height=46` and keeps all six command groups.

- [ ] **Step 2: Run the focused tests and verify failure**

Run: `python -m pytest 06_tests/test_stage1_gui.py -q`

Expected: FAIL because the calculation tab still uses the notebook frame directly and ribbon height is `91`.

- [ ] **Step 3: Implement the minimal UI change**

In `_build_calculation_tab`, assign `frame = self._scrollable_tab_body(self.tabs["5. Расчёт"])`. In `_build_title_and_ribbon`, set the ribbon height to `46` and reduce the group frame vertical padding/separator padding enough to keep group captions visible without changing command labels or callbacks.

- [ ] **Step 4: Run focused GUI tests**

Run: `python -m pytest 06_tests/test_stage1_gui.py -q`

Expected: PASS.

- [ ] **Step 5: Run the full test suite**

Run: `python -m pytest 06_tests -q`

Expected: all tests pass; existing skips only.

- [ ] **Step 6: Commit the tested UI change and design documents**

```powershell
git add 05_src/crane_plan/app.py 06_tests/test_stage1_gui.py docs/superpowers/specs/2026-11-18-stage1-responsive-scroll-design.md docs/superpowers/plans/2026-11-18-stage1-responsive-scroll.md
git commit -m "fix: adapt calculation view to small screens"
```

### Task 2: Versioned portable release

**Files:**
- Modify: `VERSION`
- Modify: `05_src/crane_plan/app.py:94`
- Modify: `06_tests/test_version_consistency.py:17`
- Generated outside repository: `C:\Users\Владимир\Documents\Codex\КранПлан 3.2.14 ГОТОВО\CranePlan_Portable_3.2.14`
- Generated outside repository: `C:\Users\Владимир\Documents\Codex\КранПлан 3.2.14 ГОТОВО\CranePlan_Portable_3.2.14_Windows.zip`

**Interfaces:**
- Consumes: tested source tree from Task 1 and `tools/build_portable_release.py`.
- Produces: consistent application version `3.2.14` and a smoke-tested Windows portable package.

- [ ] **Step 1: Write the failing version expectation**

Change `test_version_consistency.py` to require release/application version `3.2.14` while source files still report `3.2.13`.

- [ ] **Step 2: Run the version test and verify failure**

Run: `python -m pytest 06_tests/test_version_consistency.py -q`

Expected: FAIL with `3.2.13 != 3.2.14`.

- [ ] **Step 3: Bump application and release versions**

Set `VERSION` and `APP_VERSION` to `3.2.14`; do not change engine version `3.2.7`.

- [ ] **Step 4: Run version and full regression tests**

Run: `python -m pytest 06_tests/test_version_consistency.py -q` then `python -m pytest 06_tests -q`.

Expected: both commands pass with existing skips only.

- [ ] **Step 5: Build the portable release**

Run `tools/build_portable_release.py` using the repository's documented CLI, version `3.2.14`, and the approved output directory. Do not overwrite a prior release directory unless it was created by this task and its resolved path was verified.

- [ ] **Step 6: Smoke-test the exact portable artifact**

Run its bundled smoke command and verify `PASS`, including reported `app_version: 3.2.14`.

- [ ] **Step 7: Commit the version bump**

```powershell
git add VERSION 05_src/crane_plan/app.py 06_tests/test_version_consistency.py
git commit -m "chore: release KranPlan 3.2.14"
```

- [ ] **Step 8: Verify release integrity**

Run `git status --short`, calculate SHA-256 of the ZIP, and confirm the portable directory and ZIP both exist. Expected: no unintended tracked changes and a non-empty SHA-256 digest.
