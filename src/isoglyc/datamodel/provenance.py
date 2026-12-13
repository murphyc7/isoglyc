"""Where an insulin record came from (ADR-0002)."""

from enum import StrEnum


class Provenance(StrEnum):
    """Every insulin record carries one of these."""

    PUMP_AUTO = "pump_auto"
    PUMP_MANUAL = "pump_manual"
    PEN_SMART = "pen_smart"
    PEN_LOGGED = "pen_logged"
    INFERRED = "inferred"
