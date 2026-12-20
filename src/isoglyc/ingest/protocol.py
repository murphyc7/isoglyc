"""The importer contract (ADR-0003): what every vendor reader must provide.

An importer turns one source file into a validated ``Dataset``. It never contacts a device
and never gives advice. Issue messages must not contain values copied from the source,
because exports hold personal health data.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Protocol, runtime_checkable
from zoneinfo import ZoneInfo

from isoglyc.core.errors import IngestError
from isoglyc.datamodel.capabilities import Capability
from isoglyc.datamodel.dataset import Dataset


@dataclass(frozen=True, slots=True)
class Sniff:
    """How well an importer thinks it can read a source, from 0 (no) to 1 (certain)."""

    confidence: float
    reason: str = ""

    def __post_init__(self) -> None:
        if not 0.0 <= self.confidence <= 1.0:
            raise IngestError(f"sniff confidence must be within 0 and 1, got {self.confidence}")


@dataclass(frozen=True, slots=True)
class ImportOptions:
    """Choices the caller makes.

    ``timezone`` is the IANA zone the source's local times use. ``settings`` holds
    importer-specific text options (column names, units, formats). Each importer documents
    the keys it reads and ignores the rest.
    """

    timezone: str
    dataset_id: str | None = None
    settings: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        try:
            ZoneInfo(self.timezone)
        except (KeyError, ValueError, OSError) as exc:
            raise IngestError(f"unknown time zone: {self.timezone!r}") from exc
        object.__setattr__(self, "settings", MappingProxyType(dict(self.settings)))

    @property
    def zone(self) -> ZoneInfo:
        """The time zone as an object."""
        return ZoneInfo(self.timezone)


class IssueSeverity(StrEnum):
    """How much an import issue matters."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class ImportIssue:
    """Something the importer noticed. ``code`` is stable so tests and reports can match it."""

    severity: IssueSeverity
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class ImportResult:
    """The dataset plus everything notable that happened while building it."""

    dataset: Dataset
    issues: tuple[ImportIssue, ...] = ()


@runtime_checkable
class Importer(Protocol):
    """Implement this and register it under the ``isoglyc.importers`` entry-point group."""

    name: str
    capabilities: Capability

    def sniff(self, source: Path) -> Sniff:
        """Cheaply judge whether this importer can read ``source``. Must not load all of it."""
        ...

    def load(self, source: Path, options: ImportOptions) -> ImportResult:
        """Read ``source``. The dataset may only use capabilities listed in ``capabilities``."""
        ...
