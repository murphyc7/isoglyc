import pytest

from isoglyc.core.units import GlucoseUnit, convert_glucose, mgdl_to_mmoll, mmoll_to_mgdl


def test_known_values() -> None:
    assert mgdl_to_mmoll(180.156) == pytest.approx(10.0, rel=1e-6)
    assert mmoll_to_mgdl(5.5) == pytest.approx(99.09, abs=0.01)


def test_same_unit_is_identity() -> None:
    assert convert_glucose(7.2, GlucoseUnit.MMOLL, GlucoseUnit.MMOLL) == 7.2


def test_convert_glucose_both_directions() -> None:
    assert convert_glucose(100.0, GlucoseUnit.MGDL, GlucoseUnit.MMOLL) == mgdl_to_mmoll(100.0)
    assert convert_glucose(5.0, GlucoseUnit.MMOLL, GlucoseUnit.MGDL) == mmoll_to_mgdl(5.0)
