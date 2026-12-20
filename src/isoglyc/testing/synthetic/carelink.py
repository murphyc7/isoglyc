"""Synthetic exports shaped like a CareLink CSV from a 780G-style pump with a CGM.

Everything here is invented. It copies the *structure* found by inspecting one real export,
never its values, so it can be committed and shared. Structural properties planted:

* a short preamble, then three blocks (pump events, aggregated automatic insulin, sensor),
  each introduced by a five-field separator row and then the same 54-column header row
* rows written newest first, as real exports are
* two rows per bolus (a completion row, then the request row), a bolus number that is reused
  later, and a lone cancellation row for a cancelled bolus
* a wizard row that shares its timestamp with the request row of a meal bolus
* programmed basal rate rows, which are a schedule and not delivered insulin
* one aggregated automatic insulin row per date
* sensor glucose every 5 minutes on a 0.1 mmol/L grid printed with two decimals, with some
  slots replaced by sensor exception rows and some extra event-marker rows
* optionally, a pump clock that is set back by an odd number of minutes part way through, which
  interleaves two streams of glucose readings. The one row that records the change shows the
  clock reading before the change in ``Date`` and ``Time`` and the reading after it in
  ``New Device Time``, as in a real export

Confirmed against the real file's masked structure: every block repeats one 54-column header
that starts ``Index,Date,Time,New Device Time,BG Source``, and ``Index`` counts rows
continuously in file order. Still assumed: the order of the other columns, the 12 columns not
seen in the inspection (named ``Unseen Column N``), the text of categorical columns not seen
(bolus type, wizard status, alert, sensor exception, event marker) and the preamble layout.
"""

import argparse
import csv
import io
import math
import random
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from isoglyc.testing.synthetic.clock import (
    PumpClock,
    fixed_clock,
    follow_zone,
    set_back,
    zone_offset_minutes,
)

SOURCE_WIZARD = "BOLUS_WIZARD"
SOURCE_CORRECTION = "CLOSED_LOOP_BG_CORRECTION"
SOURCE_MEAL = "CLOSED_LOOP_BG_CORRECTION_AND_FOOD_BOLUS"
SOURCE_AUTO = "CLOSED_LOOP_AUTO_INSULIN"

#: Text planted in the file that must never reach an importer's output, for leak checks.
PRIVATE_STRINGS = ("SENTINEL PATIENT", "SY0000000Z", "SY1111111Q", "SynthMed 100X SMT-0000")

PUMP_COLUMNS = (
    "Index", "Date", "Time", "Bolus Type", "Bolus Number", "Bolus Volume Selected (U)",
    "Bolus Source", "Basal Rate (U/h)", "BWZ Estimate (U)", "BWZ Carb Ratio (g/U)",
    "BWZ Carb Input (grams)", "BWZ BG/SG Input (mmol/L)", "BWZ Correction Estimate (U)",
    "BWZ Food Estimate (U)", "BWZ Status", "Bolus Volume Delivered (U)", "Alert",
    "User Cleared Alerts", "Suspend", "Prime Type", "Prime Volume Delivered (U)",
    "Estimated Reservoir Volume after Fill (U)", "BG Source", "BG Reading (mmol/L)", "Rewind",
    "BLE Network Device", "Sensor Calibration BG (mmol/L)", "Sensor Calibration Rejected Reason",
    "Bolus Cancellation Reason", "BWZ Unabsorbed Insulin Total (U)", "Final Bolus Estimate",
    "Scroll Step Size", "BWZ Target High BG (mmol/L)", "BWZ Target Low BG (mmol/L)",
    "BWZ Insulin Sensitivity (mmol/L/U)", "BWZ Active Insulin (U)", "Insulin Action Curve Time",
    "New Device Time",
)  # fmt: skip
SENSOR_COLUMNS = (
    "Sensor Glucose (mmol/L)", "ISIG Value", "Sensor Exception", "Event Marker",
)  # fmt: skip
_LEADING = ("Index", "Date", "Time", "New Device Time", "BG Source")
#: The one header every block repeats. The first five names are as in a real export.
COLUMNS = (
    *_LEADING,
    *(c for c in PUMP_COLUMNS if c not in _LEADING),
    *SENSOR_COLUMNS,
    *(f"Unseen Column {n}" for n in range(1, 13)),
)

_RULE = "-------"
_BASAL_HOURS = (0, 6, 12, 20)
_BASAL_RATES = (0.55, 0.70, 0.60, 0.65)
_MEAL_HOURS = (8, 13, 19)
_Add = Callable[..., None]


@dataclass(frozen=True, slots=True)
class CareLinkSpec:
    """What to generate. The same spec always gives the same bytes."""

    seed: int = 1
    #: First instant of the data, timezone-aware UTC.
    start: datetime = datetime(2026, 3, 2, 0, 0, tzinfo=UTC)
    days: int = 3
    zone: str = "Europe/London"
    #: Whether the pump clock follows the zone's daylight saving changes.
    pump_follows_dst: bool = False
    #: If set, the pump clock is set back by this many minutes ``set_back_after_days`` in.
    set_back_minutes: int = 0
    set_back_after_days: float = 1.5
    corrections_per_day: int = 1
    markers_per_day: int = 2
    exception_rate: float = 0.02
    #: Number of meal boluses (the first ones) that are cancelled part way.
    cancellations: int = 0
    #: Bolus numbers wrap at this value, so numbers repeat after that many boluses.
    bolus_number_modulus: int = 8

    def __post_init__(self) -> None:
        if self.days < 1 or self.bolus_number_modulus < 2 or self.cancellations < 0:
            raise ValueError("days, bolus_number_modulus and cancellations out of range")
        if self.start.tzinfo is None or self.start.utcoffset() != timedelta(0):
            raise ValueError("start must be timezone-aware UTC")


@dataclass(frozen=True, slots=True)
class TruthBolus:
    """A bolus as it really happened, in true UTC."""

    number: int
    requested_at: datetime
    completed_at: datetime
    units_requested: float
    units_delivered: float
    source: str
    cancelled: bool
    carbs_g: float | None


@dataclass(frozen=True, slots=True)
class SyntheticTruth:
    """What a correct importer should recover. Times are true UTC instants."""

    glucose: tuple[tuple[datetime, float], ...]
    boluses: tuple[TruthBolus, ...]
    #: (pump-local ISO date, units delivered) for each aggregated automatic insulin row.
    daily_auto: tuple[tuple[str, float], ...]
    clock: PumpClock
    private_strings: tuple[str, ...] = PRIVATE_STRINGS


@dataclass(frozen=True, slots=True)
class SyntheticExport:
    """The file's bytes (UTF-8 with a byte order mark, CRLF line ends) and the truth behind it."""

    content: bytes
    truth: SyntheticTruth


@dataclass(slots=True)
class _Row:
    utc: datetime
    seq: int
    values: dict[str, str]


def _fmt_units(value: float) -> str:
    return f"{value:.3f}"


def _build_clock(spec: CareLinkSpec, *, with_set_back: bool = True) -> PumpClock:
    end = spec.start + timedelta(days=spec.days)
    zone = ZoneInfo(spec.zone)
    if spec.pump_follows_dst:
        clock = follow_zone(zone, spec.start, end)
    else:
        offset = zone_offset_minutes(zone, spec.start)
        clock = fixed_clock(offset, spec.start)
    if spec.set_back_minutes and with_set_back:
        at = spec.start + timedelta(days=spec.set_back_after_days)
        clock = set_back(clock, at, spec.set_back_minutes)
    return clock


def generate(spec: CareLinkSpec | None = None) -> SyntheticExport:
    """Build a synthetic export and the truth it was built from."""
    spec = spec or CareLinkSpec()
    rng = random.Random(spec.seed)  # noqa: S311 - synthetic data, not security
    clock = _build_clock(spec)
    end = spec.start + timedelta(days=spec.days)
    rows: dict[str, list[_Row]] = {"pump": [], "daily": [], "sensor": []}
    seq = 0

    def add(block: str, utc: datetime, **values: str) -> None:
        nonlocal seq
        seq += 1
        rows[block].append(_Row(utc, seq, values))

    glucose = _sensor_rows(spec, rng, end, add)
    boluses = _bolus_rows(spec, rng, end, glucose, add)
    _basal_and_alert_rows(spec, rng, clock, end, add)
    daily = _daily_rows(spec, rng, clock, end, add)
    if spec.set_back_minutes:
        at = spec.start + timedelta(days=spec.set_back_after_days)
        before = _build_clock(spec, with_set_back=False).local(at)
        add(
            "pump",
            at,
            Date=f"{before:%Y/%m/%d}",
            Time=f"{before:%H:%M:%S}",
            **{"New Device Time": f"{clock.local(at):%Y/%m/%d %H:%M:%S}"},
        )

    truth = SyntheticTruth(tuple(glucose), tuple(boluses), tuple(daily), clock)
    return SyntheticExport(_render(spec, rows, clock), truth)


def _sensor_rows(
    spec: CareLinkSpec, rng: random.Random, end: datetime, add: _Add
) -> list[tuple[datetime, float]]:
    readings: list[tuple[datetime, float]] = []
    slots = spec.days * 288
    for k in range(slots):
        utc = spec.start + timedelta(minutes=5 * k)
        if rng.random() < spec.exception_rate:
            add("sensor", utc, **{"Sensor Exception": "SENSOR_EXCEPTION_PLACEHOLDER"})
            continue
        hours = k * 5 / 60
        level = 6.5 + 2.2 * math.sin(2 * math.pi * hours / 24 + 0.7) + rng.gauss(0, 0.4)
        tenths = round(min(max(level, 2.2), 22.2) * 10)
        isig = tenths * 0.37 + rng.uniform(-0.5, 0.5)
        add(
            "sensor",
            utc,
            **{"Sensor Glucose (mmol/L)": f"{tenths / 10:.2f}", "ISIG Value": f"{isig:.2f}"},
        )
        readings.append((utc, tenths / 10))
    for _ in range(spec.markers_per_day * spec.days):
        utc = spec.start + timedelta(
            seconds=rng.randrange(60, int((end - spec.start).total_seconds()))
        )
        add("sensor", utc, **{"Event Marker": "MARKER_PLACEHOLDER"})
    return readings


def _glucose_near(readings: list[tuple[datetime, float]], utc: datetime) -> float:
    return min(readings, key=lambda r: abs((r[0] - utc).total_seconds()))[1] if readings else 6.0


def _bolus_rows(
    spec: CareLinkSpec,
    rng: random.Random,
    end: datetime,
    glucose: list[tuple[datetime, float]],
    add: _Add,
) -> list[TruthBolus]:
    plans: list[tuple[datetime, str, float | None]] = []
    for day in range(spec.days):
        midnight = spec.start + timedelta(days=day)
        for hour in _MEAL_HOURS:
            at = midnight + timedelta(
                hours=hour, minutes=rng.randint(-30, 30), seconds=rng.randint(0, 59)
            )
            plans.append((at, SOURCE_MEAL, float(rng.choice(range(20, 90, 5)))))
        for _ in range(spec.corrections_per_day):
            at = midnight + timedelta(seconds=rng.randrange(0, 86400))
            plans.append((at, SOURCE_CORRECTION, None))
    plans = sorted(p for p in plans if spec.start <= p[0] < end - timedelta(minutes=15))
    result: list[TruthBolus] = []
    cancelled_left = spec.cancellations
    for counter, (at, source, carbs) in enumerate(plans):
        number = counter % spec.bolus_number_modulus + 1
        units = round((carbs / 10 if carbs else rng.uniform(0.1, 0.8)) * 20) / 20
        cancel = carbs is not None and cancelled_left > 0
        cancelled_left -= cancel
        delivered = round(units * 0.4 * 20) / 20 if cancel else units
        done = at + timedelta(seconds=rng.randint(2, 400))
        common = {"Bolus Type": "Normal", "Bolus Number": str(number)}
        add(
            "pump",
            at,
            **common,
            **{"Bolus Volume Selected (U)": _fmt_units(units), "Bolus Source": source},
        )
        if carbs is not None:
            current = _glucose_near(glucose, at)
            add(
                "pump", at,
                **{
                    "BWZ Estimate (U)": _fmt_units(units),
                    "BWZ Carb Ratio (g/U)": "10.0",
                    "BWZ Carb Input (grams)": f"{carbs:.0f}",
                    "BWZ BG/SG Input (mmol/L)": f"{current:.1f}",
                    "BWZ Correction Estimate (U)": _fmt_units(0.0),
                    "BWZ Food Estimate (U)": _fmt_units(units),
                    "BWZ Status": "STATUS_PLACEHOLDER",
                },
            )  # fmt: skip
        add(
            "pump", done,
            **common,
            **{
                "Bolus Volume Selected (U)": _fmt_units(units),
                "Bolus Volume Delivered (U)": _fmt_units(delivered),
                "Bolus Source": source,
            },
        )  # fmt: skip
        if cancel:
            stop = at + (done - at) / 2
            add("pump", stop, **common, **{"Bolus Cancellation Reason": "User Request"})
        result.append(TruthBolus(number, at, done, units, delivered, source, cancel, carbs))
    return result


def _basal_and_alert_rows(
    spec: CareLinkSpec, rng: random.Random, clock: PumpClock, end: datetime, add: _Add
) -> None:
    first = clock.local(spec.start).date()
    last = clock.local(end).date()
    day = first
    while day <= last:
        for hour, rate in zip(_BASAL_HOURS, _BASAL_RATES, strict=True):
            local = datetime.combine(day, time(hour))
            utc = clock.to_utc(local)
            if utc is not None and spec.start <= utc < end:
                add("pump", utc, **{"Basal Rate (U/h)": _fmt_units(rate)})
        day += timedelta(days=1)
    for _ in range(spec.days):
        utc = spec.start + timedelta(
            seconds=rng.randrange(0, int((end - spec.start).total_seconds()))
        )
        add(
            "pump",
            utc,
            **{"Alert": "ALERT_PLACEHOLDER", "User Cleared Alerts": "CLEARED_PLACEHOLDER"},
        )


def _daily_rows(
    spec: CareLinkSpec, rng: random.Random, clock: PumpClock, end: datetime, add: _Add
) -> list[tuple[str, float]]:
    out: list[tuple[str, float]] = []
    day = clock.local(spec.start).date()
    last = clock.local(end).date()
    while day <= last:
        utc = clock.to_utc(datetime.combine(day, time()))
        if utc is not None and spec.start <= utc < end:
            requested = round(rng.uniform(10, 25), 1)
            delivered = round(requested * rng.uniform(0.9, 1.0), 1)
            add(
                "daily", utc,
                **{
                    "Bolus Type": "Auto Insulin",
                    "Bolus Volume Selected (U)": _fmt_units(requested),
                    "Bolus Volume Delivered (U)": _fmt_units(delivered),
                    "Bolus Source": SOURCE_AUTO,
                },
            )  # fmt: skip
            out.append((day.isoformat(), delivered))
        day += timedelta(days=1)
    return out


def _separator(kind: str, title: str) -> list[str]:
    serial = "SY1111111Q" if kind == "Sensor" else "SY0000000Z"
    return [_RULE, "SynthMed 100X SMT-0000", kind, serial, title]


def _render(spec: CareLinkSpec, rows: dict[str, list[_Row]], clock: PumpClock) -> bytes:
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    end = spec.start + timedelta(days=spec.days)
    span = f"{clock.local(spec.start):%Y/%m/%d} - {clock.local(end):%Y/%m/%d}"
    writer.writerow(["Patient", "SENTINEL PATIENT"])
    writer.writerow(["Device", "SynthMed 100X SMT-0000", "SY0000000Z"])
    writer.writerow(["Date Range", span])
    blocks = (
        ("pump", _separator("Pump", f"{_RULE} ")),
        ("daily", _separator("Pump", "Aggregated Auto Insulin Data ")),
        ("sensor", _separator("Sensor", f"{_RULE} ")),
    )
    index = 0
    for key, separator in blocks:
        writer.writerow(separator)
        writer.writerow(COLUMNS)
        # Newest first. Equal instants keep later-generated rows first.
        for row in sorted(rows[key], key=lambda r: (r.utc, r.seq), reverse=True):
            local = clock.local(row.utc)
            values = {
                "Index": str(index),
                "Date": f"{local:%Y/%m/%d}",
                "Time": f"{local:%H:%M:%S}",
                **row.values,
            }
            writer.writerow([values.get(c, "") for c in COLUMNS])
            index += 1
    return out.getvalue().encode("utf-8-sig")


def main(argv: Sequence[str] | None = None) -> int:
    """``python -m isoglyc.testing.synthetic.carelink OUT.csv [--days N] [--seed N]``."""
    parser = argparse.ArgumentParser(description="Write a synthetic CareLink-style CSV.")
    parser.add_argument("output", type=Path)
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--set-back-minutes", type=int, default=0)
    args = parser.parse_args(argv)
    export = generate(
        CareLinkSpec(seed=args.seed, days=args.days, set_back_minutes=args.set_back_minutes)
    )
    args.output.write_bytes(export.content)
    sys.stdout.write(f"wrote {args.output}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
