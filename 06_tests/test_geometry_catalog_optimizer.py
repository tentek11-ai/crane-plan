import json
import math
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "05_src"))

from crane_plan.catalog import allowed_capacity_kg, load_catalog  # noqa: E402
from crane_plan.geometry import distance_to_polygon, point_in_polygon, section_contour_height  # noqa: E402
from crane_plan.models import (  # noqa: E402
    CalculationInputMode,
    CraneConfiguration,
    Load,
    Placement,
    ProjectInput,
    SiteInput,
    WorkPoint,
)
from crane_plan.optimizer import _pair_frontier, optimize  # noqa: E402
from crane_plan.user_cranes import add_user_crane  # noqa: E402


class GeometryTests(unittest.TestCase):
    square = [(0, 0), (10, 0), (10, 10), (0, 10)]

    def test_point_inside_and_outside(self):
        self.assertTrue(point_in_polygon((5, 5), self.square))
        self.assertFalse(point_in_polygon((11, 5), self.square))

    def test_distance_to_boundary(self):
        self.assertEqual(distance_to_polygon((5, 5), self.square), 5)

    def test_section_height_is_extent_not_absolute_top_coordinate(self):
        contour = [(0, 2.95), (12, 2.95), (12, 33.95), (0, 33.95)]

        self.assertAlmostEqual(section_contour_height(contour), 31.0)


class CatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_catalog(ROOT / "02_processed_data/cranes/crane_configurations.json")

    def test_priority_130_ecb_6_first(self):
        self.assertEqual(self.catalog[0].model, "130 EC-B 6")

    def test_verified_catalog_contains_ecb_and_ech_fallbacks(self):
        models = {item.model for item in self.catalog}
        self.assertIn("150 EC-B 8 Litronic", models)
        self.assertIn("280 EC-H 12 Litronic", models)

    def test_capacity_interpolates_conservatively(self):
        self.assertAlmostEqual(allowed_capacity_kg(self.catalog[0], 28.75), 5550)

    def test_outside_jib_is_zero(self):
        self.assertEqual(allowed_capacity_kg(self.catalog[0], 61), 0)

    def test_user_catalog_is_merged_after_verified_configurations(self):
        with tempfile.TemporaryDirectory() as tmp:
            user_path = Path(tmp) / "user_cranes.json"
            added = add_user_crane(
                user_path,
                {
                    "manufacturer": "Test",
                    "model": "Manual 10",
                    "jib_length_m": 20,
                    "max_capacity_kg": 2000,
                    "max_free_standing_hook_height_m": 30,
                    "capacity_curve": ((5, 2000), (20, 500)),
                },
            )

            catalog = load_catalog(
                ROOT / "02_processed_data/cranes/crane_configurations.json",
                user_path,
            )

            self.assertEqual(catalog[-1].id, added["id"])
            self.assertEqual(catalog[-1].model, "Manual 10")
            self.assertIn("USER_INPUT", catalog[-1].source)
            self.assertEqual(catalog[0].model, "130 EC-B 6")

    def test_edited_user_json_cannot_claim_verified_priority_or_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            user_path = Path(tmp) / "user_cranes.json"
            add_user_crane(
                user_path,
                {
                    "manufacturer": "Test",
                    "model": "Tampered",
                    "jib_length_m": 20,
                    "max_capacity_kg": 2000,
                    "max_free_standing_hook_height_m": 30,
                    "capacity_curve": ((5, 2000), (20, 500)),
                },
            )
            data = json.loads(user_path.read_text(encoding="utf-8"))
            data["configurations"][0]["priority"] = -100
            data["configurations"][0]["source"] = "VERIFIED"
            user_path.write_text(json.dumps(data), encoding="utf-8")

            catalog = load_catalog(
                ROOT / "02_processed_data/cranes/crane_configurations.json",
                user_path,
            )

            self.assertEqual(catalog[-1].model, "Tampered")
            self.assertGreaterEqual(catalog[-1].priority, 1000)
            self.assertIn("USER_INPUT", catalog[-1].source)


class OptimizerTests(unittest.TestCase):
    def test_candidate_point_generator_is_not_eagerly_drained_after_cancellation(self):
        project = ProjectInput(
            "Стандартная площадь", "Москва", 2026, "", "", 0, 10,
            SiteInput(
                [(-15, -15), (15, -15), (15, 15), (-15, 15)],
                [(-5, -5), (5, -5), (5, 5), (-5, 5)],
                min_crane_to_building_m=1,
                max_crane_to_building_m=10,
            ),
            [],
            [],
            calculation_input_mode=CalculationInputMode.STANDARD_AREA,
        )
        crane = CraneConfiguration(
            "test", "130 EC-B 6", 1, 60, 6000, 44.4,
            ((0, 6000), (60, 1800)), "test",
        )
        consumed = []

        def points():
            for index in range(100):
                consumed.append(index)
                yield (float(index), 0.0)

        result = optimize(project, [crane], candidate_points=points(), checkpoint=lambda: True)

        self.assertEqual(result, [])
        self.assertLessEqual(len(consumed), 1)

    def test_standard_area_reports_capacity_when_legal_bases_exist_but_chart_is_insufficient(self):
        project = ProjectInput(
            "Стандартная площадь", "Москва", 2026, "", "", 0, 10,
            SiteInput(
                [(-15, -15), (15, -15), (15, 15), (-15, 15)],
                [(-5, -5), (5, -5), (5, 5), (-5, 5)],
                min_crane_to_building_m=1,
                max_crane_to_building_m=10,
            ),
            [],
            [],
            calculation_input_mode=CalculationInputMode.STANDARD_AREA,
        )
        crane = CraneConfiguration(
            "test", "130 EC-B 6", 1, 60, 1000, 44.4,
            ((0, 1000), (60, 1000)), "test",
        )

        result = optimize(project, [crane], step_m=2)[0]

        self.assertEqual(result.status, "BLOCKED")
        self.assertTrue(any("грузовой характеристике" in reason for reason in result.reasons))

    def test_standard_area_empty_legacy_capacity_curve_is_a_safe_blocked_result(self):
        project = ProjectInput(
            "Стандартная площадь", "Москва", 2026, "", "", 0, 10,
            SiteInput(
                [(-15, -15), (15, -15), (15, 15), (-15, 15)],
                [(-5, -5), (5, -5), (5, 5), (-5, 5)],
                min_crane_to_building_m=1,
                max_crane_to_building_m=10,
            ),
            [],
            [],
            calculation_input_mode=CalculationInputMode.STANDARD_AREA,
        )
        crane = CraneConfiguration(
            "legacy", "130 EC-B legacy", 1, 60, 6000, 44.4,
            (), "legacy",
        )

        result = optimize(project, [crane], step_m=2)[0]

        self.assertEqual(result.status, "BLOCKED")
        self.assertTrue(any("грузовой характеристике" in reason for reason in result.reasons))

    def test_standard_area_empty_catalog_keeps_explicit_catalog_diagnostic(self):
        project = ProjectInput(
            "Стандартная площадь", "Москва", 2026, "", "", 0, 10,
            SiteInput(
                [(-15, -15), (15, -15), (15, 15), (-15, 15)],
                [(-5, -5), (5, -5), (5, 5), (-5, 5)],
                min_crane_to_building_m=1,
                max_crane_to_building_m=10,
            ),
            [],
            [],
            calculation_input_mode=CalculationInputMode.STANDARD_AREA,
        )

        result = optimize(project, [], step_m=2)[0]

        self.assertEqual(result.status, "BLOCKED")
        self.assertTrue(any("каталог кранов пуст" in reason for reason in result.reasons))

    def test_standard_area_no_legal_base_keeps_installation_diagnostic(self):
        project = ProjectInput(
            "Стандартная площадь", "Москва", 2026, "", "", 0, 10,
            SiteInput(
                [(-15, -15), (15, -15), (15, 15), (-15, 15)],
                [(-5, -5), (5, -5), (5, 5), (-5, 5)],
                min_crane_to_building_m=100,
                max_crane_to_building_m=120,
            ),
            [],
            [],
            calculation_input_mode=CalculationInputMode.STANDARD_AREA,
        )
        crane = CraneConfiguration(
            "test", "130 EC-B 6", 1, 60, 6000, 44.4,
            ((0, 6000), (60, 1800)), "test",
        )

        result = optimize(project, [crane], step_m=2)[0]

        self.assertEqual(result.status, "BLOCKED")
        self.assertTrue(any("ни одной допустимой точки установки" in reason for reason in result.reasons))

    def test_standard_area_keeps_spatially_separated_pair_for_rcp01_geometry(self):
        project = ProjectInput(
            name="RCP-01",
            city="Москва",
            year=2025,
            author="",
            email="",
            pit_bottom_m=0,
            parapet_m=15,
            site=SiteInput(
                boundary=[
                    (-154.96953963964307, -38.96740666922164),
                    (-124.79377737864985, 63.03516998765687),
                    (-86.5428111323204, 64.73521293193818),
                    (-79.74263935519517, 84.71071752724356),
                    (-18.11608262499773, 90.2358570961578),
                    (-17.691071888927407, 58.7850626269536),
                    (-11.315910847872471, 57.93504115481295),
                    (-11.315910847872471, 45.184719072703125),
                    (-3.6657175986066073, 38.809558031648216),
                    (-4.940749806817569, -41.51747108564363),
                    (-24.491243666052632, -41.51747108564363),
                    (-24.491243666052632, -49.16766433490949),
                    (-30.01638323496688, -50.017685807050164),
                    (-27.04130808247459, -69.14316893021487),
                ],
                building=[
                    (-41.916683844936045, -8.366633672158097),
                    (-76.76756420270287, -8.791644408228416),
                    (-77.19257493877319, -30.04218121174478),
                    (-15.566018208575775, -30.04218121174478),
                    (-16.841050416786736, 50.70985864161738),
                    (-21.091157777490004, 53.25992305803934),
                    (-21.51616851356034, 60.48510557123491),
                    (-26.191286610333933, 61.33512704337556),
                    (-27.891329554615247, 82.1606531108216),
                    (-74.64251052235124, 82.1606531108216),
                    (-75.91754273056222, 63.03516998765687),
                    (-39.36661942851408, 63.46018072372719),
                    (-38.0915872203031, 55.38497673839098),
                    (-44.466748261358, 54.109944530179995),
                ],
                min_crane_to_building_m=1,
                max_crane_to_building_m=25,
            ),
            loads=[],
            work_points=[],
            floors=5,
            tie_ins_possible=True,
            tie_length_m=12,
            tie_angle_deg=60,
            section_building_contour=[
                (-6.144542183126752, 0.0),
                (7.96481407437026, 0.4678128748500587),
                (7.892842862854858, 11.869252299080367),
                (0.30287884846061797, 14.871051579368261),
                (-5.61375449820072, 11.539384246301486),
            ],
            calculation_input_mode=CalculationInputMode.STANDARD_AREA,
        )
        crane = load_catalog(ROOT / "02_processed_data/cranes/crane_configurations.json")[0]

        result = optimize(
            project,
            [crane],
            step_m=1,
            allowed_crane_counts=(2,),
            passport_dimensions={crane.id: (1.8, 2.1)},
            defer_logistics=True,
        )[0]

        self.assertIn(result.status, {"PASS", "PASS_WITH_CONDITIONS"}, result.reasons)
        self.assertEqual(len(result.placements), 2)
        axis_distance = math.dist(
            (result.placements[0].x, result.placements[0].y),
            (result.placements[1].x, result.placements[1].y),
        )
        self.assertGreater(axis_distance, 40)

    def test_pair_frontier_is_deterministic_and_bounded_at_1024(self):
        candidates = [
            (
                Placement(
                    crane_id="test",
                    model="130 EC-B 6",
                    x=float(index),
                    y=float(index % 17),
                    assigned_work_points=[],
                    max_radius_m=float(index % 61),
                    required_hook_height_m=20,
                    jib_length_m=60,
                ),
                [],
                {index},
                set(),
            )
            for index in range(1100)
        ]

        first = _pair_frontier(candidates)
        second = _pair_frontier(candidates)

        self.assertEqual(len(first), 1024)
        self.assertEqual(
            [(item[0].x, item[0].y, item[2]) for item in first],
            [(item[0].x, item[0].y, item[2]) for item in second],
        )

    def test_optimizer_validates_and_respects_explicit_crane_count_phase(self):
        project = ProjectInput(
            "Phase", "Moscow", 2026, "", "", 0, 10,
            SiteInput(
                [(-20, -20), (20, -20), (20, 20), (-20, 20)],
                [(-2, -2), (2, -2), (2, 2), (-2, 2)],
                min_crane_to_building_m=1, max_crane_to_building_m=10,
            ),
            [Load("Load", 100, 10, 1, 1, 1)],
            [WorkPoint(0, 0, 10, 0)],
        )
        config = CraneConfiguration(
            "phase", "Phase EC-B", 1, 20, 2000, 30, ((0, 2000), (20, 2000)), "verified"
        )

        with self.assertRaisesRegex(ValueError, "allowed_crane_counts"):
            optimize(project, [config], allowed_crane_counts=())
        result = optimize(
            project, [config], candidate_points=[(-5, 0), (5, 0)], allowed_crane_counts=(1,)
        )

        self.assertTrue(all(len(item.placements) <= 1 for item in result))

    def test_standard_area_rejects_sampled_contour_when_chart_radius_misses_upper_edge(self):
        project = ProjectInput(
            "Стандартная площадь",
            "Москва",
            2026,
            "",
            "",
            0,
            10,
            SiteInput(
                [(-20, -20), (20, -20), (20, 20), (-20, 20)],
                [(-1, -1), (1, -1), (1, 1), (-1, 1)],
                min_crane_to_building_m=1,
                max_crane_to_building_m=10,
            ),
            [Load("Особый лёгкий груз", 100, 10, 1, 1, 1)],
            [WorkPoint(0, -1, 10, 0)],
            protective_screen_possible=True,
            calculation_input_mode=CalculationInputMode.STANDARD_AREA,
        )
        crane = CraneConfiguration(
            "standard-gap",
            "Test EC-B",
            1,
            20,
            2000,
            50,
            ((0, 2000), (3.5, 1800), (20, 100)),
            "verified",
        )

        result = optimize(project, [crane], candidate_points=[(0, -3)])[0]

        self.assertEqual(result.status, "BLOCKED")
        self.assertTrue(any("не покрыт" in reason for reason in result.reasons))

    def test_finds_one_crane_for_simple_site(self):
        project = ProjectInput(
            name="Тест", city="Москва", year=2026, author="Автор", email="redacted-contact",
            pit_bottom_m=0, parapet_m=20,
            site=SiteInput(
                boundary=[(-50,-50),(50,-50),(50,50),(-50,50)],
                building=[(-10,-10),(10,-10),(10,10),(-10,10)],
                min_crane_to_building_m=1, max_crane_to_building_m=25,
            ),
            loads=[Load("Груз", 1000, 100, 1, 1, 1, 100)],
            work_points=[WorkPoint(-8,-8,20,0), WorkPoint(8,8,20,0)],
            protective_screen_possible=True,
        )
        catalog = load_catalog(ROOT / "02_processed_data/cranes/crane_configurations.json")
        result = optimize(project, catalog, step_m=5)
        self.assertIn(result[0].status, {"PASS", "PASS_WITH_CONDITIONS"})
        self.assertEqual(len(result[0].placements), 1)
        self.assertTrue(any("130 EC-B 8" in warning for warning in result[0].warnings))

    def test_unassigned_active_load_uses_existing_points_and_is_accounted(self):
        project = ProjectInput(
            name="Тест", city="Москва", year=2026, author="Автор", email="redacted-contact",
            pit_bottom_m=0, parapet_m=20,
            site=SiteInput([(-50,-50),(50,-50),(50,50),(-50,50)], [(-5,-5),(5,-5),(5,5),(-5,5)], min_crane_to_building_m=1, max_crane_to_building_m=25),
            loads=[Load("Лёгкий",100,10,1,1,1,70), Load("Без своей точки",1000,100,1,1,1,90)],
            work_points=[WorkPoint(0,0,20,0)], protective_screen_possible=True,
        )
        crane=CraneConfiguration("test","130 EC-B 6",1,60,6000,60,((0,6000),(60,6000)),"test")

        result = optimize(project, [crane], step_m=5)[0]

        self.assertIn(result.status,{"PASS","PASS_WITH_CONDITIONS"}, result.reasons)
        self.assertEqual(result.total_active_lifts,160)
        self.assertEqual(result.accounted_lifts,160)
        self.assertTrue(any("без отдельной точки" in warning for warning in result.warnings))

        project.loads[1].load_kg=13000
        blocked = optimize(project, [crane], step_m=5)[0]
        self.assertEqual(blocked.status, "BLOCKED")
        self.assertTrue(any("требует 13100 кг" in reason and "доступно" in reason for reason in blocked.reasons))

    def test_point_above_parapet_requires_explicit_special_lift(self):
        project=ProjectInput(
            "Тест","Москва",2026,"","",0,45,
            SiteInput([(-40,-40),(40,-40),(40,40),(-40,40)],[(-5,-5),(5,-5),(5,5),(-5,5)],min_crane_to_building_m=2,max_crane_to_building_m=25),
            [Load("Груз",500,50,1,1,1,10)],[WorkPoint(0,0,62,0)],protective_screen_possible=True,
        )
        crane=CraneConfiguration("test","130 EC-B 6",1,60,6000,80,((0,6000),(60,1000)),"test")
        result=optimize(project,[crane],step_m=5)[0]
        self.assertEqual(result.status,"BLOCKED")
        self.assertTrue(any("выше верха парапета" in reason for reason in result.reasons))
        project.work_points[0].special_roof_load=True
        self.assertIn(optimize(project,[crane],step_m=5)[0].status,{"PASS","PASS_WITH_CONDITIONS"})

    def test_duration_ledger_accounts_all_active_lifts(self):
        project=ProjectInput(
            "Тест","Москва",2026,"","",0,20,
            SiteInput([(-50,-50),(50,-50),(50,50),(-50,50)],[(-5,-5),(5,-5),(5,5),(-5,5)],min_crane_to_building_m=2,max_crane_to_building_m=25),
            [Load("A",500,50,1,1,1,70),Load("B",600,50,1,1,1,90)],
            [WorkPoint(-2,0,20,0),WorkPoint(2,0,20,1)],protective_screen_possible=True,
        )
        crane=CraneConfiguration("test","130 EC-B 6",1,60,6000,60,((0,6000),(60,1000)),"test")
        result=optimize(project,[crane],step_m=5)[0]
        self.assertEqual(result.total_active_lifts,160)
        self.assertEqual(result.accounted_lifts,160)
        self.assertGreater(result.calendar_days,.5)
        self.assertIsNotNone(result.capacity_reserve_ratio)
        self.assertGreaterEqual(result.capacity_reserve_ratio,0.0)
        self.assertLessEqual(result.capacity_reserve_ratio,1.0)

    def test_every_selected_point_load_pair_has_exact_route_and_lift_accounting(self):
        project=ProjectInput(
            "Тест","Москва",2026,"","",0,10,
            SiteInput(
                [(0,0),(24,0),(24,24),(0,24)],
                [(6,5),(18,5),(18,13),(6,13)],
                unloading_zone=[(1.25,2),(4.5,2),(4.5,5),(1.25,5)],
                min_crane_to_building_m=1,max_crane_to_building_m=30,
            ),
            [Load("A",500,50,1,1,1,70),Load("B",600,50,1,1,1,90)],
            [
                WorkPoint(7.5,6.75,10,0,critical_load_indices=[0,1]),
                WorkPoint(16.5,11.25,10,0,critical_load_indices=[0,1]),
            ],
            protective_screen_possible=True,
        )
        crane=CraneConfiguration("test","130 EC-B 6",1,20,6000,44.4,((0,6000),(20,6000)),"test")

        result=optimize(project,[crane],step_m=6)[0]

        self.assertIn(result.status,{"PASS","PASS_WITH_CONDITIONS"}, result.reasons)
        self.assertEqual(
            {route.operation_id for route in result.routes},
            {"OP-W1-L1","OP-W1-L2","OP-W2-L1","OP-W2-L2"},
        )
        self.assertEqual(result.total_active_lifts,320)
        self.assertEqual(result.accounted_lifts,320)

    def test_restricted_zone_blocks_boom_direction(self):
        project = ProjectInput(
            name="Тест", city="Москва", year=2026, author="", email="", pit_bottom_m=0, parapet_m=20,
            site=SiteInput([(-40,-40),(40,-40),(40,40),(-40,40)],[(-5,-5),(5,-5),(5,5),(-5,5)],restricted_zones=[[(-12,-12),(12,-12),(12,12),(-12,12)]],min_crane_to_building_m=13,max_crane_to_building_m=25),
            loads=[Load("Груз",500,50,1,1,1)],work_points=[WorkPoint(0,0,20,0)],protective_screen_possible=True,
        )
        crane=CraneConfiguration("test","130 EC-B 6 test",1,35,6000,60,((0,6000),(35,2000)),"test")
        self.assertEqual(optimize(project,[crane],step_m=5)[0].status,"BLOCKED")

    def test_self_intersecting_site_is_blocked(self):
        project=ProjectInput("x","x",2026,"","",0,10,SiteInput([(0,0),(20,20),(0,20),(20,0)],[(8,8),(12,8),(12,12),(8,12)]),[Load("x",1,0,1,1,1)],[WorkPoint(10,10,10,0)])
        crane=CraneConfiguration("test","130 EC-B 6 test",1,35,6000,60,((0,6000),(35,2000)),"test")
        result=optimize(project,[crane],step_m=5)[0]
        self.assertEqual(result.status,"BLOCKED")
        self.assertTrue(any("самопересечение" in reason for reason in result.reasons))

    def test_joint_levels_must_fit_free_standing_configuration(self):
        project = ProjectInput(
            name="Протяжённый корпус", city="Москва", year=2026, author="", email="", pit_bottom_m=0, parapet_m=20,
            site=SiteInput([(-65,-30),(65,-30),(65,30),(-65,30)],[(-50,-5),(50,-5),(50,5),(-50,5)],min_crane_to_building_m=1,max_crane_to_building_m=20),
            loads=[Load("Груз",500,50,1,1,1)],work_points=[WorkPoint(-25,0,20,0),WorkPoint(25,0,20,0)],protective_screen_possible=True,
        )
        crane=CraneConfiguration("test","130 EC-B 6 test",1,35,6000,27,((0,6000),(35,2000)),"test")
        self.assertEqual(optimize(project,[crane],step_m=5)[0].status,"BLOCKED")

    def test_explains_when_installation_area_is_empty(self):
        project = ProjectInput(
            name="Тест", city="Москва", year=2026, author="", email="",
            pit_bottom_m=0, parapet_m=20,
            site=SiteInput([(-10,-10),(10,-10),(10,10),(-10,10)], [(-9,-9),(9,-9),(9,9),(-9,9)], min_crane_to_building_m=20, max_crane_to_building_m=25),
            loads=[Load("Груз",1000,100,1,1,1)], work_points=[WorkPoint(0,0,20,0)], protective_screen_possible=True,
        )
        catalog = load_catalog(ROOT / "02_processed_data/cranes/crane_configurations.json")
        result = optimize(project, catalog, step_m=2)
        self.assertEqual(result[0].status, "BLOCKED")
        self.assertTrue(any("ни одной допустимой точки установки" in reason for reason in result[0].reasons))

    def test_uses_two_cranes_when_one_cannot_cover_building_contour(self):
        project = ProjectInput(
            name="Протяжённый корпус", city="Москва", year=2026, author="", email="",
            pit_bottom_m=0, parapet_m=20,
            site=SiteInput(
                [(-65,-30),(65,-30),(65,30),(-65,30)],
                [(-50,-5),(50,-5),(50,5),(-50,5)],
                min_crane_to_building_m=1, max_crane_to_building_m=20,
            ),
            loads=[Load("Груз",500,50,1,1,1)],
            work_points=[WorkPoint(-25,0,20,0),WorkPoint(25,0,20,0)],
            protective_screen_possible=True,
        )
        crane = CraneConfiguration("test","Тестовый башенный кран",1,45,6000,60,((0,6000),(45,2000)),"test")
        high_crane = CraneConfiguration("test-high","Тестовый башенный кран",1,45,6000,65,((0,6000),(45,2000)),"test")
        result = optimize(project,[crane, high_crane],step_m=5)
        self.assertIn(result[0].status,{"PASS","PASS_WITH_CONDITIONS"})
        self.assertEqual(len(result[0].placements),2)
        self.assertTrue(any("Совместная работа" in warning for warning in result[0].warnings))
        self.assertIsNotNone(result[0].joint_plan)
        self.assertGreaterEqual(result[0].joint_plan.vertical_separation_m,3)
        self.assertEqual(result[0].joint_plan.jib_structural_height_m,2)
        self.assertEqual(result[0].joint_plan.combined_tower_envelope_m,4)
        self.assertEqual(len(result[0].joint_plan.schedule_stages),4)
        self.assertGreater(result[0].joint_plan.overlap_area_m2,0)
        self.assertEqual(result[0].joint_plan.priority_crane_index,result[0].joint_plan.higher_crane_index)
        self.assertTrue(all(p.allowed_sector_end_deg>p.allowed_sector_start_deg for p in result[0].placements))
        self.assertEqual(sum(len(p.assigned_contour_points) for p in result[0].placements),44)
        higher=result[0].joint_plan.higher_crane_index-1
        lower=1-higher
        self.assertLess(result[0].placements[lower].jib_length_m, crane.jib_length_m)
        self.assertLessEqual(result[0].placements[lower].jib_length_m,result[0].joint_plan.axis_distance_m-7.0+1e-6)
        self.assertTrue(all(abs((p.jib_length_m/5)-round(p.jib_length_m/5))<1e-9 for p in result[0].placements))
        self.assertTrue(all(p.max_radius_m<=p.jib_length_m+1e-6 for p in result[0].placements))
        self.assertTrue(all(p.required_hook_height_m>0 for p in result[0].placements))
        self.assertTrue(all(p.radial_limits_m for p in result[0].placements))

    def test_standard_area_without_special_load_points_keeps_complementary_pair_candidates(self):
        project = ProjectInput(
            name="Протяжённый корпус", city="Москва", year=2026, author="", email="",
            pit_bottom_m=0, parapet_m=20,
            site=SiteInput(
                [(-65, -30), (65, -30), (65, 30), (-65, 30)],
                [(-50, -5), (50, -5), (50, 5), (-50, 5)],
                min_crane_to_building_m=1, max_crane_to_building_m=20,
            ),
            loads=[], work_points=[], protective_screen_possible=True,
        )
        low = CraneConfiguration(
            "standard-low", "130 EC-B 6", 1, 45, 6000, 60,
            ((0, 6000), (45, 2000)), "test",
        )
        high = CraneConfiguration(
            "standard-high", "130 EC-B 8", 2, 45, 8000, 65,
            ((0, 8000), (45, 2500)), "test",
        )

        result = optimize(project, [low, high], step_m=5)

        self.assertIn(result[0].status, {"PASS", "PASS_WITH_CONDITIONS"}, result[0].reasons)
        self.assertEqual(len(result[0].placements), 2)

    def test_work_point_cannot_reference_inactive_load(self):
        project=ProjectInput(
            "Тест","Москва",2026,"","",0,20,
            SiteInput([(-40,-40),(40,-40),(40,40),(-40,40)],[(-5,-5),(5,-5),(5,5),(-5,5)],min_crane_to_building_m=2,max_crane_to_building_m=25),
            [Load("Исключённый",500,50,1,1,1,10,active=False)],
            [WorkPoint(0,0,20,0)],protective_screen_possible=True,
        )
        crane=CraneConfiguration("test","130 EC-B 6",1,60,6000,60,((0,6000),(60,1000)),"test")
        result=optimize(project,[crane],step_m=5)[0]
        self.assertEqual(result.status,"BLOCKED")
        self.assertTrue(any("Ни один груз" in reason or "исключённый" in reason for reason in result.reasons))

    def test_optimizer_adds_minimum_mast_sections_and_tie(self):
        project=ProjectInput(
            "Высотный корпус","Москва",2026,"","",0,61,
            SiteInput([(-30,-30),(30,-30),(30,30),(-30,30)],[(-8,-8),(8,-8),(8,8),(-8,8)],min_crane_to_building_m=4,max_crane_to_building_m=9),
            [Load("Груз",500,50,1,1,1)],[WorkPoint(0,0,56,0)],protective_screen_possible=True,
            floors=20,tie_ins_possible=True,tie_length_m=12,tie_angle_deg=60,
            section_building_contour=[(0,0),(20,0),(20,61),(0,61)],
        )
        crane=CraneConfiguration("test","130 EC-B 6",1,35,6000,44.4,((0,6000),(35,2000)),"test")
        result=optimize(project,[crane],step_m=3)[0]
        self.assertEqual(result.status,"PASS_WITH_CONDITIONS")
        placement=result.placements[0]
        self.assertEqual(placement.tie_in_levels_m,[38.4])
        self.assertEqual(placement.total_additional_sections,4)
        self.assertAlmostEqual(placement.accepted_crane_height_m,64.4)


if __name__ == "__main__":
    unittest.main()
