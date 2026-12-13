"""Shared fixtures and Hypothesis profiles."""

import os
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import HealthCheck, settings

from isoglyc.core.timestamps import Timestamp
from isoglyc.core.units import GlucoseUnit
from isoglyc.datamodel.sensors import SensorSession

settings.register_profile("dev", max_examples=100)
settings.register_profile(
    "ci", max_examples=300, derandomize=True, suppress_health_check=[HealthCheck.too_slow]
)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))


@pytest.fixture
def t0() -> Timestamp:
    """A fixed reference instant: 2026-06-01 12:00 UTC, recorded under UTC+01:00."""
    return Timestamp(datetime(2026, 6, 1, 12, 0, tzinfo=UTC), offset_minutes=60)


@pytest.fixture
def session(t0: Timestamp) -> SensorSession:
    """A closed 7-day session with 5-minute sampling."""
    return SensorSession(
        session_id="s1",
        manufacturer="TestCo",
        model="T-1",
        start=t0,
        end=Timestamp(t0.utc + timedelta(days=7), offset_minutes=60),
        sampling_interval=timedelta(minutes=5),
        original_unit=GlucoseUnit.MMOLL,
    )
