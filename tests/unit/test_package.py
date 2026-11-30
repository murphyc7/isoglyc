from isoglyc import __version__
from isoglyc.core.disclaimer import DISCLAIMER


def test_version_is_a_nonempty_string() -> None:
    assert isinstance(__version__, str)
    assert __version__


def test_disclaimer_states_scope() -> None:
    assert "not a medical device" in DISCLAIMER
    assert "dosing" in DISCLAIMER
