import csv
import io
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from isoglyc.core.errors import IngestError
from isoglyc.core.units import GlucoseUnit, convert_glucose
from isoglyc.datamodel.capabilities import Capability
from isoglyc.datamodel.provenance import Provenance
from isoglyc.ingest.carelink import CareLinkImporter
from isoglyc.ingest.protocol import ImportOptions, ImportResult
from isoglyc.testing.synthetic.carelink import (
    COLUMNS,
    SOURCE_AUTO,
    SOURCE_CORRECTION,
    SOURCE_MEAL,
    CareLinkSpec,
    SyntheticExport,
    generate,
)

OPTIONS = ImportOptions("Europe/London")

# --------------------------------------------------- building small files by hand

Cells = dict[str, str]
Row = tuple[str, str, Cells]
Block = tuple[str, list[Row]]  # (kind, [(date, time, cells)])

TITLES = {"pump": ("Pump", "-------"), "daily": ("Pump", "Aggregated Auto Insulin Data "),
          "sensor": ("Sensor", "-------")}  # fmt: skip


def write_export(directory: Path, blocks: list[Block], *, header: list[str] | None = None) -> Path:
    """Write blocks of (date, time, cells) rows, newest first as given, with one shared header."""
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(["Patient", "SENTINEL PATIENT"])
    index = 0
    for kind, rows in blocks:
        third, title = TITLES[kind]
        writer.writerow(["-------", "SynthMed 100X SMT-0000", third, "SY0000000Z", title])
        writer.writerow(header or COLUMNS)
        for date, time, cells in rows:
            values = {"Index": str(index), "Date": date, "Time": time, **cells}
            writer.writerow([values.get(c, "") for c in (header or COLUMNS)])
            index += 1
    path = directory / "export.csv"
    path.write_bytes(out.getvalue().encode("utf-8-sig"))
    return path


def reading(date: str, time: str, mmol: str = "6.50") -> tuple[str, str, Cells]:
    return date, time, {"Sensor Glucose (mmol/L)": mmol}


# ------------------------------------------------------------------------

IMPORTER = CareLinkImporter()


def load(path: Path, **settings: str) -> ImportResult:
    return IMPORTER.load(path, ImportOptions("Europe/London", settings=settings))


def run(export: SyntheticExport, tmp_path: Path) -> ImportResult:
    path = tmp_path / "export.csv"
    path.write_bytes(export.content)
    return load(path)


def codes(result: ImportResult) -> set[str]:
    return {i.code for i in result.issues}


def glucose_utc(result: ImportResult) -> list[datetime]:
    return [t.to_pydatetime() for t in result.dataset.glucose["utc"]]


# ----------------------------------------------------------------- against the truth


def test_a_plain_export_is_recovered_exactly(tmp_path: Path) -> None:
    export = generate(CareLinkSpec(days=4, cancellations=2))
    result = run(export, tmp_path)
    dataset = result.dataset
    truth = export.truth
    assert glucose_utc(result) == [t for t, _ in truth.glucose]
    expected = [convert_glucose(v, GlucoseUnit.MMOLL, GlucoseUnit.MGDL) for _, v in truth.glucose]
    assert list(dataset.glucose["glucose_mgdl"]) == pytest.approx(expected)
    assert dataset.capabilities == IMPORTER.capabilities
    assert codes(result) == {"sensor_rows_without_glucose"}


def test_boluses_pair_up_even_though_numbers_are_reused(tmp_path: Path) -> None:
    export = generate(CareLinkSpec(days=4, cancellations=2, bolus_number_modulus=3))
    boluses = run(export, tmp_path).dataset.boluses
    assert boluses is not None
    truth = export.truth.boluses
    assert len(boluses) == len(truth)
    assert [t.to_pydatetime() for t in boluses["utc"]] == [b.requested_at for b in truth]
    assert list(boluses["units_requested"]) == [b.units_requested for b in truth]
    assert list(boluses["units_delivered"]) == [b.units_delivered for b in truth]
    assert list(boluses["status"]) == ["cancelled" if b.cancelled else "delivered" for b in truth]
    assert list(boluses["source"]) == [b.source for b in truth]
    assert sum(boluses["status"] == "cancelled") == 2


def test_provenance_follows_the_vendor_source(tmp_path: Path) -> None:
    boluses = run(generate(CareLinkSpec(days=3)), tmp_path).dataset.boluses
    assert boluses is not None
    by_source = dict(zip(boluses["source"], boluses["provenance"], strict=True))
    assert by_source[SOURCE_MEAL] == Provenance.PUMP_MANUAL.value
    assert by_source[SOURCE_CORRECTION] == Provenance.PUMP_AUTO.value


def test_carbs_basal_and_daily_automatic_insulin(tmp_path: Path) -> None:
    export = generate(CareLinkSpec(days=3))
    dataset = run(export, tmp_path).dataset
    meals = sorted((b.requested_at, b.carbs_g) for b in export.truth.boluses if b.carbs_g)
    assert dataset.carbs is not None
    assert [t.to_pydatetime() for t in dataset.carbs["utc"]] == [t for t, _ in meals]
    assert list(dataset.carbs["grams"]) == [g for _, g in meals]
    assert dataset.basal_schedule is not None
    assert set(dataset.basal_schedule["rate_u_per_h"]) == {0.55, 0.70, 0.60, 0.65}
    assert "units" not in dataset.basal_schedule.columns
    assert dataset.auto_insulin_daily is not None
    assert list(zip(dataset.auto_insulin_daily["local_date"], dataset.auto_insulin_daily["units"],
                    strict=True)) == list(export.truth.daily_auto)  # fmt: skip


@pytest.mark.parametrize(
    ("start", "minutes"),
    [
        # Autumn: the pump stays on summer time for a day, then is set back to GMT.
        (datetime(2026, 10, 24, 12, tzinfo=UTC), 60),
        # Spring: the pump stays on GMT for a day, then is set forward to summer time.
        (datetime(2026, 3, 28, 12, tzinfo=UTC), -60),
    ],
)
def test_a_clock_set_by_hand_is_undone_exactly(
    tmp_path: Path, start: datetime, minutes: int
) -> None:
    spec = CareLinkSpec(
        start=start, days=3, set_back_minutes=minutes, set_back_after_days=1.2, cancellations=1
    )
    export = generate(spec)
    result = run(export, tmp_path)
    assert glucose_utc(result) == [t for t, _ in export.truth.glucose]
    assert "clock_change_applied" in codes(result)
    boluses = result.dataset.boluses
    assert boluses is not None
    assert [t.to_pydatetime() for t in boluses["utc"]] == [
        b.requested_at for b in export.truth.boluses
    ]


def test_a_clock_one_minute_off_local_time_shifts_everything_together(tmp_path: Path) -> None:
    spec = CareLinkSpec(
        start=datetime(2026, 10, 24, 12, tzinfo=UTC),
        days=3,
        set_back_minutes=59,
        set_back_after_days=1.2,
    )
    export = generate(spec)
    got = glucose_utc(run(export, tmp_path))
    want = [t for t, _ in export.truth.glucose]
    assert {g - w for g, w in zip(got, want, strict=True)} == {timedelta(minutes=1)}


def test_a_pump_that_follows_daylight_saving_needs_no_hand_set(tmp_path: Path) -> None:
    spec = CareLinkSpec(start=datetime(2026, 10, 24, 12, tzinfo=UTC), days=3, pump_follows_dst=True)
    export = generate(spec)
    result = run(export, tmp_path)
    assert glucose_utc(result) == [t for t, _ in export.truth.glucose]
    assert "repeated_wall_time" in codes(result)


def test_an_export_without_insulin_rows_still_loads_as_cgm_only(tmp_path: Path) -> None:
    export = generate(CareLinkSpec(days=2))
    # Keep the sensor block only.
    lines = export.content.decode("utf-8-sig").split("\r\n")
    start = max(i for i, line in enumerate(lines) if line.startswith("-------"))
    sensor_only = "\r\n".join(lines[:3] + lines[start:])
    path = tmp_path / "cgm.csv"
    path.write_text(sensor_only, encoding="utf-8")
    result = load(path)
    assert result.dataset.capabilities == Capability.CGM
    assert result.dataset.boluses is None


# ------------------------------------------------------------------------- sniffing


def test_sniff_recognises_exports_and_nothing_else(tmp_path: Path) -> None:
    path = tmp_path / "export.csv"
    path.write_bytes(generate().content)
    assert IMPORTER.sniff(path).confidence >= 0.9
    other = tmp_path / "other.csv"
    other.write_text("timestamp,glucose\n2026-01-01 00:00:00,5.5\n")
    assert IMPORTER.sniff(other).confidence == 0.0


# ------------------------------------------------------------- hand-built edge cases


def pump(*rows: tuple[str, str, dict[str, str]]) -> Block:
    return "pump", list(rows)


SENSOR: Block = ("sensor", [reading("2026/03/02", "10:00:00")])
D = "2026/03/02"


def request(time: str, number: str = "1", units: str = "2.000", source: str = SOURCE_MEAL) -> Row:
    return D, time, {"Bolus Number": number, "Bolus Volume Selected (U)": units,
                     "Bolus Source": source}  # fmt: skip


def completion(time: str, number: str = "1", units: str = "2.000", delivered: str = "2.000") -> Row:
    cells = {"Bolus Number": number, "Bolus Volume Selected (U)": units,
             "Bolus Source": SOURCE_MEAL}  # fmt: skip
    if delivered:
        cells["Bolus Volume Delivered (U)"] = delivered
    return D, time, cells


def boluses_of(tmp_path: Path, *rows: tuple[str, str, dict[str, str]]) -> ImportResult:
    return load(write_export(tmp_path, [pump(*rows), SENSOR]))


def test_a_completion_without_a_request_is_kept_and_reported(tmp_path: Path) -> None:
    result = boluses_of(tmp_path, completion("10:00:30", delivered="1.500", units="2.000"))
    boluses = result.dataset.boluses
    assert boluses is not None
    assert list(boluses["units_requested"]) == [2.0]
    assert list(boluses["units_delivered"]) == [1.5]
    assert "bolus_request_missing" in codes(result)


def test_a_completion_with_no_selected_amount_uses_the_delivered_amount(tmp_path: Path) -> None:
    row = (D, "10:00:30", {"Bolus Number": "1", "Bolus Volume Delivered (U)": "1.250"})
    boluses = boluses_of(tmp_path, row).dataset.boluses
    assert boluses is not None
    assert list(boluses["units_requested"]) == [1.25]
    assert list(boluses["source"]) == ["unknown"]


def test_a_request_with_no_completion_is_reported(tmp_path: Path) -> None:
    result = boluses_of(tmp_path, request("10:00:00"))
    boluses = result.dataset.boluses
    assert boluses is not None
    assert list(boluses["status"]) == ["not_delivered"]
    assert boluses["units_delivered"].isna().all()
    assert "bolus_unfinished" in codes(result)


def test_a_new_request_closes_an_open_one_with_the_same_number(tmp_path: Path) -> None:
    result = boluses_of(tmp_path, completion("10:10:30"), request("10:10:00"), request("10:00:00"))
    boluses = result.dataset.boluses
    assert boluses is not None
    assert list(boluses["status"]) == ["not_delivered", "delivered"]
    assert "bolus_unfinished" in codes(result)


def test_a_completion_more_than_an_hour_after_its_request_does_not_pair(tmp_path: Path) -> None:
    result = boluses_of(tmp_path, (D, "12:00:30", completion("12:00:30")[2]), request("10:00:00"))
    boluses = result.dataset.boluses
    assert boluses is not None
    assert sorted(boluses["status"]) == ["delivered", "not_delivered"]
    assert {"bolus_unfinished", "bolus_request_missing"} <= codes(result)


def test_cancellation_marks_the_open_bolus(tmp_path: Path) -> None:
    cancel = (D, "10:00:10", {"Bolus Number": "1", "Bolus Cancellation Reason": "User Request"})
    result = boluses_of(
        tmp_path, completion("10:00:30", delivered="0.500"), cancel, request("10:00:00")
    )
    boluses = result.dataset.boluses
    assert boluses is not None
    assert list(boluses["status"]) == ["cancelled"]
    assert list(boluses["units_delivered"]) == [0.5]


def test_a_cancelled_request_with_no_completion_is_cancelled_without_an_amount(
    tmp_path: Path,
) -> None:
    cancel = (D, "10:00:10", {"Bolus Number": "1", "Bolus Cancellation Reason": "User Request"})
    boluses = boluses_of(tmp_path, cancel, request("10:00:00")).dataset.boluses
    assert boluses is not None
    assert list(boluses["status"]) == ["cancelled"]
    assert boluses["units_delivered"].isna().all()


def test_a_cancellation_with_no_request_is_reported(tmp_path: Path) -> None:
    cancel = (D, "10:00:10", {"Bolus Number": "9", "Bolus Cancellation Reason": "User Request"})
    result = boluses_of(tmp_path, cancel, request("10:00:00", number="1"))
    assert "cancellation_unmatched" in codes(result)


def test_wizard_rows_with_no_carbs_add_no_carb_row(tmp_path: Path) -> None:
    rows = (
        (D, "10:00:00", {"BWZ Carb Input (grams)": "0"}),
        (D, "09:00:00", {"BWZ Carb Input (grams)": "45"}),
    )
    carbs = boluses_of(tmp_path, *rows).dataset.carbs
    assert carbs is not None
    assert list(carbs["grams"]) == [45.0]


def test_basal_rows_with_unreadable_rates_are_ignored(tmp_path: Path) -> None:
    rows = (
        (D, "10:00:00", {"Basal Rate (U/h)": "fast"}),
        (D, "09:00:00", {"Basal Rate (U/h)": "0.6"}),
    )
    basal = boluses_of(tmp_path, *rows).dataset.basal_schedule
    assert basal is not None
    assert list(basal["rate_u_per_h"]) == [0.6]


def test_a_pump_section_with_no_insulin_rows_adds_no_tables(tmp_path: Path) -> None:
    result = boluses_of(tmp_path, (D, "10:00:00", {"Alert": "ALERT_PLACEHOLDER"}))
    assert result.dataset.boluses is None
    assert result.dataset.capabilities == Capability.CGM


def daily(date: str, units: str) -> tuple[str, str, dict[str, str]]:
    return date, "00:00:00", {"Bolus Volume Delivered (U)": units, "Bolus Source": SOURCE_AUTO}


def test_daily_totals_keep_the_printed_local_date(tmp_path: Path) -> None:
    path = write_export(
        tmp_path, [("daily", [daily("2026/03/03", "20.0"), daily("2026/03/02", "18.5")]), SENSOR]
    )
    table = load(path).dataset.auto_insulin_daily
    assert table is not None
    assert list(table["local_date"]) == ["2026-03-02", "2026-03-03"]
    assert list(table["units"]) == [18.5, 20.0]


def test_a_repeated_daily_total_is_one_row_but_conflicting_ones_are_an_error(
    tmp_path: Path,
) -> None:
    same = write_export(tmp_path, [("daily", [daily("2026/03/02", "18.5")] * 2), SENSOR])
    table = load(same).dataset.auto_insulin_daily
    assert table is not None
    assert len(table) == 1
    clash = write_export(
        tmp_path, [("daily", [daily("2026/03/02", "18.5"), daily("2026/03/02", "19.5")]), SENSOR]
    )
    with pytest.raises(IngestError, match="share one date"):
        load(clash)


def test_daily_rows_without_a_total_are_ignored(tmp_path: Path) -> None:
    path = write_export(
        tmp_path, [("daily", [(D, "00:00:00", {"Bolus Source": SOURCE_AUTO})]), SENSOR]
    )
    assert load(path).dataset.auto_insulin_daily is None


def test_glucose_in_mgdl_is_kept_as_is(tmp_path: Path) -> None:
    header = ["Index", "Date", "Time", "Sensor Glucose (mg/dL)"]
    path = write_export(
        tmp_path, [("sensor", [(D, "10:00:00", {"Sensor Glucose (mg/dL)": "117"})])], header=header
    )
    result = load(path)
    assert list(result.dataset.glucose["glucose_mgdl"]) == [117.0]
    assert result.dataset.sessions[0].original_unit.value == "mg/dL"


def test_unreadable_zero_and_exception_rows_are_counted_not_kept(tmp_path: Path) -> None:
    rows = [
        reading(D, "10:15:00", "0.00"),
        (D, "10:10:00", {"Sensor Exception": "SENSOR_EXCEPTION_PLACEHOLDER"}),
        reading(D, "10:05:00", "6.50"),
        ("2026/99/99", "10:00:00", {}),
    ]
    result = load(write_export(tmp_path, [("sensor", rows)]))
    assert len(result.dataset.glucose) == 1
    assert {"rows_skipped", "sensor_rows_without_glucose"} <= codes(result)
    skipped = next(i for i in result.issues if i.code == "rows_skipped")
    assert skipped.message.startswith("2 rows")  # the zero reading and the unreadable date


def test_repeated_readings_are_dropped_and_conflicting_ones_are_an_error(tmp_path: Path) -> None:
    same = load(
        write_export(
            tmp_path, [("sensor", [reading(D, "10:05:00")] * 2 + [reading(D, "10:00:00")])]
        )
    )
    assert len(same.dataset.glucose) == 2
    assert "duplicate_rows_dropped" in codes(same)
    clash = write_export(
        tmp_path, [("sensor", [reading(D, "10:00:00", "6.5"), reading(D, "10:00:00", "7.5")])]
    )
    with pytest.raises(IngestError, match="share one timestamp"):
        load(clash)


def test_a_single_reading_gets_the_default_interval(tmp_path: Path) -> None:
    session = load(write_export(tmp_path, [SENSOR])).dataset.sessions[0]
    assert session.sampling_interval == timedelta(minutes=5)


def test_no_glucose_at_all_is_an_error(tmp_path: Path) -> None:
    path = write_export(
        tmp_path, [pump(request("10:00:00")), ("sensor", [(D, "10:00:00", {"ISIG Value": "1"})])]
    )
    with pytest.raises(IngestError, match="no sensor glucose readings"):
        load(path)


def test_a_header_with_no_glucose_column_is_an_error(tmp_path: Path) -> None:
    path = write_export(
        tmp_path,
        [("pump", [(D, "10:00:00", {"Alert": "x"})])],
        header=["Index", "Date", "Time", "Alert"],
    )
    with pytest.raises(IngestError, match="no sensor glucose column"):
        load(path)


def test_the_date_format_setting_is_used(tmp_path: Path) -> None:
    path = write_export(tmp_path, [("sensor", [reading("02/03/2026", "10:00:00")])])
    assert len(load(path, date_format="%d/%m/%Y").dataset.glucose) == 1
    with pytest.raises(IngestError, match="no sensor glucose readings"):
        load(path)


def test_an_unreadable_new_device_time_is_ignored_and_reported(tmp_path: Path) -> None:
    row = (D, "10:00:00", {"New Device Time": "not a time"})
    result = load(write_export(tmp_path, [pump(row), SENSOR]))
    assert "clock_change_unreadable" in codes(result)
    assert "clock_change_applied" not in codes(result)


def test_a_clock_change_that_cannot_be_located_in_the_sensor_stream_is_reported(
    tmp_path: Path,
) -> None:
    row = (D, "10:00:00", {"New Device Time": "2026/03/02 09:00:00"})
    stream = [reading(D, f"10:{m:02d}:00") for m in (50, 45, 40, 35, 30)]
    result = load(write_export(tmp_path, [pump(row), ("sensor", stream)]))
    assert "clock_change_not_located" in codes(result)
    assert len(result.dataset.glucose) == 5


def test_time_running_backwards_without_a_recorded_change_is_reported(tmp_path: Path) -> None:
    rows = [
        reading(D, "12:05:00"),
        reading(D, "12:00:00"),
        reading(D, "13:00:00"),
        reading(D, "12:55:00"),
    ]
    result = load(write_export(tmp_path, [("sensor", rows)]))
    assert "clock_step_unexplained" in codes(result)


def test_the_spring_gap_and_a_first_reading_in_the_repeated_hour_are_reported(
    tmp_path: Path,
) -> None:
    spring = [reading("2026/03/29", t) for t in ("01:20:00", "01:15:00", "01:10:00")]
    assert "nonexistent_wall_time_shifted" in codes(
        load(write_export(tmp_path, [("sensor", spring)]))
    )
    autumn = [reading("2026/10/25", t) for t in ("01:20:00", "01:15:00")]
    assert "ambiguous_first_reading" in codes(load(write_export(tmp_path, [("sensor", autumn)])))


def test_several_pump_sections_are_each_placed_by_their_own_rows(tmp_path: Path) -> None:
    blocks: list[Block] = [
        pump(request("10:00:00", number="1")),
        pump(request("09:00:00", number="2")),
        SENSOR,
    ]
    boluses = load(write_export(tmp_path, blocks)).dataset.boluses
    assert boluses is not None
    assert len(boluses) == 2


def test_the_dataset_id_defaults_to_a_hash_and_can_be_set(tmp_path: Path) -> None:
    path = write_export(tmp_path, [SENSOR])
    assert load(path).dataset.dataset_id.startswith("carelink-")
    chosen = IMPORTER.load(path, ImportOptions("Europe/London", dataset_id="mine"))
    assert chosen.dataset.dataset_id == "mine"


def test_no_text_from_the_file_reaches_issue_messages(tmp_path: Path) -> None:
    path = write_export(
        tmp_path,
        [pump(request("10:00:00")), ("sensor", [reading("2026/99/99", "10:00:00"), *SENSOR[1]])],
    )
    result = load(path)
    assert result.issues
    for issue in result.issues:
        assert "SENTINEL" not in issue.message
        assert "2026" not in issue.message


def test_a_row_with_only_a_bolus_number_adds_nothing(tmp_path: Path) -> None:
    result = boluses_of(tmp_path, (D, "10:00:00", {"Bolus Number": "4"}))
    assert result.dataset.boluses is None
    assert not result.issues


def test_two_hand_set_changes_are_located_in_turn(tmp_path: Path) -> None:
    # Winter, so London is UTC+0. The oldest third of the readings is on a clock 122 minutes
    # ahead, the middle third 60 ahead, the newest on local time. The change rows are recorded
    # in the pump section, newest first.
    start = datetime(2026, 1, 10, tzinfo=UTC)
    true = [start + timedelta(minutes=5 * k) for k in range(300)]
    ahead = [122] * 100 + [60] * 100 + [0] * 100
    walls = [t + timedelta(minutes=a) for t, a in zip(true, ahead, strict=True)]

    def row(when: datetime) -> tuple[str, str]:
        return f"{when:%Y/%m/%d}", f"{when:%H:%M:%S}"

    def change(at: datetime, before: int, after: int) -> Row:
        date, time = row(at + timedelta(minutes=before))
        new = at + timedelta(minutes=after)
        return date, time, {"New Device Time": f"{new:%Y/%m/%d %H:%M:%S}"}

    c1 = true[200] - timedelta(minutes=2)
    c2 = true[100] - timedelta(minutes=2)
    pump_rows = [change(c1, 60, 0), change(c2, 122, 60)]
    # One reading just before the older change is missing, so that boundary has a 10-minute gap
    # and the newer boundary fits the older change better unless it is excluded from the search.
    keep = [k for k in range(300) if k != 99]
    sensor_rows = [(*row(walls[k]), {"Sensor Glucose (mmol/L)": "6.50"}) for k in reversed(keep)]
    result = load(write_export(tmp_path, [("pump", pump_rows), ("sensor", sensor_rows)]))
    assert glucose_utc(result) == [true[k] for k in keep]
    assert "2 hand-set clock changes" in " ".join(i.message for i in result.issues)
