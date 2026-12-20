"""The contract every importer must satisfy (ADR-0003).

These are plain functions, so third-party importers can call them from any test framework::

    from isoglyc.testing.contract import ContractCase, run_contract

    def test_my_importer(tmp_path):
        run_contract(ContractCase(MyImporter(), sample_path, ImportOptions("Europe/London")))

A failed check raises ``ContractViolation``, which is an ``AssertionError``, so pytest reports
it as an ordinary failure with the message.
"""

import hashlib
import json
import re
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

from isoglyc.datamodel.capabilities import Capability
from isoglyc.datamodel.dataset import Dataset
from isoglyc.ingest.protocol import Importer, ImportIssue, ImportOptions, ImportResult
from isoglyc.ingest.registry import DEFAULT_THRESHOLD

_NAME = re.compile(r"[a-z][a-z0-9_]*")
_CODE = re.compile(r"[a-z][a-z0-9_]*")
_TABLES = ("glucose", "boluses", "carbs", "basal_schedule", "auto_insulin_daily")
_DATASET_ID = "contract-check"


class ContractViolation(AssertionError):  # noqa: N818 - reads better as a test failure
    """An importer broke a rule every importer must follow."""


@dataclass(frozen=True, slots=True)
class ContractCase:
    """An importer, a sample it must accept and what must never leak from that sample."""

    importer: Importer
    #: A valid source this importer can read.
    source: Path
    options: ImportOptions
    #: Text in the sample that is personal. It must not appear in any output metadata.
    private_strings: tuple[str, ...] = ()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ContractViolation(message)


def check_identity(importer: Importer) -> None:
    """The name is a safe identifier and the capabilities are a ``Capability``."""
    _require(isinstance(importer.name, str), "name must be a string")
    _require(
        _NAME.fullmatch(importer.name) is not None,
        f"name {importer.name!r} must be lowercase letters, digits and underscores, "
        "starting with a letter",
    )
    _require(isinstance(importer.capabilities, Capability), "capabilities must be a Capability")


def check_sniff(case: ContractCase) -> None:
    """The importer recognises its own sample and ignores files that are not its format."""
    importer = case.importer
    try:
        own = importer.sniff(case.source).confidence
    except Exception as exc:
        raise ContractViolation(f"sniff raised on the valid sample: {exc!r}") from exc
    _require(
        own >= DEFAULT_THRESHOLD,
        f"sniff gave {own} on the valid sample, below the detection threshold {DEFAULT_THRESHOLD}",
    )
    with tempfile.TemporaryDirectory() as directory:
        junk = {
            "empty": b"",
            "binary": bytes(range(256)) * 4,
            "prose": b"This is not an export. It is a sentence about nothing in particular.\n",
        }
        for label, content in junk.items():
            path = Path(directory) / f"{label}.dat"
            path.write_bytes(content)
            try:
                confidence = importer.sniff(path).confidence
            except Exception as exc:
                raise ContractViolation(f"sniff raised on a {label} file: {exc!r}") from exc
            _require(
                confidence < DEFAULT_THRESHOLD,
                f"sniff gave {confidence} on a {label} file that is not an export",
            )


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _check_issues(issues: tuple[ImportIssue, ...]) -> None:
    for issue in issues:
        _require(
            _CODE.fullmatch(issue.code) is not None,
            f"issue code {issue.code!r} must be lowercase letters, digits and underscores",
        )
        _require(bool(issue.message.strip()), f"issue {issue.code!r} has an empty message")


def _check_dataset(case: ContractCase, dataset: Dataset) -> None:
    importer = case.importer
    extra = dataset.capabilities & ~importer.capabilities
    _require(not extra, f"dataset uses capabilities the importer did not declare: {extra}")
    _require(
        dataset.source == importer.name,
        f"dataset.source is {dataset.source!r}, expected the importer name {importer.name!r}",
    )
    _require(
        dataset.dataset_id == _DATASET_ID,
        "the importer ignored ImportOptions.dataset_id",
    )
    manifest = json.loads(json.dumps(dataset.manifest()))
    rebuilt = Dataset.from_manifest(manifest, **{name: getattr(dataset, name) for name in _TABLES})
    _require(
        rebuilt.manifest() == dataset.manifest(), "manifest does not survive a JSON round trip"
    )


def _check_same(first: Dataset, second: Dataset) -> None:
    _require(
        first.manifest() == second.manifest(),
        "loading the same source twice gave different metadata",
    )
    for name in _TABLES:
        a, b = getattr(first, name), getattr(second, name)
        same = (a is None and b is None) or (a is not None and b is not None and a.equals(b))
        _require(same, f"loading the same source twice gave a different {name} table")


def _check_no_leak(case: ContractCase, result: ImportResult) -> None:
    text = json.dumps(result.dataset.manifest()) + " ".join(i.message for i in result.issues)
    text += " ".join(i.code for i in result.issues)
    lowered = text.lower()
    for secret in case.private_strings:
        _require(
            secret.lower() not in lowered,
            "personal text from the source appears in the dataset metadata or issues",
        )


def check_load(case: ContractCase) -> ImportResult:
    """Loading is valid, repeatable, honest about capabilities, and leaves the source alone."""
    options = replace(case.options, dataset_id=_DATASET_ID)
    before = _digest(case.source)
    first = case.importer.load(case.source, options)
    second = case.importer.load(case.source, options)
    _require(_digest(case.source) == before, "the importer modified the source file")
    _check_dataset(case, first.dataset)
    _check_issues(first.issues)
    _check_same(first.dataset, second.dataset)
    _check_no_leak(case, first)
    return first


def run_contract(case: ContractCase) -> ImportResult:
    """Run every check. Returns the first load result so callers can assert more about it."""
    check_identity(case.importer)
    before = _digest(case.source)
    check_sniff(case)
    result = check_load(case)
    _require(_digest(case.source) == before, "the importer modified the source file")
    return result
