# Task 7 report — calculated PPRk sheets and automatic format

## Result

Implemented bundle-driven planning and rendering of calculated PPRk sheets
without a second engineering-calculation path. The renderer consumes one
canonically bound `ScenarioResult`, uses existing plan/section/SOZR/joint-work
primitives, expands logical graphical references to physical sheets before the
contents page is rendered, and appends those sheets in bundle order.

Delivered behavior:

- deterministic smallest-fitting A3/A2/A1 choice with a 1.8 mm text gate and
  fail-closed A1 overflow;
- content bounds include site/building/logistics/restricted polygons, work
  points, complete crane radii, per-crane SOZR points/contours/routes, and all
  accepted crane/jib/tie/building elevations;
- site-plan planning and fallback drawing share the same padded transform, so
  complete radius strokes remain inside the viewport;
- no inferred below/above-zero engineering stages: in the absence of verified
  stage snapshots the single accepted configuration is rendered unchanged;
- one SOZR/route sheet per crane with confirmed SOZR data and a responsive
  drawing viewport beside the fixed-size point table;
- load schedules split deterministically at 24 rows; 100 active loads produce
  five physical sheets rather than unreadable or clipped output;
- every emitted physical sheet is inserted into bundle parts and contents
  exactly once, with stable designations such as `ГЧ-01.1`;
- production report generation invokes `calculated_sheet_page_map()` from the
  actual explanatory-page count and validates the physical order;
- the existing faded raster/vector PDF underlay path is preserved unchanged.

## Canonical scenario binding

`PPRKContext` now transfers the ordered crane models in addition to existing
protocol hashes and verified traces. `compose_pprk()` stores an immutable
calculation binding containing protocol identity and ordered placement
identity/geometry. Bundle report generation matches that binding against the
supplied scenarios and requires exactly one result. Zero or multiple matches
block output. Positional `scenarios[0]` selection has been removed.

Legacy/synthetic bundles without a binding remain compatible only when exactly
one scenario is supplied.

## TDD evidence

Fix-round RED regressions reproduced:

- first scenario rejected/different while the second is the selected scenario;
- duplicate matching scenarios (ambiguous binding);
- invented below/above-zero sheets and modified tie/height values;
- restricted zone at X=1000 m;
- 200 m building and 200 m accepted crane elevation;
- 100 active loads;
- contents/designation parity after physical-sheet expansion.

Focused verification:

```text
python -m unittest 06_tests.test_pprk_sheets -v
Ran 10 tests
OK

python -m unittest 06_tests.test_pprk_sheets 06_tests.test_pprk_context \
  06_tests.test_pprk_composer 06_tests.test_pprk_text_report \
  06_tests.test_sozr_report 06_tests.test_io_pdf_report -v
Ran 77 tests
OK
```

Full-suite verification:

```text
python -m unittest discover -s 06_tests -v
Ran 340 tests in 120.110s
OK
```

`git diff --check` completed without whitespace errors.

## Visual QA

Generated `tmp/task7-qa-a3-a2-a1.pdf`, rendered it with Poppler at 120 dpi,
and inspected all three pages:

1. A3 load schedule: table, frame and stamp readable; no clipping.
2. A2 vertical section: both accepted crane configurations, jib levels, tie P1,
   elevation table, legend and stamp visible without overlap.
3. A1 site plan: full working-radius circles, site/building/logistics polygons,
   crane symbols, legend and stamp remain inside the drawing viewport. A final
   two-metre world-space padding was added after this inspection.

## Scope and limits

- No load chart, placement, tie, route, SOZR or collision value is recalculated
  by the report layer.
- Explicit verified stage snapshots are not yet present in `PPRKContext`, so
  this task deliberately emits one accepted configuration rather than
  fabricating construction stages.
- Exact reference slinging clips remain Task 8 scope.
