from datetime import datetime, timedelta
from pathlib import Path

import pytest

from isoglyc.core.errors import (
    AmbiguousSourceError,
    IngestError,
    PluginError,
    UnknownPluginError,
    UnsupportedSourceError,
)
from isoglyc.core.timestamps import Timestamp
from isoglyc.core.units import GlucoseUnit
from isoglyc.datamodel.capabilities import Capability
from isoglyc.datamodel.dataset import Dataset
from isoglyc.datamodel.sensors import SensorSession
from isoglyc.datamodel.tables import make_carbs_table, make_glucose_table
from isoglyc.ingest.protocol import (
    Importer,
    ImportIssue,
    ImportOptions,
    ImportResult,
    IssueSeverity,
    Sniff,
)
from isoglyc.ingest.registry import detect, importers, load, new_registry
from isoglyc.plugins.registry import Registry

OPTIONS = ImportOptions(timezone="Europe/London")


class FakeImporter:
    """A tiny importer. ``extra`` adds a capability it never declared, to test the guard."""

    def __init__(
        self,
        name: str,
        confidence: float,
        *,
        declared: Capability = Capability.CGM,
        extra: bool = False,
    ) -> None:
        self.name = name
        self.capabilities = declared
        self._confidence = confidence
        self._extra = extra

    def sniff(self, source: Path) -> Sniff:
        return Sniff(self._confidence, f"{self.name} sniffed {source.name}")

    def load(self, source: Path, options: ImportOptions) -> ImportResult:
        t0 = Timestamp.from_local(datetime(2026, 6, 1, 12, 0), options.zone)
        session = SensorSession(
            session_id="s1",
            manufacturer="Fake",
            model="F-1",
            start=t0,
            end=Timestamp(t0.utc + timedelta(days=1), t0.offset_minutes),
            sampling_interval=timedelta(minutes=5),
            original_unit=GlucoseUnit.MMOLL,
        )
        caps = self.capabilities
        carbs = None
        if self._extra:
            caps |= Capability.CARBS
            carbs = make_carbs_table([(t0, 10.0)])
        dataset = Dataset(
            dataset_id=options.dataset_id or "d1",
            source=self.name,
            capabilities=caps,
            sessions=(session,),
            glucose=make_glucose_table([(t0, 100.0)], "s1"),
            carbs=carbs,
        )
        return ImportResult(dataset, (ImportIssue(IssueSeverity.INFO, "fake", "loaded"),))


def _registry(*fakes: FakeImporter) -> Registry[Importer]:
    reg = new_registry(discover=False)
    for fake in fakes:
        reg.register(fake.name, lambda fake=fake: fake)  # type: ignore[misc]
    return reg


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "export.csv"
    path.write_text("not real data\n")
    return path


# ------------------------------------------------------------------------- value types


def test_sniff_confidence_must_be_a_probability() -> None:
    assert Sniff(0.0).reason == ""
    assert Sniff(1.0).confidence == 1.0
    for bad in (-0.1, 1.1):
        with pytest.raises(IngestError, match="within 0 and 1"):
            Sniff(bad)


def test_settings_are_copied_and_read_only() -> None:
    raw = {"unit": "mg/dL"}
    options = ImportOptions("UTC", settings=raw)
    raw["unit"] = "changed"
    assert options.settings["unit"] == "mg/dL"
    assert ImportOptions("UTC").settings == {}
    with pytest.raises(TypeError):
        options.settings["unit"] = "x"  # type: ignore[index]


def test_options_validate_the_time_zone() -> None:
    assert OPTIONS.zone.key == "Europe/London"
    assert ImportOptions("UTC", dataset_id="x").dataset_id == "x"
    for bad in ("Nowhere/Land", "../etc/passwd", ""):
        with pytest.raises(IngestError, match="unknown time zone"):
            ImportOptions(bad)


def test_the_protocol_is_checked_structurally() -> None:
    assert isinstance(FakeImporter("a", 0.5), Importer)
    assert not isinstance(object(), Importer)


# ---------------------------------------------------------------------------- detection


def test_detect_picks_the_best_match(source: Path) -> None:
    reg = _registry(FakeImporter("generic", 0.6), FakeImporter("vendor", 0.95))
    assert detect(source, registry=reg).name == "vendor"


def test_detect_rejects_weak_matches(source: Path) -> None:
    with pytest.raises(UnsupportedSourceError, match="no importer"):
        detect(source, registry=_registry(FakeImporter("weak", 0.4)))
    with pytest.raises(UnsupportedSourceError):
        detect(source, registry=new_registry(discover=False))


def test_detect_threshold_and_margin_are_adjustable(source: Path) -> None:
    reg = _registry(FakeImporter("weak", 0.4))
    assert detect(source, registry=reg, threshold=0.3).name == "weak"
    close = _registry(FakeImporter("a", 0.9), FakeImporter("b", 0.85))
    with pytest.raises(AmbiguousSourceError, match="a, b"):
        detect(source, registry=close)
    assert detect(source, registry=close, margin=0.01).name == "a"


def test_detect_reports_only_the_close_importers_as_ambiguous(source: Path) -> None:
    reg = _registry(FakeImporter("a", 0.9), FakeImporter("b", 0.9), FakeImporter("c", 0.5))
    with pytest.raises(AmbiguousSourceError) as info:
        detect(source, registry=reg)
    assert str(info.value).endswith("equally: a, b")


def test_detect_skips_importers_that_fail_to_load(source: Path) -> None:
    reg = _registry(FakeImporter("good", 0.9))
    reg.register("broken", lambda: object())
    assert detect(source, registry=reg).name == "good"
    assert "broken" in reg.problems()


def test_missing_sources_are_rejected_before_any_sniffing(tmp_path: Path) -> None:
    for call in (
        lambda: detect(tmp_path / "nope.csv", registry=new_registry(discover=False)),
        lambda: load(tmp_path, OPTIONS, registry=new_registry(discover=False)),
    ):
        with pytest.raises(IngestError, match="not a readable file"):
            call()


# -------------------------------------------------------------------------------- load


def test_load_detects_the_importer_when_none_is_named(source: Path) -> None:
    result = load(source, OPTIONS, registry=_registry(FakeImporter("vendor", 0.9)))
    assert result.dataset.source == "vendor"
    assert result.issues[0].code == "fake"


def test_load_uses_the_named_importer_whatever_it_sniffs(source: Path) -> None:
    reg = _registry(FakeImporter("vendor", 0.9), FakeImporter("other", 0.0))
    assert load(source, OPTIONS, importer="other", registry=reg).dataset.source == "other"
    with pytest.raises(UnknownPluginError, match="available: other, vendor"):
        load(source, OPTIONS, importer="missing", registry=reg)


def test_options_reach_the_importer(source: Path) -> None:
    reg = _registry(FakeImporter("vendor", 0.9))
    result = load(source, ImportOptions("Europe/London", dataset_id="mine"), registry=reg)
    assert result.dataset.dataset_id == "mine"


def test_load_rejects_undeclared_capabilities(source: Path) -> None:
    reg = _registry(FakeImporter("liar", 0.9, extra=True))
    with pytest.raises(IngestError, match=r"did not declare: \['CARBS'\]"):
        load(source, OPTIONS, registry=reg)
    honest = _registry(
        FakeImporter("honest", 0.9, declared=Capability.CGM | Capability.CARBS, extra=True)
    )
    assert load(source, OPTIONS, registry=honest).dataset.carbs is not None


def test_importer_name_must_match_its_registration(source: Path) -> None:
    reg = new_registry(discover=False)
    reg.register("alias", lambda: FakeImporter("real", 0.9))
    with pytest.raises(PluginError, match="calls itself 'real'"):
        reg.get("alias")


def test_the_global_registry_only_lists_importers_this_package_installs() -> None:
    assert importers.group == "isoglyc.importers"
    assert set(importers.names()) <= {"generic_csv", "carelink"}  # whatever this package installs
