"""Timestamps that keep the UTC instant and the local offset they were recorded under.

ADR-0002: timestamps are UTC with the original local offset retained, and naive
datetimes are rejected. Device exports usually carry local wall-clock time with no
offset, so ``Timestamp.from_local`` makes the two awkward cases explicit: a time that
occurs twice when clocks go back, and a time that never happens when they go forward.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from typing import Self

from isoglyc.core.errors import (
    AmbiguousLocalTimeError,
    NonexistentLocalTimeError,
    TimeError,
)

_MINUTE = timedelta(minutes=1)
_MAX_OFFSET_MINUTES = 24 * 60 - 1
_NAIVE_MESSAGE = "naive datetime rejected: attach a timezone or use Timestamp.from_local"


def _whole_minutes(offset: timedelta) -> int:
    if offset % _MINUTE:
        raise TimeError(f"UTC offset {offset} is not a whole number of minutes")
    return offset // _MINUTE


@dataclass(frozen=True, slots=True, order=True)
class Timestamp:
    """An instant (always UTC) plus the UTC offset of the clock that recorded it.

    Equality, ordering and hashing use the instant only, so one moment recorded under two
    different offsets compares equal. ``offset_minutes`` is carried as metadata.
    """

    utc: datetime
    offset_minutes: int = field(default=0, compare=False)

    def __post_init__(self) -> None:
        if self.utc.utcoffset() is None:
            raise TimeError(
                "naive datetime rejected: attach a timezone or use Timestamp.from_local"
            )
        if abs(self.offset_minutes) > _MAX_OFFSET_MINUTES:
            raise TimeError(f"offset_minutes {self.offset_minutes} is outside one day")
        if self.utc.tzinfo is not UTC:
            object.__setattr__(self, "utc", self.utc.astimezone(UTC))

    @classmethod
    def from_aware(cls, value: datetime) -> Self:
        """Build from an aware datetime. Its own UTC offset becomes the recorded local offset."""
        offset = value.utcoffset()
        if offset is None:
            raise TimeError(
                "naive datetime rejected: attach a timezone or use Timestamp.from_local"
            )
        return cls(utc=value, offset_minutes=_whole_minutes(offset))

    @classmethod
    def from_local(cls, local: datetime, zone: tzinfo, *, fold: int | None = None) -> Self:
        """Interpret a naive wall-clock time in ``zone``.

        Raises ``AmbiguousLocalTimeError`` if the time occurs twice and ``fold`` is not given
        (0 selects the first occurrence, 1 the second), and ``NonexistentLocalTimeError`` if
        the time was skipped by a clock change.
        """
        if local.tzinfo is not None:
            raise TimeError("from_local expects a naive datetime")
        if fold not in (None, 0, 1):
            raise TimeError(f"fold must be 0, 1 or None, got {fold!r}")
        first = local.replace(tzinfo=zone, fold=0)
        second = local.replace(tzinfo=zone, fold=1)
        offset_first, offset_second = first.utcoffset(), second.utcoffset()
        if offset_first is None or offset_second is None:
            raise TimeError(f"time zone {zone!r} does not provide a UTC offset")
        if offset_first == offset_second:
            return cls.from_aware(first)
        if offset_first < offset_second:
            raise NonexistentLocalTimeError(f"{local.isoformat()} does not exist in {zone!r}")
        if fold is None:
            raise AmbiguousLocalTimeError(f"{local.isoformat()} occurs twice in {zone!r}")
        return cls.from_aware(second if fold else first)

    @classmethod
    def from_iso(cls, text: str) -> Self:
        """Parse an ISO 8601 string that includes a UTC offset (``Z`` is accepted)."""
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as exc:
            raise TimeError(f"not an ISO 8601 timestamp: {text!r}") from exc
        return cls.from_aware(parsed)

    def to_local(self) -> datetime:
        """The wall-clock time on the recording device, as an aware datetime."""
        return self.utc.astimezone(timezone(timedelta(minutes=self.offset_minutes)))

    def isoformat(self) -> str:
        """ISO 8601 local time with offset. It preserves both the instant and the offset."""
        return self.to_local().isoformat()
