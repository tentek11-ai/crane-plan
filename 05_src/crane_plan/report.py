"""Формирование комплектного предварительного ППРк в стиле реальных проектов."""
from __future__ import annotations

import io
from datetime import datetime
from html import escape
from math import atan2, cos, hypot, pi, sin
from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A3, A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.lib.utils import ImageReader

from .geometry import polygon_bounds, polygon_centroid
from .models import ProjectInput, ScenarioResult
from .normative import NormativeInputError, danger_zone_offset_from_outer_edge
from .pdf_workspace import render_page

NAVY = colors.HexColor("#17365D")
RED = colors.HexColor("#C00000")


def _font() -> str:
    # ISOCP с кириллицей визуально соответствует чертёжному шрифту типа А/Б
    # по ГОСТ 2.304; Arial Narrow оставлен переносимым резервом.
    for path in (Path("C:/Windows/Fonts/isocpeur.ttf"), Path("C:/Windows/Fonts/ARIALN.TTF"), Path("C:/Windows/Fonts/arial.ttf")):
        if path.exists():
            if "CranePlanGOST" not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont("CranePlanGOST", str(path)))
            return "CranePlanGOST"
    return "Helvetica"


def _table(rows, font, widths=None, size=8, header=True):
    cell_style=ParagraphStyle("TableCell",fontName=font,fontSize=size,leading=size+2,textColor=colors.black)
    data=[[value if hasattr(value,"wrap") else Paragraph(escape(str(value)).replace("\n","<br/>"),cell_style) for value in row] for row in rows]
    table = Table(data, colWidths=widths, repeatRows=1 if header else 0, hAlign="LEFT")
    commands = [
        ("FONTNAME", (0, 0), (-1, -1), font), ("FONTSIZE", (0, 0), (-1, -1), size),
        ("LEADING", (0, 0), (-1, -1), size + 2), ("GRID", (0, 0), (-1, -1), .45, colors.black),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4), ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    if header:
        commands += [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8E8E8")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.black)]
    table.setStyle(TableStyle(commands))
    return table


def _project_stamp(canvas, project: ProjectInput, sheet_title: str, sheet_number: str = ""):
    font=_font(); width,_=canvas._pagesize; x=width-190*mm; y=5*mm; w=185*mm; h=40*mm
    canvas.setStrokeColor(colors.black); canvas.setLineWidth(.5)
    # Низ и правая сторона совпадают с рамкой листа: отдельной пересекающей рамки нет.
    canvas.line(x,y,x,y+h); canvas.line(x,y+h,x+w,y+h)
    for row in (8,16,24,32): canvas.line(x,y+row*mm,x+w,y+row*mm)
    canvas.line(x+65*mm,y,x+65*mm,y+24*mm); canvas.line(x+165*mm,y,x+165*mm,y+h)
    canvas.line(x+105*mm,y+24*mm,x+105*mm,y+h); canvas.line(x+135*mm,y+24*mm,x+135*mm,y+h)
    canvas.setFillColor(colors.black); canvas.setFont(font,5.6)
    canvas.drawString(x+2*mm,y+34.5*mm,(project.organization or "Организация ____________________")[:38])
    canvas.drawCentredString(x+120*mm,y+34.5*mm,"Стадия"); canvas.drawCentredString(x+150*mm,y+34.5*mm,"Лист")
    canvas.drawCentredString(x+175*mm,y+34.5*mm,"Листов")
    canvas.setFont(font,8); canvas.drawCentredString(x+120*mm,y+26.5*mm,project.project_stage or "ППРк")
    canvas.drawCentredString(x+150*mm,y+26.5*mm,str(sheet_number or "__")); canvas.drawCentredString(x+175*mm,y+26.5*mm,"__")
    canvas.setFont(font,5.4); canvas.drawString(x+2*mm,y+18.5*mm,(project.name or "Наименование объекта ____________________")[:48])
    canvas.drawString(x+67*mm,y+18.5*mm,(project.project_code or "Шифр проекта ____________________")[:48])
    canvas.setFont(font,6); canvas.drawString(x+67*mm,y+10.5*mm,sheet_title[:55])
    canvas.setFont(font,5.2); canvas.drawString(x+2*mm,y+10.5*mm,f"Разраб. {(project.author or '__________')[:18]}")
    canvas.drawString(x+2*mm,y+2.5*mm,f"Пров. {(project.checked_by or '__________')[:20]}")
    canvas.drawString(x+34*mm,y+2.5*mm,f"Утв. {(project.approved_by or '__________')[:20]}")


def _sheet_frame(canvas, project: ProjectInput, sheet_title: str, sheet_number: str = ""):
    width,height=canvas._pagesize; canvas.setStrokeColor(colors.black); canvas.setLineWidth(.7)
    canvas.rect(20*mm,5*mm,width-25*mm,height-10*mm)
    _project_stamp(canvas,project,sheet_title,sheet_number)


def _page_frame(canvas, doc, project: ProjectInput):
    canvas.saveState(); _sheet_frame(canvas,project,"Пояснительная записка",str(doc.page)); canvas.restoreState()


def _draw_polygon(canvas, points, transform, stroke, fill=None, width=1.3):
    if not points: return
    path = canvas.beginPath(); x,y = transform(points[0]); path.moveTo(x,y)
    for point in points[1:]: x,y=transform(point); path.lineTo(x,y)
    path.close(); canvas.setStrokeColor(stroke); canvas.setLineWidth(width)
    if fill: canvas.setFillColor(fill)
    canvas.drawPath(path, stroke=1, fill=1 if fill else 0)


def _draw_lattice(canvas, start, end, width=3*mm, panels=8):
    """Плоская ферма стрелы/противострелы с раскосами."""
    x1,y1=start; x2,y2=end; length=max(hypot(x2-x1,y2-y1),1); nx=-(y2-y1)/length*width/2; ny=(x2-x1)/length*width/2
    a=(x1+nx,y1+ny); b=(x1-nx,y1-ny); c=(x2-nx,y2-ny); d=(x2+nx,y2+ny)
    canvas.line(*a,*d); canvas.line(*b,*c); canvas.line(*a,*b); canvas.line(*c,*d)
    last_top,last_bottom=a,b
    for index in range(1,panels+1):
        ratio=index/panels; cx=x1+(x2-x1)*ratio; cy=y1+(y2-y1)*ratio
        top=(cx+nx,cy+ny); bottom=(cx-nx,cy-ny)
        canvas.line(*top,*bottom)
        if index%2: canvas.line(*last_top,*bottom)
        else: canvas.line(*last_bottom,*top)
        last_top,last_bottom=top,bottom


def _draw_tower_crane_plan(canvas, center, target, reach, color, label):
    """Узнаваемое условное изображение башенного крана в плане."""
    x,y=center; tx,ty=target; length=max(hypot(tx-x,ty-y),1); ux=(tx-x)/length; uy=(ty-y)/length
    jib=max(22*mm,reach); counter=min(24*mm,jib*.28)
    canvas.setStrokeColor(color); canvas.setFillColor(colors.white); canvas.setLineWidth(.8)
    canvas.rect(x-4*mm,y-4*mm,8*mm,8*mm,stroke=1,fill=1); canvas.line(x-4*mm,y-4*mm,x+4*mm,y+4*mm); canvas.line(x-4*mm,y+4*mm,x+4*mm,y-4*mm)
    _draw_lattice(canvas,(x,y),(x+ux*jib,y+uy*jib),3.2*mm,max(6,int(jib/(8*mm))))
    _draw_lattice(canvas,(x,y),(x-ux*counter,y-uy*counter),4*mm,4)
    canvas.setFillColor(color); canvas.rect(x-ux*(counter+4*mm)-2*mm,y-uy*(counter+4*mm)-2*mm,4*mm,4*mm,stroke=1,fill=1)
    trolley=(x+ux*jib*.72,y+uy*jib*.72); canvas.circle(*trolley,1.2*mm,stroke=1,fill=0)
    canvas.setFont(_font(),7); canvas.drawString(x+5*mm,y+5*mm,label)


def _draw_tower_crane_elevation(canvas, base_x, base_y, top_y, jib_half, color, label):
    """Фасад башенного крана: решётчатая башня, стрела, противострела и крюк."""
    mast_w=7*mm; canvas.setStrokeColor(color); canvas.setFillColor(colors.white); canvas.setLineWidth(.8)
    canvas.rect(base_x-mast_w/2,base_y,mast_w,max(top_y-base_y,8*mm),stroke=1,fill=0)
    segments=max(2,int(max(top_y-base_y,8*mm)/(11*mm)))
    for index in range(segments):
        y1=base_y+(top_y-base_y)*index/segments; y2=base_y+(top_y-base_y)*(index+1)/segments
        canvas.line(base_x-mast_w/2,y1,base_x+mast_w/2,y2); canvas.line(base_x+mast_w/2,y1,base_x-mast_w/2,y2)
    canvas.rect(base_x-5*mm,base_y-2*mm,10*mm,2*mm,stroke=1,fill=0)
    _draw_lattice(canvas,(base_x,top_y),(base_x+jib_half,top_y),4*mm,max(6,int(jib_half/(8*mm))))
    _draw_lattice(canvas,(base_x,top_y),(base_x-jib_half*.38,top_y),4.5*mm,5)
    canvas.rect(base_x-jib_half*.38-5*mm,top_y-3*mm,5*mm,6*mm,stroke=1,fill=0)
    canvas.rect(base_x+2*mm,top_y-7*mm,6*mm,6*mm,stroke=1,fill=0)
    hook_x=base_x+jib_half*.78; canvas.line(hook_x,top_y-2*mm,hook_x,base_y+8*mm); canvas.circle(hook_x,base_y+6*mm,1.7*mm,stroke=1,fill=0)
    canvas.setFillColor(color); canvas.setFont(_font(),7); canvas.drawString(base_x+7*mm,top_y+5*mm,label)


def _plan_page(canvas: Canvas, project: ProjectInput, scenario: ScenarioResult, number: int) -> None:
    font=_font(); width,height=landscape(A4); canvas.saveState(); canvas.setFont(font,14); canvas.setFillColor(NAVY)
    canvas.drawString(22*mm,height-13*mm,f"СТРОЙГЕНПЛАН. Вариант {number}: расположение башенных кранов")
    left,bottom=22*mm,48*mm; draw_w,draw_h=width-29*mm,height-68*mm; transform=None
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
        canvas.setFont(font,7); canvas.drawString(x+2*mm,y+2*mm,f"ТПГ-{index}")
    crane_colors=[colors.HexColor("#004C99"),colors.HexColor("#C05000")]
    building_target=transform(polygon_centroid(project.site.building))
    clip=canvas.beginPath(); clip.rect(left,bottom,draw_w,draw_h); canvas.saveState(); canvas.clipPath(clip,stroke=0,fill=0)
    for index,placement in enumerate(scenario.placements,1):
        x,y=transform((placement.x,placement.y)); rx,_=transform((placement.x+placement.max_radius_m,placement.y)); radius=abs(rx-x)
        color=crane_colors[(index-1)%len(crane_colors)]; canvas.setStrokeColor(color); canvas.setLineWidth(.9); canvas.setDash(6,3); canvas.circle(x,y,radius,stroke=1,fill=0); canvas.setDash()
        _draw_tower_crane_plan(canvas,(x,y),building_target,radius,color,f"К{index} {placement.model}; R={placement.max_radius_m:.1f} м")
    canvas.restoreState()
    canvas.setFillColor(colors.black); canvas.setFont(font,7)
    canvas.drawString(22*mm,49*mm,"Синий - здание; красный - запрет/опасная огибающая; оранжевый - разгрузка; фиолетовый - склад; ТПГ - точка подачи груза.")
    canvas.drawRightString(width-7*mm,49*mm,"Эскиз спроецирован на загруженный план PDF")
    _sheet_frame(canvas,project,"Стройгенплан. Расстановка башенных кранов",str(number)); canvas.restoreState(); canvas.showPage()


def _section_page(canvas: Canvas, project: ProjectInput, scenario: ScenarioResult, number: int) -> None:
    font=_font(); width,height=landscape(A4); canvas.saveState(); canvas.setFont(font,14); canvas.setFillColor(NAVY)
    canvas.drawString(22*mm,height-13*mm,f"ВЫСОТНАЯ ПРИВЯЗКА. Вариант {number}")
    left,bottom=22*mm,48*mm; draw_w,draw_h=width-29*mm,height-68*mm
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
        _,ty=cv_height(placement.required_hook_height_m); color=[colors.HexColor("#004C99"),colors.HexColor("#C05000")][(index-1)%2]
        base_x=ox-(18*mm if len(scenario.placements)>1 and index==1 else 0)+(18*mm if len(scenario.placements)>1 and index==2 else 0)
        _draw_tower_crane_elevation(canvas,base_x,oy,ty,42*mm,color,f"К{index} {placement.model}; Hкр={placement.required_hook_height_m:.1f} м")
    canvas.setFillColor(colors.black); canvas.setFont(font,7)
    note="Привязка выполнена по двум точкам загруженного PDF-разреза." if calibrated else "Разрез не откалиброван: показана расчётная схема без привязки к исходному PDF."
    canvas.drawString(22*mm,49*mm,note); canvas.drawRightString(width-7*mm,49*mm,"Проверить по паспорту крана и проекту пристёжек")
    _sheet_frame(canvas,project,"Высотная привязка башенного крана",str(number)); canvas.restoreState(); canvas.showPage()


def _wrapped(canvas, text, x, y, width_chars=55, leading=3.5*mm, max_lines=4):
    words=text.split(); lines=[]; current=""
    for word in words:
        test=(current+" "+word).strip()
        if len(test)>width_chars and current: lines.append(current); current=word
        else: current=test
    if current: lines.append(current)
    for index,line in enumerate(lines[:max_lines]): canvas.drawString(x,y-index*leading,line)


def _canvas_table(canvas, rows, x, y_top, widths, font, size=6.2, header=True):
    style=ParagraphStyle("CanvasCell",fontName=font,fontSize=size,leading=size+1,alignment=TA_CENTER,textColor=colors.black)
    data=[[Paragraph(str(value),style) for value in row] for row in rows]
    table=Table(data,colWidths=widths,repeatRows=1 if header else 0)
    commands=[("FONTNAME",(0,0),(-1,-1),font),("GRID",(0,0),(-1,-1),.45,colors.black),("VALIGN",(0,0),(-1,-1),"MIDDLE"),("LEFTPADDING",(0,0),(-1,-1),2),("RIGHTPADDING",(0,0),(-1,-1),2),("TOPPADDING",(0,0),(-1,-1),2),("BOTTOMPADDING",(0,0),(-1,-1),2)]
    if header: commands.append(("BACKGROUND",(0,0),(-1,0),colors.HexColor("#E8E8E8")))
    table.setStyle(TableStyle(commands)); _,height=table.wrap(sum(widths),1000*mm); table.drawOn(canvas,x,y_top-height); return height


def _sling_type(name: str) -> tuple[str,str]:
    low=name.lower()
    if "арматур" in low: return "Двухточечная строповка пакета", "Два петлевых стропа или траверса; применять оттяжки."
    if "опалуб" in low: return "Четырёхветвевая схема за штатные точки", "Проверить замки пакета и исключить свободные элементы."
    if "газоблок" in low or "поддон" in low: return "Поддон в сертифицированной таре", "Обязательны ограждение/сетка от выпадения блоков."
    if "бадь" in low or "бетон" in low: return "За штатные цапфы или проушины бадьи", "Затвор закрыт; нахождение под бадьёй запрещено."
    if "фасад" in low: return "Пакет с траверсой и двумя поясами", "Защитить кромки и исключить прогиб элементов."
    if "контейнер" in low or "раствор" in low: return "Четырёхветвевая схема за проушины", "Проверить запорные устройства и отсутствие налипания."
    return "Симметричная четырёхветвевая схема", "Точки зацепки и оснастку подтвердить изготовителем груза."


def _draw_sling_card(canvas, project: ProjectInput, load, x, y, w, h, number):
    font=_font(); canvas.setStrokeColor(colors.black); canvas.setLineWidth(.5); canvas.rect(x,y,w,h)
    canvas.setFont(font,9); canvas.setFillColor(NAVY); canvas.drawString(x+4*mm,y+h-6*mm,f"{number}. {load.name}")
    diagram_cx=x+38*mm; hook_y=y+h-17*mm; load_y=y+18*mm; load_w=min(52*mm,max(30*mm,load.length_m/max(load.length_m,load.width_m)*52*mm))
    canvas.setStrokeColor(colors.black); canvas.setLineWidth(1.2); canvas.circle(diagram_cx,hook_y,2.2*mm,stroke=1,fill=0)
    title,note=_sling_type(load.name); use_spreader=("арматур" in load.name.lower() or "фасад" in load.name.lower())
    if use_spreader:
        canvas.line(diagram_cx,hook_y-2*mm,diagram_cx,hook_y-9*mm); canvas.line(diagram_cx-21*mm,hook_y-9*mm,diagram_cx+21*mm,hook_y-9*mm)
        canvas.line(diagram_cx-18*mm,hook_y-9*mm,diagram_cx-load_w/2+3*mm,load_y+12*mm); canvas.line(diagram_cx+18*mm,hook_y-9*mm,diagram_cx+load_w/2-3*mm,load_y+12*mm)
    else:
        canvas.line(diagram_cx-1*mm,hook_y-2*mm,diagram_cx-load_w/2+3*mm,load_y+12*mm); canvas.line(diagram_cx+1*mm,hook_y-2*mm,diagram_cx+load_w/2-3*mm,load_y+12*mm)
        canvas.line(diagram_cx,hook_y-2*mm,diagram_cx-10*mm,load_y+12*mm); canvas.line(diagram_cx,hook_y-2*mm,diagram_cx+10*mm,load_y+12*mm)
    low=load.name.lower(); canvas.setFillColor(colors.HexColor("#F4F4F4")); canvas.rect(diagram_cx-load_w/2,load_y,load_w,12*mm,stroke=1,fill=1)
    if "газоблок" in low or "поддон" in low or "кирпич" in low:
        canvas.line(diagram_cx-load_w/2,load_y,diagram_cx+load_w/2,load_y+12*mm); canvas.line(diagram_cx+load_w/2,load_y,diagram_cx-load_w/2,load_y+12*mm)
        for offset in (-load_w/4,0,load_w/4): canvas.line(diagram_cx+offset,load_y,diagram_cx+offset,load_y+12*mm)
        canvas.line(diagram_cx-load_w/2,load_y+6*mm,diagram_cx+load_w/2,load_y+6*mm)
    elif "арматур" in low:
        for offset in (-4,-2,0,2,4): canvas.line(diagram_cx-load_w/2+2*mm,load_y+(6+offset/2)*mm,diagram_cx+load_w/2-2*mm,load_y+(6+offset/2)*mm)
    elif "опалуб" in low or "фанер" in low:
        for offset in (-load_w/3,0,load_w/3): canvas.line(diagram_cx+offset,load_y,diagram_cx+offset,load_y+12*mm)
        canvas.line(diagram_cx-load_w/2,load_y,diagram_cx+load_w/2,load_y+12*mm); canvas.line(diagram_cx+load_w/2,load_y,diagram_cx-load_w/2,load_y+12*mm)
    elif "бадь" in low or "бетон" in low:
        canvas.line(diagram_cx-load_w/3,load_y,diagram_cx-load_w/5,load_y-7*mm); canvas.line(diagram_cx+load_w/3,load_y,diagram_cx+load_w/5,load_y-7*mm); canvas.line(diagram_cx-load_w/5,load_y-7*mm,diagram_cx+load_w/5,load_y-7*mm)
    canvas.setFillColor(colors.black); canvas.setFont(font,7)
    canvas.drawCentredString(diagram_cx,load_y+4.5*mm,f"Q={load.total_kg:.0f} кг")
    tx=x+72*mm; canvas.setFont(font,7.5); canvas.setFillColor(NAVY); _wrapped(canvas,title,tx,y+h-18*mm,45,3.7*mm,3)
    canvas.setFillColor(colors.black); canvas.setFont(font,6.5); _wrapped(canvas,note,tx,y+h-34*mm,48,3.3*mm,4)
    _wrapped(canvas,"Марку, количество ветвей, угол, точки зацепки и грузоподъёмность оснастки утвердить отдельной картой строповки.",tx,y+h-51*mm,51,3.1*mm,4)


def _slinging_page(canvas: Canvas, project: ProjectInput, loads, page_number: int, sheet_number: int):
    font=_font(); width,height=landscape(A3); canvas.saveState(); canvas.setFillColor(NAVY); canvas.setFont(font,14)
    canvas.drawString(22*mm,height-14*mm,f"ТИПОВЫЕ СХЕМЫ СТРОПОВКИ. ТАБЛИЦА МАСС ГРУЗОВ. Лист {page_number}")
    positions=[(22*mm,195*mm),(155*mm,195*mm),(22*mm,124*mm),(155*mm,124*mm),(22*mm,53*mm),(155*mm,53*mm)]
    for index,(load,pos) in enumerate(zip(loads,positions),1): _draw_sling_card(canvas,project,load,*pos,128*mm,66*mm,(page_number-1)*6+index)
    table_x=290*mm; canvas.setFillColor(NAVY); canvas.setFont(font,10); canvas.drawString(table_x,257*mm,"ТАБЛИЦА МАСС ГРУЗОВ")
    mass_rows=[["№","Наименование элемента","Элемент, кг","Оснастка, кг","Всего, кг","Схема","Подъёмов"]]
    for index,load in enumerate(loads,1):
        mass_rows.append([str((page_number-1)*6+index),load.name,f"{load.load_kg:g}",f"{load.rigging_kg:g}",f"{load.total_kg:g}",str((page_number-1)*6+index),str(load.lifts)])
    used=_canvas_table(canvas,mass_rows,table_x,253*mm,[7*mm,40*mm,16*mm,16*mm,16*mm,12*mm,14*mm],font,5.8)
    rigging_y=249*mm-used; canvas.setFont(font,10); canvas.setFillColor(NAVY); canvas.drawString(table_x,rigging_y,"ВЕДОМОСТЬ ГРУЗОЗАХВАТНЫХ ПРИСПОСОБЛЕНИЙ")
    rig_rows=[["Тип","Наименование","Кол-во","Подтверждение"]]
    for index,load in enumerate(loads,1):
        title,_=_sling_type(load.name); rig_rows.append([str((page_number-1)*6+index),title,"1 компл.","Паспорт / бирка"])
    _canvas_table(canvas,rig_rows,table_x,rigging_y-4*mm,[10*mm,61*mm,18*mm,32*mm],font,5.8)
    canvas.setFont(font,6.2); canvas.setFillColor(RED); _wrapped(canvas,"Работы выполнять только по утверждённым схемам. Массу груза, марку стропа, число ветвей, угол между ветвями, точки зацепки и грузоподъёмность оснастки подтвердить до подъёма.",290*mm,73*mm,82,3.4*mm,6)
    _sheet_frame(canvas,project,"Схемы строповки. Таблица масс грузов",str(sheet_number)); canvas.restoreState(); canvas.showPage()


def _arrow(canvas,x1,y1,x2,y2):
    from math import atan2,cos,sin,pi
    canvas.line(x1,y1,x2,y2); angle=atan2(y2-y1,x2-x1)
    for delta in (.8,-.8): canvas.line(x2,y2,x2-5*mm*cos(angle+delta),y2-5*mm*sin(angle+delta))


def _logistics_page(canvas: Canvas, project: ProjectInput, sheet_number: int):
    font=_font(); width,height=landscape(A4); canvas.saveState(); canvas.setFont(font,14); canvas.setFillColor(NAVY)
    canvas.drawString(22*mm,height-13*mm,"ТЕХНОЛОГИЧЕСКАЯ СХЕМА: РАЗГРУЗКА - СКЛАД - ПОДАЧА")
    boxes=[("Грузовой автомобиль","Подача по команде"),("Зона разгрузки","Строповка и контрольный подъём 200-300 мм"),("Зона складирования","Устойчивое размещение по видам материалов"),("Точка подачи на здании","Приём груза обученным персоналом")]
    x_positions=[22,87,152,217]
    for (title,note),xm in zip(boxes,x_positions):
        x=xm*mm; y=95*mm; canvas.setFillColor(colors.HexColor("#E7EEF6")); canvas.setStrokeColor(NAVY); canvas.rect(x,y,58*mm,42*mm,stroke=1,fill=1)
        canvas.setFillColor(NAVY); canvas.setFont(font,9); canvas.drawCentredString(x+29*mm,y+32*mm,title)
        canvas.setFillColor(colors.black); canvas.setFont(font,6.5); _wrapped(canvas,note,x+4*mm,y+23*mm,40,3.3*mm,5)
    canvas.setStrokeColor(colors.HexColor("#008040")); canvas.setLineWidth(2)
    for a,b in zip(x_positions,x_positions[1:]): _arrow(canvas,(a+58)*mm,116*mm,b*mm,116*mm)
    notes=["1. Водитель покидает кабину/опасную зону по принятой схеме.","2. Стропальщик проверяет массу, маркировку и исправность тары.","3. После натяжения выполняется пробный подъём на 200-300 мм.","4. Пронос над людьми, бытовыми помещениями и действующими проездами запрещён.","5. Путь груза назначается внутри границ площадки и контролируемой опасной зоны."]
    canvas.setFont(font,8); canvas.setFillColor(colors.black)
    for i,note in enumerate(notes): canvas.drawString(22*mm,(78-i*8)*mm,note)
    _sheet_frame(canvas,project,"Схема разгрузки, складирования и подачи",str(sheet_number)); canvas.restoreState(); canvas.showPage()


def _installation_page(canvas: Canvas, project: ProjectInput, sheet_number: int):
    font=_font(); width,height=landscape(A4); canvas.saveState(); canvas.setFont(font,14); canvas.setFillColor(NAVY)
    canvas.drawString(22*mm,height-13*mm,"ТЕХНОЛОГИЧЕСКАЯ СХЕМА ПОДЪЁМА И МОНТАЖА ЭЛЕМЕНТА")
    steps=[("1","Осмотр груза и оснастки"),("2","Строповка по утверждённой карте"),("3","Пробный подъём 200-300 мм"),("4","Перемещение с оттяжками"),("5","Наведение и временное закрепление"),("6","Расстроповка после устойчивого закрепления")]
    for index,(num,label) in enumerate(steps):
        col=index%3; row=index//3; x=(22+col*89)*mm; y=(118-row*63)*mm
        canvas.setFillColor(colors.HexColor("#F3F6F9")); canvas.setStrokeColor(NAVY); canvas.roundRect(x,y,82*mm,48*mm,3*mm,stroke=1,fill=1)
        canvas.setFillColor(NAVY); canvas.circle(x+10*mm,y+34*mm,6*mm,stroke=1,fill=0); canvas.setFont(font,11); canvas.drawCentredString(x+10*mm,y+31*mm,num)
        canvas.setFont(font,8); _wrapped(canvas,label,x+20*mm,y+37*mm,36,4*mm,4)
        if index<5:
            nx=(22+((index+1)%3)*89)*mm if (index+1)%3 else 0
            if col<2: canvas.setStrokeColor(colors.HexColor("#008040")); _arrow(canvas,x+82*mm,y+24*mm,x+88*mm,y+24*mm)
    canvas.setFont(font,7); canvas.setFillColor(RED); canvas.drawString(22*mm,49*mm,"Запрещается исправлять положение стропов на весу, находиться под грузом и расстроповывать незакреплённый элемент.")
    _sheet_frame(canvas,project,"Последовательность подъёма и монтажа",str(sheet_number)); canvas.restoreState(); canvas.showPage()


def _coordination_page(canvas: Canvas, project: ProjectInput, sheet_number: int):
    font=_font(); width,height=landscape(A4); canvas.saveState(); canvas.setFont(font,14); canvas.setFillColor(NAVY)
    canvas.drawString(22*mm,height-13*mm,"СХЕМА СОВМЕСТНОЙ РАБОТЫ ДВУХ БАШЕННЫХ КРАНОВ")
    c1=(95*mm,112*mm); c2=(175*mm,112*mm); radius=58*mm
    canvas.setStrokeColor(colors.HexColor("#008040")); canvas.setLineWidth(1.5); canvas.circle(*c1,radius,stroke=1,fill=0)
    canvas.setStrokeColor(colors.HexColor("#C06000")); canvas.circle(*c2,radius,stroke=1,fill=0)
    canvas.setFillColor(colors.HexColor("#008040")); canvas.circle(*c1,3*mm,stroke=0,fill=1); canvas.setFillColor(colors.HexColor("#C06000")); canvas.circle(*c2,3*mm,stroke=0,fill=1)
    canvas.setFillColor(colors.black); canvas.setFont(font,8); canvas.drawString(c1[0]-8*mm,c1[1]+5*mm,"Кран К1"); canvas.drawString(c2[0]-8*mm,c2[1]+5*mm,"Кран К2")
    canvas.setDash(4,3); canvas.setStrokeColor(RED); canvas.rect(117*mm,70*mm,36*mm,84*mm,stroke=1,fill=0); canvas.setDash()
    canvas.setFillColor(RED); canvas.drawCentredString(135*mm,65*mm,"Зона совместного контроля")
    notes=["- назначить разные уровни стрел и проверить вертикальный габарит;","- обеспечить не менее установленного проектом горизонтального разрыва;","- задать секторы, приоритет движения и запрет одновременного входа в общую зону;","- применить координатную защиту, радиосвязь и единый порядок команд;","- фактические ограничения уточнить по выбранным кранам и утверждённому ППРк."]
    canvas.setFont(font,7.5); canvas.setFillColor(colors.black)
    for i,note in enumerate(notes): canvas.drawString(22*mm,(75-i*6)*mm,note)
    _sheet_frame(canvas,project,"Совместная работа двух кранов",str(sheet_number)); canvas.restoreState(); canvas.showPage()


def generate_report(path: str|Path, project: ProjectInput, scenarios: list[ScenarioResult], selected_pages: list[int] | None = None) -> Path:
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True); font=_font(); styles=getSampleStyleSheet()
    for style in styles.byName.values(): style.fontName=font
    title=ParagraphStyle("PPRKTitle",parent=styles["Title"],fontName=font,fontSize=17,leading=21,textColor=colors.black,alignment=TA_CENTER,spaceAfter=8*mm)
    h1=ParagraphStyle("PPRKH1",parent=styles["Heading1"],fontName=font,fontSize=13,leading=16,textColor=colors.black,spaceBefore=2*mm,spaceAfter=4*mm)
    h2=ParagraphStyle("PPRKH2",parent=styles["Heading2"],fontName=font,fontSize=10,leading=13,textColor=colors.black,spaceBefore=3*mm,spaceAfter=1.5*mm)
    body=ParagraphStyle("PPRKBody",parent=styles["Normal"],fontName=font,fontSize=8.5,leading=12,alignment=TA_JUSTIFY,spaceAfter=2*mm)
    small=ParagraphStyle("PPRKSmall",parent=body,fontSize=7.5,leading=10,alignment=TA_LEFT)
    blank="____________________________"; author=project.author.strip() or blank; email=project.email.strip() or blank
    story=[Spacer(1,12*mm),Paragraph("ПРОЕКТ ПРОИЗВОДСТВА РАБОТ КРАНАМИ",title),
        Paragraph("предварительная автоматизированная редакция",ParagraphStyle("Sub",parent=body,alignment=TA_CENTER,fontSize=10)),Spacer(1,8*mm),
        _table([["Объект",project.name or blank],["Местонахождение",project.city or blank],["Организация",project.organization or blank],["Шифр / стадия",f"{project.project_code or blank} / {project.project_stage or 'ППРк'}"],["Разработчик ППРк",author],["Проверил",project.checked_by or blank],["Утвердил",project.approved_by or blank],["Контактный e-mail",email],["Год",str(project.year)]],font,[48*mm,122*mm],9,False),
        Spacer(1,20*mm),_table([["Разработал","________________","____________","__________"],["Проверил","________________","____________","__________"],["Утвердил","________________","____________","__________"]],font,[35*mm,55*mm,40*mm,40*mm],8,False),
        Spacer(1,12*mm),Paragraph("Подписи, должности, организация, шифр проекта и согласования заполняются разработчиком до выпуска документа в производство.",small),PageBreak()]
    sheets=[("Пояснительная записка","Исходные данные, технология, организация и безопасность"),("Сравнение вариантов","До трёх вариантов размещения"),("Стройгенплан","Эскиз поверх исходного PDF-плана"),("Высотная привязка","Требуемая высота крюка и отметки"),("Грузовая ведомость","Массы, габариты, оснастка и количество подъёмов"),("Схемы строповки","Типовые схемы для каждого груза"),("Опасные зоны","Границы работы и перемещения грузов"),("Разгрузка, складирование и подача","Технологическая схема материального потока"),("Подъём и монтаж элемента","Последовательность безопасной операции"),("Совместная работа кранов","Зоны и организационные ограничения"),("Требования охраны труда и промышленной безопасности","Обязательные организационные меры"),("Контрольные листы","Проверка исходных данных и готовности"),("Лист регистрации изменений","Заполняется при корректировках")]
    story += [Paragraph("ВЕДОМОСТЬ СОСТАВА ППРк",h1),_table([["№","Наименование","Содержание"]]+[[str(i),a,b] for i,(a,b) in enumerate(sheets,1)],font,[10*mm,65*mm,95*mm]),PageBreak()]
    story += [Paragraph("1. ОБЩИЕ ДАННЫЕ И ОБЛАСТЬ ПРИМЕНЕНИЯ",h1),Paragraph(f"ППРк разработан для объекта «{project.name or 'наименование не заполнено'}» в городе {project.city or 'не указан'}. Несущая система - монолитный железобетон; перегородки - газобетонные блоки; наружная облицовка - вентилируемый фасад.",body),Paragraph("Документ определяет предварительное размещение башенных кранов, проверку охвата, грузовысотных параметров, опасных зон и организацию типовых подъёмов. Расчёт фундамента крана, монтаж и демонтаж крана, проект пристёжек, фасадные люльки и специальные подъёмы разрабатываются отдельно.",body),Paragraph("Исходные документы",h2),_table([["Документ","Статус"],["Векторный PDF-план",Path(project.source_plan_pdf).name if project.source_plan_pdf else "Не приложен"],["PDF-разрез",Path(project.source_section_pdf).name if project.source_section_pdf else "Не приложен"],["Паспорт конкретного крана","Подлежит приложению перед утверждением"],["ПОС / календарный график","Подлежит сверке"],["Геология и решение по основанию","Отдельный расчёт"]],font,[75*mm,95*mm]),Paragraph("Высотные исходные данные",h2),Paragraph(f"Отметка низа котлована: {project.pit_bottom_m:g} м. Отметка верха парапета: {project.parapet_m:g} м. Расчётная высота: {project.parapet_m-project.pit_bottom_m:g} м.",body),PageBreak()]
    story += [Paragraph("2. СРАВНЕНИЕ ВАРИАНТОВ И ПРИНЯТОЕ РЕШЕНИЕ",h1)]
    rows=[["№","Статус","Краны","Модели","Срок, кал. дн.","Условия / ограничения"]]
    for index,s in enumerate(scenarios,1): rows.append([str(index),s.status,str(len(s.placements)),", ".join(p.model for p in s.placements) or "-",f"{s.calendar_days:.2f}" if s.calendar_days is not None else "-","; ".join(s.warnings+s.reasons) or "Нет"])
    story += [_table(rows,font,[9*mm,22*mm,13*mm,35*mm,22*mm,69*mm],7),Spacer(1,4*mm),Paragraph(f"Режим: {project.hours_per_day:g} ч/сут; коэффициент использования: {project.utilization:g}; приоритет - {'стоимость' if project.priority=='cost' else 'скорость'}. Стоимость {'учитывается по коммерческому предложению' if project.commercial_offer_present else 'не рассчитывается: коммерческое предложение не введено'}.",body)]
    for i,s in enumerate(scenarios,1):
        story.append(Paragraph(f"Вариант {i}",h2))
        for p in s.placements: story.append(Paragraph(f"{p.model}: X={p.x:.1f} м, Y={p.y:.1f} м; рабочий вылет {p.max_radius_m:.1f} м; требуемая высота крюка {p.required_hook_height_m:.1f} м.",body))
    story.append(Paragraph("Алгоритм выбора положения крана",h2))
    algorithm_steps=[
        "Граница площадки покрывается регулярной сеткой с шагом 2 м. Каждая узловая точка рассматривается как возможная ось вращения крана.",
        "Исключаются точки вне площадки, внутри здания, в запретных зонах и за пределами введённого диапазона расстояний от здания.",
        "Контур здания дискретизируется контрольными точками с шагом не более 5 м. Вариант с одним краном допускается только при покрытии всех точек подачи грузов и всего контура здания.",
        "Для каждой точки подачи и каждого груза проверяются вылет, паспортная грузоподъёмность Q(R), требуемая высота крюка Hкр = Hточки + 2,3 + Hгруза + 1,5 и опасная зона.",
        "Если один кран не покрывает весь контур, перебираются пары допустимых позиций. Пара принимается, когда объединение зон двух кранов покрывает весь контур и все точки подачи, а расстояние между осями не менее 5 м.",
        "Допустимые варианты ранжируются по числу кранов, календарной продолжительности, рабочему вылету и приоритету модели. При приоритете цены штраф за второй кран существенно выше; при приоритете скорости допускается преимущество параллельной работы.",
    ]
    for step_index,item in enumerate(algorithm_steps,1): story.append(Paragraph(f"{step_index}. {item}",small))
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
    sections=[("5. ПОДГОТОВИТЕЛЬНЫЕ МЕРОПРИЯТИЯ",["Оформить разрешительную документацию и назначить ответственных специалистов.","Проверить основание, пути, заземление, ограждения, освещение, связь и знаки безопасности.","Сверить фактические препятствия, ЛЭП, действующие кабели, деревья, охранные зоны, проезды и соседние здания с планом; до начала работ выполнить предусмотренный проектом вынос или защиту коммуникаций.","Обеспечить монтажную площадку и подъезд; монтаж и демонтаж выполнять по отдельному проекту."]),("6. ОРГАНИЗАЦИЯ РАЗГРУЗКИ, СКЛАДИРОВАНИЯ И ПОДАЧИ",["Автотранспорт принимается в выделенной зоне разгрузки по команде ответственного лица; работа крана над кабиной запрещается.","После строповки люди покидают кузов и опасную зону; выполняется контрольный подъём на 200-300 мм.","Материал передаётся на обозначенную площадку складирования, затем - к точке подачи груза на здание.","Арматура, опалубка и иные материалы складируются устойчиво по типу, с прокладками и проходами; высота штабеля подтверждается технологической картой.","Проходы, проезды, пожарные подъезды и доступ к инженерным сетям не загромождаются."]),("7. ОПАСНЫЕ ЗОНЫ И ОГРАНИЧЕНИЯ",["Опасная зона определяется от крайнего положения груза с учётом его максимального габарита и нормативного расстояния возможного отлёта.","Груз не должен проноситься за границей строительной площадки. Выход расчётной зоны требует отдельного решения и повторной проверки.","При допустимости защитных ограждений на монтажном горизонте их конструкция оформляется отдельным техническим решением.","Ограничители поворота и вылета настраиваются по утверждённому стройгенплану и проверяются перед работой.","Места стоянки автотранспорта и складирования назначаются за пределами путей движения противовеса и контролируемой зоны, если паспортом или ППРк не установлено иное."]),("8. СОВМЕСТНАЯ РАБОТА КРАНОВ",["При применении двух кранов назначается единый порядок взаимодействия и приоритет операций.","Обеспечиваются требуемые горизонтальные и вертикальные разрывы, зонно-координатная защита и радиосвязь.","Одновременная работа в общей зоне выполняется только по команде ответственного специалиста.","В общей зоне запрещается одновременное перемещение грузов без согласованной очередности; расстояния между грузами, стрелами и конструкциями подтверждаются отдельной схемой совместной работы."]),("9. ОХРАНА ТРУДА И ПРОМЫШЛЕННАЯ БЕЗОПАСНОСТЬ",["К работе допускается аттестованный и проинструктированный персонал.","Применяются только исправные и освидетельствованные грузозахватные приспособления с маркировкой.","Запрещаются подъём людей, подтаскивание груза, освобождение защемлённых стропов краном, нахождение людей под грузом и работа при неисправных приборах безопасности.","Работа прекращается при ветре выше паспортного значения, грозе, тумане, снегопаде или недостаточной видимости.","Должны быть определены сигналы, радиоканал, аварийная остановка и порядок действий при штормовом предупреждении."])]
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
    doc=SimpleDocTemplate(str(path),pagesize=A4,leftMargin=25*mm,rightMargin=10*mm,topMargin=16*mm,bottomMargin=50*mm,title=f"ППРк - {project.name}",author=project.author or "")
    page_callback=lambda canvas,doc:_page_frame(canvas,doc,project)
    doc.build(story,onFirstPage=page_callback,onLaterPages=page_callback)
    if scenarios:
        from pypdf import PdfReader,PdfWriter
        base=PdfReader(str(path)); writer=PdfWriter()
        for page in base.pages: writer.add_page(page)
        for index,scenario in enumerate(scenarios,1):
            packet=io.BytesIO(); canvas=Canvas(packet,pagesize=landscape(A4)); _plan_page(canvas,project,scenario,index); canvas.save(); packet.seek(0); writer.add_page(PdfReader(packet).pages[0])
            packet=io.BytesIO(); canvas=Canvas(packet,pagesize=landscape(A4)); _section_page(canvas,project,scenario,index); canvas.save(); packet.seek(0); writer.add_page(PdfReader(packet).pages[0])
        for page_index,start in enumerate(range(0,len(project.loads),6),1):
            packet=io.BytesIO(); canvas=Canvas(packet,pagesize=landscape(A3)); _slinging_page(canvas,project,project.loads[start:start+6],page_index,len(writer.pages)+1); canvas.save(); packet.seek(0); writer.add_page(PdfReader(packet).pages[0])
        packet=io.BytesIO(); canvas=Canvas(packet,pagesize=landscape(A4)); _logistics_page(canvas,project,len(writer.pages)+1); canvas.save(); packet.seek(0); writer.add_page(PdfReader(packet).pages[0])
        packet=io.BytesIO(); canvas=Canvas(packet,pagesize=landscape(A4)); _installation_page(canvas,project,len(writer.pages)+1); canvas.save(); packet.seek(0); writer.add_page(PdfReader(packet).pages[0])
        packet=io.BytesIO(); canvas=Canvas(packet,pagesize=landscape(A4)); _coordination_page(canvas,project,len(writer.pages)+1); canvas.save(); packet.seek(0); writer.add_page(PdfReader(packet).pages[0])
        with path.open("wb") as stream: writer.write(stream)
    if selected_pages is not None:
        from pypdf import PdfReader,PdfWriter
        reader=PdfReader(str(path)); page_count=len(reader.pages)
        if not selected_pages:
            raise ValueError("Для итогового ППРк должен быть выбран хотя бы один лист")
        if len(set(selected_pages))!=len(selected_pages) or any(index<0 or index>=page_count for index in selected_pages):
            raise ValueError("Некорректный состав или порядок листов ППРк")
        selected_writer=PdfWriter()
        for index in selected_pages: selected_writer.add_page(reader.pages[index])
        selected_path=path.with_name(path.stem+"_selected.pdf")
        with selected_path.open("wb") as stream: selected_writer.write(stream)
        selected_path.replace(path)
    return path
