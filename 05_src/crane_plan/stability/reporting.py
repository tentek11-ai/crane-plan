"""Read-only selection and rendering of the optional stability evidence sheet."""

from __future__ import annotations

import io
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, landscape
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen.canvas import Canvas

from .domain import AnalysisStatus, GuaranteeLevel, StabilityParameter
from .serialization import ProtocolFreshness, StabilityProtocol, validate_stability_protocol


ALGORITHM_VERSION = "STABILITY-1.0"

_PARAMETER_LABELS = {
    StabilityParameter.AXIS_POSITION: "Смещение оси крана",
    StabilityParameter.LOAD_MASS: "Увеличение массы груза",
    StabilityParameter.RIGGING_MASS: "Увеличение массы оснастки",
    StabilityParameter.PLAN_SCALE: "Погрешность масштаба плана",
    StabilityParameter.VERTICAL_INPUTS: "Изменение высотных данных",
    StabilityParameter.SITE_BOUNDARY: "Уточнение границы площадки",
    StabilityParameter.BUILDING_CONTOUR: "Уточнение контура здания",
    StabilityParameter.RESTRICTED_ZONES: "Расширение запретных зон",
    StabilityParameter.PAIR_RELATIVE_POSITION: "Взаимное положение двух кранов",
    StabilityParameter.PAIR_VERTICAL_SEPARATION: "Высотное разделение двух кранов",
}

_STATUS_LABELS = {
    AnalysisStatus.BLOCKED: "АНАЛИЗ ЗАБЛОКИРОВАН",
    AnalysisStatus.INDETERMINATE: "ТРЕБУЕТСЯ ДОПОЛНИТЕЛЬНОЕ ИССЛЕДОВАНИЕ",
    AnalysisStatus.ERROR: "ТРЕБУЕТСЯ ДОПОЛНИТЕЛЬНОЕ ИССЛЕДОВАНИЕ",
    AnalysisStatus.CANCELLED: "АНАЛИЗ ОСТАНОВЛЕН",
}


def select_current_stability_result(
    protocol: StabilityProtocol | None,
    variant_id: str,
    *,
    stage1_sha256: str,
    catalog_digest: str | None = None,
    variant_fingerprint: str | None = None,
):
    """Return one current, integrity-checked result; stale evidence is omitted."""

    if protocol is None or not variant_id or not stage1_sha256:
        return None
    expected_catalog = catalog_digest or protocol.metadata.catalog_digest
    freshness = validate_stability_protocol(
        protocol,
        stage1_sha256=stage1_sha256,
        catalog_digest=expected_catalog,
        variant_fingerprints=protocol.metadata.variant_fingerprints,
        algorithm_version=ALGORITHM_VERSION,
    )
    if freshness is not ProtocolFreshness.CURRENT:
        return None
    fingerprints = dict(protocol.metadata.variant_fingerprints)
    if variant_id not in fingerprints:
        return None
    if variant_fingerprint is not None and fingerprints[variant_id] != variant_fingerprint:
        return None
    matches = tuple(item for item in protocol.results if item.variant_id == variant_id)
    return matches[0] if len(matches) == 1 else None


def _limit_text(limit) -> str:
    if limit.lower_bound_only and limit.last_pass_alpha is not None:
        value = f"ρ >= {limit.last_pass_alpha:g}"
    elif limit.last_pass_alpha is not None and limit.first_fail_alpha is not None:
        value = f"ρ: [{limit.last_pass_alpha:.3f}; {limit.first_fail_alpha:.3f}]"
    else:
        value = "численный предел не определён"
    evidence = []
    if limit.critical_code:
        evidence.append(limit.critical_code)
    if limit.critical_operation_id:
        evidence.append(limit.critical_operation_id)
    if limit.critical_crane_id:
        evidence.append(limit.critical_crane_id)
    return value + (("; " + "; ".join(evidence)) if evidence else "")


def _draw_wrapped(canvas, text: str, x: float, y: float, width: float, font: str, size: float) -> float:
    lines = simpleSplit(str(text), font, size, width) or [""]
    for line in lines:
        canvas.drawString(x, y, line)
        y -= (size + 2)
    return y


def render_stability_page(protocol: StabilityProtocol, result) -> object:
    """Render one self-contained evidence page and return its PDF page object."""

    from ..report import _font

    packet = io.BytesIO()
    canvas = Canvas(packet, pagesize=landscape(A3), pageCompression=1)
    width, height = landscape(A3)
    font = _font()
    margin = 16 * mm
    y = height - margin
    title = (
        "Область гарантированной допустимости"
        if result.guarantee_level is GuaranteeLevel.CONSERVATIVE_INTERVAL
        else "Сценарная оценка устойчивости"
    )
    canvas.setFont(font, 16)
    canvas.drawString(margin, y, title)
    y -= 10 * mm
    canvas.setFont(font, 9)
    canvas.drawString(margin, y, f"Вариант: {result.variant_id}")
    y -= 6 * mm
    canvas.drawString(margin, y, f"Алгоритм: {result.algorithm_version}")
    y -= 6 * mm
    canvas.drawString(margin, y, f"Уровень доказательности: {result.guarantee_level.value}")
    y -= 8 * mm

    status = _STATUS_LABELS.get(result.status)
    if status is None and result.joint_limit is not None:
        if result.joint_limit.lower_bound_only:
            status = "ВЫСОКИЙ ЗАПАС"
        elif result.joint_limit.first_fail_alpha is not None and result.joint_limit.first_fail_alpha < 1.0:
            status = "ПОГРАНИЧНОЕ РЕШЕНИЕ"
        else:
            status = "ДОСТАТОЧНЫЙ ЗАПАС"
    status = status or "ТРЕБУЕТСЯ ДОПОЛНИТЕЛЬНОЕ ИССЛЕДОВАНИЕ"
    canvas.setFillColor(colors.HexColor("#8B0000") if result.status is not AnalysisStatus.COMPLETE else colors.black)
    canvas.setFont(font, 11)
    canvas.drawString(margin, y, status)
    canvas.setFillColor(colors.black)
    y -= 9 * mm

    if result.status is AnalysisStatus.COMPLETE and result.joint_limit is not None:
        canvas.setFont(font, 10)
        canvas.drawString(margin, y, "Совместный предел: " + _limit_text(result.joint_limit))
        y -= 8 * mm
        canvas.setFont(font, 8)
        for limit in result.individual_limits:
            label = _PARAMETER_LABELS.get(limit.parameter, limit.parameter.value)
            y = _draw_wrapped(canvas, f"• {label}: {_limit_text(limit)}", margin, y, width - 2 * margin, font, 8)
            y -= 2 * mm

    canvas.setFont(font, 10)
    canvas.drawString(margin, y, "Принятые диапазоны и источники")
    y -= 6 * mm
    canvas.setFont(font, 8)
    for tolerance in protocol.settings.active_tolerances:
        label = _PARAMETER_LABELS.get(tolerance.parameter, tolerance.parameter.value)
        line = (
            f"• {label}: {tolerance.value:g} {tolerance.unit}; "
            f"{tolerance.source_kind.value}; {tolerance.source_note}"
        )
        y = _draw_wrapped(canvas, line, margin, y, width - 2 * margin, font, 8)
        y -= 2 * mm

    if result.messages:
        y -= 2 * mm
        canvas.setFont(font, 10)
        canvas.drawString(margin, y, "Сообщения анализа")
        y -= 6 * mm
        canvas.setFont(font, 8)
        for message in result.messages:
            y = _draw_wrapped(canvas, f"• {message}", margin, y, width - 2 * margin, font, 8)
            y -= 2 * mm

    y = max(y - 5 * mm, 18 * mm)
    canvas.setFont(font, 8)
    _draw_wrapped(
        canvas,
        "Ограничение: оценка является дополнительным сценарием чувствительности, "
        "не заменяет инженерную экспертизу, паспортные проверки и обязательные проверки ППРк.",
        margin,
        y,
        width - 2 * margin,
        font,
        8,
    )
    canvas.save()
    packet.seek(0)
    return PdfReader(packet).pages[0]


def append_stability_sheet(path: Path, protocol: StabilityProtocol, result) -> Path:
    """Atomically append exactly one optional evidence page."""

    target = Path(path)
    reader = PdfReader(str(target))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.add_page(render_stability_page(protocol, result))
    temporary = target.with_name(f".{target.name}.stability.tmp")
    try:
        with temporary.open("wb") as stream:
            writer.write(stream)
        if len(PdfReader(str(temporary)).pages) != len(reader.pages) + 1:
            raise ValueError("Лист оценки устойчивости не добавлен")
        temporary.replace(target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return target
