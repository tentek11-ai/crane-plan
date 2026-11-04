"""Fail-closed validation of reference identities at release boundaries."""
from dataclasses import fields, is_dataclass
from enum import Enum
from collections.abc import Mapping
import unicodedata
import xml.etree.ElementTree as ET

from pypdf import PdfReader
from .pprk_assets import FORBIDDEN_STRINGS


FORBIDDEN_RELEASE_STRINGS = (*FORBIDDEN_STRINGS, "Тружеников", "Труженников",
    "Хамовник", "AC-TRZ", "АрхиКом", "F:/работа/аспирантура/апробация")


class ForbiddenReferenceError(ValueError):
    pass


def _normalized(value):
    return "".join(c for c in unicodedata.normalize("NFKC", value).casefold().replace("\\", "/")
                   if not c.isspace() and unicodedata.category(c) not in {"Cc", "Cf"})


def validate_release_inputs(*values):
    def strings(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, Enum):
            yield from strings(value.value)
        elif is_dataclass(value):
            for field in fields(value):
                yield from strings(getattr(value, field.name))
        elif isinstance(value, Mapping):
            for key, item in value.items():
                yield from strings(key)
                yield from strings(item)
        elif isinstance(value, (list, tuple, set, frozenset)):
            for item in value:
                yield from strings(item)
    tokens = tuple(_normalized(s) for s in FORBIDDEN_RELEASE_STRINGS)
    for value in values:
        for text in strings(value):
            normalized = _normalized(text)
            if any(token in normalized for token in tokens):
                raise ForbiddenReferenceError("Запрещённые реквизиты или путь исходного reference обнаружены в выпуске.")


def validate_release_pdf(path):
    """Reopen the physical PDF before any destination or sidecar is replaced."""
    reader = PdfReader(path)
    validate_pdf_metadata(reader)
    for page in reader.pages:
        validate_pdf_page(page)


def validate_pdf_page(page):
    _validate_metadata_stream(page.get("/Metadata"))
    validate_release_inputs(page.extract_text())


def validate_underlays(project):
    """Inspect vector text/XMP before rasterization can remove the text layer."""
    from pathlib import Path
    for source in (project.source_plan_pdf, project.source_section_pdf):
        if source and Path(source).is_file():
            validate_release_pdf(source)


def _validate_metadata_stream(metadata):
    if metadata is not None:
        data = metadata.get_object().get_data()
        encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        text = data.decode(encoding)
        validate_release_inputs(text)
        if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
            raise ValueError("XMP с DTD/ENTITY не допускается")
        root = ET.fromstring(data)
        # Parse entities and join canonical text nodes; raw substring matching
        # alone misses numeric references and text split across XML elements.
        validate_release_inputs("".join(root.itertext()),
                                tuple(value for node in root.iter() for value in node.attrib.values()))


def validate_pdf_metadata(reader):
    validate_release_inputs(dict(reader.metadata or {}))
    _validate_metadata_stream(reader.trailer["/Root"].get("/Metadata"))
