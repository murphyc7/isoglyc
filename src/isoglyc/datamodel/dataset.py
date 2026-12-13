"""The canonical Dataset (ADR-0002): real exports and simulator output share this shape.

A Dataset is immutable metadata plus validated tables. Persisting the tables (Parquet) is a
later change, so ``manifest``/``from_manifest`` carry only the metadata and check row counts.
"""

from collections.abc import Mapping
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
from isoglyc.datamodel.tables import validate_carbs, validate_glucose, validate_insulin

SCHEMA_VERSION = 1

_INSULIN = Capability.BOLUS_DOSES | Capability.BASAL_INJECTIONS | Capability.BASAL_DELIVERY
# PUMP_SETTINGS and LOOP_STATE have no table yet. They arrive with the CareLink importer.
_SUPPORTED = Capability.CGM | Capability.CARBS | _INSULIN
_KIND_TO_CAPABILITY = {
    "bolus": Capability.BOLUS_DOSES,
    "basal_delivery": Capability.BASAL_DELIVERY,
    "basal_injection": Capability.BASAL_INJECTIONS,
}


@dataclass(frozen=True, slots=True, eq=False)
class Dataset:
    """Validated on construction. Equality is by identity because tables are DataFrames."""

    dataset_id: str
    source: str
    capabilities: Capability
    sessions: tuple[SensorSession, ...]
    glucose: pd.DataFrame
    insulin: pd.DataFrame | None = None
    carbs: pd.DataFrame | None = None

    def __post_init__(self) -> None:
        if not self.dataset_id or not self.source:
            raise SchemaError("dataset_id and source must not be empty")
        unsupported = self.capabilities & ~_SUPPORTED
        if unsupported:
            raise SchemaError(f"capabilities not yet supported: {capability_names(unsupported)}")
        self._check_sessions_and_glucose()
        self._check_insulin()
        self._check_carbs()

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

    def _check_insulin(self) -> None:
        declared = self.capabilities & _INSULIN
        if self.insulin is None:
            if declared:
                raise SchemaError("insulin capabilities declared but no insulin table given")
            return
        if not declared:
            raise SchemaError("insulin table given but no insulin capability declared")
        validate_insulin(self.insulin)
        used = Capability.NONE
        for kind in self.insulin["kind"].unique():
            used |= _KIND_TO_CAPABILITY[kind]
        undeclared = used & ~self.capabilities
        if undeclared:
            raise SchemaError(
                f"insulin rows use undeclared capabilities: {capability_names(undeclared)}"
            )

    def _check_carbs(self) -> None:
        declared = Capability.CARBS in self.capabilities
        if self.carbs is None:
            if declared:
                raise SchemaError("CARBS declared but no carbs table given")
            return
        if not declared:
            raise SchemaError("carbs table given but CARBS not declared")
        validate_carbs(self.carbs)

    def manifest(self) -> dict[str, Any]:
        """JSON-compatible metadata. Inverse of ``from_manifest`` when given the same tables."""
        return {
            "schema_version": SCHEMA_VERSION,
            "dataset_id": self.dataset_id,
            "source": self.source,
            "capabilities": capability_names(self.capabilities),
            "sessions": [s.to_dict() for s in self.sessions],
            "row_counts": {
                "glucose": len(self.glucose),
                "insulin": None if self.insulin is None else len(self.insulin),
                "carbs": None if self.carbs is None else len(self.carbs),
            },
        }

    @classmethod
    def from_manifest(
        cls,
        manifest: Mapping[str, Any],
        *,
        glucose: pd.DataFrame,
        insulin: pd.DataFrame | None = None,
        carbs: pd.DataFrame | None = None,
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
                insulin=insulin,
                carbs=carbs,
            )
            expected = manifest["row_counts"]
        except (KeyError, TypeError) as exc:
            raise SchemaError(f"invalid manifest: {exc}") from exc
        if dataset.manifest()["row_counts"] != expected:
            raise SchemaError("table row counts do not match the manifest")
        return dataset
