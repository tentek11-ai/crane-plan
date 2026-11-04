import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "05_src"))

from crane_plan.engine.domain import SourceKind, SourceLocator  # noqa: E402
from crane_plan.engine.integration import IntegrationStatus, ScenarioVerificationV21  # noqa: E402
from crane_plan.engine.verification import VerificationCheck, VerificationReport, VerificationStatus  # noqa: E402
from crane_plan.models import (  # noqa: E402
    LiftRoute,
    Load,
    Placement,
    ProjectInput,
    RestrictedZone,
    RestrictedZoneKind,
    RouteAlternative,
    RouteWaypoint,
    SOZRPlan,
    SOZRPoint,
    SOZRRestrictionClass,
    ScenarioResult,
    SiteInput,
    WorkPoint,
)
from crane_plan.pprk_context import PPRKValueTrace, build_pprk_context  # noqa: E402


SOURCE = SourceLocator(SourceKind.PASSPORT, "LIEBHERR-130-ECB", "load chart p.12")


def _fixture():
    route = LiftRoute(
        "OP-W1-L1",
        (
            RouteWaypoint(-8.0, 0.0, 18.0, "hoist"),
            RouteWaypoint(8.0, 0.0, 34.0, "slew"),
        ),
        34.0,
        (RouteAlternative("direct", True, 3.5, 24.0),),
        "route-input-hash",
    )
    sozr = SOZRPlan(
        "CR-1",
        45.0,
        (),
        (),
        (
            SOZRPoint(
                "ОТ1",
                12.0,
                3.0,
                14.0,
                31.0,
                SOZRRestrictionClass.PERMANENT,
                "RZ-1",
                16.0,
                "запрет",
            ),
        ),
        (route,),
        "SOZR-1.0",
        crane_x=0.0,
        crane_y=0.0,
    )
    placement = Placement(
        "CR-1",
        "Liebherr 130 EC-B 6",
        0.0,
        -8.0,
        [0],
        31.0,
        36.0,
        jib_length_m=45.0,
        max_free_standing_height_m=44.4,
        accepted_crane_height_m=63.4,
        tie_in_levels_m=[38.4],
        tie_in_stage_sections=[4],
        total_additional_sections=4,
        required_tie_length_m=12.0,
        sozr_plan=sozr,
    )
    project = ProjectInput(
        "Жилой дом",
        "Москва",
        2026,
        "",
        "",
        -3.0,
        30.0,
        SiteInput(
            [(-30, -30), (30, -30), (30, 30), (-30, 30)],
            [(-5, -5), (5, -5), (5, 5), (-5, 5)],
            restricted_zones=[
                RestrictedZone(
                    "RZ-1",
                    "ЛЭП",
                    RestrictedZoneKind.HEIGHT_OBSTACLE,
                    [(10, -2), (14, -2), (14, 2), (10, 2)],
                    16.0,
                    source_refs=["План стройплощадки"],
                )
            ],
            unloading_zone=[(-20, -4), (-16, -4), (-16, 4), (-20, 4)],
            storage_zones=[[(-14, -4), (-10, -4), (-10, 4), (-14, 4)]],
        ),
        [Load("Щит опалубки", 1800.0, 120.0, 3.0, 1.2, 2.8, lifts=24)],
        [WorkPoint(8.0, 0.0, 30.0, 0)],
        organization="ООО Генподрядчик",
        project_code="ППРк-01",
        restricted_zones_confirmed=True,
        loads_verified=True,
    )
    scenario = ScenarioResult(
        "PASS",
        [placement],
        [],
        [],
        total_active_lifts=24,
        accounted_lifts=24,
        routes=[route],
    )
    checks = (
        VerificationCheck("REACH", True, 29.5, 45.0, "m", "OP-W1-L1", "CR-1", (SOURCE,)),
        VerificationCheck("CAPACITY_INSUFFICIENT", True, 1920.0, 2350.0, "kg", "OP-W1-L1", "CR-1", (SOURCE,)),
        VerificationCheck("HEIGHT", True, 34.3, 44.4, "m", "OP-W1-L1", "CR-1", (SOURCE,)),
    )
    protocol = SimpleNamespace(
        run_id="RUN-1",
        input_sha256="a" * 64,
        result_sha256="b" * 64,
        algorithm_version="3.0.1",
        verification=VerificationReport(VerificationStatus.VALID, checks),
    )
    verification = ScenarioVerificationV21(
        0,
        IntegrationStatus.VERIFIED,
        True,
        (),
        SimpleNamespace(verification=protocol.verification),
        protocol,
    )
    return project, scenario, verification


class PPRKContextTests(unittest.TestCase):
    def test_builds_object_identity_and_template_values(self):
        project, scenario, verification = _fixture()

        context = build_pprk_context(project, scenario, verification)

        self.assertEqual(context.object_name, "Жилой дом")
        self.assertEqual(context.object_address, "Москва")
        self.assertEqual(context.project_code, "ППРк-01")
        self.assertEqual(context.crane_ids, ("CR-1",))
        self.assertEqual(context.operation_ids, ("OP-W1-L1",))
        self.assertEqual(context.values["crane_count"], 1)
        self.assertEqual(context.values["crane_model"], "Liebherr 130 EC-B 6")
        self.assertEqual(context.values["building_height_m"], 33.0)
        self.assertEqual(context.values["storage_zone_count"], 1)

    def test_capacity_reach_and_height_come_from_verification_not_recalculation(self):
        project, scenario, verification = _fixture()
        scenario.placements[0].max_radius_m = 31.0

        context = build_pprk_context(project, scenario, verification)

        self.assertEqual(context.trace("reach.required_m", "OP-W1-L1", "CR-1").value, 29.5)
        self.assertEqual(context.trace("capacity.required_kg", "OP-W1-L1", "CR-1").value, 1920.0)
        self.assertEqual(context.trace("capacity.available_kg", "OP-W1-L1", "CR-1").value, 2350.0)
        self.assertEqual(context.trace("height.required_m", "OP-W1-L1", "CR-1").value, 34.3)
        self.assertEqual(context.trace("height.available_m", "OP-W1-L1", "CR-1").value, 44.4)
        self.assertEqual(context.values["work_radii_m"], (29.5,))

    def test_traces_configuration_ties_zones_sozr_routes_and_lifts(self):
        project, scenario, verification = _fixture()

        context = build_pprk_context(project, scenario, verification)

        expected_fields = {
            "crane.jib_length_m",
            "crane.accepted_height_m",
            "crane.tie_level_m",
            "crane.tie_stage_sections",
            "load.mass_kg",
            "load.rigging_kg",
            "load.lift_count",
            "restricted_zone.height_m",
            "sozr.point.x_m",
            "sozr.point.y_m",
            "sozr.point.bearing_deg",
            "sozr.point.radius_m",
            "route.transport_hook_height_m",
            "route.waypoint.hook_height_m",
        }
        self.assertTrue(expected_fields.issubset({trace.field_id for trace in context.traces}))
        numeric_traces = [trace for trace in context.traces if isinstance(trace.value, (int, float)) and not isinstance(trace.value, bool)]
        self.assertTrue(numeric_traces)
        for trace in numeric_traces:
            with self.subTest(field_id=trace.field_id):
                self.assertTrue(trace.source)
                self.assertTrue(trace.rule)
                self.assertTrue(trace.algorithm_version)
        self.assertEqual(context.values["tie_levels_m"], (38.4,))
        self.assertEqual(context.values["tower_sections"], (4,))
        self.assertIn("ОТ1", context.values["sozr_points"])
        self.assertIn("OP-W1-L1", context.values["route_register"])

    def test_missing_protocol_is_explicit_and_never_invented(self):
        project, scenario, verification = _fixture()
        verification = ScenarioVerificationV21(
            0,
            IntegrationStatus.EXPERT_REVIEW_REQUIRED,
            False,
            ("нет протокола",),
            None,
            None,
        )

        context = build_pprk_context(project, scenario, verification)

        self.assertTrue(any(issue.code == "PPRK_PROTOCOL_REQUIRED" for issue in context.completeness_issues))
        missing = context.trace("verification.protocol", "", "")
        self.assertIsNone(missing.value)
        self.assertFalse(missing.verified)
        self.assertNotIn(0, context.values["work_radii_m"])

    def test_trace_rejects_untraceable_numeric_value(self):
        with self.assertRaises(ValueError):
            PPRKValueTrace("x", 1.0, "m", "", "", "")


if __name__ == "__main__":
    unittest.main()
