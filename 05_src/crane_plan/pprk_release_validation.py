"""Fail-closed validation of reference identities at release boundaries."""
from dataclasses import fields, is_dataclass
from enum import Enum
from collections.abc import Mapping
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import unicodedata
import xml.etree.ElementTree as ET

from pypdf import PdfReader
from pypdf.generic import IndirectObject
from .pprk_assets import FORBIDDEN_STRINGS


FORBIDDEN_RELEASE_STRINGS = (*FORBIDDEN_STRINGS, "Тружеников", "Труженников",
    "Хамовник", "AC-TRZ", "АрхиКом", "F:/работа/аспирантура/апробация")


class ForbiddenReferenceError(ValueError):
    pass


class UnsafePDFMetadataError(ForbiddenReferenceError):
    """Unsafe XML is fatal source evidence, including in preliminary releases."""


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
        validate_release_inputs(page.extract_text())


def validate_pdf_page(page):
    _validate_metadata_graph(page)
    validate_release_inputs(page.extract_text())


def validate_underlays(project):
    """Inspect vector text/XMP before rasterization can remove the text layer."""
    for source in (project.source_plan_pdf, project.source_section_pdf):
        if source and Path(source).is_file():
            validate_release_pdf(source)


def snapshot_underlays(project, directory):
    """Validate one immutable read, then render only controlled copies of it."""
    snapshot = deepcopy(project)
    captured = {}
    for kind in ("plan", "section"):
        source = getattr(project, f"source_{kind}_pdf")
        if not source or not Path(source).is_file():
            continue
        path = Path(source)
        key = path.resolve()
        if key not in captured:
            data = path.read_bytes()
            validate_release_pdf(BytesIO(data))
            captured[key] = data
        destination = Path(directory) / kind / path.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(captured[key])
        setattr(snapshot, f"source_{kind}_pdf", str(destination))
    return snapshot


def _validate_metadata_stream(metadata):
    if metadata is not None:
        try:
            data = metadata.get_object().get_data()
            encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
            text = data.decode(encoding)
            validate_release_inputs(text)
            if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
                raise UnsafePDFMetadataError("Небезопасные XML-метаданные PDF: DTD/ENTITY не допускается")
            root = ET.fromstring(data)
            validate_release_inputs("".join(root.itertext()),
                                    tuple(value for node in root.iter() for value in node.attrib.values()))
        except ForbiddenReferenceError:
            raise
        except Exception as error:
            raise UnsafePDFMetadataError("Небезопасные или некорректные XML-метаданные PDF") from error


def _validate_metadata_graph(root):
    """Visit reachable dictionaries/resources once, including cyclic Form graphs."""
    pending, indirect_seen, direct_seen = [root], set(), set()
    while pending:
        value = pending.pop()
        if isinstance(value, IndirectObject):
            key = (id(value.pdf), value.idnum, value.generation)
            if key in indirect_seen:
                continue
            indirect_seen.add(key)
            value = value.get_object()
        if isinstance(value, Mapping):
            if id(value) in direct_seen:
                continue
            direct_seen.add(id(value))
            if value.get("/Type") == "/Metadata" or value.get("/Subtype") == "/XML":
                _validate_metadata_stream(value)
            for key, item in value.items():
                if key == "/Metadata":
                    _validate_metadata_stream(item)
                pending.append(item)
        elif isinstance(value, (list, tuple)):
            if id(value) not in direct_seen:
                direct_seen.add(id(value))
                pending.extend(value)


def validate_pdf_metadata(reader):
    validate_release_inputs(dict(reader.metadata or {}))
    _validate_metadata_graph(reader.trailer)
