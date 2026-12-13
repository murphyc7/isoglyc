"""Sensor sessions: one continuous period of wear for one sensor (ADR-0002)."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Self

from isoglyc.core.errors import SchemaError
from isoglyc.core.timestamps import Timestamp
from isoglyc.core.units import GlucoseUnit


@dataclass(frozen=True, slots=True)
class SensorSession:
    """A sensor session. ``end`` is ``None`` while the session is still open.

    ``serial_hash`` must be a hash of the device serial, never the serial itself.
    """

    session_id: str
    manufacturer: str
    model: str
    start: Timestamp
    end: Timestamp | None
    sampling_interval: timedelta
    original_unit: GlucoseUnit
    warmup: timedelta = timedelta(0)
    calibrations: tuple[Timestamp, ...] = ()
    serial_hash: str | None = None

    def __post_init__(self) -> None:
        if not self.session_id:
            raise SchemaError("session_id must not be empty")
        if self.sampling_interval <= timedelta(0):
            raise SchemaError("sampling_interval must be positive")
        if self.warmup < timedelta(0):
            raise SchemaError("warmup must not be negative")
        if self.sampling_interval.microseconds or self.warmup.microseconds:
            raise SchemaError("sampling_interval and warmup must be whole seconds")
        if self.end is not None and self.end < self.start:
            raise SchemaError("session end is before its start")

    @property
    def is_open(self) -> bool:
        """True while the session has no recorded end."""
        return self.end is None

    def to_dict(self) -> dict[str, Any]:
        """JSON-compatible form. Inverse of ``from_dict``."""
        return {
            "session_id": self.session_id,
            "manufacturer": self.manufacturer,
            "model": self.model,
            "start": self.start.isoformat(),
            "end": None if self.end is None else self.end.isoformat(),
            "sampling_interval_s": int(self.sampling_interval.total_seconds()),
            "original_unit": self.original_unit.value,
            "warmup_s": int(self.warmup.total_seconds()),
            "calibrations": [c.isoformat() for c in self.calibrations],
            "serial_hash": self.serial_hash,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Rebuild a session from ``to_dict`` output. Bad input raises ``SchemaError``."""
        try:
            end = data["end"]
            return cls(
                session_id=data["session_id"],
                manufacturer=data["manufacturer"],
                model=data["model"],
                start=Timestamp.from_iso(data["start"]),
                end=None if end is None else Timestamp.from_iso(end),
                sampling_interval=timedelta(seconds=data["sampling_interval_s"]),
                original_unit=GlucoseUnit(data["original_unit"]),
                warmup=timedelta(seconds=data["warmup_s"]),
                calibrations=tuple(Timestamp.from_iso(c) for c in data["calibrations"]),
                serial_hash=data["serial_hash"],
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise SchemaError(f"invalid sensor session record: {exc}") from exc
