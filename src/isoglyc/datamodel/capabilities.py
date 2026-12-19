"""What a dataset contains (ADR-0002). Analyses declare which capabilities they need."""

from collections.abc import Iterable
from enum import Flag, auto

from isoglyc.core.errors import SchemaError


class Capability(Flag):
    """Capabilities are combined with ``|``. The tiers T0 to T3 are combinations of these."""

    NONE = 0
    CGM = auto()
    CARBS = auto()
    BOLUS_DOSES = auto()
    BASAL_INJECTIONS = auto()
    BASAL_SCHEDULE = auto()
    AUTO_INSULIN_DAILY = auto()
    PUMP_SETTINGS = auto()
    LOOP_STATE = auto()


def capability_names(capabilities: Capability) -> list[str]:
    """Names of the set capabilities in definition order, for stable manifests."""
    return [
        member.name
        for member in Capability
        if member is not Capability.NONE and member in capabilities and member.name is not None
    ]


def capabilities_from_names(names: Iterable[str]) -> Capability:
    """Inverse of ``capability_names``. Unknown names raise ``SchemaError``."""
    result = Capability.NONE
    for name in names:
        try:
            result |= Capability[name]
        except KeyError as exc:
            raise SchemaError(f"unknown capability: {name!r}") from exc
    return result
