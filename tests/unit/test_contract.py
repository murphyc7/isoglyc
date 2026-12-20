from datetime import datetime, timedelta
from pathlib import Path

import pytest

from isoglyc.core.timestamps import Timestamp
from isoglyc.core.units import GlucoseUnit
from isoglyc.datamodel.capabilities import Capability
from isoglyc.datamodel.dataset import Dataset
from isoglyc.datamodel.sensors import SensorSession
from isoglyc.datamodel.tables import make_carbs_table, make_glucose_table
from isoglyc.ingest.protocol import (
    ImportIssue,
    ImportOptions,
    ImportResult,
    IssueSeverity,
    Sniff,
)
from isoglyc.testing.contract import (
    ContractCase,
    ContractViolation,
    check_identity,
    check_load,
    check_sniff,
    run_contract,
)

PRIVATE_NAME = "SENTINEL PATIENT"
OPTIONS = ImportOptions("Europe/London")


class Toy:
    """A small importer that recognises files starting with ``toy``. ``fault`` breaks one rule."""

    def __init__(self, fault: str = "") -> None:
        self.fault = fault
        self.name = "Bad-Name" if fault == "name" else "toy"
        self.capabilities = Capability.CGM
        self.loads = 0

    def sniff(self, source: Path) -> Sniff:
        data = source.read_bytes()
        if self.fault == "sniff_raises_on_own" and data.startswith(b"toy"):
            raise OSError("cannot read")
        if self.fault == "sniff_raises_on_junk" and not data:
            raise ValueError("empty")
        if self.fault == "weak_on_own":
            return Sniff(0.1)
        if self.fault == "greedy":
            return Sniff(0.9)
        return Sniff(0.9 if data.startswith(b"toy") else 0.0)

    def load(self, source: Path, options: ImportOptions) -> ImportResult:
        self.loads += 1
        if self.fault == "mutates":
            with source.open("ab") as handle:
                handle.write(b"!")
        t0 = Timestamp.from_local(datetime(2026, 6, 1, 12, 0), options.zone)
        value = 100.0 + (self.loads if self.fault == "table_varies" else 0)
        session_id = f"s{self.loads}" if self.fault == "manifest_varies" else "s1"
        session = SensorSession(
            session_id=session_id,
            manufacturer=PRIVATE_NAME if self.fault == "leaks" else "Toy Co",
            model="T-1",
            start=t0,
            end=Timestamp(t0.utc + timedelta(days=1), t0.offset_minutes),
            sampling_interval=timedelta(minutes=5),
            original_unit=GlucoseUnit.MMOLL,
        )
        capabilities = Capability.CGM
        carbs = None
        if self.fault == "undeclared":
            capabilities |= Capability.CARBS
            carbs = make_carbs_table([(t0, 10.0)])
        dataset = Dataset(
            dataset_id="fixed" if self.fault == "ignores_id" else (options.dataset_id or "x"),
            source="other" if self.fault == "wrong_source" else self.name,
            capabilities=capabilities,
            sessions=(session,),
            glucose=make_glucose_table([(t0, value)], session_id),
            carbs=carbs,
        )
        issues = {
            "bad_code": (ImportIssue(IssueSeverity.INFO, "Bad Code", "fine"),),
            "empty_message": (ImportIssue(IssueSeverity.INFO, "ok", "   "),),
            "leaky_issue": (ImportIssue(IssueSeverity.WARNING, "gap", f"seen {PRIVATE_NAME}"),),
        }.get(self.fault, (ImportIssue(IssueSeverity.INFO, "loaded", "read one reading"),))
        return ImportResult(dataset, issues)


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    path = tmp_path / "sample.toy"
    path.write_bytes(b"toy export")
    return path


def case(toy: Toy, sample: Path) -> ContractCase:
    return ContractCase(toy, sample, OPTIONS, private_strings=(PRIVATE_NAME,))


def test_a_well_behaved_importer_passes_every_check(sample: Path) -> None:
    result = run_contract(case(Toy(), sample))
    assert result.dataset.dataset_id == "contract-check"
    assert result.issues[0].code == "loaded"
    assert sample.read_bytes() == b"toy export"


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        ("name", "must be lowercase"),
        ("sniff_raises_on_own", "sniff raised on the valid sample"),
        ("weak_on_own", "below the detection threshold"),
        ("sniff_raises_on_junk", "sniff raised on a empty file"),
        ("greedy", "not an export"),
        ("mutates", "modified the source"),
        ("undeclared", "did not declare"),
        ("wrong_source", "expected the importer name"),
        ("ignores_id", "ignored ImportOptions.dataset_id"),
        ("manifest_varies", "different metadata"),
        ("table_varies", "different glucose table"),
        ("bad_code", "issue code"),
        ("empty_message", "empty message"),
        ("leaks", "personal text"),
        ("leaky_issue", "personal text"),
    ],
)
def test_each_broken_rule_is_reported(fault: str, message: str, sample: Path) -> None:
    with pytest.raises(ContractViolation, match=message):
        run_contract(case(Toy(fault), sample))


def test_the_checks_can_be_run_one_at_a_time(sample: Path) -> None:
    toy = Toy()
    check_identity(toy)
    check_sniff(case(toy, sample))
    assert check_load(case(toy, sample)).dataset.source == "toy"


def test_an_optional_table_present_in_both_loads_is_compared(sample: Path) -> None:
    class WithCarbs(Toy):
        def __init__(self) -> None:
            super().__init__()
            self.capabilities = Capability.CGM | Capability.CARBS

        def load(self, source: Path, options: ImportOptions) -> ImportResult:
            result = super().load(source, options)
            t0 = result.dataset.glucose["utc"].iloc[0]
            carbs = make_carbs_table([(Timestamp(t0.to_pydatetime(), 60), 20.0)])
            dataset = Dataset(
                dataset_id=result.dataset.dataset_id,
                source=result.dataset.source,
                capabilities=self.capabilities,
                sessions=result.dataset.sessions,
                glucose=result.dataset.glucose,
                carbs=carbs,
            )
            return ImportResult(dataset, result.issues)

    assert run_contract(case(WithCarbs(), sample)).dataset.carbs is not None


def test_violations_are_assertion_errors() -> None:
    assert issubclass(ContractViolation, AssertionError)
