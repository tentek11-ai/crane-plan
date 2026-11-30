import tempfile
import unittest
from pathlib import Path
import sys


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "05_src"))

from pypdf import PdfReader, PdfWriter  # noqa: E402
from pypdf.generic import NameObject, NumberObject, RectangleObject  # noqa: E402
from reportlab.pdfgen.canvas import Canvas  # noqa: E402

from crane_plan.models import ProjectInput, SiteInput  # noqa: E402
from crane_plan.plan_viewport import build_plan_viewport  # noqa: E402


def _project(source: Path) -> ProjectInput:
    project = ProjectInput("Объект", "Москва", 2026, "", "", 0, 20, SiteInput([], []), [], [])
    project.source_plan_pdf = str(source)
    project.plan_render_scale = 1.5
    project.plan_m_per_pixel = 0.25
    project.plan_origin_x_px = 100
    project.plan_origin_y_px = 100
    project.plan_background_intensity = 0.35
    return project


class PlanViewportTests(unittest.TestCase):
    def test_rendered_crop_size_matches_pdfium_fractional_pixel_rounding(self):
        from crane_plan.pdf_workspace import render_page, rendered_crop_size

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "odd-size.pdf"
            canvas = Canvas(str(source), pagesize=(103, 100))
            canvas.drawString(5, 5, "X")
            canvas.save()

            image = render_page(source, scale=1.5)

            self.assertEqual(rendered_crop_size(source, scale=1.5), image.size)

    def test_calibrated_underlay_and_engineering_bounds_share_one_fitted_viewport(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "plan.pdf"
            canvas = Canvas(str(source), pagesize=(200, 200))
            canvas.drawString(20, 20, "PLAN")
            canvas.save()
            viewport = build_plan_viewport(
                _project(source),
                (600, 400),
                (20, 30, 500, 320),
                (-1000, -800, 1000, 800),
            )

            for point in ((-1000, -800), (-1000, 800), (1000, -800), (1000, 800)):
                x, y = viewport.point(point)
                self.assertGreaterEqual(x, 20)
                self.assertLessEqual(x, 520)
                self.assertGreaterEqual(y, 30)
                self.assertLessEqual(y, 350)
            self.assertGreater(viewport.actual_scale_denominator, 200)

    def test_rotated_cropbox_uses_the_same_display_geometry_as_pdf_renderer(self):
        with tempfile.TemporaryDirectory() as tmp:
            original = Path(tmp) / "original.pdf"
            canvas = Canvas(str(original), pagesize=(400, 200))
            canvas.drawString(20, 20, "ROTATED")
            canvas.save()
            reader = PdfReader(str(original))
            page = reader.pages[0]
            page.cropbox = RectangleObject((50, 20, 200, 180))
            page[NameObject("/Rotate")] = NumberObject(90)
            source = Path(tmp) / "rotated.pdf"
            writer = PdfWriter(); writer.add_page(page)
            with source.open("wb") as stream:
                writer.write(stream)

            viewport = build_plan_viewport(
                _project(source), (600, 400), (20, 30, 500, 320), (-10, -10, 10, 10)
            )

            self.assertIsNotNone(viewport.background_rect)
            _, _, shown_w, shown_h = viewport.background_rect
            self.assertAlmostEqual(shown_w / shown_h, 240 / 225, places=2)


if __name__ == "__main__":
    unittest.main()
