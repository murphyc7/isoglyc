import pytest

from isoglyc.core.errors import IngestError
from isoglyc.core.units import GlucoseUnit
from isoglyc.ingest.carelink_reader import (
    decode,
    glucose_unit,
    looks_like_export,
    read_layout,
)

SEP_PUMP = "-------,Model X,Pump,SN1,-------"
SEP_DAILY = "-------,Model X,Pump,SN1,Aggregated Auto Insulin Data "
SEP_SENSOR = "-------,Model X,Sensor,SN2,-------"
HEADER = "Index,Date,Time,New Device Time,Bolus Number,Sensor Glucose (mmol/L)"


def text(*lines: str) -> str:
    return "\r\n".join(lines) + "\r\n"


def test_sections_get_their_kind_from_the_separator() -> None:
    layout = read_layout(
        text(
            "Patient,SENTINEL PATIENT",
            SEP_PUMP, HEADER, "1,2026/03/02,10:00:00,,5,",
            SEP_DAILY, HEADER, "2,2026/03/02,00:00:00,,,",
            SEP_SENSOR, HEADER, "3,2026/03/02,10:05:00,,,6.5",
        )
    )  # fmt: skip
    assert [s.kind for s in layout.sections] == ["pump", "daily", "sensor"]
    assert [len(s.rows) for s in layout.sections] == [1, 1, 1]


def test_rows_keep_file_order_and_only_non_empty_cells() -> None:
    layout = read_layout(
        text(SEP_PUMP, HEADER, "1,2026/03/02,10:05:00,,7,", "2,2026/03/02,10:00:00,,8,")
    )
    rows = layout.sections[0].rows
    assert [r.cells for r in rows] == [{"Bolus Number": "7"}, {"Bolus Number": "8"}]
    assert rows[0].wall > rows[1].wall


def test_preamble_and_separators_are_never_returned() -> None:
    layout = read_layout(
        text("Patient,SENTINEL PATIENT", SEP_PUMP, HEADER, "1,2026/03/02,10:00:00,,7,")
    )
    everything = repr(layout)
    assert "SENTINEL" not in everything
    assert "SN1" not in everything
    assert "Model X" not in everything


def test_each_section_may_have_its_own_header() -> None:
    layout = read_layout(
        text(
            SEP_PUMP, "Index,Date,Time,Bolus Number", "1,2026/03/02,10:00:00,5",
            SEP_SENSOR, "Index,Date,Time,Sensor Glucose (mg/dL)", "2,2026/03/02,10:05:00,117",
            SEP_DAILY, "Index,Date,Time,Bolus Number", "3,2026/03/02,00:00:00,5",
        )
    )  # fmt: skip
    assert layout.sections[1].rows[0].cells == {"Sensor Glucose (mg/dL)": "117"}
    assert layout.glucose_unit is GlucoseUnit.MGDL


def test_unreadable_and_stray_rows_are_counted_not_returned() -> None:
    layout = read_layout(
        text(
            SEP_PUMP, HEADER,
            "1,2026/13/45,10:00:00,,5,",   # bad date
            "2,2026/03/02,25:00:00,,5,",   # bad time
            "3,,,,5,",                      # no date at all
            "stray words,here",
            "4,2026/03/02,10:00:00,,5,",
            "",
        )
    )  # fmt: skip
    assert layout.skipped == 4
    assert len(layout.sections[0].rows) == 1


def test_date_format_can_be_set() -> None:
    layout = read_layout(text(SEP_PUMP, HEADER, "1,02/03/2026,10:00:00,,5,"), "%d/%m/%Y")
    assert layout.sections[0].rows[0].wall.month == 3
    assert read_layout(text(SEP_PUMP, HEADER, "1,02/03/2026,10:00:00,,5,")).skipped == 1


def test_a_header_without_date_and_time_is_an_error() -> None:
    with pytest.raises(IngestError, match="Date and Time"):
        read_layout(text(SEP_PUMP, "Index,Bolus Number", "1,5"))


def test_a_file_without_a_header_is_an_error() -> None:
    with pytest.raises(IngestError, match="no CareLink header"):
        read_layout("just,some,words\r\n")
    with pytest.raises(IngestError, match="no CareLink header"):
        read_layout("")


def test_a_header_before_any_separator_is_a_pump_section() -> None:
    layout = read_layout(text(HEADER, "1,2026/03/02,10:00:00,,5,"))
    assert layout.sections[0].kind == "pump"


def test_short_separators_are_pump_sections() -> None:
    layout = read_layout(text("-------", HEADER, "1,2026/03/02,10:00:00,,5,"))
    assert layout.sections[0].kind == "pump"


def test_glucose_unit_from_header() -> None:
    assert glucose_unit(["Index", "Sensor Glucose (mmol/L)"]) is GlucoseUnit.MMOLL
    assert glucose_unit(["Sensor Glucose (mg/dL)"]) is GlucoseUnit.MGDL
    assert glucose_unit(["Sensor Glucose (mg / dl)"]) is GlucoseUnit.MGDL
    assert glucose_unit(["Index", "Date"]) is None
    with pytest.raises(IngestError, match="known unit"):
        glucose_unit(["Sensor Glucose (furlongs)"])


def test_decode_accepts_a_byte_order_mark_and_rejects_other_encodings() -> None:
    assert decode(b"\xef\xbb\xbfIndex") == "Index"
    with pytest.raises(IngestError, match="UTF-8"):
        decode(b"\xff\xfe\x00")


def test_looks_like_export() -> None:
    good = text(SEP_PUMP, HEADER).encode()
    assert looks_like_export(good)
    assert looks_like_export(good[:-3])  # cut mid-file
    assert not looks_like_export(b"")
    assert not looks_like_export(b"Index,Date,Time\r\n")  # no marker columns
    assert not looks_like_export(b"Index,Date,Time,Sensor Glucose (mmol/L)\x00\r\n")
    assert not looks_like_export(b"Index,Date,Time," + b"x" * 200_000)  # csv.Error
    assert not looks_like_export(b"hello world\r\n")
