import csv
import io
import itertools
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from isoglyc.testing.synthetic.carelink import (
    COLUMNS,
    PRIVATE_STRINGS,
    SOURCE_AUTO,
    SOURCE_CORRECTION,
    SOURCE_MEAL,
    SOURCE_WIZARD,
    CareLinkSpec,
    SyntheticExport,
    generate,
    main,
)

Row = dict[str, str]


@dataclass
class Parsed:
    preamble: list[list[str]]
    separators: list[list[str]]
    headers: list[list[str]]
    blocks: list[list[Row]]


def parse(export: SyntheticExport) -> Parsed:
    """Read the file the way an outsider would, knowing only its layout."""
    text = export.content.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text, newline="")))
    parsed = Parsed(rows[:3], [], [], [])
    header: list[str] = []
    for row in rows[3:]:
        if row[0] == "-------":
            parsed.separators.append(row)
            parsed.blocks.append([])
            header = []
        elif not header:
            header = row
            parsed.headers.append(row)
        else:
            parsed.blocks[-1].append(dict(zip(header, row, strict=True)))
    return parsed


def when(row: Row) -> datetime:
    return datetime.strptime(f"{row['Date']} {row['Time']}", "%Y/%m/%d %H:%M:%S").replace(
        tzinfo=UTC
    )


def glucose_rows(parsed: Parsed) -> list[Row]:
    return [r for r in parsed.blocks[2] if r["Sensor Glucose (mmol/L)"]]


@pytest.fixture(scope="module")
def plain() -> SyntheticExport:
    return generate(CareLinkSpec(days=5, cancellations=2))


@pytest.fixture(scope="module")
def faulty() -> SyntheticExport:
    return generate(CareLinkSpec(days=3, set_back_minutes=59, set_back_after_days=1.5))


# ----------------------------------------------------------------------------- layout


def test_file_layout(plain: SyntheticExport) -> None:
    raw = plain.content
    assert raw.startswith(b"\xef\xbb\xbf")
    assert raw.count(b"\r\n") == raw.count(b"\n")
    parsed = parse(plain)
    assert parsed.preamble[0] == ["Patient", "SENTINEL PATIENT"]
    assert [s[2] for s in parsed.separators] == ["Pump", "Pump", "Sensor"]
    assert [len(s) for s in parsed.separators] == [5, 5, 5]
    assert parsed.separators[1][4] == "Aggregated Auto Insulin Data "
    assert parsed.headers == [list(COLUMNS)] * 3
    assert len(COLUMNS) == 54
    assert len(set(COLUMNS)) == 54
    assert COLUMNS[:5] == ("Index", "Date", "Time", "New Device Time", "BG Source")


def test_index_counts_rows_in_file_order(plain: SyntheticExport) -> None:
    parsed = parse(plain)
    indexes = [int(r["Index"]) for block in parsed.blocks for r in block]
    assert indexes == list(range(len(indexes)))


def test_every_block_is_written_newest_first(plain: SyntheticExport) -> None:
    for block in parse(plain).blocks:
        times = [when(r) for r in block]
        assert times == sorted(times, reverse=True)


def test_planted_private_text_is_in_the_file(plain: SyntheticExport) -> None:
    text = plain.content.decode("utf-8-sig")
    assert all(secret in text for secret in PRIVATE_STRINGS)
    assert plain.truth.private_strings == PRIVATE_STRINGS


# ---------------------------------------------------------------------------- glucose


def test_glucose_is_on_a_five_minute_grid_and_a_tenth_grid(plain: SyntheticExport) -> None:
    rows = glucose_rows(parse(plain))
    values = [r["Sensor Glucose (mmol/L)"] for r in rows]
    assert all(re.fullmatch(r"\d+\.\d0", v) for v in values)
    assert all(2.2 <= float(v) <= 22.2 for v in values)
    times = sorted(when(r) for r in rows)
    gaps = [(b - a).total_seconds() / 60 for a, b in itertools.pairwise(times)]
    assert all(g % 5 == 0 for g in gaps)
    assert sum(g == 5 for g in gaps) / len(gaps) > 0.9
    assert len(set(times)) == len(times)


def test_exception_and_marker_rows_carry_no_glucose(plain: SyntheticExport) -> None:
    block = parse(plain).blocks[2]
    exceptions = [r for r in block if r["Sensor Exception"]]
    markers = [r for r in block if r["Event Marker"]]
    assert exceptions
    assert len(markers) == 2 * 5
    assert all(not r["Sensor Glucose (mmol/L)"] for r in exceptions + markers)
    assert len(glucose_rows(parse(plain))) == len(plain.truth.glucose)


def test_truth_matches_the_rows_through_the_pump_clock(plain: SyntheticExport) -> None:
    emitted = {(when(r), r["Sensor Glucose (mmol/L)"]) for r in glucose_rows(parse(plain))}
    expected = {
        (plain.truth.clock.local(utc).replace(tzinfo=UTC), f"{value:.2f}")
        for utc, value in plain.truth.glucose
    }
    assert emitted == expected


# ----------------------------------------------------------------------------- boluses


def _bolus_rows(parsed: Parsed) -> list[Row]:
    return [r for r in parsed.blocks[0] if r["Bolus Number"]]


def test_each_bolus_has_a_completion_row_before_its_request_row(plain: SyntheticExport) -> None:
    parsed = parse(plain)
    requests = [
        r
        for r in _bolus_rows(parsed)
        if r["Bolus Volume Selected (U)"] and not r["Bolus Volume Delivered (U)"]
    ]
    completions = [r for r in _bolus_rows(parsed) if r["Bolus Volume Delivered (U)"]]
    assert len(requests) == len(completions) == len(plain.truth.boluses)
    position = {id(r): i for i, r in enumerate(parsed.blocks[0])}
    for request in requests:
        number = request["Bolus Number"]
        later = [c for c in completions if c["Bolus Number"] == number and when(c) >= when(request)]
        nearest = min(later, key=lambda c: when(c) - when(request))
        assert position[id(nearest)] < position[id(request)]  # newest first, so it comes earlier


def test_bolus_numbers_are_reused_but_only_much_later(plain: SyntheticExport) -> None:
    requests = [
        (r["Bolus Number"], when(r))
        for r in _bolus_rows(parse(plain))
        if r["Bolus Volume Selected (U)"] and not r["Bolus Volume Delivered (U)"]
    ]
    by_number: dict[str, list[datetime]] = {}
    for number, moment in requests:
        by_number.setdefault(number, []).append(moment)
    gaps = [
        b - a
        for times in by_number.values()
        for a, b in zip(sorted(times), sorted(times)[1:], strict=False)
    ]
    assert gaps
    assert min(gaps) > timedelta(hours=24)


def test_wizard_rows_share_the_request_timestamp_of_meal_boluses(plain: SyntheticExport) -> None:
    parsed = parse(plain)
    wizard = [r for r in parsed.blocks[0] if r["BWZ Carb Input (grams)"]]
    requests = {
        when(r)
        for r in _bolus_rows(parsed)
        if r["Bolus Volume Selected (U)"] and not r["Bolus Volume Delivered (U)"]
    }
    meals = [b for b in plain.truth.boluses if b.carbs_g is not None]
    assert len(wizard) == len(meals) == 3 * 5
    assert all(not r["Bolus Number"] for r in wizard)
    assert all(when(r) in requests for r in wizard)


def test_cancelled_boluses_leave_a_lone_row_and_a_partial_delivery(plain: SyntheticExport) -> None:
    parsed = parse(plain)
    lone = [r for r in parsed.blocks[0] if r["Bolus Cancellation Reason"]]
    cancelled = [b for b in plain.truth.boluses if b.cancelled]
    assert len(lone) == len(cancelled) == 2
    assert all(r["Bolus Number"] and not r["Bolus Volume Selected (U)"] for r in lone)
    assert all(b.units_delivered < b.units_requested for b in cancelled)
    assert all(
        b.units_delivered == b.units_requested for b in plain.truth.boluses if not b.cancelled
    )


# ----------------------------------------------------------- basal, daily, other rows


def test_basal_rows_are_a_schedule_with_no_delivery_fields(plain: SyntheticExport) -> None:
    rows = [r for r in parse(plain).blocks[0] if r["Basal Rate (U/h)"]]
    assert len(rows) >= 4 * 5
    assert {when(r).hour for r in rows} == {0, 6, 12, 20}
    assert all(not r["Bolus Number"] and not r["Bolus Volume Delivered (U)"] for r in rows)


def test_one_automatic_insulin_row_per_date(plain: SyntheticExport) -> None:
    rows = parse(plain).blocks[1]
    dates = [r["Date"] for r in rows]
    assert len(dates) == len(set(dates)) == len(plain.truth.daily_auto)
    assert {r["Bolus Source"] for r in rows} == {"CLOSED_LOOP_AUTO_INSULIN"}
    assert all(
        float(r["Bolus Volume Delivered (U)"]) <= float(r["Bolus Volume Selected (U)"])
        for r in rows
    )
    assert [d.replace("/", "-") for d in dates][::-1] == [d for d, _ in plain.truth.daily_auto]


def test_there_are_alert_rows_for_importers_to_skip(plain: SyntheticExport) -> None:
    assert sum(1 for r in parse(plain).blocks[0] if r["Alert"]) == 5


def test_bolus_source_labels_are_the_vendor_strings_seen_in_real_exports() -> None:
    assert SOURCE_WIZARD == "BOLUS_WIZARD"
    assert SOURCE_CORRECTION == "CLOSED_LOOP_BG_CORRECTION"
    assert SOURCE_MEAL == "CLOSED_LOOP_BG_CORRECTION_AND_FOOD_BOLUS"
    assert SOURCE_AUTO == "CLOSED_LOOP_AUTO_INSULIN"


# ---------------------------------------------------------------------- clock changes


def test_no_new_device_time_without_a_clock_fault(plain: SyntheticExport) -> None:
    assert not any(r["New Device Time"] for r in parse(plain).blocks[0])


def test_a_set_back_clock_interleaves_two_glucose_streams(faulty: SyntheticExport) -> None:
    parsed = parse(faulty)
    assert sum(1 for r in parsed.blocks[0] if r["New Device Time"]) == 1
    rows = glucose_rows(parsed)
    times = [when(r) for r in rows]
    assert len(set(times)) == len(times)  # no duplicates, as in the real export
    ordered = sorted(times)
    gaps = [int((b - a).total_seconds() // 60) for a, b in itertools.pairwise(ordered)]
    assert gaps.count(1) >= 10
    assert gaps.count(4) >= 10
    # In file order (newest first) the pump time falls steadily except at the one set-back.
    rises = sum(1 for a, b in itertools.pairwise(times) if b > a)
    assert rises == 1


def test_a_dst_following_pump_skips_an_hour_in_spring() -> None:
    export = generate(
        CareLinkSpec(start=datetime(2026, 3, 28, tzinfo=UTC), days=3, pump_follows_dst=True)
    )
    hours = {when(r).hour for r in glucose_rows(parse(export)) if when(r).day == 29}
    assert 1 not in hours
    assert {0, 2} <= hours


def test_a_dst_following_pump_repeats_an_hour_in_autumn() -> None:
    export = generate(
        CareLinkSpec(start=datetime(2026, 10, 24, tzinfo=UTC), days=3, pump_follows_dst=True)
    )
    times = [when(r) for r in glucose_rows(parse(export))]
    assert len(times) - len(set(times)) >= 10  # the repeated hour appears as duplicate stamps


# ------------------------------------------------------------------------ determinism


def test_the_same_spec_gives_the_same_bytes() -> None:
    assert generate(CareLinkSpec(seed=7)).content == generate(CareLinkSpec(seed=7)).content
    assert generate(CareLinkSpec(seed=7)).content != generate(CareLinkSpec(seed=8)).content


@pytest.mark.parametrize(
    "bad",
    [
        {"days": 0},
        {"bolus_number_modulus": 1},
        {"cancellations": -1},
        {"start": datetime(2026, 1, 1)},
    ],
)
def test_bad_specs_are_rejected(bad: dict[str, object]) -> None:
    with pytest.raises(ValueError, match=r"out of range|UTC"):
        CareLinkSpec(**bad)  # type: ignore[arg-type]


def test_command_line_writes_a_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = tmp_path / "synthetic.csv"
    assert main([str(target), "--days", "1", "--seed", "3", "--set-back-minutes", "59"]) == 0
    assert (
        target.read_bytes() == generate(CareLinkSpec(seed=3, days=1, set_back_minutes=59)).content
    )
    assert str(target) in capsys.readouterr().out


def test_the_set_back_row_shows_the_old_clock_and_the_new_one(faulty: SyntheticExport) -> None:
    rows = [r for r in parse(faulty).blocks[0] if r["New Device Time"]]
    assert len(rows) == 1
    new = datetime.strptime(rows[0]["New Device Time"], "%Y/%m/%d %H:%M:%S").replace(tzinfo=UTC)
    assert (new - when(rows[0])).total_seconds() == -59 * 60
