# Final integration hardening — implementation and verification report

Base before hardening: `dff1c0444ae43f5388f05dca9ecf16ddb4bc90f7`.
User-requested pause checkpoint: `92a00fc` (retained; not amended).
Completion is a new commit over that checkpoint. No merge/push/publication or delegation.

## Nine findings

1. **Vertical geometry** — section mast/jib axes use `jib_level_m`; the section, joint plan and schedule share the actual separation check. The 32.4/42.4 m fixture prints `10.0 = 2.0 + 8.0`, including the minimum permitted clearance. Physical glyphs and both 7 mm mast rectangles are checked against their verified elevations; inconsistent schedule separation fails closed.
2. **Mandatory documents** — `crane_passport`, `foundation_project`, `erection_project` are required independently of the record's `required` flag. Tie and screen project IDs are conditional. The immutable bundle records the required ID set, and final assembly reapplies it to freshly read records. A file that disappears after preparation cannot pass as optional; prior output remains unchanged.
3. **Screen evidence** — passed authoritative `DANGER_ZONE_PROTECTED` evidence carries its mitigation type through context. `PROTECTIVE_SCREEN` includes the canonical protective-screen sheet and requires `protective_screen_project`. Missing project or clip blocks advanced status. Physical preliminary PDF contains the screen image and pending project row.
4. **Regulations** — frozen records preserve all eight CSV fields and explicitly stated validity dates. Required records appear by identifier/name in the basis section, including editions, locators, status and source notes. Exact issue date is persisted and editable; missing/invalid date, unverified status and out-of-date records block coordination/approval/production. No actual registry record was promoted or invented. Implementation/catalog/reference statuses are not legal verification.
5. **Forbidden references** — release inputs, final PDF text, Info metadata and XMP streams are scanned before atomic publication. The same validation inspects imported sources. The public legacy `generate_report(bundle=None)` also validates inputs and stages/scans its physical PDF before replacement; its compatibility signature and page selection are preserved. Physical Info/XMP contamination and forbidden project code fail while retaining old output. Existing atomic writes, source revision checks and sidecar rollback remain.
6. **Rigging completeness** — `Load` has defaulted typed fields for rigging type, branch count, sling identification, capacity, documentary evidence and explicit confirmation; the load editor reads/writes them. A mass checkbox does not confirm missing rigging. Context requires these fields, finite sufficient capacity and matching authoritative capacity evidence. A physical production card with complete evidence says confirmed and has no missing marker; preliminary cards remain explicitly pending. Legacy projects load empty/unconfirmed, without rewriting their source JSON.
7. **Variant identity** — immutable calculation binding carries `scenario_index` and protocol run identity; every calculated page prints the canonical number plus protocol/run and result digest prefix. Joint sheets receive that number, not constant 1. Sheet designations stay separate. Physical nonfirst-variant PDF checks all nine calculated pages.
8. **One set of requisites** — frozen release-card requisites feed an isolated effective project used by measured planning and all legacy drawing primitives. Titles, stamps, SOZR and text use the same values; original mutable project remains unchanged. Physical extraction excludes former organization/code/author and includes release-card replacements.
9. **Internal pagination/preparation** — final physical contents assembly always runs, even with no external records/issues. Contents continuations list every physical page once and retain drawing designations. The 38-active-load test calls `require_saveable_release`, then physically renders three or more contents leaves. Preparation exercises the production service/note fitters and contents cells, including actual expanded load-card titles; appendix planning and drawing share measured layout, so oversized headers/tables fail during preparation with the exact blocker.

## Status matrix

| Defect, otherwise complete controlled test evidence | PRELIMINARY | REVIEW | COORDINATION | APPROVED | PRODUCTION |
|---|---|---|---|---|---|
| No defect | requested | requested | requested | requested | requested |
| Missing mandatory document | requested/pending | requested/pending | blocked → REVIEW | blocked → REVIEW | blocked → REVIEW |
| Missing exact issue date | requested/pending | requested/pending | blocked → REVIEW | blocked → REVIEW | blocked → REVIEW |
| Expired-at-issue-date regulation | requested/pending | requested/pending | blocked → REVIEW | blocked → REVIEW | blocked → REVIEW |
| Unverified regulation | requested/pending | requested/pending | blocked → REVIEW | blocked → REVIEW | blocked → REVIEW |
| Missing rigging/appendix evidence | pending draft | blocked → PRELIMINARY | blocked | blocked | blocked |
| Missing screen project or verified screen clip | pending draft | existing appendix rules apply | blocked | blocked | blocked |

The positive matrix deliberately uses controlled verified normative test records and generated/hash-verified test PDFs. The shipped registry retains its real unresolved statuses. No test-only bypass exists in production. Real tie scenarios retain the independent expert gate and can be saved only as explicit preliminary drafts with a genuine canonical protocol and no hard rejection.

## RED → GREEN

- Original nine regressions were written before fixes. `tmp/final-hardening-red.log`: 9 tests, 7 assertion failures and one setup error. Corrected the duplicate-showPage test setup and exercised the empty registry without implicit tie rows; `tmp/final-hardening-red-layout.log`: section assertion failure and the actual contents-overflow ValueError. Thus all nine original behaviors were observed RED.
- The public legacy report initially published a forbidden code; `test_legacy_report_cannot_publish_forbidden_reference_code` observed RED, then the common validated/atomic boundary and all 23 legacy PDF/IO tests passed.
- Editor evidence round-trip initially failed (`sling_identification` discarded), then passed after wiring typed load fields.
- Supplemental preparation cases observed RED before their fixes: `test_unsaveable_internal_text_layout_is_rejected_during_preparation`, `test_oversized_rigging_card_is_rejected_during_preparation`, `test_physical_load_card_contents_title_is_checked_during_preparation`.
- Final assembly race and XMP branches observed RED independently: `test_disappeared_mandatory_pdf_cannot_bypass_required_flag_at_render`, `test_forbidden_xmp_metadata_is_scanned_before_replacement`; both then passed, including physical positive production card extraction.
- Unfinished pre-pause focused run was recovered: 51 tests / 195.338 s / OK. Fresh final targeted suite and full discovery are recorded below.
- First full attempt after resumption was interrupted at a legacy fake three-byte PDF test, which opened an unexpected native error dialog after the new physical validator rejected it. Replaced that test fixture with a real generated PDF; no validator was weakened.
- Next full run: 441 tests / 328.166 s / one error, `test_joint_crane_sheet_contains_calculated_sectors`. Its legacy fixture claimed 3 m separation but supplied levels 58/59 m. Corrected the fixture to 58/61 m; original sector and clearance assertions retained. Focused legacy regression passed.

## Commands and final evidence

Every Python/test/build command uses bundled Python:
`C:/Users/Владимир/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe`.
Environment: `PYTHONPATH=05_src;06_tests`, `PYTHONIOENCODING=utf-8`, `TEMP=TMP=<worktree>/tmp/test-temp`.

```text
python -m unittest test_pprk_final_hardening test_app_engine_integration test_pprk_merge -v
python -m unittest discover -s 06_tests -v
python -m compileall -q 05_src tools 06_tests
git diff --check
git diff --cached --check
python 06_tests/test_full_pprk_end_to_end.py --evidence
python tools/build_portable_release.py --runtime <bundled-python-directory> --output tmp/final-hardening-portable-completion
Move-Item -LiteralPath tmp/final-hardening-portable-completion -Destination tmp/pprk-final
<worktree>/tmp/pprk-final/CranePlan_Portable_3.0.1/runtime/python.exe 06_tests/test_full_pprk_end_to_end.py --portable <worktree>/tmp/pprk-final/CranePlan_Portable_3.0.1
```

- Fresh final focused suite: **53/53**, **84.851 s**, exit 0 (`tmp/final-hardening-focused-completion.log`).
- Full final discovery: **446/446**, **342.410 s**, exit 0, no failures/errors/skips (`tmp/final-hardening-full-completion.log`). The prior 444-test run also passed; the intermediate 445-test run was deliberately interrupted after the final legacy-boundary change so the complete suite could restart against the final code.
- Compileall and unstaged whitespace check: exit 0; final staged and unstaged checks both passed after staging, exit 0.
- Evidence PDF: `tmp/task11-evidence/full-pprk.pdf`, **50 pages**, **15,189,892 bytes**, SHA-256 `ae878b2b289fe38708175ceebfebdf2d9b94f6ed830baaf25d71623a68923915`.
- Re-rendered **50/50 pages**, **six contact sheets**. Minimum raster ink ratio `0.008339601257019215`; no blank pages/edge clipping. Inspected all six contact sheets (all pages 1–50) plus full-page 31 (section), 38 (joint schedule), 42 (sling board/table). No clipping, table overlap or modification of canonical clips found. Final regeneration has exactly the same SHA-256 as the inspected PDF. Ordinary short-section whitespace and the intentional expert watermark remain.
- Page map is a literal ordered 50-page oracle: note 5–28 with basis continuation 7 and safety continuation 14; external register 29; calculated sheets 30–38; six canonical clip pages 39–44; contents continuation 45; external foundation 46 and tie pages 47–50. Mixed boxes/rotation/content and all six image pixel identities remain checked.
- Portable ZIP: `tmp/pprk-final/CranePlan_Portable_3.0.1_Windows.zip`, **174,667,848 bytes**, SHA-256 `3aceaf36c727e5b908e8d1d918f75921bfce2bbf4b0e3217a111d10a7871bd22`.
- Own-runtime smoke passed: **8364 files / 6 canonical assets / 50 pages** through public GUI save; CRC, archive/disk inventory, offline library files, application import location and source-PDF/cache/secret-path exclusions passed (`tmp/final-hardening-portable-completion-smoke.log`). Initial execution under the long intermediate output path met the Windows DLL path-length limit; the identical ZIP/release was moved within the worktree to `tmp/pprk-final`, then the packaged runtime completed the smoke. No archive bytes changed.
- The builder used the same 19-file local library evidence input as prior Task 11. The temporary root copy was moved to `tmp/final-hardening-completion-library-input` after path-containment checks, not committed; original library and source reference PDF were not modified.
- Earlier ZIP iterations are superseded; only the above ZIP includes the final common legacy scan boundary.

## Scope and limits

Additive schema-4 fields preserve old positional callers and source projects; no schema rewrite is performed while loading. Missing historical dates/rigging evidence stay missing. No regulatory source was reverified as part of this code change. The ordinary registry's unresolved statuses therefore continue to prevent false advanced releases. Explicit expert tie rules, canonical protocol equivalence, stale-input checks, all-scenario guards, external revision binding, atomic output replacement and rollback are retained. PDF raster-only forbidden content is governed by the canonical reviewed asset bytes and visual QA; no OCR dependency was added. The native GUI save is exercised through the existing headless real workflow fixture, not an exhaustive new manual Tk acceptance test.

Final author self-review: checked the nine brief entries against code, status matrix, physical regressions, full test result and own-runtime payload. No known remaining finding from this brief. Independent integration re-review remains with the parent; no child reviewer was dispatched.
