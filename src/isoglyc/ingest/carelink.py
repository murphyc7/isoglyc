"""Importer for CareLink-style CSV exports from an insulin pump with a CGM.

Reads the pump events, the daily automatic insulin totals and the sensor glucose readings, and
places them all on one UTC timeline. The mapping, and what it means for later analysis:

* ``glucose``: sensor glucose rows, converted to mg/dL from the header's unit. Sensor exception
  and event marker rows carry no glucose and are counted, not kept. All readings go in one
  sensor session; sensor changes are not detected yet
* ``boluses``: one row per bolus, timed at the request. A bolus is two rows (a request and a
  completion) sharing a bolus number, and a number is reused later, so a completion pairs with
  the open request of the same number up to an hour earlier. A cancellation row marks the open
  bolus cancelled. Sources starting ``CLOSED_LOOP`` that are not food boluses are recorded
  ``pump_auto``, others ``pump_manual``; the vendor's source text is kept as it is
* ``carbs``: the wizard's carbohydrate input, one row per wizard entry with grams above zero
* ``basal_schedule``: programmed basal rates. These are a schedule, not delivered insulin
* ``auto_insulin_daily``: one total per printed local date. Automatic insulin is not
  time-resolved in these exports

Times are the pump's wall clock. Clock changes made by hand are found from the rows that record
them (see ``isoglyc.ingest.carelink_clock``). Setting: ``date_format``, a ``strptime`` format for
the ``Date`` column (default ``%Y/%m/%d``).

Messages never contain values from the file.
"""

import hashlib
import itertools
import statistics
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from isoglyc.core.errors import IngestError
from isoglyc.core.timestamps import Timestamp
from isoglyc.core.units import GlucoseUnit, convert_glucose
from isoglyc.datamodel.capabilities import Capability
from isoglyc.datamodel.dataset import Dataset
from isoglyc.datamodel.provenance import Provenance
from isoglyc.datamodel.sensors import SensorSession
from isoglyc.datamodel.tables import (
    BolusRecord,
    BolusStatus,
    make_auto_insulin_daily_table,
    make_basal_schedule_table,
    make_boluses_table,
    make_carbs_table,
    make_glucose_table,
)
from isoglyc.ingest.carelink_clock import ClockChange, locate_boundary, place
from isoglyc.ingest.carelink_reader import (
    DEFAULT_DATE_FORMAT,
    TIME_FORMAT,
    Layout,
    Row,
    Section,
    decode,
    looks_like_export,
    read_layout,
)
from isoglyc.ingest.protocol import (
    ImportIssue,
    ImportOptions,
    ImportResult,
    IssueSeverity,
    Sniff,
)

_SESSION_ID = "s1"
_SNIFF_BYTES = 16384
_PAIR_WINDOW = timedelta(hours=1)
_DEFAULT_INTERVAL = timedelta(minutes=5)
_NEW_TIME = "New Device Time"
_GLUCOSE = "Sensor Glucose"
_AUTO_PREFIX = "CLOSED_LOOP"


def _number(text: str | None) -> float | None:
    """A finite non-negative number from a cell, or ``None``."""
    if text is None:
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    return value if 0 <= value < float("inf") else None


def _glucose_cell(cells: Mapping[str, str]) -> str | None:
    return next((value for name, value in cells.items() if name.startswith(_GLUCOSE)), None)


def _provenance(source: str) -> Provenance:
    auto = source.startswith(_AUTO_PREFIX) and "FOOD" not in source
    return Provenance.PUMP_AUTO if auto else Provenance.PUMP_MANUAL


@dataclass(slots=True)
class _Tally:
    """Counts behind the issues. Nothing here is a value from the file."""

    counts: Counter[str] = field(default_factory=Counter)
    changes_placed: int = 0
    repeated: int = 0
    shifted: int = 0
    unexplained: int = 0
    ambiguous_start: bool = False


@dataclass(slots=True)
class _OpenBolus:
    time: Timestamp
    requested: float
    source: str
    cancelled: bool = False


@dataclass(slots=True)
class _Pump:
    boluses: list[BolusRecord] = field(default_factory=list)
    carbs: list[tuple[Timestamp, float]] = field(default_factory=list)
    basal: list[tuple[Timestamp, float]] = field(default_factory=list)


def _changes_in(section: Section, tally: _Tally) -> tuple[list[ClockChange], list[int]]:
    """Clock changes recorded in a pump section, newest first, with their row positions."""
    changes: list[ClockChange] = []
    positions: list[int] = []
    for position, row in enumerate(section.rows):
        text = row.cells.get(_NEW_TIME)
        if text is None:
            continue
        try:
            after = datetime.strptime(text, f"{DEFAULT_DATE_FORMAT} {TIME_FORMAT}")  # noqa: DTZ007
        except ValueError:
            tally.counts["clock_change_unreadable"] += 1
            continue
        changes.append(ClockChange(row.wall, after))
        positions.append(position)
    return changes, positions


def _place_section(
    section: Section,
    recorded: list[ClockChange],
    own: tuple[list[ClockChange], list[int]] | None,
    options: ImportOptions,
    tally: _Tally,
) -> tuple[Timestamp, ...]:
    walls = [row.wall for row in section.rows]
    if own is not None:
        changes, boundaries = own
    elif section.kind == "sensor":
        changes, boundaries = [], []
        start = 0
        for change in recorded:
            found = locate_boundary(walls, change, start)
            if found is None:
                tally.counts["clock_change_not_located"] += 1
                break
            changes.append(change)
            boundaries.append(found)
            start = found
    else:
        changes, boundaries = [], []
    placement = place(walls, changes, boundaries, options.zone)
    if own is not None:
        tally.changes_placed += len(changes)
    tally.repeated += len(placement.newest.repeated)
    tally.shifted += len(placement.newest.shifted)
    tally.unexplained += len(placement.newest.unexplained)
    tally.ambiguous_start = tally.ambiguous_start or placement.newest.ambiguous_start
    return placement.stamps


def _close(open_: _OpenBolus, pump: _Pump, tally: _Tally) -> None:
    """Record a request that never completed."""
    tally.counts["bolus_unfinished"] += 1
    status = BolusStatus.CANCELLED if open_.cancelled else BolusStatus.NOT_DELIVERED
    pump.boluses.append(
        BolusRecord(
            open_.time,
            open_.requested,
            None,
            open_.source,
            _provenance(open_.source),
            status,
        )
    )


def _bolus_row(
    row: Row, stamp: Timestamp, open_: dict[str, _OpenBolus], pump: _Pump, tally: _Tally
) -> None:
    cells = row.cells
    number = cells["Bolus Number"]
    selected = _number(cells.get("Bolus Volume Selected (U)"))
    delivered = _number(cells.get("Bolus Volume Delivered (U)"))
    source = cells.get("Bolus Source", "unknown")
    current = open_.get(number)
    if "Bolus Cancellation Reason" in cells:
        if current is None:
            tally.counts["cancellation_unmatched"] += 1
        else:
            current.cancelled = True
    elif delivered is not None:
        if current is not None and stamp.utc - current.time.utc <= _PAIR_WINDOW:
            status = BolusStatus.CANCELLED if current.cancelled else BolusStatus.DELIVERED
            pump.boluses.append(
                BolusRecord(
                    current.time,
                    current.requested,
                    delivered,
                    current.source,
                    _provenance(current.source),
                    status,
                )
            )
            del open_[number]
            return
        if current is not None:
            _close(open_.pop(number), pump, tally)
        tally.counts["bolus_request_missing"] += 1
        pump.boluses.append(
            BolusRecord(
                stamp,
                delivered if selected is None else selected,
                delivered,
                source,
                _provenance(source),
                BolusStatus.DELIVERED,
            )
        )
    elif selected is not None:
        if current is not None:
            _close(open_.pop(number), pump, tally)
        open_[number] = _OpenBolus(stamp, selected, source)


def _read_pump(section: Section, stamps: Sequence[Timestamp], pump: _Pump, tally: _Tally) -> None:
    open_: dict[str, _OpenBolus] = {}
    for row, stamp in zip(reversed(section.rows), reversed(stamps), strict=True):
        cells = row.cells
        if "Bolus Number" in cells:
            _bolus_row(row, stamp, open_, pump, tally)
        grams = _number(cells.get("BWZ Carb Input (grams)"))
        if grams:
            pump.carbs.append((stamp, grams))
        rate = _number(cells.get("Basal Rate (U/h)"))
        if rate is not None:
            pump.basal.append((stamp, rate))
    for pending in open_.values():
        _close(pending, pump, tally)


def _read_daily(
    section: Section, stamps: Sequence[Timestamp], found: dict[str, tuple[Timestamp, float]]
) -> None:
    for row, stamp in zip(section.rows, stamps, strict=True):
        units = _number(row.cells.get("Bolus Volume Delivered (U)"))
        if units is None:
            continue
        day = row.wall.date().isoformat()
        if day in found and found[day][1] != units:
            raise IngestError("different automatic insulin totals share one date")
        found.setdefault(day, (stamp, units))


def _read_sensor(
    section: Section,
    stamps: Sequence[Timestamp],
    unit: GlucoseUnit,
    readings: list[tuple[Timestamp, float]],
    tally: _Tally,
) -> None:
    for row, stamp in zip(section.rows, stamps, strict=True):
        text = _glucose_cell(row.cells)
        if text is None:
            tally.counts["sensor_rows_without_glucose"] += 1
            continue
        value = _number(text)
        if not value:
            tally.counts["rows_skipped"] += 1
        else:
            readings.append((stamp, convert_glucose(value, unit, GlucoseUnit.MGDL)))


def _unique(
    readings: list[tuple[Timestamp, float]], tally: _Tally
) -> list[tuple[Timestamp, float]]:
    unique: list[tuple[Timestamp, float]] = []
    for stamp, value in sorted(readings, key=lambda r: r[0]):
        if unique and unique[-1][0] == stamp:
            if unique[-1][1] != value:
                raise IngestError("different readings share one timestamp")
            tally.counts["duplicate_rows_dropped"] += 1
        else:
            unique.append((stamp, value))
    return unique


def _session(readings: list[tuple[Timestamp, float]], unit: GlucoseUnit) -> SensorSession:
    seconds = [(b[0].utc - a[0].utc).total_seconds() for a, b in itertools.pairwise(readings)]
    interval = (
        timedelta(seconds=max(1, round(statistics.median(seconds))))
        if seconds
        else _DEFAULT_INTERVAL
    )
    return SensorSession(
        session_id=_SESSION_ID,
        manufacturer="Medtronic",
        model="unknown",
        start=readings[0][0],
        end=readings[-1][0],
        sampling_interval=interval,
        original_unit=unit,
    )


_MESSAGES = {
    "rows_skipped": (
        IssueSeverity.WARNING,
        "{n} rows had no readable date, time or glucose value and were skipped",
    ),
    "clock_change_unreadable": (
        IssueSeverity.WARNING,
        "{n} clock change rows had a new time that could not be read and were ignored",
    ),
    "clock_change_not_located": (
        IssueSeverity.WARNING,
        "a clock change could not be located in a sensor section; older readings in it may be "
        "placed wrongly",
    ),
    "bolus_request_missing": (
        IssueSeverity.WARNING,
        "{n} completed boluses had no request row and are timed at completion",
    ),
    "bolus_unfinished": (
        IssueSeverity.WARNING,
        "{n} bolus requests had no completion row and have no delivered amount",
    ),
    "cancellation_unmatched": (
        IssueSeverity.WARNING,
        "{n} cancellation rows matched no bolus request",
    ),
    "sensor_rows_without_glucose": (
        IssueSeverity.INFO,
        "{n} sensor rows (exceptions and event markers) hold no glucose and were not kept",
    ),
    "duplicate_rows_dropped": (IssueSeverity.INFO, "{n} repeated rows dropped"),
}


def _issues(layout: Layout, tally: _Tally) -> tuple[ImportIssue, ...]:
    tally.counts["rows_skipped"] += layout.skipped
    out = [
        ImportIssue(severity, code, text.format(n=tally.counts[code]))
        for code, (severity, text) in _MESSAGES.items()
        if tally.counts[code]
    ]
    extra = (
        (tally.changes_placed, IssueSeverity.INFO, "clock_change_applied",
         f"{tally.changes_placed} hand-set clock changes were found and applied"),
        (tally.repeated, IssueSeverity.INFO, "repeated_wall_time",
         f"{tally.repeated} readings fall in an hour repeated by a clock change and were placed "
         "after the clocks went back"),
        (tally.shifted, IssueSeverity.WARNING, "nonexistent_wall_time_shifted",
         f"{tally.shifted} readings have a wall time skipped by a clock change and were moved "
         "forward"),
        (tally.unexplained, IssueSeverity.WARNING, "clock_step_unexplained",
         f"time ran backwards {tally.unexplained} times in a way daylight saving and the "
         "recorded clock changes do not explain"),
        (tally.ambiguous_start, IssueSeverity.WARNING, "ambiguous_first_reading",
         "the newest reading falls in an hour repeated by a clock change; the first occurrence "
         "was assumed"),
    )  # fmt: skip
    out += [ImportIssue(sev, code, msg) for present, sev, code, msg in extra if present]
    return tuple(out)


class CareLinkImporter:
    """Reads a CareLink-style CSV export. See the module docstring."""

    name = "carelink"
    capabilities = (
        Capability.CGM
        | Capability.BOLUS_DOSES
        | Capability.CARBS
        | Capability.BASAL_SCHEDULE
        | Capability.AUTO_INSULIN_DAILY
    )

    def sniff(self, source: Path) -> Sniff:
        """Looks at the first 16 KB for a header with the columns CareLink exports have."""
        with source.open("rb") as handle:
            head = handle.read(_SNIFF_BYTES)
        if looks_like_export(head):
            return Sniff(0.95, "found a CareLink-style header row")
        return Sniff(0.0, "no CareLink-style header row")

    def load(self, source: Path, options: ImportOptions) -> ImportResult:
        """Read ``source``. Anything unreadable is skipped and counted in the issues."""
        raw = source.read_bytes()
        layout = read_layout(decode(raw), options.settings.get("date_format", DEFAULT_DATE_FORMAT))
        if layout.glucose_unit is None:
            raise IngestError("the header has no sensor glucose column")
        tally = _Tally()
        own = {id(s): _changes_in(s, tally) for s in layout.sections if s.kind == "pump"}
        recorded = [c for s in layout.sections if s.kind == "pump" for c in own[id(s)][0]]
        pump = _Pump()
        daily: dict[str, tuple[Timestamp, float]] = {}
        readings: list[tuple[Timestamp, float]] = []
        for section in layout.sections:
            stamps = _place_section(section, recorded, own.get(id(section)), options, tally)
            if section.kind == "pump":
                _read_pump(section, stamps, pump, tally)
            elif section.kind == "daily":
                _read_daily(section, stamps, daily)
            else:
                _read_sensor(section, stamps, layout.glucose_unit, readings, tally)
        unique = _unique(readings, tally)
        if not unique:
            raise IngestError("no sensor glucose readings")
        dataset = self._dataset(raw, options, layout.glucose_unit, unique, pump, daily)
        return ImportResult(dataset, _issues(layout, tally))

    def _dataset(
        self,
        raw: bytes,
        options: ImportOptions,
        unit: GlucoseUnit,
        glucose: list[tuple[Timestamp, float]],
        pump: _Pump,
        daily: dict[str, tuple[Timestamp, float]],
    ) -> Dataset:
        flags = Capability.CGM
        boluses = make_boluses_table(pump.boluses) if pump.boluses else None
        carbs = make_carbs_table(pump.carbs) if pump.carbs else None
        basal = make_basal_schedule_table(pump.basal) if pump.basal else None
        totals = (
            make_auto_insulin_daily_table([(t, d, u) for d, (t, u) in daily.items()])
            if daily
            else None
        )
        for flag, table in (
            (Capability.BOLUS_DOSES, boluses),
            (Capability.CARBS, carbs),
            (Capability.BASAL_SCHEDULE, basal),
            (Capability.AUTO_INSULIN_DAILY, totals),
        ):
            if table is not None:
                flags |= flag
        digest = hashlib.sha256(raw).hexdigest()[:12]
        return Dataset(
            dataset_id=options.dataset_id or f"carelink-{digest}",
            source=self.name,
            capabilities=flags,
            sessions=(_session(glucose, unit),),
            glucose=make_glucose_table(glucose, _SESSION_ID),
            boluses=boluses,
            carbs=carbs,
            basal_schedule=basal,
            auto_insulin_daily=totals,
        )
