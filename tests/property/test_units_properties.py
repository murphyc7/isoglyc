import math

from hypothesis import given
from hypothesis import strategies as st

from isoglyc.core.units import mgdl_to_mmoll, mmoll_to_mgdl

glucose_mgdl = st.floats(min_value=1.0, max_value=1500.0, allow_nan=False)


@given(glucose_mgdl)
def test_round_trip_mgdl(value: float) -> None:
    assert math.isclose(mmoll_to_mgdl(mgdl_to_mmoll(value)), value, rel_tol=1e-12)


@given(glucose_mgdl, glucose_mgdl)
def test_conversion_is_monotonic(a: float, b: float) -> None:
    if a <= b:
        assert mgdl_to_mmoll(a) <= mgdl_to_mmoll(b)
