# Automatic Unloading-Zone Design

## Intent

Stage 1 must no longer require the user to draw an unloading polygon before the
crane search can start.  The user marks at least one possible site entrance;
CranePlan proposes rectangular unloading zones and evaluates each zone together
with the crane arrangement.  This reduces manual drafting while keeping the
result understandable and editable for an engineer.

The feature serves preliminary crane-placement analysis.  It does not claim to
be a traffic-management project or a final swept-path proof for an articulated
vehicle.

## Current behaviour

- `SiteInput` stores one user-drawn `unloading_zone` polygon.
- the Plan view exposes a manual `6. Зона разгрузки` drawing mode;
- Stage 1 validation rejects a project without at least three unloading-zone
  points;
- Stage 1 creates lift operations from the centroid of that polygon;
- reports draw the polygon but do not preserve how it was selected.

The new workflow must preserve manually drawn zones and old project files.

## Goals

- Require at least one entrance marker and allow several alternative entrances.
- Treat every marker as a separate possible entrance, not as a vertex of one
  route.
- Generate editable rectangular unloading-zone candidates using explicit
  vehicle profiles.
- Evaluate entrance, unloading zone and crane placement as a linked candidate.
- Search one-crane arrangements first and start the two-crane search only when
  no acceptable one-crane arrangement exists.
- Return up to three ranked alternatives and explain why other candidates were
  rejected.
- Show the selected rectangle, vehicle footprint, entrance number and a
  preliminary access corridor on the plan and generated Stage 1 sheet.
- Keep the mathematical process deterministic and suitable for description in
  a dissertation.

## Non-goals

- No detailed swept-path simulation of a tractor and semitrailer in this
  version.
- No guarantee that an external public-road approach is legal or physically
  available.
- No modelling of the cab or prohibition of a suspended load passing above the
  vehicle.
- No automatic design of permanent or temporary roads, pavement strength,
  gradients, drainage or traffic-control measures.
- Storage zones remain user-provided; this design does not auto-size them.
- The algorithm does not simultaneously optimize every continuous coordinate.

## Anti-goals

- Do not label the proposed rectangle as a universal normative unloading-zone
  dimension.
- Do not silently manufacture an entrance when the user has supplied none.
- Do not accept a geometrically attractive zone that the chosen crane cannot
  serve.
- Do not erase or reinterpret an unloading zone saved by an earlier version.
- Do not hide the vehicle profile, design allowances or rejection reasons.

## Constraints and engineering defaults

Russian vehicle limits provide the transport envelope, not a statutory
unloading-zone rectangle.  The program therefore distinguishes the vehicle
footprint from the editable engineering working rectangle.

Initial profiles, tried from largest to smallest:

| Profile | Vehicle footprint used for display | Working rectangle |
|---|---:|---:|
| A20 articulated vehicle | 20.0 x 2.6 m | 22.0 x 7.0 m |
| A16 articulated vehicle | 16.5 x 2.6 m | 19.0 x 7.0 m |
| Rigid truck | 12.0 x 2.6 m | 14.0 x 6.0 m |

The dimensions are versioned, visible and editable project defaults.  They are
not presented as direct normative quotations.  The default entrance opening is
6.0 m and is editable per entrance.

The access corridor is a preliminary geometric envelope based on the selected
profile and simplified turning data.  Its status is `PRELIMINARY`, never
`VERIFIED`, until a future detailed vehicle-motion module exists.

## Approaches considered

### 1. Place one rectangle near a selected entrance

This is fast and simple but does not test whether a crane can serve the zone or
whether the rectangle conflicts with the rest of the site.  Rejected because it
only moves the present manual error to an automatic default.

### 2. Sequential linked-candidate search — selected

Generate a finite set of unloading poses from each entrance, filter their site
geometry, then evaluate crane placements for each surviving pose.  This keeps
the search explainable, deterministic and bounded while coupling the unloading
decision to crane reach and capacity.

### 3. Fully continuous joint optimization

Optimize entrances, roads, zones, stores and cranes in one continuous model.
This may become a later research direction, but it is too opaque and expensive
for the current testable Stage 1 core.

## Project data

Add persistent domain objects equivalent to:

- `SiteEntrance`: stable ID, point on the site boundary, opening width, enabled
  flag, user label and source (`USER_MARKED`);
- `VehicleProfile`: stable ID, display name, vehicle length/width, working-zone
  length/width and preliminary turning parameters;
- `UnloadingZoneProposal`: stable ID, entrance ID, profile ID, oriented
  rectangle, vehicle footprint, preliminary access corridor, orientation,
  generation status and diagnostics;
- `UnloadingZoneSelection`: selected proposal ID plus whether it was accepted,
  moved, rotated or resized by the user.

The exact class placement and serialization shape are builder decisions, but
the persisted project must retain stable IDs and enough provenance to reproduce
the result.

Backward compatibility:

- an existing non-empty `site.unloading_zone` loads as a `MANUAL_LEGACY`
  selection and remains usable;
- a saved manual or legacy zone has authority until the user explicitly selects
  automatic design; entrance markers do not silently replace it or compete with
  it during calculation;
- switching to automatic design preserves the manual geometry in the project so
  that the user can switch back without redrawing it;
- missing entrance fields in old files default to an empty list;
- saving an old project after calculation writes the new schema without losing
  its original unloading polygon.

## Plan interaction

Replace the current mandatory manual-only workflow with:

1. `Въезд` mode: one click is snapped to the nearest site-boundary segment.
2. Every click creates an independent entrance `В-1`, `В-2`, and so on.
3. At least one enabled entrance is required for automatic design.
4. An entrance can be selected, moved along the boundary, disabled, deleted or
   assigned a different opening width.
5. `Предложить разгрузку` generates candidates and displays them without
   starting the full crane calculation.
6. The calculation can also generate them automatically if none were generated
   explicitly.
7. A selected proposal remains movable, rotatable and resizable.  Any edit
   changes its source to `USER_ADJUSTED` and triggers recalculation.
8. The existing manual polygon tool remains available as `Нарисовать вручную`.

An edited automatic rectangle retains its vehicle-profile association.  It must
still contain the oriented vehicle footprint and satisfy the profile allowances.
If the user needs a smaller or arbitrary outline, they must choose another
profile or switch explicitly to manual mode; the program must not continue to
report a profile that no longer fits.

Drawing conventions:

- entrance: numbered gate marker and inward arrow;
- vehicle footprint: thin dashed outline;
- working rectangle: solid orange outline with translucent fill;
- access corridor: lighter translucent outline and `предварительно` label;
- rejected candidates: hidden by default but available in diagnostics;
- dimensions and profile name appear when the proposal is selected.

## Candidate generation

For each enabled entrance and each vehicle profile, largest first:

1. Snap the entrance to the boundary and calculate the inward normal from the
   building-site polygon.
2. Generate a bounded deterministic set of poses using longitudinal and
   perpendicular orientations plus small permitted offsets and rotations.
3. Construct the working rectangle, vehicle footprint and preliminary access
   corridor.
4. Reject a pose if its working rectangle is outside the site, intersects the
   building, a full-exclusion zone, or a crane no-installation zone.
5. Reject a pose if the preliminary corridor has no geometrically continuous
   connection from the entrance to the rectangle.
6. Keep the reason and geometric witness for every rejection.

The builder may select the exact sampling step after profiling, but it must be
versioned and deterministic.  Candidate caps are required per entrance/profile
to prevent a combinatorial explosion.

## Linked crane search

For every surviving unloading proposal:

1. Materialize its rectangle as the temporary Stage 1 unloading zone.
2. Expand lift/logistics operations using the zone's defined service point,
   initially its centroid.
3. Run the one-crane candidate search and verification.
4. Keep feasible linked candidates and rank them.
5. If at least one technically feasible one-crane arrangement exists, return up
   to three one-crane alternatives and do not start the two-crane fallback.
6. Only if no technically feasible one-crane arrangement exists, run the
   two-crane search.

Here `technically feasible` means that site geometry, crane placement, exact
load-chart capacity, height/clearance and required logistics routes pass.  A
missing evidence document, expert-review flag or accepted preliminary-access
warning may limit readiness or release, but must not cause the optimizer to add
a second crane to an otherwise technically valid arrangement.

For two cranes:

- first search for one common unloading rectangle serviceable within the
  accepted logistics model;
- if none exists, permit two generated rectangles, normally one per crane;
- also permit unloading by one crane and later collection from a user-defined
  storage zone by the other crane;
- suspended direct handoff between cranes remains forbidden.

With two separate rectangles, each rectangle is bound to one crane placement.
The optimizer partitions the active point/load operations between those
crane/rectangle pairs using reach, exact capacity, route feasibility and the
ranking objective.  Every operation has exactly one unloading source and one
responsible crane for that leg.  The assignment is printed in the variant
details for engineering review; the current version does not add a separate
manual per-load reassignment editor.  A storage transfer is represented as two
landed operations with independently assigned cranes, never as a suspended
handoff.

This unloading-zone design composes with the separate Stage 1 logistics design;
it does not weaken exact crane-chart, geometry, route or evidence checks.

## Ranking

Rank linked candidates lexicographically by safety/readiness first and the
existing user priority second.  Within an otherwise equal readiness class,
prefer:

1. one crane over two cranes;
2. one unloading zone over two;
3. fewer logistics legs and intermediate storage operations;
4. the larger vehicle profile, because it preserves broader delivery access;
5. shorter entrance-to-zone preliminary travel;
6. shorter crane delivery paths and better capacity reserve;
7. deterministic stable IDs as the final tie-breaker.

The existing `баланс / стоимость / скорость` priority may reorder economic and
productivity terms but must not outrank safety or engineering feasibility.

## Validation and diagnostics

Automatic mode replaces `UNLOAD_ZONE_MISSING` with entrance/proposal-specific
checks:

- `SITE_ENTRANCE_MISSING`: no enabled entrance and no accepted manual zone;
- `ENTRANCE_NOT_ON_BOUNDARY`: marker cannot be snapped within tolerance;
- `UNLOAD_PROFILE_NO_FIT`: no working rectangle of the profile fits;
- `UNLOAD_ACCESS_PRECHECK_FAILED`: simplified corridor is discontinuous or
  intersects a blocking object;
- `UNLOAD_CRANE_UNREACHABLE`: site geometry fits but no crane candidate serves
  the required lifts;
- `UNLOAD_CANDIDATES_EXHAUSTED`: all entrance/profile combinations failed.

Every message shown to the user must be Russian, name the entrance/profile and
suggest the next useful action.  Full structured diagnostics remain available
on the calculation tab rather than in an oversized modal dialog.

The preliminary access result must state that detailed vehicle access requires
engineering confirmation.  The user may accept a warning with a non-empty
comment, but cannot override building, site-boundary, full-exclusion or
crane-capacity failures.

## Output and reporting

The Stage 1 plan sheet includes the selected entrance(s), numbered unloading
rectangle(s), vehicle footprint(s), dimensions, orientation arrows and
preliminary access corridor(s).  The comparison table includes profile,
working-zone dimensions, entrance, number of cranes, number of unloading zones,
route status and warnings.

The explanatory text identifies generated dimensions as CranePlan engineering
defaults and records any user edits.  It does not call them mandatory normative
dimensions.  A manually accepted preliminary-access warning and its comment
are included in the audit data; an empty comment is not published.

## Acceptance criteria

- A new project with a boundary, building and one entrance can reach Stage 1
  search without a manually drawn unloading polygon.
- Multiple entrances produce independently identified candidates.
- A20 is tried before A16, then the rigid truck; smaller profiles are used only
  when needed or score better after a larger profile is rejected.
- A linked candidate is never reported feasible if its unloading rectangle is
  geometrically invalid or unserviceable by its crane arrangement.
- One-crane search completes before two-crane fallback begins.
- A two-crane result prefers one common unloading zone and uses two only when
  the common-zone search fails.
- Evidence/release incompleteness alone never triggers the two-crane fallback.
- In a two-zone result every operation has one explicit source-zone and crane
  assignment, and the assignment is visible in the variant details.
- Up to three alternatives are returned with stable ranking and explicit
  rejection summaries.
- Manual move/rotate/resize invalidates the old result and recalculates.
- An edited automatic rectangle cannot become smaller than its associated
  oriented vehicle footprint while still retaining that profile label.
- Old project files with a manual unloading polygon still load, calculate and
  save without data loss.
- Generated plan/report graphics remain stable under zoom and PDF export.
- Unit, integration, persistence, GUI and report tests cover the new workflow.

## Builder decisions left open

- Exact candidate sampling distances/angles and performance caps, established
  through profiling while preserving deterministic results.
- Internal module boundaries for proposal generation and linked-search
  orchestration.
- The simplified corridor geometry implementation, provided its status remains
  explicitly preliminary.
- Minor colours and line weights consistent with the existing Revit-style UI
  and GOST-oriented report output.
