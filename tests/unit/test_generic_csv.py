from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from isoglyc.core.errors import IngestError
from isoglyc.core.units import MGDL_PER_MMOLL, GlucoseUnit
from isoglyc.datamodel.capabilities import Capability
from isoglyc.ingest.generic_csv import GenericCsvImporter
from isoglyc.ingest.protocol import ImportOptions, ImportResult
from isoglyc.ingest.registry import detect, importers, load
from isoglyc.testing.contract import ContractCase, run_contract
from isoglyc.testing.synthetic.carelink import CareLinkSpec, generate

LONDON = ZoneInfo("Europe/London")
OPTIONS = ImportOptions("Europe/London")
HEADER = "timestamp,glucose (mmol/L)"
FMT = "%Y-%m-%d %H:%M:%S"


def write(directory: Path, text: str, name: str = "export.csv") -> Path:
    path = directory / name
    path.write_bytes(text.encode("utf-8"))
    return path


def csv_text(rows: Sequence[tuple[str, object]], header: str = HEADER, sep: str = ",") -> str:
    return "\n".join([header, *(f"{t}{sep}{v}" for t, v in rows)]) + "\n"


def walls(start: datetime, count: int, step: int = 5, zone: ZoneInfo = LONDON) -> list[str]:
    instants = [start + timedelta(minutes=step * k) for k in range(count)]
    return [i.astimezone(zone).strftime(FMT) for i in instants]


def read(
    tmp_path: Path, text: str, options: ImportOptions = OPTIONS, name: str = "export.csv"
) -> ImportResult:
    return GenericCsvImporter().load(write(tmp_path, text, name), options)


def codes(result: ImportResult) -> list[str]:
    return [i.code for i in result.issues]


# ------------------------------------------------------------------------- the basics


def test_a_simple_file_loads_as_one_session(tmp_path: Path) -> None:
    start = datetime(2026, 6, 1, 11, 0, tzinfo=UTC)
    text = csv_text(list(zip(walls(start, 4), [5.6, 6.0, 6.4, 7.0], strict=True)))
    result = read(tmp_path, text)
    dataset = result.dataset
    assert dataset.source == "generic_csv"
    assert dataset.capabilities is Capability.CGM
    assert dataset.glucose["utc"].tolist() == [start + timedelta(minutes=5 * k) for k in range(4)]
    assert dataset.glucose["glucose_mgdl"].round(3).tolist() == [
        round(v * MGDL_PER_MMOLL, 3) for v in (5.6, 6.0, 6.4, 7.0)
    ]
    assert set(dataset.glucose["offset_minutes"]) == {60}
    (session,) = dataset.sessions
    assert session.original_unit is GlucoseUnit.MMOLL
    assert session.sampling_interval == timedelta(minutes=5)
    assert (session.manufacturer, session.model) == ("unknown", "unknown")
    assert session.start.utc == start
    assert session.end is not None
    assert session.end.utc == start + timedelta(minutes=15)
    assert result.issues == ()


def test_dataset_ids_are_stable_content_hashes_unless_given(tmp_path: Path) -> None:
    text = csv_text([("2026-06-01 12:00:00", 5.6)])
    first = read(tmp_path, text).dataset.dataset_id
    assert first == read(tmp_path, text).dataset.dataset_id
    assert first.startswith("generic-csv-")
    assert first != read(tmp_path, csv_text([("2026-06-01 12:00:00", 5.7)])).dataset.dataset_id
    named = read(tmp_path, text, ImportOptions("Europe/London", dataset_id="mine"))
    assert named.dataset.dataset_id == "mine"


def test_manufacturer_and_model_can_be_recorded(tmp_path: Path) -> None:
    options = ImportOptions("UTC", settings={"manufacturer": "Acme", "model": "G1"})
    session = read(tmp_path, csv_text([("2026-06-01 12:00:00", 5.6)]), options).dataset.sessions[0]
    assert (session.manufacturer, session.model) == ("Acme", "G1")
    assert session.sampling_interval == timedelta(minutes=5)  # a single reading


def test_the_sampling_interval_is_the_median_gap(tmp_path: Path) -> None:
    rows = [("2026-06-01 12:00:00", 5), ("2026-06-01 12:01:00", 5), ("2026-06-01 12:02:00", 5)]
    rows.append(("2026-06-01 12:30:00", 5))
    result = read(tmp_path, csv_text(rows), ImportOptions("UTC"))
    assert result.dataset.sessions[0].sampling_interval == timedelta(minutes=1)


# -------------------------------------------------------------------- order and clocks


def test_newest_first_files_give_the_same_dataset(tmp_path: Path) -> None:
    start = datetime(2026, 10, 24, 23, 0, tzinfo=UTC)
    rows = list(zip(walls(start, 60), range(60, 120), strict=True))
    up = read(tmp_path, csv_text(rows), name="up.csv").dataset
    down = read(tmp_path, csv_text(rows[::-1]), name="down.csv").dataset
    assert up.glucose.equals(down.glucose)
    assert up.manifest()["sessions"] == down.manifest()["sessions"]


def test_the_repeated_autumn_hour_is_placed_correctly_in_either_order(tmp_path: Path) -> None:
    start = datetime(2026, 10, 24, 23, 30, tzinfo=UTC)
    instants = [start + timedelta(minutes=5 * k) for k in range(60)]
    rows = list(zip(walls(start, 60), range(60, 120), strict=True))
    for ordering in (rows, rows[::-1]):
        result = read(tmp_path, csv_text(ordering))
        assert result.dataset.glucose["utc"].tolist() == instants
        assert codes(result) == ["repeated_wall_time"]
        assert "12 readings" in result.issues[0].message


def test_a_skipped_spring_wall_time_is_moved_forward_with_a_warning(tmp_path: Path) -> None:
    text = csv_text(
        [("2026-03-29 00:55:00", 6), ("2026-03-29 01:30:00", 6), ("2026-03-29 02:05:00", 6)]
    )
    result = read(tmp_path, text)
    assert "nonexistent_wall_time_shifted" in codes(result)
    assert result.dataset.glucose["utc"].dt.hour.tolist() == [0, 1, 1]


def test_a_file_starting_in_the_repeated_hour_is_warned_about(tmp_path: Path) -> None:
    result = read(tmp_path, csv_text([("2026-10-25 01:10:00", 6), ("2026-10-25 01:15:00", 6)]))
    assert "ambiguous_first_reading" in codes(result)


def test_a_hand_set_clock_is_reported_not_hidden(tmp_path: Path) -> None:
    truth = generate(
        CareLinkSpec(start=datetime(2026, 10, 24, tzinfo=UTC), days=3, set_back_minutes=59)
    ).truth
    rows = [(truth.clock.local(u).strftime(FMT), v) for u, v in truth.glucose]
    result = read(tmp_path, csv_text(rows))
    assert "clock_step_unexplained" in codes(result)


def test_times_with_offsets_are_used_as_written(tmp_path: Path) -> None:
    text = csv_text(
        [
            ("2026-06-01T12:00:00+01:00", 5.6),
            ("2026-06-01T11:05:00Z", 5.7),
            ("2026-06-01 12:10:00", 5.8),  # no offset: read in the options' zone
        ]
    )
    result = read(tmp_path, text)
    glucose = result.dataset.glucose
    assert glucose["utc"].dt.minute.tolist() == [0, 5, 10]
    assert glucose["offset_minutes"].tolist() == [60, 0, 60]


def test_an_explicit_time_format_with_a_zone_is_aware(tmp_path: Path) -> None:
    text = csv_text([("01/06/2026 12:00 +0200", 5.6)])
    options = ImportOptions("UTC", settings={"time_format": "%d/%m/%Y %H:%M %z"})
    assert read(tmp_path, text, options).dataset.glucose["offset_minutes"].tolist() == [120]


# ----------------------------------------------------------------------- file layouts


def test_separate_date_and_time_columns(tmp_path: Path) -> None:
    text = "Date,Time,Glucose mg/dL\n2026/06/01,12:00:00,100\n2026/06/01,12:05:00,101\n"
    result = read(tmp_path, text, ImportOptions("UTC"))
    assert result.dataset.glucose["utc"].dt.minute.tolist() == [0, 5]
    assert result.dataset.sessions[0].original_unit is GlucoseUnit.MGDL
    assert result.dataset.glucose["glucose_mgdl"].tolist() == [100.0, 101.0]
    assert result.issues == ()


def test_columns_can_be_named_in_settings(tmp_path: Path) -> None:
    text = "when,day,reading,other\n12:00:00,2026-06-01,5.5,1\n12:05:00,2026-06-01,5.6,2\n"
    options = ImportOptions(
        "UTC",
        settings={
            "time_column": "when",
            "date_column": "day",
            "glucose_column": "reading",
            "unit": "mmol/l",
        },
    )
    result = read(tmp_path, text, options)
    assert len(result.dataset.glucose) == 2
    assert result.dataset.sessions[0].original_unit is GlucoseUnit.MMOLL


def test_a_lone_time_column_can_hold_the_whole_timestamp(tmp_path: Path) -> None:
    text = "time,sgv\n2026-06-01 12:00:00,100\n2026-06-01 12:05:00,101\n"
    assert len(read(tmp_path, text, ImportOptions("UTC")).dataset.glucose) == 2


def test_nightscout_and_libre_style_headers_are_recognised(tmp_path: Path) -> None:
    libre = "Device Timestamp,Historic Glucose mg/dL\n2026-06-01 12:00:00,100\n"
    assert read(tmp_path, libre).dataset.sessions[0].original_unit is GlucoseUnit.MGDL
    nightscout = "dateString,sgv\n2026-06-01 12:00:00,100\n"
    with pytest.raises(IngestError, match="no time and glucose columns"):
        read(tmp_path, nightscout)
    named = ImportOptions("UTC", settings={"time_column": "dateString"})
    assert len(read(tmp_path, nightscout, named).dataset.glucose) == 1


def test_semicolons_and_decimal_commas(tmp_path: Path) -> None:
    text = "timestamp;glucose (mmol/L)\n2026-06-01 12:00:00;5,6\n2026-06-01 12:05:00;5,8\n"
    result = read(tmp_path, text, ImportOptions("UTC"))
    assert result.dataset.glucose["glucose_mgdl"].round(2).tolist() == [100.89, 104.49]


def test_tabs_and_an_explicit_delimiter(tmp_path: Path) -> None:
    text = "timestamp\tglucose (mmol/L)\n2026-06-01 12:00:00\t5.6\n"
    assert len(read(tmp_path, text, ImportOptions("UTC")).dataset.glucose) == 1
    pipes = "timestamp|glucose (mmol/L)\n2026-06-01 12:00:00|5.6\n"
    options = ImportOptions("UTC", settings={"delimiter": "|"})
    assert len(read(tmp_path, pipes, options).dataset.glucose) == 1
    with pytest.raises(IngestError, match="single character"):
        read(tmp_path, pipes, ImportOptions("UTC", settings={"delimiter": "||"}))


def test_day_first_dates_need_an_explicit_format(tmp_path: Path) -> None:
    text = csv_text([("01/06/2026 12:00", 5.6), ("02/06/2026 12:00", 5.7)])
    with pytest.raises(IngestError, match="no readable glucose rows"):
        read(tmp_path, text)
    options = ImportOptions("UTC", settings={"time_format": "%d/%m/%Y %H:%M"})
    assert read(tmp_path, text, options).dataset.glucose["utc"].dt.day.tolist() == [1, 2]
    wrong = ImportOptions("UTC", settings={"time_format": "%Y"})
    with pytest.raises(IngestError, match="no readable glucose rows"):
        read(tmp_path, text, wrong)


def test_slash_dates_year_first_are_understood(tmp_path: Path) -> None:
    text = csv_text([("2026/06/01 12:00:00", 5.6), ("2026.06.01 12:05", 5.7)])
    assert len(read(tmp_path, text, ImportOptions("UTC")).dataset.glucose) == 2


def test_byte_order_marks_and_windows_line_ends(tmp_path: Path) -> None:
    text = "\ufefftimestamp,glucose (mmol/L)\r\n2026-06-01 12:00:00,5.6\r\n\r\n"
    assert len(read(tmp_path, text).dataset.glucose) == 1


# ------------------------------------------------------------------------------ units


def test_units_from_the_header_the_setting_or_the_values(tmp_path: Path) -> None:
    rows = [("2026-06-01 12:00:00", 6.2), ("2026-06-01 12:05:00", 6.4)]
    mmol = read(tmp_path, csv_text(rows, header="timestamp,glucose"))
    assert mmol.dataset.sessions[0].original_unit is GlucoseUnit.MMOLL
    assert codes(mmol) == ["unit_inferred"]
    mg = read(tmp_path, csv_text([(t, v * 18) for t, v in rows], header="timestamp,glucose"))
    assert mg.dataset.sessions[0].original_unit is GlucoseUnit.MGDL
    forced = ImportOptions("Europe/London", settings={"unit": "mg/dL"})
    result = read(tmp_path, csv_text(rows, header="timestamp,glucose"), forced)
    assert result.dataset.glucose["glucose_mgdl"].tolist() == [6.2, 6.4]
    assert result.issues == ()
    with pytest.raises(IngestError, match="unit must be"):
        read(tmp_path, csv_text(rows), ImportOptions("UTC", settings={"unit": "grams"}))


# -------------------------------------------------------------------- bad rows and files


def test_unreadable_rows_are_skipped_and_counted(tmp_path: Path) -> None:
    text = "\n".join(
        [
            HEADER,
            "2026-06-01 12:00:00,5.6",
            "2026-06-01 12:05:00,high",
            "2026-06-01 12:10:00,0",
            "2026-06-01 12:15:00,-1",
            "2026-06-01 12:20:00,nan",
            "2026-06-01 12:25:00,",
            "not a time,5.6",
            "2026-06-01,5.6",
            "2026-06-01T12:30:00+05:53:20,5.6",
            "2026-06-01 12:35:00",
            "2026-06-01 12:40:00,5.9",
        ]
    )
    result = read(tmp_path, text)
    assert len(result.dataset.glucose) == 2
    assert codes(result) == ["rows_skipped"]
    assert result.issues[0].message.startswith("9 rows")


def test_duplicate_rows_are_dropped_but_conflicts_are_errors(tmp_path: Path) -> None:
    same = csv_text(
        [("2026-06-01 12:00:00", 5.6), ("2026-06-01 12:00:00", 5.6), ("2026-06-01 12:05:00", 5.7)]
    )
    result = read(tmp_path, same)
    assert len(result.dataset.glucose) == 2
    assert codes(result) == ["duplicate_rows_dropped"]
    clash = csv_text([("2026-06-01 12:00:00", 5.6), ("2026-06-01 12:00:00", 5.7)])
    with pytest.raises(IngestError, match="share one timestamp"):
        read(tmp_path, clash)


def test_files_that_cannot_be_read_raise_ingest_errors(tmp_path: Path) -> None:
    with pytest.raises(IngestError, match="no rows"):
        read(tmp_path, "")
    with pytest.raises(IngestError, match="no readable glucose rows"):
        read(tmp_path, HEADER + "\n")
    with pytest.raises(IngestError, match="no time and glucose columns"):
        read(tmp_path, "a,b\n1,2\n")
    with pytest.raises(IngestError, match="not UTF-8"):
        _load_bytes(tmp_path, b"\xff\xfe\x00\x01")


def _load_bytes(directory: Path, data: bytes) -> ImportResult:
    path = directory / "bytes.csv"
    path.write_bytes(data)
    return GenericCsvImporter().load(path, OPTIONS)


def test_named_columns_must_exist(tmp_path: Path) -> None:
    text = csv_text([("2026-06-01 12:00:00", 5.6)])
    for key in ("glucose_column", "time_column", "date_column"):
        with pytest.raises(
            IngestError, match=f"{key} 'nope' is not a column; columns are: timestamp"
        ):
            read(tmp_path, text, ImportOptions("UTC", settings={key: "nope"}))


def test_error_messages_do_not_contain_row_values(tmp_path: Path) -> None:
    needle = "9876543.21"
    with pytest.raises(IngestError) as info:
        read(tmp_path, csv_text([("2026-06-01 12:00:00", needle), ("2026-06-01 12:00:00", "5.5")]))
    assert needle not in str(info.value)


# ----------------------------------------------------------- detection and the contract


def test_sniff_recognises_headers_and_rejects_everything_else(tmp_path: Path) -> None:
    importer = GenericCsvImporter()
    good = write(tmp_path, csv_text([("2026-06-01 12:00:00", 5.6)]))
    assert importer.sniff(good).confidence == 0.7
    for text in (
        "",
        "Patient,Name\n",
        "just words here\n",
        "timestamp,value\n1,2\n",
        "glucose only\n",
    ):
        assert importer.sniff(write(tmp_path, text, "other.csv")).confidence == 0.0
    binary = tmp_path / "bin.dat"
    binary.write_bytes(bytes(range(256)))
    assert importer.sniff(binary).reason == "not UTF-8 text"


def test_the_importer_is_found_by_detection_and_through_the_registry(tmp_path: Path) -> None:
    path = write(tmp_path, csv_text([("2026-06-01 12:00:00", 5.6)]))
    assert "generic_csv" in importers.names()
    assert detect(path).name == "generic_csv"
    assert load(path, OPTIONS).dataset.source == "generic_csv"


def test_a_carelink_shaped_export_is_not_claimed_by_the_generic_importer(tmp_path: Path) -> None:
    path = tmp_path / "carelink.csv"
    path.write_bytes(generate(CareLinkSpec(days=1)).content)
    assert GenericCsvImporter().sniff(path).confidence == 0.0


def test_the_importer_passes_the_shared_contract(tmp_path: Path) -> None:
    start = datetime(2026, 10, 24, 23, 0, tzinfo=UTC)
    path = write(tmp_path, csv_text(list(zip(walls(start, 40), range(100, 140), strict=True))))
    case = ContractCase(GenericCsvImporter(), path, OPTIONS)
    assert run_contract(case).dataset.glucose.shape[0] == 40
