"""Glucose unit conversion.

Canonical internal unit is mg/dL. Original units are preserved separately on records
(see ADR-0002), so conversion here is only for computation and display.
"""

from enum import StrEnum

# Molar mass of glucose is 180.156 g/mol, so 1 mmol/L = 18.0156 mg/dL.
MGDL_PER_MMOLL: float = 18.0156


class GlucoseUnit(StrEnum):
    """Supported glucose display units."""

    MGDL = "mg/dL"
    MMOLL = "mmol/L"


def mgdl_to_mmoll(value_mgdl: float) -> float:
    """Convert a glucose concentration from mg/dL to mmol/L."""
    return value_mgdl / MGDL_PER_MMOLL


def mmoll_to_mgdl(value_mmoll: float) -> float:
    """Convert a glucose concentration from mmol/L to mg/dL."""
    return value_mmoll * MGDL_PER_MMOLL


def convert_glucose(value: float, source: GlucoseUnit, target: GlucoseUnit) -> float:
    """Convert a glucose concentration between supported units."""
    if source is target:
        return value
    if source is GlucoseUnit.MGDL:
        return mgdl_to_mmoll(value)
    return mmoll_to_mgdl(value)
