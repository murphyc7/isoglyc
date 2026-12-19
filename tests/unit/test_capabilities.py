import pytest

from isoglyc.core.errors import SchemaError
from isoglyc.datamodel.capabilities import Capability, capabilities_from_names, capability_names


def test_names_follow_definition_order_and_skip_none() -> None:
    caps = Capability.LOOP_STATE | Capability.CGM | Capability.CARBS
    assert capability_names(caps) == ["CGM", "CARBS", "LOOP_STATE"]
    assert capability_names(Capability.NONE) == []


def test_names_round_trip() -> None:
    caps = (
        Capability.CGM
        | Capability.BOLUS_DOSES
        | Capability.BASAL_SCHEDULE
        | Capability.AUTO_INSULIN_DAILY
    )
    assert capabilities_from_names(capability_names(caps)) is caps


def test_unknown_name_is_rejected() -> None:
    with pytest.raises(SchemaError, match="unknown capability"):
        capabilities_from_names(["CGM", "TELEPORTATION"])


def test_basal_delivery_was_replaced_by_schedule_and_daily_totals() -> None:
    """ADR-0006: CareLink gives a programmed schedule and daily totals, not delivered basal."""
    with pytest.raises(SchemaError, match="unknown capability"):
        capabilities_from_names(["BASAL_DELIVERY"])
    assert {"BASAL_SCHEDULE", "AUTO_INSULIN_DAILY"} <= {c.name for c in Capability if c.name}
