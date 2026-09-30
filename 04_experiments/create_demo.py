from pathlib import Path
import sys


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "05_src"))

from crane_plan.catalog import load_catalog
from crane_plan.models import Load, ProjectInput, SiteInput, WorkPoint
from crane_plan.optimizer import optimize
from crane_plan.report import generate_report


project = ProjectInput(
    name="Демонстрационный монолитный жилой дом",
    city="Москва",
    year=2026,
    author="Мигин Владимир Игоревич",
    email="tentek11@gmail.com",
    pit_bottom_m=-3.0,
    parapet_m=42.0,
    site=SiteInput(
        boundary=[(-55,-45),(55,-45),(55,45),(-55,45)],
        building=[(-24,-12),(24,-12),(24,12),(-24,12)],
        restricted_zones=[[(-50,25),(-25,25),(-25,40),(-50,40)]],
        min_crane_to_building_m=1.0,
        max_crane_to_building_m=25.0,
    ),
    loads=[
        Load("Пакет арматуры",2500,120,11.7,0.6,0.6,180),
        Load("Бадья с бетоном 1 м³",2600,100,1.8,1.8,2.4,420),
        Load("Поддон газобетона",1200,80,1.2,1.0,1.5,160),
    ],
    work_points=[
        WorkPoint(-22,-10,45,0,"Угол А"), WorkPoint(22,-10,45,1,"Угол Б"),
        WorkPoint(22,10,45,2,"Угол В"), WorkPoint(-22,10,45,1,"Угол Г"),
        WorkPoint(0,0,45,1,"Центр"),
    ],
    priority="cost",
    hours_per_day=24,
    utilization=0.7,
    protective_screen_possible=True,
)

catalog = load_catalog(ROOT / "02_processed_data/cranes/crane_configurations.json")
scenarios = optimize(project, catalog, max_variants=3, step_m=2.0)
output = ROOT.parent / "outputs" / "CranePlan_demo_PPRK.pdf"
generate_report(output, project, scenarios)
print(output)
print([scenario.to_dict() for scenario in scenarios])
