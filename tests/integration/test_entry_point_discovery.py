"""Discovery through the real ``importlib.metadata`` machinery, with a fake installed package."""

import sys
import textwrap
from pathlib import Path

import pytest

from isoglyc.ingest.protocol import Sniff
from isoglyc.ingest.registry import IMPORTER_GROUP, new_registry


def _install_fake_package(root: Path) -> None:
    (root / "fake_vendor_importer.py").write_text(
        textwrap.dedent(
            """
            from isoglyc.datamodel.capabilities import Capability
            from isoglyc.ingest.protocol import Sniff


            class FakeVendor:
                name = "fake_vendor"
                capabilities = Capability.CGM

                def sniff(self, source):
                    return Sniff(0.9, "entry point")

                def load(self, source, options):
                    raise NotImplementedError
            """
        )
    )
    info = root / "fake_vendor-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: fake-vendor\nVersion: 1.0\n")
    (info / "entry_points.txt").write_text(
        f"[{IMPORTER_GROUP}]\nfake_vendor = fake_vendor_importer:FakeVendor\n"
    )


def test_an_installed_package_is_discovered_and_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_package(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    registry = new_registry()

    assert registry.names() == ["fake_vendor"]
    assert "fake_vendor_importer" not in sys.modules  # listing imports nothing
    importer = registry.get("fake_vendor")
    assert importer.sniff(tmp_path / "x.csv") == Sniff(0.9, "entry point")
    assert importer.capabilities.name == "CGM"
    monkeypatch.delitem(sys.modules, "fake_vendor_importer")
