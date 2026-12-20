"""Every importer installed in this environment must pass the shared contract.

Each importer needs a sample factory in ``SAMPLES``: given a directory it returns the
contract case to run. The CareLink importer adds its entry when it is introduced.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from isoglyc.ingest.protocol import ImportOptions
from isoglyc.ingest.registry import importers
from isoglyc.testing.contract import ContractCase, run_contract

pytestmark = pytest.mark.contract


def _generic_csv(directory: Path) -> ContractCase:
    # Spans the autumn clock change, so the sample exercises the repeated hour too.
    start = datetime(2026, 10, 24, 23, 0, tzinfo=UTC)
    zone = ZoneInfo("Europe/London")
    lines = ["timestamp,glucose (mmol/L)"]
    for k in range(60):
        wall = (start + timedelta(minutes=5 * k)).astimezone(zone)
        lines.append(f"{wall:%Y-%m-%d %H:%M:%S},{5.0 + (k % 10) / 10:.1f}")
    path = directory / "sample.csv"
    path.write_text("\n".join(lines) + "\n")
    return ContractCase(importers.get("generic_csv"), path, ImportOptions("Europe/London"))


SAMPLES: dict[str, Callable[[Path], ContractCase]] = {"generic_csv": _generic_csv}


def test_every_registered_importer_has_a_sample() -> None:
    assert sorted(set(importers.names()) - set(SAMPLES)) == []


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_registered_importer_passes_the_contract(name: str, tmp_path: Path) -> None:
    run_contract(SAMPLES[name](tmp_path))
