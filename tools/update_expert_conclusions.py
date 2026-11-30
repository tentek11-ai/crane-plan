"""Prepare the seven expert-conclusion drafts from the 3.4.5 approbation facts."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from docx import Document


APPROBATION_VERSION = "3.4.5"
CONDITION_CODE = "STAGE2_LOGISTICS_REQUIRED:CONTINUOUS_SERVICE_REGION"
CONDITION_REASON = "UNLOADING_SOURCE_MISSING"
CONDITION_TEXT = (
    "Не задан подтверждённый источник или зона разгрузки. Эксперт должен проверить "
    "возможность подачи материалов от зоны разгрузки и складирования ко всей "
    "обслуживаемой части здания."
)


@dataclass(frozen=True)
class ConclusionFacts:
    project_id: str
    crane_count: int
    crane_description: str
    pdf_name: str = "ППРк_предварительный.pdf"


FACTS = (
    ConclusionFacts(
        "RCP-01",
        2,
        "LIEBHERR 130 EC-B 6 (стрелы 55 и 40 м; высоты 28,0 и 24,9 м)",
    ),
    ConclusionFacts("RCP-02", 1, "LIEBHERR 130 EC-B 6 (стрела 35 м; высота 30,8 м)"),
    ConclusionFacts("RCP-03", 1, "LIEBHERR 130 EC-B 6 (стрела 50 м; высота 49,4 м)"),
    ConclusionFacts("RCP-04", 1, "LIEBHERR 130 EC-B 6 (стрела 50 м; высота 22,8 м)"),
    ConclusionFacts("RCP-05", 1, "LIEBHERR 130 EC-B 6 (стрела 55 м; высота 30,8 м)"),
    ConclusionFacts(
        "RCP-06",
        2,
        "LIEBHERR 130 EC-B 6 (стрелы 55 и 40 м; высоты 64,4 и 59,4 м)",
    ),
    ConclusionFacts("RCP-07", 1, "LIEBHERR 130 EC-B 6 (стрела 55 м; высота 49,4 м)"),
)


def _replace_in_paragraph(paragraph, old: str, new: str) -> None:
    """Replace text while keeping the paragraph's first-run formatting."""
    if old not in paragraph.text:
        return
    full_text = paragraph.text.replace(old, new)
    if paragraph.runs:
        paragraph.runs[0].text = full_text
        for run in paragraph.runs[1:]:
            run.text = ""
    else:
        paragraph.text = full_text


def _set_cell(cell, value: str) -> None:
    cell.text = value


def update_document(source: Path, output: Path) -> Path:
    document = Document(source)

    for paragraph in document.paragraphs:
        _replace_in_paragraph(paragraph, "3.0.1", APPROBATION_VERSION)

    for index, facts in enumerate(FACTS):
        project_table = document.tables[2 + index * 4]
        fact_table = document.tables[3 + index * 4]
        check_table = document.tables[4 + index * 4]

        _set_cell(
            project_table.cell(4, 1),
            f"{facts.project_id}   версия программы {APPROBATION_VERSION}",
        )
        _set_cell(fact_table.cell(0, 3), f"{facts.project_id} — {facts.pdf_name}")
        _set_cell(fact_table.cell(1, 1), facts.crane_description)
        _set_cell(fact_table.cell(1, 3), str(facts.crane_count))

        _set_cell(check_table.cell(1, 2), "Соответствует представленным материалам")
        _set_cell(check_table.cell(2, 2), "Пригодно как основа для инженерной разработки")
        _set_cell(check_table.cell(3, 2), "Проверено по расчётному протоколу")
        _set_cell(check_table.cell(4, 2), "Учтено в объёме автоматических проверок")
        _set_cell(check_table.cell(5, 2), "Пригодно для последующей инженерной проверки")

        row = check_table.add_row()
        _set_cell(row.cells[0], "Результат автоматической проверки")
        _set_cell(row.cells[1], "Допустим с условием экспертного подтверждения")
        _set_cell(row.cells[2], "VALID_WITH_CONDITIONS")

        row = check_table.add_row()
        _set_cell(row.cells[0], "Условная проверка логистической зоны")
        _set_cell(row.cells[1], f"{CONDITION_CODE}; причина: {CONDITION_REASON}")
        _set_cell(row.cells[2], "Подтвердить подписью специалиста")

        section_start = 9 + index * 8
        review_paragraph = document.paragraphs[section_start + 3]
        review_paragraph.text = (
            review_paragraph.text.rstrip()
            + f" Расчёт выполнен программой «КранПлан» версии {APPROBATION_VERSION}; "
            + "результат автоматической проверки — VALID_WITH_CONDITIONS."
        )
        condition_paragraph = document.paragraphs[section_start + 4]
        condition_paragraph.text = (
            f"Условие экспертного подтверждения ({CONDITION_CODE}; {CONDITION_REASON}): "
            f"{CONDITION_TEXT}"
        )
        disclaimer_paragraph = document.paragraphs[section_start + 5]
        disclaimer_paragraph.text = (
            "Положительное заключение подтверждает пригодность результата программы "
            "как основы для дальнейшей инженерной разработки, но не является "
            "разрешением на производство строительных работ. До внесения даты и "
            "подписи специалиста данный лист является проектом заключения."
        )

    output.parent.mkdir(parents=True, exist_ok=True)
    document.save(output)
    return output


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    update_document(args.source, args.output)
    print(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
