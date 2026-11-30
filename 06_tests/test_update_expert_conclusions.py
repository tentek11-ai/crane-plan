from pathlib import Path

from docx import Document

from tools.update_expert_conclusions import CONDITION_CODE, FACTS, update_document


def _build_source(path: Path) -> None:
    document = Document()
    for _ in range(9):
        document.add_paragraph("Вводный текст версии 3.0.1")
    document.add_table(rows=1, cols=1)
    document.add_table(rows=4, cols=2)
    for facts in FACTS:
        project = document.add_table(rows=5, cols=2)
        project.cell(4, 1).text = f"{facts.project_id}   версия программы 3.0.1"
        detail = document.add_table(rows=2, cols=4)
        detail.cell(0, 3).text = "[УКАЗАТЬ ФАЙЛ]"
        detail.cell(1, 1).text = "[ЗАПОЛНИТЬ]"
        detail.cell(1, 3).text = "[ЗАПОЛНИТЬ]"
        document.add_table(rows=6, cols=3)
        document.add_table(rows=2, cols=3)
        for _ in range(8):
            document.add_paragraph(f"Текст {facts.project_id}")
    document.save(path)


def test_updates_all_seven_conclusions_without_signing(tmp_path):
    source = tmp_path / "source.docx"
    output = tmp_path / "output.docx"
    _build_source(source)

    update_document(source, output)

    document = Document(output)
    all_text = "\n".join(p.text for p in document.paragraphs)
    all_text += "\n" + "\n".join(
        cell.text for table in document.tables for row in table.rows for cell in row.cells
    )
    assert "3.0.1" not in all_text
    assert all_text.count("версия программы 3.4.5") == 7
    assert all_text.count("3.4.5") >= 21
    assert all_text.count("VALID_WITH_CONDITIONS") == 14
    assert all_text.count(CONDITION_CODE) == 14
    assert "Подтвердить подписью специалиста" in all_text
    assert "Дата «___»" not in all_text  # the fixture has no fabricated signature date
