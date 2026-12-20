"""Every importer installed in this environment must pass the shared contract.

Each importer needs a sample factory in ``SAMPLES``: given a directory it returns the
contract case to run. The CareLink importer adds its entry when it is introduced.
"""

from collections.abc import Callable
from pathlib import Path

import pytest

from isoglyc.ingest.registry import importers
from isoglyc.testing.contract import ContractCase, run_contract

pytestmark = pytest.mark.contract

SAMPLES: dict[str, Callable[[Path], ContractCase]] = {}


def test_every_registered_importer_has_a_sample() -> None:
    assert sorted(set(importers.names()) - set(SAMPLES)) == []


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_registered_importer_passes_the_contract(name: str, tmp_path: Path) -> None:
    run_contract(SAMPLES[name](tmp_path))
