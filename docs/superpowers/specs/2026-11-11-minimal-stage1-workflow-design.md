# Minimal Stage 1 Workflow Design

## Intent

CranePlan must begin with the engineering problem rather than the PPRk passport.
A designer supplies only calibrated plan/section geometry and at least one site
entrance.  The program applies a standard monolithic-building load case,
proposes unloading geometry, selects one or two tower cranes and produces the
preliminary graphical sheets.  Object identity, approvals, narrative sections
and special loads are deferred until the user accepts an arrangement.

This separation makes the calculation engine independently testable and usable
for approbation while preventing document-completeness fields from suppressing
valid preliminary engineering variants.

## Approved approach

The selected approach is a two-stage workflow:

1. `Расстановка кранов` — minimal inputs, calculation and preliminary graphics.
2. `Комплект ППРк` — passport, safety confirmation, special loads, explanatory
   note, appendices and final release.

Alternatives considered and rejected:

- making current full-form fields optional leaves the first-stage user facing
  irrelevant passport and load-register controls;
- automatic PDF recognition is not evidence-grade and may invent scale,
  contours, storeys or access points.

## Stage 1 required inputs

### Plan

- PDF plan underlay and optional crop;
- two calibration points plus one known distance;
- one closed construction-site boundary;
- one closed external building contour, without interior courtyards/holes in
  this version;
- at least one entrance point snapped to the site boundary; additional points
  are independent alternative entrances.

The entrance is required for automatic unloading-zone design.  An explicitly
selected manual unloading polygon waives the entrance requirement, including
for legacy and cropped plans where the gate is not visible.

### Section

- PDF section underlay and optional crop;
- two calibration points plus one known distance;
- bottom and top reference points, or an equivalent known vertical distance;
- one closed building contour;
- storey count.

The calibrated bottom/top reference points are authoritative for calculation.
The section contour supplies graphical shape and attachment direction.  If its
derived height differs from the authoritative reference-point height by more
than `0.5 m`, Stage 1 shows a review warning and uses the reference-point
height; the mismatch alone does not block the preliminary calculation.

The project name, city, address, author, organization, project code, approval
table, commercial offer, full load register, individual delivery points and
PPRk narrative data are not Stage 1 prerequisites.

## Standard monolithic load case

If the user has not created special loads, Stage 1 automatically uses:

- load mass: `1600 kg`;
- rigging mass: `200 kg`;
- total suspended mass: `1800 kg`;
- destination level: the upper installation horizon derived from the calibrated
  section/building height;
- horizontal requirement: continuous coverage of the complete external
  building polygon.

The standard vertical envelope is:

- safety clearance above the installation horizon: `2.3 m`;
- conditional element height: `3.0 m`;
- short-sling/rigging height: `1.5 m`;
- required hook elevation: upper installation horizon `+ 6.8 m`.

These are visible, versioned engineering defaults.  A special load replaces the
conditional element and rigging dimensions with its own values while retaining
the applicable safety clearance.

The standard case is explicit in the UI, calculation snapshot and report.  It
is a program engineering default, not a claim that every object has the same
real lifting schedule.

## Continuous area coverage

Manual delivery points are not required for the standard case.  For each exact
crane configuration, the verified load chart determines the maximum admissible
radius for `1800 kg`.  A one-crane variant passes horizontal coverage only when
the entire building polygon is contained in its admissible working region.  A
two-crane variant passes when the polygon is contained in the union of the two
admissible regions, subject to all joint-work restrictions.

The engine must verify polygon vertices, edges and interior coverage.  A visual
sampling grid may help candidate search and display, but it is not the final
coverage proof.  Narrow projections may not fall between sampling points.

Coverage is not proved by reach circles alone.  For each crane/unloading
combination the engine constructs the admissible service region reachable by a
safe suspended-load route from the unloading service point under site boundary,
restricted-zone, SOZR, capacity and radial constraints.  The full building
polygon must be contained in that connected service region for one crane, or in
the correctly assigned union of two connected service regions for two cranes.
Representative routes may be drawn for readability, but the proof uses the
region boundary/critical geometry rather than only sampled routes.

When restricted zones have not been supplied or confirmed absent, this route
region is conditional on their absence and the complete result retains the
mandatory preliminary warning.

The highest installation horizon is used for the standard height check.  Lower
floors need no duplicate standard operations because they do not create a more
demanding height case for the same plan radius.  Exact chart, crane height,
free-standing/tie-in and vertical-clearance checks remain mandatory.

## Special loads

Special loads are optional in Stage 1 and available through `Добавить особый
груз`.  Each special load has its own mass, rigging, dimensions, destination
point and height.  Special-load operations are checked in addition to, not
instead of, the standard continuous-coverage case unless the user explicitly
disables the standard case with a recorded engineering reason.

Adding or editing a special load invalidates the chosen calculation and starts
a new Stage 1 calculation.  The existing detailed load register remains part of
Stage 2 for complete PPRk documentation.

## Entrances and unloading zones

Stage 1 uses the separately approved automatic-unloading-zone design:

- minimum one entrance marker, multiple alternative entrances allowed;
- automatic profiles A20 `22 x 7 m`, A16 `19 x 7 m`, rigid truck `14 x 6 m`;
- linked entrance/unloading/crane candidate evaluation;
- one-crane search first;
- two-crane search only if no technically feasible one-crane arrangement exists;
- common unloading zone first for two cranes, then two zones if required;
- access corridor marked preliminary rather than a verified swept path.

The manual unloading polygon remains available and authoritative when manual
mode is selected.

## Restricted zones and preliminary status

Restricted zones are optional for an initial Stage 1 calculation.  When they
have not been drawn or explicitly confirmed absent:

- the calculation may proceed;
- every variant and sheet is marked `ПРЕДВАРИТЕЛЬНО: ЗАПРЕТНЫЕ И ОПАСНЫЕ ЗОНЫ
  НЕ ПОДТВЕРЖДЕНЫ`;
- the result is not final-release ready;
- Stage 2 requires the user either to draw the zones or explicitly confirm that
  none exist, followed by recalculation.

Adding or changing a restricted zone invalidates all prior coverage, logistics,
SOZR and crane-placement evidence.

## Stage 1 calculation order

1. Validate the plan/section calibrations and required contours.
2. Derive building height and upper installation horizon.
3. Create the standard 1800 kg continuous-area requirement.
4. Add optional special-load operations.
5. Generate unloading-zone candidates from every enabled entrance.
6. Search and verify all one-crane combinations.
7. If at least one technically feasible one-crane combination exists, rank and
   return up to three one-crane alternatives; do not run two-crane fallback.
8. Otherwise search common-zone two-crane combinations, then two-zone
   combinations if necessary.
9. Rank up to three variants, retaining structured reasons for every rejection.
10. Generate preliminary graphical sheets for user review.

Missing passport fields, author details, approval data and evidence-only review
flags do not trigger a second crane.  Only technical infeasibility does.

Because minimal Stage 1 has no truthful lift count, it does not calculate or
rank by calendar duration, utilization, commercial cost or claimed speed.
Variants are ranked by technical feasibility, crane count, unloading-zone
count, capacity reserve, height reserve, jib length, safe-route length,
installation/logistics complexity and stable deterministic tie-breakers.  Time,
speed and cost comparisons become available only after quantities or an
explicit lift schedule are supplied.

## Stage 1 outputs

For a one-crane variant:

1. plan with the calibrated underlay, boundary, building, entrance, unloading
   zone, crane, working/admissible coverage and relevant danger/restricted data;
2. section with building contour, crane height, jib level, hook clearance and
   tie-ins where required.

For a two-crane variant:

1. common plan with both cranes and unloading/logistics geometry;
2. section with cranes separated vertically and tie-ins;
3. joint-work schedule/graph.

Up to three alternatives are shown.  Stage 1 sheets use a preliminary title
block with blank object/passport fields and a stable calculation identifier.
They are printable but cannot be represented as a final PPRk.

## User acceptance and Stage 2 transition

The user selects one Stage 1 variant and presses `Перейти к комплекту ППРк`.
Stage 2 then requests:

- project name, address/city, year and project code;
- organization, author, checker, approver and approval table;
- restricted-zone confirmation;
- special/full load details and evidence where applicable;
- commercial data when cost calculation is required;
- narrative choices and final document metadata.

Stage 2 distinguishes two change classes:

- documentary-only fields (name, address, author, organizations, approval
  table, narrative selections and formatting metadata) enrich the PPRk but do
  not invalidate the accepted Stage 1 calculation;
- engineering fields (load/rigging mass or dimensions, destination point or
  height, lift schedule used for time/cost, contours, entrances, unloading or
  storage geometry, restricted zones, crane configuration and calculation
  settings) invalidate it and return the user to Stage 1.

Stage 2 uses the accepted calculation package rather than silently recalculating
from mutable UI state.  Any engineering input change marks that package stale,
returns the user to Stage 1 and requires explicit re-acceptance.

## UI structure

The main workflow exposes two top-level stages rather than six equally weighted
data tabs.

`Этап 1. Расстановка кранов` contains guided plan, section, optional special
loads, calculation, comparison and preliminary-sheet preview.

`Этап 2. Комплект ППРк` remains locked until a Stage 1 variant is accepted.  It
contains passport, safety confirmation, detailed loads, explanatory note,
appendices, sheet preview and release.

Advanced controls remain available but collapsed.  The default path must not
ask the user to create delivery points or confirm the entire standard load
register.

## Data and audit requirements

The Stage 1 calculation snapshot records:

- source PDF identities/crops and calibration coordinates;
- plan and section contours;
- storey count and derived height/horizon;
- standard load/rigging values and their default version;
- entrances and selected unloading proposal;
- restricted-zone confirmation state;
- special loads, if any;
- crane catalog/passport digest, algorithm version and settings;
- selected variant and all verification results.

The Stage 2 package references the accepted immutable Stage 1 snapshot hash.
Blank passport fields are not inserted into the calculation hash until Stage 2.

## Backward compatibility

- Existing projects with manual loads, work points and unloading geometry remain
  loadable and calculable in `расширенный/совместимый` mode.
- Existing fields are not deleted from the project schema.
- A legacy project does not silently acquire the 1800 kg standard case if it has
  a previously accepted explicit operation model; migration shows the chosen
  mode and asks the user before switching.
- Final PPRk release gates remain strict.

## Non-goals

- automatic recognition of contours or storeys from PDF content;
- internal courtyards/holes in the first continuous-coverage model;
- detailed construction traffic or swept-path design;
- automatic assumption that restricted zones are absent;
- final PPRk release from minimal Stage 1 data;
- replacing special engineering lifts with the 1800 kg default.

## Acceptance criteria

- A new project can calculate from the listed minimal plan/section inputs and
  one entrance, without project name, author, load-table confirmation or manual
  delivery points.
- The default calculation explicitly uses `1600 + 200 = 1800 kg`.
- The standard hook requirement is the upper installation horizon plus `6.8 m`
  (`2.3 + 3.0 + 1.5 m`) and those components are visible in the audit data.
- Continuous polygon coverage detects an uncovered narrow projection that a
  coarse grid would miss.
- Continuous service-region verification rejects a building portion that is in
  radius but cannot be reached by a safe connected route from unloading.
- Any technically feasible one-crane variant suppresses two-crane fallback,
  including when only documentary evidence remains incomplete.
- A two-crane variant is generated only after all one-crane technical candidates
  fail.
- Missing restricted-zone confirmation allows only prominently marked
  preliminary sheets and blocks Stage 2 final readiness.
- Additional special loads are checked together with continuous standard
  coverage and invalidate prior results when changed.
- One-crane output has two sheets; two-crane output has three.
- Passport fields are requested only after variant acceptance.
- Documentary-only Stage 2 edits preserve the accepted calculation; engineering
  edits make it stale.
- Any engineering-input change after acceptance makes the package stale and
  requires recalculation/re-acceptance.
- Existing explicit-operation projects retain their prior data and behavior.

## Builder decisions left open

- Exact internal module boundary for analytic polygon-union coverage, provided
  it does not rely on sampling as proof.
- Candidate-search sampling density and performance caps, provided final
  coverage verification remains analytic and deterministic.
- Minor wording, icons and Revit-style visual treatment consistent with the
  existing application.
