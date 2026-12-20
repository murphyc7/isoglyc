"""A vendor-neutral importer for CGM glucose readings in a CSV file.

It reads one time and one glucose value per row, from the file's first line as header. It is
the importer to start from for exports without a dedicated reader. It produces CGM data only,
as a single sensor session, because a plain glucose CSV does not say when sensors changed.

Settings (``ImportOptions.settings``), all optional:

* ``time_column``: the column holding the full date and time (or just the time of day when
  ``date_column`` is also given)
* ``date_column``: a separate date column
* ``glucose_column``: the glucose column
* ``unit``: ``mmol/L`` or ``mg/dL``. If absent the header is checked, then the values
* ``time_format``: a ``strptime`` format. ISO 8601 and ``YYYY/MM/DD`` are tried otherwise.
  Day-first and month-first formats are never guessed
* ``delimiter``: one character. If absent comma, semicolon or tab is detected
* ``manufacturer`` and ``model``: recorded on the sensor session

Times with a UTC offset are used as written. Times without one are read in the options'
time zone, assuming the device followed that zone's daylight saving, using
``isoglyc.ingest.clock``. Rows may run oldest first or newest first.
"""

import csv
import hashlib
import itertools
import math
import re
import statistics
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from isoglyc.core.errors import IngestError, TimeError
from isoglyc.core.timestamps import Timestamp
from isoglyc.core.units import GlucoseUnit, convert_glucose
from isoglyc.datamodel.capabilities import Capability
from isoglyc.datamodel.dataset import Dataset
from isoglyc.datamodel.sensors import SensorSession
from isoglyc.datamodel.tables import make_glucose_table
from isoglyc.ingest.clock import resolve_following_zone
from isoglyc.ingest.protocol import (
    ImportIssue,
    ImportOptions,
    ImportResult,
    IssueSeverity,
    Sniff,
)

_SESSION_ID = "s1"
_SNIFF_BYTES = 4096
_COMBINED_TIME_NAMES = frozenset(
    {"timestamp", "datetime", "date time", "time stamp", "device timestamp", "local time"}
)
_GLUCOSE_WORDS = frozenset({"glucose", "sgv", "bg", "cgm"})
_FALLBACK_FORMATS = (
    "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d %H:%M",
    "%Y.%m.%d %H:%M:%S",
    "%Y.%m.%d %H:%M",
)
_DEFAULT_INTERVAL = timedelta(minutes=5)
_UNIT_CUTOFF = 35.0


def _normal(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


@dataclass(frozen=True, slots=True)
class _Columns:
    time: int
    date: int | None
    glucose: int
    header_unit: GlucoseUnit | None


def _find(header: list[str], wanted: str | None, label: str) -> int | None:
    if wanted is None:
        return None
    for index, name in enumerate(header):
        if name.strip() == wanted.strip():
            return index
    raise IngestError(f"{label} {wanted!r} is not a column; columns are: {', '.join(header)}")


def _choose_columns(header: list[str], settings: dict[str, str]) -> _Columns:
    names = [_normal(h) for h in header]
    glucose = _find(header, settings.get("glucose_column"), "glucose_column")
    if glucose is None:
        glucose = next((i for i, n in enumerate(names) if _GLUCOSE_WORDS & set(n.split())), None)
    date = _find(header, settings.get("date_column"), "date_column")
    time = _find(header, settings.get("time_column"), "time_column")
    if time is None:
        time = next((i for i, n in enumerate(names) if n in _COMBINED_TIME_NAMES), None)
        if time is None and date is None and "date" in names and "time" in names:
            date, time = names.index("date"), names.index("time")
    if time is None:
        time = next((i for i, n in enumerate(names) if n in {"time", "date"}), None)
    if time is None or glucose is None:
        raise IngestError(f"no time and glucose columns found; columns are: {', '.join(header)}")
    lowered = header[glucose].lower()
    unit = None
    if "mmol" in lowered:
        unit = GlucoseUnit.MMOLL
    elif re.search(r"mg\s*/?\s*dl", lowered):
        unit = GlucoseUnit.MGDL
    return _Columns(time, date, glucose, unit)


def _delimiter(first_line: str, settings: dict[str, str]) -> str:
    chosen = settings.get("delimiter")
    if chosen:
        if len(chosen) != 1:
            raise IngestError("delimiter must be a single character")
        return chosen
    return max(",;\t", key=lambda d: (first_line.count(d), d == ","))


def _parse_time(text: str, fmt: str | None) -> datetime | None:
    text = text.strip()
    if ":" not in text:
        return None
    formats = (fmt,) if fmt else _FALLBACK_FORMATS
    if not fmt:
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            pass
    for candidate in formats:
        try:
            return datetime.strptime(text, candidate)  # noqa: DTZ007 - naive on purpose
        except ValueError:
            continue
    return None


def _number(text: str, decimal_comma: bool) -> float | None:
    text = text.strip()
    if decimal_comma:
        text = text.replace(",", ".")
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 0 else None


def _parse_unit(text: str) -> GlucoseUnit:
    for unit in GlucoseUnit:
        if text.strip().lower() == unit.value.lower():
            return unit
    raise IngestError("unit must be 'mmol/L' or 'mg/dL'")


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise IngestError("the file is not UTF-8 text") from exc


def _issue(severity: IssueSeverity, code: str, message: str) -> ImportIssue:
    return ImportIssue(severity, code, message)


@dataclass(slots=True)
class _Parsed:
    aware: list[tuple[Timestamp, float]]
    naive: list[tuple[datetime, float]]
    skipped: int


def _read_rows(
    rows: list[list[str]], columns: _Columns, fmt: str | None, decimal_comma: bool
) -> _Parsed:
    parsed = _Parsed([], [], 0)
    needed = max(columns.time, columns.glucose, columns.date or 0)
    for row in rows:
        if len(row) <= needed:
            parsed.skipped += 1
            continue
        stamp_text = row[columns.time]
        if columns.date is not None:
            stamp_text = f"{row[columns.date].strip()} {stamp_text.strip()}"
        when = _parse_time(stamp_text, fmt)
        value = _number(row[columns.glucose], decimal_comma)
        if when is None or value is None:
            parsed.skipped += 1
        elif when.tzinfo is None:
            parsed.naive.append((when, value))
        else:
            try:
                parsed.aware.append((Timestamp.from_aware(when), value))
            except TimeError:
                parsed.skipped += 1
    return parsed


def _decide_unit(
    columns: _Columns, settings: dict[str, str], values: list[float], issues: list[ImportIssue]
) -> GlucoseUnit:
    if "unit" in settings:
        return _parse_unit(settings["unit"])
    if columns.header_unit is not None:
        return columns.header_unit
    # Fasting glucose is a few mmol/L and about a hundred mg/dL, so the median separates them.
    unit = GlucoseUnit.MMOLL if statistics.median(values) < _UNIT_CUTOFF else GlucoseUnit.MGDL
    issues.append(
        _issue(
            IssueSeverity.INFO,
            "unit_inferred",
            "the glucose unit was inferred from the values; set the 'unit' setting to be sure",
        )
    )
    return unit


def _resolve_naive(
    naive: list[tuple[datetime, float]], options: ImportOptions, issues: list[ImportIssue]
) -> list[tuple[Timestamp, float]]:
    if not naive:
        return []
    walls = [w for w, _ in naive]
    steps = [(b > a) - (b < a) for a, b in itertools.pairwise(walls)]
    ordered = naive[::-1] if sum(steps) < 0 else naive
    resolution = resolve_following_zone([w for w, _ in ordered], options.zone)
    if resolution.repeated:
        issues.append(
            _issue(
                IssueSeverity.INFO,
                "repeated_wall_time",
                f"{len(resolution.repeated)} readings fall in an hour repeated by a clock change "
                "and were placed after the clocks went back",
            )
        )
    if resolution.ambiguous_start:
        issues.append(
            _issue(
                IssueSeverity.WARNING,
                "ambiguous_first_reading",
                "the first reading falls in an hour repeated by a clock change; "
                "the first occurrence was assumed",
            )
        )
    if resolution.shifted:
        issues.append(
            _issue(
                IssueSeverity.WARNING,
                "nonexistent_wall_time_shifted",
                f"{len(resolution.shifted)} readings have a wall time skipped by a clock change "
                "and were moved forward",
            )
        )
    if resolution.unexplained:
        issues.append(
            _issue(
                IssueSeverity.WARNING,
                "clock_step_unexplained",
                f"time ran backwards {len(resolution.unexplained)} times in a way daylight saving "
                "does not explain, so the device clock may have been changed by hand",
            )
        )
    return [(stamp, value) for stamp, (_, value) in zip(resolution.stamps, ordered, strict=True)]


def _drop_duplicates(
    readings: list[tuple[Timestamp, float]], issues: list[ImportIssue]
) -> list[tuple[Timestamp, float]]:
    unique: list[tuple[Timestamp, float]] = []
    dropped = 0
    for stamp, value in readings:
        if unique and unique[-1][0] == stamp:
            if unique[-1][1] != value:
                raise IngestError("different readings share one timestamp")
            dropped += 1
        else:
            unique.append((stamp, value))
    if dropped:
        issues.append(
            _issue(IssueSeverity.INFO, "duplicate_rows_dropped", f"{dropped} repeated rows dropped")
        )
    return unique


def _session(
    readings: list[tuple[Timestamp, float]], unit: GlucoseUnit, settings: dict[str, str]
) -> SensorSession:
    seconds = [(b[0].utc - a[0].utc).total_seconds() for a, b in itertools.pairwise(readings)]
    interval = (
        timedelta(seconds=max(1, round(statistics.median(seconds))))
        if seconds
        else _DEFAULT_INTERVAL
    )
    return SensorSession(
        session_id=_SESSION_ID,
        manufacturer=settings.get("manufacturer", "unknown"),
        model=settings.get("model", "unknown"),
        start=readings[0][0],
        end=readings[-1][0],
        sampling_interval=interval,
        original_unit=unit,
    )


class GenericCsvImporter:
    """Reads a glucose CSV with at least a time and a glucose column. See the module docstring."""

    name = "generic_csv"
    capabilities = Capability.CGM

    def sniff(self, source: Path) -> Sniff:
        """Looks only at the first line for a time column and a glucose column."""
        with source.open("rb") as handle:
            head = handle.read(_SNIFF_BYTES)
        try:
            text = _decode(head)
        except IngestError:
            return Sniff(0.0, "not UTF-8 text")
        first = text.splitlines()[0] if text.strip() else ""
        header = next(csv.reader([first], delimiter=_delimiter(first, {})), [])
        try:
            _choose_columns(header, {})
        except IngestError:
            return Sniff(0.0, "no time and glucose columns")
        return Sniff(0.7, "found time and glucose columns")

    def load(self, source: Path, options: ImportOptions) -> ImportResult:
        """Read ``source``. Rows that cannot be read are skipped and counted in the issues."""
        raw = source.read_bytes()
        settings = dict(options.settings)
        lines = [line for line in _decode(raw).splitlines() if line.strip()]
        if not lines:
            raise IngestError("the file has no rows")
        delimiter = _delimiter(lines[0], settings)
        rows = list(csv.reader(lines, delimiter=delimiter))
        columns = _choose_columns(rows[0], settings)

        parsed = _read_rows(rows[1:], columns, settings.get("time_format"), delimiter != ",")
        every = [v for _, v in parsed.aware] + [v for _, v in parsed.naive]
        if not every:
            raise IngestError("no readable glucose rows")
        issues: list[ImportIssue] = []
        if parsed.skipped:
            issues.append(
                _issue(
                    IssueSeverity.WARNING,
                    "rows_skipped",
                    f"{parsed.skipped} rows had no readable time or glucose value and were skipped",
                )
            )
        unit = _decide_unit(columns, settings, every, issues)
        readings = sorted(
            parsed.aware + _resolve_naive(parsed.naive, options, issues), key=lambda r: r[0]
        )
        unique = _drop_duplicates(readings, issues)
        converted = [(s, convert_glucose(v, unit, GlucoseUnit.MGDL)) for s, v in unique]
        digest = hashlib.sha256(raw).hexdigest()[:12]
        dataset = Dataset(
            dataset_id=options.dataset_id or f"generic-csv-{digest}",
            source=self.name,
            capabilities=self.capabilities,
            sessions=(_session(unique, unit, settings),),
            glucose=make_glucose_table(converted, _SESSION_ID),
        )
        return ImportResult(dataset, tuple(issues))
