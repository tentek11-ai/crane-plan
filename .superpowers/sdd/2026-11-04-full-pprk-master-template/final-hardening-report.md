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

## Integration re-review: round 2

Base: `bd5ae1bb47e5f65cb49a25f9ad42a629121354a3`. The independent integration review rejected that revision with two Critical and seven Important findings. This section supersedes the affected round-1 assertions above. One new completion commit retains both earlier commits unchanged; no merge, push, publication or delegation.

### Resolution of all nine findings

1. **Critical / joint clearance:** the common section/schedule guard requires finite actual jib levels, finite nonnegative reported separation and structural height, a finite minimum clearance of at least 1 m, actual separation at least structure plus that minimum, consistent reported separation, and the actual higher-crane ordering. The minimum comparison has no tolerance that could admit a subminimum gap. Invalid priority indices also fail. The guard runs before preparation, saveability and both public PDF paths, so a preliminary fallback cannot print a negative clearance. The 32.4/42.4 m, structure 12 m case rejects at the real GUI boundary atomically. Valid section/schedule physical assertions remain. Bundle validation binds the canonical selected scenario; a separate RED→GREEN regression preserves a valid selection when an unrelated rejected scenario has invalid geometry.
2. **Critical / route screen:** authoritative passed `DANGER_ZONE_PROTECTED` and `DANGER_ROUTE_PROTECTED` checks both transfer `PROTECTIVE_SCREEN`. The existing composer then includes the canonical screen sheet and requires verified `protective_screen_project`. A physical public-GUI draft includes both the screen and pending project; production without the project is blocked. Existing verified-asset gates remain.
3. **Vector underlays:** plan and section source PDFs are scanned before rasterization in preparation and public `generate_report`, for bundle and legacy paths. Both source text and PDF metadata are inspected. A neutral filename containing vector `27.06-23` rejects before output, with prior project/protocol/revisions/PDF bytes preserved. There is no OCR: raster-only source content still needs visual review, as documented in README and guide.
4. **Entity XMP:** XMP is XML-parsed after raw validation, and decoded text nodes and attributes are scanned. Numeric character references and text split across XML nodes cannot hide forbidden tokens. DTD/entity declarations and malformed XML fail closed. External page-level XMP containing `27.06&#45;23` rejects physically and at GUI save, even with a matching previously recorded file hash. Forbidden external content is fatal in drafts too, rather than being silently downgraded to a pending attachment.
5. **Nine-column registry:** the on-disk CSV now has one explicit nine-column schema, including separate `verification_status` and `software_status`. All original fields/notes are retained. The original REG-007/008/009 nine-field rows now bind their locator, implementation status, summary and full note correctly; eight-field rows gain only an explicit verification classification copied from an existing source-verification flag or `UNVERIFIED_STATUS`. No source was reverified and no unresolved record was promoted. Header/row ambiguity raises; only explicit source-verification statuses permit advanced release. Physical public-GUI extraction checks the corrected fields/notes.
6. **Exact date and title:** validity is evaluated against the exact persisted `issue_date`. The physical title now prints it and derives its displayed year from it. A separately supplied conflicting `issue_year` raises `PPRK_ISSUE_YEAR_MISMATCH` for advanced statuses. The 2026-09-25 / 2028 example prints 2026 and the exact date in a draft, and cannot reach production. The year cannot extend a regulation's validity.
7. **Explicit approval roles:** additive `ApprovalSlot.role` is editable and persisted. Exact legacy position labels such as `Проверил` and `Утвердил` also identify the role without inventing it. Exactly one meaningful named signer per role supplies the frozen stamp requisites; the project manager never fills either role implicitly. Missing/duplicate roles remain blank and create `PPRK_APPROVAL_ROLE_REQUIRED` at APPROVED/PRODUCTION, matching the existing approval-scope policy. All eight approval rows and entered signatures remain preserved. Public physical PDFs prove distinct checker/approver stamps and no manager substitution; missing role rejects atomically.
8. **Rigging sentinels:** normalized whitespace, punctuation, brackets and placeholder variants (`НЕ ЗАПОЛНЕНО`, `Не заполнена`, `Н/Д`, `None`, etc.) are not meaningful evidence even when `rigging_verified=True`. All three rigging text fields share this gate. A physical public draft stays `НЕ ПОДТВЕРЖДЕНО`; production rejects. The separate 18-case sentinel matrix also covers zero-width whitespace. Historical missing data stays missing/unconfirmed.
9. **Actual external contents:** one formatter supplies the exact title / document ID / source-page strings to both preparation and final physical contents. Preparation measures every accepted external page string with the production cell fitter. A 400-W ID fails in `prepare_release` before `require_saveable_release` can approve or any public GUI output changes. Existing multi-page/multi-contents and 38-load physical regressions remain passing.

### Round-2 status matrix

All rows assume otherwise complete, genuine protocol-bound controlled evidence. The real unresolved registry is never bypassed in production.

| Defect | PRELIMINARY | REVIEW | COORDINATION | APPROVED | PRODUCTION |
|---|---|---|---|---|---|
| Invalid joint geometry/order | fatal | fatal | fatal | fatal | fatal |
| Forbidden vector underlay / decoded external XMP | fatal | fatal | fatal | fatal | fatal |
| Oversized actual contents string | fatal | fatal | fatal | fatal | fatal |
| Ambiguous regulation CSV schema/row | fatal | fatal | fatal | fatal | fatal |
| Screen project absent/unverified, clip verified | pending | pending | blocked | blocked | blocked |
| Required screen clip absent/unverified | pending draft | blocked | blocked | blocked | blocked |
| Missing/invalid exact date, conflicting title year | pending; date-derived year | pending; date-derived year | blocked | blocked | blocked |
| Expired/unverified regulation | pending | pending | blocked | blocked | blocked |
| Missing explicit checker/approver | blank/pending | blank/pending | blank/pending | blocked | blocked |
| Sentinel/missing rigging evidence | unconfirmed draft | blocked | blocked | blocked | blocked |

The earlier five-status physical/status matrix remains covered by `test_status_matrix_rejects_unverified_expired_or_missing_required_evidence`. The new module adds public GUI, physical PDF and byte-preservation assertions for every round-2 finding. Its atomic helper preserves both prior preliminary and production PDFs plus all other project files.

### Round-2 RED → GREEN and verification

- Initial nine regressions: `tmp/hardening-r2-red.log`, 9 tests / 49.194 s, 11 assertion failures and one missing-screen `KeyError`, reproducing all nine findings. The error was the intended missing canonical screen sheet, not fixture setup. First corrected run: 9/9 / 114.702 s (`hardening-r2-green-first.log`).
- Sentinel extension: 12 failing subcases before the common meaningful-text gate; then 20/20 / 4.492 s including composer compatibility (`hardening-r2-sentinel-compat-green.log`).
- Canonical selected-scenario extension: one RED error before binding the geometry guard, then 1/1 / 19.446 s (`hardening-r2-selected-green.log`).
- Final boundary self-review: the new structure 9.0005 m subcase reproduced acceptance of a 0.9995 m gap (1 failure / 1.789 s). Removed the minimum comparison's 1 mm tolerance, then 1/1 / 1.174 s (`hardening-r2-minimum-red.log`, `hardening-r2-minimum-green.log`). All final suites/builds below were restarted after that last production change. An earlier 11/11 / 136.967 s run had also verified the strengthened helper preserves both old PDF names.
- Additional data/migration audit compared every original field of all 13 CSV rows with the normalized records, rejected three ambiguous header/row shapes, confirmed an old role-less approval remains role-less, and round-tripped explicit checker/approver roles; all assertions passed.
- Compatibility pass: 87 tests with one stale title-field oracle missing the newly printed `issue_date`; updated the oracle without relaxing behavior. An early full run was deliberately interrupted before final physical evidence assertions were refreshed; it is not counted as a completed verification.
- Fresh focused after the strict-minimum fix: **48/48 / 228.090 s / OK**, exit 0 (`tmp/hardening-r2-focused-completion.log`).
- Fresh full discovery after the strict-minimum fix: **457/457 / 488.381 s / OK**, exit 0, no failures/errors/skips (`tmp/hardening-r2-full-completion.log`).
- `python -m compileall -q 05_src tools 06_tests`, `git diff --check` and `git diff --cached --check`: exit 0 after the strict-minimum fix.

Exact commands (the same bundled Python and worktree-local TEMP/TMP used above):

```text
python -m unittest test_pprk_final_round2 test_pprk_final_hardening test_pprk_merge -v
python -m unittest discover -s 06_tests -v
python -m compileall -q 05_src tools 06_tests
git diff --check
git diff --cached --check
python 06_tests/test_full_pprk_end_to_end.py --evidence
python tools/build_portable_release.py --runtime C:/Users/Владимир/.cache/codex-runtimes/codex-primary-runtime/dependencies/python --output tmp/pprk-r2-final
tmp/pprk-r2-final/CranePlan_Portable_3.0.1/runtime/python.exe 06_tests/test_full_pprk_end_to_end.py --portable <worktree>/tmp/pprk-r2-final/CranePlan_Portable_3.0.1
```

- Evidence: `tmp/task11-evidence/full-pprk.pdf`, **50 pages / 15,191,640 bytes**, SHA-256 `5033ae3735cb15a4aa9ab1ad529acec4dde96c7a6d4eb59b69093610d0444c99`. Regenerated and rendered after the strict-minimum fix; SHA is identical to the visually inspected PDF. The exact-date fixture and corrected registry preserve the literal 50-page map; the basis continuation anchor is updated to its actual retained source note.
- Rendered **50/50**, six contact sheets inspected; minimum ink ratio `0.008339601257019215`. Full-page title/date, basis register/continuation, section, joint schedule and rigging board were also inspected. No new clipping/overlap; intentional expert watermark and ordinary short-section whitespace remain.
- Portable: `tmp/pprk-r2-final/CranePlan_Portable_3.0.1_Windows.zip`, **174,671,159 bytes**, SHA-256 `9b58c49a48c5e217ddc8116a0d6a87e3b023f1a1f076d0e7046c78de5367b605`. Own-runtime smoke passed, exit 0: **8364 files / six canonical assets / 50-page public-GUI save**, including CRC, disk/archive inventory, offline library and excluded-source/cache/secret-path checks (`tmp/hardening-r2-portable-completion-smoke.log`). Byte comparison confirms all **44 Python modules**, README, packaged guide and registry match current worktree (**47 files**). Earlier `tmp/pprk-r2` ZIP is superseded by the strict-minimum fix.
- Temporary 19-file library evidence input was copied from the prior local input for the builder, then moved to `tmp/hardening-r2-final-library-input` after absolute containment checks. Original library and source reference PDF were not modified. No network or OCR dependency was added.

Author self-review covers the public save boundary, canonical bundle binding, legacy rasterization/report path, atomic source inspection and final publication, approval migration, real CSV fields, exact date, and contents preparation/assembly. Independent integration re-review remains with the parent.
