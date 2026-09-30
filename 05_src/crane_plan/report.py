"""Формирование печатного PDF предварительного ППРк."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.pdfgen.canvas import Canvas

from .geometry import polygon_bounds
from .models import ProjectInput, ScenarioResult


def _font() -> str:
    candidates = [Path("C:/Windows/Fonts/arial.ttf"), Path("C:/Windows/Fonts/calibri.ttf")]
    for path in candidates:
        if path.exists():
            if "CranePlanFont" not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont("CranePlanFont", str(path)))
            return "CranePlanFont"
    return "Helvetica"


def _plan_page(canvas: Canvas, doc, project: ProjectInput, scenario: ScenarioResult, number: int) -> None:
    font = _font()
    width, height = landscape(A4)
    canvas.saveState()
    canvas.setFont(font, 15)
    canvas.drawString(15 * mm, height - 15 * mm, f"Вариант {number}: план расположения кранов")
    polygons = [project.site.boundary, project.site.building] + project.site.restricted_zones
    min_x = min(polygon_bounds(p)[0] for p in polygons if p)
    min_y = min(polygon_bounds(p)[1] for p in polygons if p)
    max_x = max(polygon_bounds(p)[2] for p in polygons if p)
    max_y = max(polygon_bounds(p)[3] for p in polygons if p)
    area_w, area_h = width - 30 * mm, height - 45 * mm
    scale = min(area_w / max(1, max_x - min_x), area_h / max(1, max_y - min_y))
    ox, oy = 15 * mm, 15 * mm

    def cv(p):
        return ox + (p[0] - min_x) * scale, oy + (p[1] - min_y) * scale

    def polygon(points, stroke, fill=None):
        path = canvas.beginPath()
        x, y = cv(points[0]); path.moveTo(x, y)
        for point in points[1:]:
            x, y = cv(point); path.lineTo(x, y)
        path.close()
        canvas.setStrokeColor(stroke)
        if fill:
            canvas.setFillColor(fill)
        canvas.drawPath(path, stroke=1, fill=1 if fill else 0)

    polygon(project.site.boundary, colors.black)
    polygon(project.site.building, colors.darkblue, colors.Color(0.85, 0.9, 1))
    for zone in project.site.restricted_zones:
        polygon(zone, colors.red, colors.Color(1, 0.85, 0.85))
    for index, placement in enumerate(scenario.placements, 1):
        x, y = cv((placement.x, placement.y))
        canvas.setStrokeColor(colors.darkgreen)
        canvas.circle(x, y, placement.max_radius_m * scale, stroke=1, fill=0)
        canvas.setFillColor(colors.darkgreen)
        canvas.circle(x, y, 2.2 * mm, stroke=1, fill=1)
        canvas.setFont(font, 8)
        canvas.drawString(x + 3 * mm, y + 2 * mm, f"К{index} {placement.model}")
    canvas.setFillColor(colors.black)
    canvas.setFont(font, 8)
    canvas.drawRightString(width - 15 * mm, 8 * mm, "Предварительная схема. Требует проверки и утверждения ответственным специалистом.")
    canvas.restoreState()
    canvas.showPage()


def generate_report(path: str | Path, project: ProjectInput, scenarios: list[ScenarioResult]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    font = _font()
    styles = getSampleStyleSheet()
    for style in styles.byName.values():
        style.fontName = font
    styles.add(ParagraphStyle(name="CenteredRu", parent=styles["Title"], fontName=font, alignment=TA_CENTER))
    story = [
        Paragraph("ПРЕДВАРИТЕЛЬНЫЙ ПРОЕКТ ПРОИЗВОДСТВА РАБОТ КРАНАМИ", styles["CenteredRu"]),
        Spacer(1, 8 * mm),
        Paragraph(f"Объект: {project.name}", styles["Heading2"]),
        Paragraph(f"Город: {project.city}. Год: {project.year}", styles["Normal"]),
        Paragraph(f"Автор: {project.author}, {project.email}", styles["Normal"]),
        Paragraph(f"Сформировано: {datetime.now():%d.%m.%Y %H:%M}", styles["Normal"]),
        Spacer(1, 8 * mm),
        Paragraph("Документ создан программой как предварительный вариант. До производства работ требуется проверка исходных данных, разработка всех обязательных решений ППРк и утверждение ответственными специалистами.", styles["Normal"]),
        PageBreak(),
        Paragraph("Сравнение вариантов", styles["Heading1"]),
    ]
    rows = [["№", "Статус", "Краны", "Модели", "Срок, кал. дн.", "Условия"]]
    for index, scenario in enumerate(scenarios, 1):
        rows.append([
            str(index), scenario.status, str(len(scenario.placements)),
            ", ".join(p.model for p in scenario.placements) or "—",
            f"{scenario.calendar_days:.2f}" if scenario.calendar_days is not None else "—",
            "; ".join(scenario.warnings + scenario.reasons) or "Нет",
        ])
    table = Table(rows, colWidths=[10*mm, 30*mm, 15*mm, 38*mm, 25*mm, 70*mm], repeatRows=1)
    table.setStyle(TableStyle([
        ("FONTNAME", (0,0), (-1,-1), font), ("FONTSIZE", (0,0), (-1,-1), 7),
        ("BACKGROUND", (0,0), (-1,0), colors.lightgrey), ("GRID", (0,0), (-1,-1), 0.4, colors.grey),
        ("VALIGN", (0,0), (-1,-1), "TOP"),
    ]))
    story += [table, Spacer(1, 6*mm), Paragraph("Принятые параметры", styles["Heading2"])]
    story += [Paragraph(f"Работа: {project.hours_per_day:g} ч/сут; коэффициент использования: {project.utilization:g}; приоритет: {'цена' if project.priority == 'cost' else 'скорость'}.", styles["Normal"])]
    story += [Paragraph(f"Отметка низа котлована: {project.pit_bottom_m:g} м; отметка парапета: {project.parapet_m:g} м; высота объекта: {project.parapet_m-project.pit_bottom_m:g} м.", styles["Normal"])]
    story += [Paragraph("Оценка продолжительности: сумма типовых подъёмов × 12 мин / (рабочих часов в сутки × коэффициент использования × число параллельно работающих кранов). Продолжительность ориентировочная и редактируется после уточнения технологических циклов.", styles["Normal"])]
    story += [Paragraph("Стоимость не рассчитывается без введённого коммерческого предложения.", styles["Normal"])] if not project.commercial_offer_present else []
    story += [PageBreak(), Paragraph("Перечень грузов", styles["Heading1"])]
    load_rows = [["Груз", "Груз, кг", "Оснастка, кг", "Итого, кг", "Габарит, м", "Подъёмов"]]
    for load in project.loads:
        load_rows.append([load.name, f"{load.load_kg:g}", f"{load.rigging_kg:g}", f"{load.total_kg:g}", f"{load.length_m:g}×{load.width_m:g}×{load.height_m:g}", str(load.lifts)])
    load_table = Table(load_rows, repeatRows=1)
    load_table.setStyle(TableStyle([("FONTNAME",(0,0),(-1,-1),font),("FONTSIZE",(0,0),(-1,-1),8),("GRID",(0,0),(-1,-1),0.4,colors.grey),("BACKGROUND",(0,0),(-1,0),colors.lightgrey)]))
    story.append(load_table)

    story += [PageBreak(), Paragraph("Расчётные и организационные решения", styles["Heading1"])]
    sections = [
        ("Область применения", "Несущий каркас - монолитный железобетон; перегородки из газобетонных блоков; наружная облицовка - вентилируемый фасад. Люльки, отдельный проект монтажа крана, фундамент крана и перерасчёт основания в данный документ не входят."),
        ("Подбор крана", "Кран проверяется по полному весу груза с оснасткой, рабочему вылету, высоте крюка и паспортной грузовой характеристике конкретной длины стрелы. Приоритет моделей: 130 EC-B 6, затем 130 EC-B 8, другие EC-B и после них EC-H до 12 т."),
        ("Высотная проверка", "Потребная высота крюка учитывает отметку рабочей точки, высоту груза, высоту строповки и безопасный зазор. По п. 156(к) ФНП № 461 принимается не менее 0,5 м над выступающими частями и не менее 2,3 м над площадками, где могут находиться люди."),
        ("Опасные зоны", "Граница определяется по приложению № 2 ФНП № 461 от наружной крайней точки горизонтальной проекции с добавлением наибольшего габарита груза и табличного расстояния отлёта. Выход опасной зоны за границу площадки требует отдельного технического решения и повторной проверки."),
        ("Совместная работа", "Для двух кранов должны соблюдаться не менее 5 м по горизонтали и не менее 1 м между уровнями стрел при наложении зон. Требуются ограничения вылета, поворота и высоты, порядок взаимодействия и система предотвращения опасного сближения."),
        ("Разгрузка и складирование", "Материалы принимаются в выделенной зоне разгрузки грузового транспорта, передаются краном на раздельные площадки складирования, затем подаются к рабочим точкам здания. Конкретные площадки и маршруты подтверждаются на плане."),
        ("Монтаж и демонтаж", "До утверждения ППРк необходимо подтвердить подъезд, монтажную площадку, возможность сборки/разборки стрелы, размещение элементов и работу монтажного крана. Выбор монтажного крана выполняется отдельным проектом."),
        ("Основание и крепления", "Тип фундамента, несущая способность грунта, устойчивость откосов и расчёт анкерных/пристёжных связей не определяются автоматически. Уровни пристёжек предлагаются только после выбора башенной системы и подтверждаются отдельным расчётом."),
    ]
    for heading, body in sections:
        story += [Paragraph(heading, styles["Heading2"]), Paragraph(body, styles["Normal"]), Spacer(1, 2*mm)]

    story += [PageBreak(), Paragraph("Нормативные ссылки и обязательные проверки", styles["Heading1"])]
    norms = [
        "Приказ Ростехнадзора от 26.11.2020 № 461, редакция от 16.04.2026: ФНП для ОПО, на которых используются подъёмные сооружения.",
        "Пункт 156 ФНП № 461: содержание ППР, опасные зоны и безопасные высотные расстояния.",
        "Пункт 164 ФНП № 461: совместная работа нескольких подъёмных сооружений.",
        "Приложение № 2 ФНП № 461: границы опасных зон и таблица расстояний отлёта.",
        "Приказ Минтруда России от 11.12.2020 № 883н, редакция от 29.04.2025: охрана труда при строительстве, реконструкции и ремонте.",
        "СП 48.13330.2019 с изменениями № 1 и № 2: организация строительства.",
        "Руководство по эксплуатации и паспорт конкретного экземпляра Liebherr имеют обязательный приоритет для комплектации, высоты, балласта и ограничений крана.",
    ]
    for item in norms:
        story.append(Paragraph("• " + item, styles["Normal"]))
    story += [Spacer(1,4*mm), Paragraph("До допуска к работам ответственный специалист должен подтвердить исходные PDF, масштаб, контуры, массы и габариты грузов, оснастку, грузовые характеристики, основание крана, ЛЭП и иные охранные зоны, монтаж/демонтаж, ветровые ограничения, связь и порядок безопасного производства работ.", styles["Normal"])]

    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=15*mm, rightMargin=15*mm, topMargin=15*mm, bottomMargin=15*mm, title=f"ППРк — {project.name}", author=project.author)
    def footer(canvas, doc):
        canvas.saveState(); canvas.setFont(font, 7); canvas.setFillColor(colors.grey)
        canvas.drawString(15*mm, 8*mm, "КранПлан - предварительный ППРк. Требует проверки и утверждения.")
        canvas.drawRightString(A4[0]-15*mm, 8*mm, f"Стр. {doc.page}"); canvas.restoreState()
    doc.build(story, onFirstPage=footer, onLaterPages=footer)

    if scenarios and scenarios[0].placements:
        from pypdf import PdfReader, PdfWriter
        import io
        base = PdfReader(str(path))
        writer = PdfWriter()
        for page in base.pages:
            writer.add_page(page)
        for index, scenario in enumerate(scenarios, 1):
            packet = io.BytesIO()
            canvas = Canvas(packet, pagesize=landscape(A4))
            _plan_page(canvas, None, project, scenario, index)
            canvas.save()
            packet.seek(0)
            writer.add_page(PdfReader(packet).pages[0])
        with path.open("wb") as stream:
            writer.write(stream)
    return path
