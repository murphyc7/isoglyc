"""Reading the layout of a CareLink-style CSV export.

The file starts with a few lines about the patient and device, which are skipped without being
kept. The data then comes in sections. Each section starts with a five-field separator row
(a rule, a model, ``Pump`` or ``Sensor``, a serial number, a title), then a header row that
starts ``Index``, then data rows. A real export repeats one header for every section, but this
reader takes each section's own header, so either layout works.

A section's kind comes from its separator: ``daily`` if the title says aggregated automatic
insulin, ``sensor`` if the third field says so, ``pump`` otherwise. ``Date`` and ``Time`` are
separate columns holding the device's wall-clock time, with no offset. Rows are returned in
file order, which is newest first in real exports. ``Index`` is never used, because it counts
rows in one file and means nothing across files.

Nothing from the preamble or separators is returned, so device names and serial numbers cannot
leak into a dataset.
"""

import csv
import io
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from isoglyc.core.errors import IngestError
from isoglyc.core.units import GlucoseUnit

SectionKind = Literal["pump", "daily", "sensor"]

DEFAULT_DATE_FORMAT = "%Y/%m/%d"
TIME_FORMAT = "%H:%M:%S"
#: Cells that name a row's place in the file rather than what it records.
_STRUCTURE = frozenset({"Index", "Date", "Time"})
_GLUCOSE_PREFIX = "Sensor Glucose"
_MARKERS = ("New Device Time", _GLUCOSE_PREFIX, "Bolus Volume Selected (U)")


@dataclass(frozen=True, slots=True)
class Row:
    """One data row. ``cells`` holds only the non-empty cells, keyed by column name."""

    wall: datetime
    cells: Mapping[str, str]


@dataclass(slots=True)
class Section:
    """The data rows between one header and the next separator, in file order."""

    kind: SectionKind
    rows: list[Row] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Layout:
    """Everything read from a file."""

    sections: tuple[Section, ...]
    #: Data rows whose date or time could not be read, plus stray rows inside a section.
    skipped: int
    #: Unit named by the sensor glucose column header, or ``None`` if there is no such column.
    glucose_unit: GlucoseUnit | None


def decode(data: bytes) -> str:
    """Decode UTF-8, with or without a byte order mark."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise IngestError("the file is not UTF-8 text") from exc


def _kind(separator: list[str]) -> SectionKind:
    title = separator[4].lower() if len(separator) > 4 else ""
    third = separator[2].strip().lower() if len(separator) > 2 else ""
    if "aggregated auto insulin" in title:
        return "daily"
    return "sensor" if third == "sensor" else "pump"


def glucose_unit(header: list[str]) -> GlucoseUnit | None:
    """The unit in a ``Sensor Glucose (...)`` column name, if the header has one."""
    for name in header:
        if name.startswith(_GLUCOSE_PREFIX):
            text = name.lower()
            if "mmol" in text:
                return GlucoseUnit.MMOLL
            if re.search(r"mg\s*/?\s*dl", text):
                return GlucoseUnit.MGDL
            raise IngestError("the sensor glucose column does not name a known unit")
    return None


def looks_like_export(head: bytes) -> bool:
    """Cheap check on the first bytes: a header that starts ``Index`` and has marker columns."""
    if b"\x00" in head:
        return False
    text = head.decode("utf-8-sig", errors="ignore")
    try:
        for row in csv.reader(io.StringIO(text, newline="")):
            if row and row[0] == "Index" and {"Date", "Time"} <= set(row):
                return sum(any(c.startswith(m) for c in row) for m in _MARKERS) >= 2
    except csv.Error:
        return False
    return False


def read_layout(text: str, date_format: str = DEFAULT_DATE_FORMAT) -> Layout:
    """Split ``text`` into sections of dated rows. Raises ``IngestError`` if there is no header."""
    sections: list[Section] = []
    header: list[str] | None = None
    kind: SectionKind = "pump"
    unit: GlucoseUnit | None = None
    skipped = 0
    for row in csv.reader(io.StringIO(text, newline="")):
        first = row[0].strip() if row else ""
        if first.startswith("-------"):
            kind, header = _kind(row), None
        elif first == "Index":
            header = [name.strip() for name in row]
            if "Date" not in header or "Time" not in header:
                raise IngestError("a header row has no Date and Time columns")
            unit = unit or glucose_unit(header)
            sections.append(Section(kind))
        elif header is not None and first:
            parsed = _data_row(row, header, date_format) if first.isdigit() else None
            if parsed is None:
                skipped += 1
            else:
                sections[-1].rows.append(parsed)
    if not sections:
        raise IngestError("no CareLink header row found")
    return Layout(tuple(sections), skipped, unit)


def _data_row(row: list[str], header: list[str], date_format: str) -> Row | None:
    cells = {n: v.strip() for n, v in zip(header, row, strict=False) if v.strip()}
    try:
        wall = datetime.strptime(  # noqa: DTZ007 - naive on purpose
            f"{cells['Date']} {cells['Time']}", f"{date_format} {TIME_FORMAT}"
        )
    except (KeyError, ValueError):
        return None
    return Row(wall, {n: v for n, v in cells.items() if n not in _STRUCTURE})
