"""Формирование комплектного предварительного ППРк в стиле реальных проектов."""
from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.lib.utils import ImageReader

from .geometry import polygon_bounds
from .models import ProjectInput, ScenarioResult
from .normative import NormativeInputError, danger_zone_offset_from_outer_edge
from .pdf_workspace import render_page

NAVY = colors.HexColor("#17365D")
RED = colors.HexColor("#C00000")


def _font() -> str:
    for path in (Path("C:/Windows/Fonts/arial.ttf"), Path("C:/Windows/Fonts/calibri.ttf")):
        if path.exists():
            if "CranePlanFont" not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont("CranePlanFont", str(path)))
            return "CranePlanFont"
    return "Helvetica"


def _table(rows, font, widths=None, size=8, header=True):
    table = Table(rows, colWidths=widths, repeatRows=1 if header else 0, hAlign="LEFT")
    commands = [
        ("FONTNAME", (0, 0), (-1, -1), font), ("FONTSIZE", (0, 0), (-1, -1), size),
        ("LEADING", (0, 0), (-1, -1), size + 2), ("GRID", (0, 0), (-1, -1), .45, colors.HexColor("#667788")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4), ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    if header:
        commands += [("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white)]
    table.setStyle(TableStyle(commands))
    return table


def _page_frame(canvas, doc):
    font = _font(); width, height = A4
    canvas.saveState(); canvas.setStrokeColor(NAVY); canvas.setLineWidth(.7)
    canvas.rect(10*mm, 10*mm, width-20*mm, height-20*mm); canvas.line(10*mm, 18*mm, width-10*mm, 18*mm)
    canvas.setFont(font, 7); canvas.setFillColor(colors.HexColor("#445566"))
    canvas.drawString(13*mm, 13*mm, "КранПлан - предварительный ППРк. Требует проверки, дополнения и утверждения.")
    canvas.drawRightString(width-13*mm, 13*mm, f"Лист {doc.page}"); canvas.restoreState()


def _draw_polygon(canvas, points, transform, stroke, fill=None, width=1.3):
    if not points: return
    path = canvas.beginPath(); x,y = transform(points[0]); path.moveTo(x,y)
    for point in points[1:]: x,y=transform(point); path.lineTo(x,y)
    path.close(); canvas.setStrokeColor(stroke); canvas.setLineWidth(width)
    if fill: canvas.setFillColor(fill)
    canvas.drawPath(path, stroke=1, fill=1 if fill else 0)


def _plan_page(canvas: Canvas, project: ProjectInput, scenario: ScenarioResult, number: int) -> None:
    font=_font(); width,height=landscape(A4); canvas.saveState(); canvas.setFont(font,14); canvas.setFillColor(NAVY)
    canvas.drawString(12*mm,height-13*mm,f"СТРОЙГЕНПЛАН. Вариант {number}: расположение башенных кранов")
    left,bottom=12*mm,25*mm; draw_w,draw_h=width-24*mm,height-45*mm; transform=None
    source=Path(project.source_plan_pdf) if project.source_plan_pdf else None
    if source and source.exists() and project.plan_m_per_pixel>0:
        image=render_page(source,0,project.plan_render_scale); scale=min(draw_w/image.width,draw_h/image.height)
        shown_w,shown_h=image.width*scale,image.height*scale; left+=(draw_w-shown_w)/2; bottom+=(draw_h-shown_h)/2
        canvas.drawImage(ImageReader(image),left,bottom,shown_w,shown_h,preserveAspectRatio=True,mask="auto")
        def transform(point):
            px=project.plan_origin_x_px+point[0]/project.plan_m_per_pixel
            py=project.plan_origin_y_px-point[1]/project.plan_m_per_pixel
            return left+px*scale,bottom+(image.height-py)*scale
    else:
        polygons=[project.site.boundary,project.site.building]+project.site.restricted_zones
        min_x=min(polygon_bounds(p)[0] for p in polygons if p); min_y=min(polygon_bounds(p)[1] for p in polygons if p)
        max_x=max(polygon_bounds(p)[2] for p in polygons if p); max_y=max(polygon_bounds(p)[3] for p in polygons if p)
        scale=min(draw_w/max(1,max_x-min_x),draw_h/max(1,max_y-min_y))
        transform=lambda p:(left+(p[0]-min_x)*scale,bottom+(p[1]-min_y)*scale)
    _draw_polygon(canvas,project.site.boundary,transform,colors.black)
    _draw_polygon(canvas,project.site.building,transform,colors.HexColor("#0066CC"),colors.HexColor("#DCE6F1"),1.6)
    for zone in project.site.restricted_zones: _draw_polygon(canvas,zone,transform,RED,colors.HexColor("#FADBD8"),1.5)
    _draw_polygon(canvas,project.site.unloading_zone,transform,colors.HexColor("#E67E00"),colors.HexColor("#FDEBD0"),1.5)
    for zone in project.site.storage_zones: _draw_polygon(canvas,zone,transform,colors.HexColor("#7A1FA2"),colors.HexColor("#E8DAEF"),1.5)
    try:
        offsets=[danger_zone_offset_from_outer_edge(wp.level_m,load.largest_dimension_m) for wp in project.work_points for load in project.loads]
        if offsets:
            bx0,by0,bx1,by1=polygon_bounds(project.site.building); d=max(offsets)
            canvas.setDash(5,3); _draw_polygon(canvas,[(bx0-d,by0-d),(bx1+d,by0-d),(bx1+d,by1+d),(bx0-d,by1+d)],transform,colors.HexColor("#D00000"),None,1.0); canvas.setDash()
    except NormativeInputError:
        pass
    for index,wp in enumerate(project.work_points,1):
        x,y=transform(wp.point); canvas.setFillColor(colors.HexColor("#009E73")); canvas.rect(x-1.5*mm,y-1.5*mm,3*mm,3*mm,stroke=0,fill=1)
        canvas.setFont(font,7); canvas.drawString(x+2*mm,y+2*mm,f"РТ-{index}")
    for index,placement in enumerate(scenario.placements,1):
        x,y=transform((placement.x,placement.y)); rx,_=transform((placement.x+placement.max_radius_m,placement.y)); radius=abs(rx-x)
        canvas.setStrokeColor(colors.HexColor("#008040")); canvas.setLineWidth(1.2); canvas.circle(x,y,radius,stroke=1,fill=0)
        canvas.setFillColor(colors.HexColor("#008040")); canvas.circle(x,y,2.2*mm,stroke=1,fill=1); canvas.setFont(font,8)
        canvas.drawString(x+3*mm,y+2*mm,f"К{index} {placement.model}; R={placement.max_radius_m:.1f} м")
    canvas.setFillColor(colors.black); canvas.setFont(font,7)
    canvas.drawString(12*mm,16*mm,"Синий - здание; красный - запрет/опасная огибающая; оранжевый - разгрузка; фиолетовый - склад; зелёный - кран/РТ.")
    canvas.drawRightString(width-12*mm,16*mm,"Эскиз спроецирован на загруженный план PDF")
    canvas.setStrokeColor(NAVY); canvas.rect(8*mm,8*mm,width-16*mm,height-16*mm); canvas.restoreState(); canvas.showPage()


def _section_page(canvas: Canvas, project: ProjectInput, scenario: ScenarioResult, number: int) -> None:
    font=_font(); width,height=landscape(A4); canvas.saveState(); canvas.setFont(font,14); canvas.setFillColor(NAVY)
    canvas.drawString(12*mm,height-13*mm,f"ВЫСОТНАЯ ПРИВЯЗКА. Вариант {number}")
    left,bottom=12*mm,25*mm; draw_w,draw_h=width-24*mm,height-45*mm
    source=Path(project.source_section_pdf) if project.source_section_pdf else None
    calibrated=bool(source and source.exists() and project.section_m_per_pixel>0)
    if calibrated:
        image=render_page(source,0,project.section_render_scale); scale=min(draw_w/image.width,draw_h/image.height)
        shown_w,shown_h=image.width*scale,image.height*scale; left+=(draw_w-shown_w)/2; bottom+=(draw_h-shown_h)/2
        canvas.drawImage(ImageReader(image),left,bottom,shown_w,shown_h,preserveAspectRatio=True,mask="auto")
        def cv_height(value):
            px=project.section_origin_x_px+project.section_axis_dx*(value/project.section_m_per_pixel)
            py=project.section_origin_y_px+project.section_axis_dy*(value/project.section_m_per_pixel)
            return left+px*scale,bottom+(image.height-py)*scale
    else:
        origin=(70*mm,35*mm); available=height-65*mm; max_height=max([p.required_hook_height_m for p in scenario.placements]+[project.parapet_m-project.pit_bottom_m,1])
        cv_height=lambda value:(origin[0],origin[1]+value/max_height*available)
    ox,oy=cv_height(0); px,py=cv_height(project.parapet_m-project.pit_bottom_m)
    canvas.setStrokeColor(colors.HexColor("#0066CC")); canvas.setLineWidth(3); canvas.line(ox+25*mm,oy,px+25*mm,py)
    canvas.setFont(font,8); canvas.setFillColor(colors.HexColor("#0066CC")); canvas.drawString(px+28*mm,py,f"Верх парапета {project.parapet_m:g} м")
    canvas.setFillColor(colors.black); canvas.drawString(ox+28*mm,oy,f"Низ котлована {project.pit_bottom_m:g} м")
    for index,placement in enumerate(scenario.placements,1):
        tx,ty=cv_height(placement.required_hook_height_m); canvas.setStrokeColor(colors.HexColor("#008040")); canvas.setLineWidth(2)
        canvas.line(ox,oy,tx,ty); canvas.line(tx-18*mm,ty,tx+18*mm,ty); canvas.line(tx+12*mm,ty,tx+12*mm,ty-8*mm)
        canvas.setFillColor(colors.HexColor("#008040")); canvas.drawString(tx+20*mm,ty,f"К{index} {placement.model}; H крюка {placement.required_hook_height_m:.1f} м")
    canvas.setFillColor(colors.black); canvas.setFont(font,7)
    note="Привязка выполнена по двум точкам загруженного PDF-разреза." if calibrated else "Разрез не откалиброван: показана расчётная схема без привязки к исходному PDF."
    canvas.drawString(12*mm,16*mm,note); canvas.drawRightString(width-12*mm,16*mm,"Проверить по паспорту крана и проекту пристёжек")
    canvas.setStrokeColor(NAVY); canvas.rect(8*mm,8*mm,width-16*mm,height-16*mm); canvas.restoreState(); canvas.showPage()


def generate_report(path: str|Path, project: ProjectInput, scenarios: list[ScenarioResult]) -> Path:
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True); font=_font(); styles=getSampleStyleSheet()
    for style in styles.byName.values(): style.fontName=font
    title=ParagraphStyle("PPRKTitle",parent=styles["Title"],fontName=font,fontSize=17,leading=21,textColor=NAVY,alignment=TA_CENTER,spaceAfter=8*mm)
    h1=ParagraphStyle("PPRKH1",parent=styles["Heading1"],fontName=font,fontSize=13,leading=16,textColor=NAVY,spaceBefore=2*mm,spaceAfter=4*mm)
    h2=ParagraphStyle("PPRKH2",parent=styles["Heading2"],fontName=font,fontSize=10,leading=13,textColor=NAVY,spaceBefore=3*mm,spaceAfter=1.5*mm)
    body=ParagraphStyle("PPRKBody",parent=styles["Normal"],fontName=font,fontSize=8.5,leading=12,alignment=TA_JUSTIFY,spaceAfter=2*mm)
    small=ParagraphStyle("PPRKSmall",parent=body,fontSize=7.5,leading=10,alignment=TA_LEFT)
    blank="____________________________"; author=project.author.strip() or blank; email=project.email.strip() or blank
    story=[Spacer(1,12*mm),Paragraph("ПРОЕКТ ПРОИЗВОДСТВА РАБОТ КРАНАМИ",title),
        Paragraph("предварительная автоматизированная редакция",ParagraphStyle("Sub",parent=body,alignment=TA_CENTER,fontSize=10)),Spacer(1,8*mm),
        _table([["Объект",project.name or blank],["Местонахождение",project.city or blank],["Разработчик ППРк",author],["Контактный e-mail",email],["Год",str(project.year)]],font,[48*mm,122*mm],9,False),
        Spacer(1,20*mm),_table([["Разработал","________________","____________","__________"],["Проверил","________________","____________","__________"],["Утвердил","________________","____________","__________"]],font,[35*mm,55*mm,40*mm,40*mm],8,False),
        Spacer(1,12*mm),Paragraph("Подписи, должности, организация, шифр проекта и согласования заполняются разработчиком до выпуска документа в производство.",small),PageBreak()]
    sheets=[("Пояснительная записка","Исходные данные, технология, организация и безопасность"),("Сравнение вариантов","До трёх вариантов размещения"),("Стройгенплан","Эскиз поверх исходного PDF-плана"),("Высотная привязка","Требуемая высота крюка и отметки"),("Грузовая ведомость","Массы, габариты, оснастка и количество подъёмов"),("Опасные зоны","Границы работы и перемещения грузов"),("Организация разгрузки и складирования","Технологическая последовательность"),("Требования охраны труда и промышленной безопасности","Обязательные организационные меры"),("Контрольные листы","Проверка исходных данных и готовности"),("Лист регистрации изменений","Заполняется при корректировках")]
    story += [Paragraph("ВЕДОМОСТЬ СОСТАВА ППРк",h1),_table([["№","Наименование","Содержание"]]+[[str(i),a,b] for i,(a,b) in enumerate(sheets,1)],font,[10*mm,65*mm,95*mm]),PageBreak()]
    story += [Paragraph("1. ОБЩИЕ ДАННЫЕ И ОБЛАСТЬ ПРИМЕНЕНИЯ",h1),Paragraph(f"ППРк разработан для объекта «{project.name or 'наименование не заполнено'}» в городе {project.city or 'не указан'}. Несущая система - монолитный железобетон; перегородки - газобетонные блоки; наружная облицовка - вентилируемый фасад.",body),Paragraph("Документ определяет предварительное размещение башенных кранов, проверку охвата, грузовысотных параметров, опасных зон и организацию типовых подъёмов. Расчёт фундамента крана, монтаж и демонтаж крана, проект пристёжек, фасадные люльки и специальные подъёмы разрабатываются отдельно.",body),Paragraph("Исходные документы",h2),_table([["Документ","Статус"],["Векторный PDF-план",Path(project.source_plan_pdf).name if project.source_plan_pdf else "Не приложен"],["PDF-разрез",Path(project.source_section_pdf).name if project.source_section_pdf else "Не приложен"],["Паспорт конкретного крана","Подлежит приложению перед утверждением"],["ПОС / календарный график","Подлежит сверке"],["Геология и решение по основанию","Отдельный расчёт"]],font,[75*mm,95*mm]),Paragraph("Высотные исходные данные",h2),Paragraph(f"Отметка низа котлована: {project.pit_bottom_m:g} м. Отметка верха парапета: {project.parapet_m:g} м. Расчётная высота: {project.parapet_m-project.pit_bottom_m:g} м.",body),PageBreak()]
    story += [Paragraph("2. СРАВНЕНИЕ ВАРИАНТОВ И ПРИНЯТОЕ РЕШЕНИЕ",h1)]
    rows=[["№","Статус","Краны","Модели","Срок, кал. дн.","Условия / ограничения"]]
    for index,s in enumerate(scenarios,1): rows.append([str(index),s.status,str(len(s.placements)),", ".join(p.model for p in s.placements) or "-",f"{s.calendar_days:.2f}" if s.calendar_days is not None else "-","; ".join(s.warnings+s.reasons) or "Нет"])
    story += [_table(rows,font,[9*mm,22*mm,13*mm,35*mm,22*mm,69*mm],7),Spacer(1,4*mm),Paragraph(f"Режим: {project.hours_per_day:g} ч/сут; коэффициент использования: {project.utilization:g}; приоритет - {'стоимость' if project.priority=='cost' else 'скорость'}. Стоимость {'учитывается по коммерческому предложению' if project.commercial_offer_present else 'не рассчитывается: коммерческое предложение не введено'}.",body)]
    for i,s in enumerate(scenarios,1):
        story.append(Paragraph(f"Вариант {i}",h2))
        for p in s.placements: story.append(Paragraph(f"{p.model}: X={p.x:.1f} м, Y={p.y:.1f} м; рабочий вылет {p.max_radius_m:.1f} м; требуемая высота крюка {p.required_hook_height_m:.1f} м.",body))
    story.append(PageBreak())
    story += [Paragraph("3. ХАРАКТЕРИСТИКИ КРАНОВ И ВЫСОТНАЯ ПРИВЯЗКА",h1)]
    crane_rows=[["Вар.","Кран","Модель","X, м","Y, м","R, м","H крюка, м"]]
    for i,s in enumerate(scenarios,1):
        for j,p in enumerate(s.placements,1): crane_rows.append([str(i),f"К{j}",p.model,f"{p.x:.1f}",f"{p.y:.1f}",f"{p.max_radius_m:.1f}",f"{p.required_hook_height_m:.1f}"])
    story += [_table(crane_rows,font,[13*mm,14*mm,47*mm,20*mm,20*mm,20*mm,27*mm],8),Spacer(1,4*mm),Paragraph("Требуемая высота крюка определяется по отметке точки подачи груза на здание, высоте груза, высоте строповки и безопасному зазору. Окончательная башенная комбинация, балласт, анкеровка и уровни пристёжек принимаются только по паспорту и руководству изготовителя конкретного крана.",body),Paragraph("Высотная схема на загруженном разрезе проверяется ответственным специалистом. Автоматическая численная привязка не заменяет проект пристёжек и расчёт башенной системы.",body),PageBreak()]
    story += [Paragraph("4. ГРУЗОВАЯ ВЕДОМОСТЬ И ТИПОВЫЕ ПОДЪЁМЫ",h1)]
    load_rows=[["№","Груз","Груз, кг","Оснастка, кг","Итого, кг","Габарит Д×Ш×В, м","Подъёмов"]]
    for i,load in enumerate(project.loads,1): load_rows.append([str(i),load.name,f"{load.load_kg:g}",f"{load.rigging_kg:g}",f"{load.total_kg:g}",f"{load.length_m:g}×{load.width_m:g}×{load.height_m:g}",str(load.lifts)])
    story += [_table(load_rows,font,[8*mm,45*mm,23*mm,23*mm,23*mm,34*mm,18*mm],7.5),Spacer(1,3*mm),Paragraph("Перед производством работ массы и габариты сверяются с паспортами, накладными и фактической оснасткой. Для груза, отсутствующего в ведомости, разрабатывается и утверждается отдельная схема строповки; подъём неизвестного по массе груза запрещается.",body),PageBreak()]
    sections=[("5. ПОДГОТОВИТЕЛЬНЫЕ МЕРОПРИЯТИЯ",["Оформить разрешительную документацию и назначить ответственных специалистов.","Проверить основание, пути, заземление, ограждения, освещение, связь и знаки безопасности.","Сверить фактические препятствия, ЛЭП, деревья, охранные зоны, проезды и соседние здания с планом.","Обеспечить монтажную площадку и подъезд; монтаж и демонтаж выполнять по отдельному проекту."]),("6. ОРГАНИЗАЦИЯ РАЗГРУЗКИ, СКЛАДИРОВАНИЯ И ПОДАЧИ",["Автотранспорт принимается в выделенной зоне разгрузки по команде ответственного лица.","После строповки люди покидают кузов и опасную зону; выполняется контрольный подъём на 200-300 мм.","Материал передаётся на обозначенную площадку складирования, затем - к точке подачи груза на здание.","Проходы, проезды, пожарные подъезды и доступ к инженерным сетям не загромождаются."]),("7. ОПАСНЫЕ ЗОНЫ И ОГРАНИЧЕНИЯ",["Опасная зона определяется от крайнего положения груза с учётом его максимального габарита и нормативного расстояния возможного отлёта.","Груз не должен проноситься за границей строительной площадки. Выход расчётной зоны требует отдельного решения и повторной проверки.","При допустимости защитных ограждений на монтажном горизонте их конструкция оформляется отдельным техническим решением.","Ограничители поворота и вылета настраиваются по утверждённому стройгенплану и проверяются перед работой."]),("8. СОВМЕСТНАЯ РАБОТА КРАНОВ",["При применении двух кранов назначается единый порядок взаимодействия и приоритет операций.","Обеспечиваются требуемые горизонтальные и вертикальные разрывы, зонно-координатная защита и радиосвязь.","Одновременная работа в общей зоне выполняется только по команде ответственного специалиста."]),("9. ОХРАНА ТРУДА И ПРОМЫШЛЕННАЯ БЕЗОПАСНОСТЬ",["К работе допускается аттестованный и проинструктированный персонал.","Применяются только исправные и освидетельствованные грузозахватные приспособления с маркировкой.","Запрещаются подъём людей, подтаскивание груза, освобождение защемлённых стропов краном, нахождение людей под грузом и работа при неисправных приборах безопасности.","Работа прекращается при ветре выше паспортного значения, грозе, тумане, снегопаде или недостаточной видимости.","Должны быть определены сигналы, радиоканал, аварийная остановка и порядок действий при штормовом предупреждении."])]
    for heading,bullets in sections:
        story.append(Paragraph(heading,h1))
        for item in bullets: story.append(Paragraph("• "+item,body))
        story.append(Spacer(1,2*mm))
    story.append(PageBreak())
    checklist=["Исходный план и масштаб проверены","Границы площадки и здания подтверждены","Запретные и охранные зоны нанесены","Точки подачи грузов и монтажные горизонты подтверждены","Массы, габариты и оснастка подтверждены","Паспортная грузовая характеристика сверена","Основание и фундамент крана рассчитаны","Монтаж/демонтаж разработаны отдельным проектом","Ограничители и опасные зоны назначены","Персонал, связь, знаки и ограждения обеспечены"]
    story += [Paragraph("10. КОНТРОЛЬНЫЙ ЛИСТ ГОТОВНОСТИ",h1),_table([["№","Проверка","Отметка","Ответственный / дата"]]+[[str(i),x,"□","________________"] for i,x in enumerate(checklist,1)],font,[10*mm,100*mm,18*mm,42*mm],8),PageBreak(),Paragraph("11. НОРМАТИВНЫЕ И ЭКСПЛУАТАЦИОННЫЕ ДОКУМЕНТЫ",h1)]
    norms=["ФНП для ОПО, на которых используются подъёмные сооружения, приказ Ростехнадзора № 461.","Правила по охране труда при строительстве, реконструкции и ремонте, приказ Минтруда России № 883н.","СП 48.13330.2019 «Организация строительства» с действующими изменениями.","Паспорт и руководство по эксплуатации конкретного экземпляра крана.","Проект основания, проект монтажа/демонтажа и проект пристёжек - при их применимости."]
    for item in norms: story.append(Paragraph("• "+item,body))
    story += [Spacer(1,5*mm),Paragraph("12. ЛИСТ РЕГИСТРАЦИИ ИЗМЕНЕНИЙ",h1),_table([["Изм.","Листы","Содержание изменения","Основание","Подпись","Дата"]]+[["","","","","",""] for _ in range(8)],font,[13*mm,22*mm,65*mm,30*mm,20*mm,20*mm],8),Spacer(1,4*mm),Paragraph(f"Документ сформирован {datetime.now():%d.%m.%Y %H:%M}.",small)]
    doc=SimpleDocTemplate(str(path),pagesize=A4,leftMargin=15*mm,rightMargin=15*mm,topMargin=16*mm,bottomMargin=22*mm,title=f"ППРк - {project.name}",author=project.author or "")
    doc.build(story,onFirstPage=_page_frame,onLaterPages=_page_frame)
    if scenarios:
        from pypdf import PdfReader,PdfWriter
        base=PdfReader(str(path)); writer=PdfWriter()
        for page in base.pages: writer.add_page(page)
        for index,scenario in enumerate(scenarios,1):
            packet=io.BytesIO(); canvas=Canvas(packet,pagesize=landscape(A4)); _plan_page(canvas,project,scenario,index); canvas.save(); packet.seek(0); writer.add_page(PdfReader(packet).pages[0])
            packet=io.BytesIO(); canvas=Canvas(packet,pagesize=landscape(A4)); _section_page(canvas,project,scenario,index); canvas.save(); packet.seek(0); writer.add_page(PdfReader(packet).pages[0])
        with path.open("wb") as stream: writer.write(stream)
    return path
