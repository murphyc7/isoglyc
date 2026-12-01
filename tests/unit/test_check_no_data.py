from check_no_data import offending


def test_flags_csv_outside_synthetic() -> None:
    assert offending(["data/export.csv", "notes/cgm.csv"]) == ["data/export.csv", "notes/cgm.csv"]


def test_allows_synthetic_fixtures_and_code() -> None:
    paths = ["tests/fixtures/synthetic/day1.csv", "src/isoglyc/cli.py", "uv.lock"]
    assert offending(paths) == []


def test_flags_anything_under_data_dir() -> None:
    assert offending(["data/readme.txt"]) == ["data/readme.txt"]
