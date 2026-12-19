"""The canonical Dataset (ADR-0002, ADR-0006): real exports and simulator output share this shape.

A Dataset is immutable metadata plus validated tables. Persisting the tables (Parquet) is a
later change, so ``manifest``/``from_manifest`` carry only the metadata and check row counts.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Self

import pandas as pd

from isoglyc.core.errors import SchemaError
from isoglyc.datamodel.capabilities import (
    Capability,
    capabilities_from_names,
    capability_names,
)
from isoglyc.datamodel.sensors import SensorSession
from isoglyc.datamodel.tables import (
    validate_auto_insulin_daily,
    validate_basal_schedule,
    validate_boluses,
    validate_carbs,
    validate_glucose,
)

SCHEMA_VERSION = 2


@dataclass(frozen=True, slots=True)
class _OptionalTable:
    """An optional table, the capability that declares it and the check that validates it."""

    field: str
    capability: Capability
    validate: Callable[[pd.DataFrame], None]


_OPTIONAL_TABLES = (
    _OptionalTable("boluses", Capability.BOLUS_DOSES, validate_boluses),
    _OptionalTable("carbs", Capability.CARBS, validate_carbs),
    _OptionalTable("basal_schedule", Capability.BASAL_SCHEDULE, validate_basal_schedule),
    _OptionalTable(
        "auto_insulin_daily", Capability.AUTO_INSULIN_DAILY, validate_auto_insulin_daily
    ),
)
# BASAL_INJECTIONS, PUMP_SETTINGS and LOOP_STATE have no table yet. They arrive with the
# importers that need them.
_SUPPORTED = (
    Capability.CGM
    | Capability.BOLUS_DOSES
    | Capability.CARBS
    | Capability.BASAL_SCHEDULE
    | Capability.AUTO_INSULIN_DAILY
)


@dataclass(frozen=True, slots=True, eq=False)
class Dataset:
    """Validated on construction. Equality is by identity because tables are DataFrames."""

    dataset_id: str
    source: str
    capabilities: Capability
    sessions: tuple[SensorSession, ...]
    glucose: pd.DataFrame
    boluses: pd.DataFrame | None = None
    carbs: pd.DataFrame | None = None
    basal_schedule: pd.DataFrame | None = None
    auto_insulin_daily: pd.DataFrame | None = None

    def __post_init__(self) -> None:
        if not self.dataset_id or not self.source:
            raise SchemaError("dataset_id and source must not be empty")
        unsupported = self.capabilities & ~_SUPPORTED
        if unsupported:
            raise SchemaError(f"capabilities not yet supported: {capability_names(unsupported)}")
        self._check_sessions_and_glucose()
        for table in _OPTIONAL_TABLES:
            self._check_optional(table)

    def _check_sessions_and_glucose(self) -> None:
        ids = [s.session_id for s in self.sessions]
        if len(set(ids)) != len(ids):
            raise SchemaError("session ids must be unique")
        validate_glucose(self.glucose)
        unknown = set(self.glucose["session_id"]) - set(ids)
        if unknown:
            raise SchemaError(f"glucose rows refer to unknown sessions: {sorted(unknown)}")
        if len(self.glucose) and Capability.CGM not in self.capabilities:
            raise SchemaError("glucose rows present but CGM capability not declared")

    def _check_optional(self, table: _OptionalTable) -> None:
        frame: pd.DataFrame | None = getattr(self, table.field)
        name = table.capability.name
        declared = table.capability in self.capabilities
        if frame is None:
            if declared:
                raise SchemaError(f"{name} declared but no {table.field} table given")
            return
        if not declared:
            raise SchemaError(f"{table.field} table given but {name} not declared")
        table.validate(frame)

    def manifest(self) -> dict[str, Any]:
        """JSON-compatible metadata. Inverse of ``from_manifest`` when given the same tables."""
        counts: dict[str, int | None] = {"glucose": len(self.glucose)}
        for table in _OPTIONAL_TABLES:
            frame: pd.DataFrame | None = getattr(self, table.field)
            counts[table.field] = None if frame is None else len(frame)
        return {
            "schema_version": SCHEMA_VERSION,
            "dataset_id": self.dataset_id,
            "source": self.source,
            "capabilities": capability_names(self.capabilities),
            "sessions": [s.to_dict() for s in self.sessions],
            "row_counts": counts,
        }

    @classmethod
    def from_manifest(
        cls,
        manifest: Mapping[str, Any],
        *,
        glucose: pd.DataFrame,
        boluses: pd.DataFrame | None = None,
        carbs: pd.DataFrame | None = None,
        basal_schedule: pd.DataFrame | None = None,
        auto_insulin_daily: pd.DataFrame | None = None,
    ) -> Self:
        """Rebuild a dataset from a manifest and its tables, checking they agree."""
        if manifest.get("schema_version") != SCHEMA_VERSION:
            raise SchemaError(f"unsupported schema_version: {manifest.get('schema_version')!r}")
        try:
            dataset = cls(
                dataset_id=manifest["dataset_id"],
                source=manifest["source"],
                capabilities=capabilities_from_names(manifest["capabilities"]),
                sessions=tuple(SensorSession.from_dict(s) for s in manifest["sessions"]),
                glucose=glucose,
                boluses=boluses,
                carbs=carbs,
                basal_schedule=basal_schedule,
                auto_insulin_daily=auto_insulin_daily,
            )
            expected = manifest["row_counts"]
        except (KeyError, TypeError) as exc:
            raise SchemaError(f"invalid manifest: {exc}") from exc
        if dataset.manifest()["row_counts"] != expected:
            raise SchemaError("table row counts do not match the manifest")
        return dataset
