from importlib.metadata import PackageNotFoundError

import pytest

import isoglyc
from isoglyc import __version__
from isoglyc.core.disclaimer import DISCLAIMER


def test_version_is_a_nonempty_string() -> None:
    assert isinstance(__version__, str)
    assert __version__


def test_version_falls_back_when_the_package_is_not_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def not_installed(name: str) -> str:
        raise PackageNotFoundError(name)

    monkeypatch.setattr(isoglyc, "version", not_installed)
    assert isoglyc._installed_version() == "0.0.0+unknown"


def test_disclaimer_states_scope() -> None:
    assert "not a medical device" in DISCLAIMER
    assert "dosing" in DISCLAIMER
