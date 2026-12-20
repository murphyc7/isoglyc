"""A pump's wall clock: UTC plus whatever offset was set on the device at the time.

Real pump clocks are set by hand. They can follow daylight saving, miss a change, or be
corrected by an odd number of minutes. A ``PumpClock`` is a list of segments, each with the
offset in force from its start instant.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True, slots=True)
class ClockSegment:
    """From ``starts_at`` (timezone-aware UTC) the pump shows UTC plus ``offset_minutes``."""

    starts_at: datetime
    offset_minutes: int

    def __post_init__(self) -> None:
        if self.starts_at.tzinfo is None or self.starts_at.utcoffset() != timedelta(0):
            raise ValueError("starts_at must be timezone-aware UTC")


class PumpClock:
    """Converts between true UTC instants and the naive wall-clock time the pump records."""

    def __init__(self, segments: list[ClockSegment]) -> None:
        if not segments:
            raise ValueError("a pump clock needs at least one segment")
        self._segments = sorted(segments, key=lambda s: s.starts_at)

    @property
    def segments(self) -> tuple[ClockSegment, ...]:
        """The segments in time order."""
        return tuple(self._segments)

    def offset_at(self, utc: datetime) -> int:
        """Offset in minutes in force at ``utc``. Before the first segment, the first applies."""
        offset = self._segments[0].offset_minutes
        for segment in self._segments:
            if segment.starts_at <= utc:
                offset = segment.offset_minutes
        return offset

    def local(self, utc: datetime) -> datetime:
        """The naive wall-clock time the pump shows at ``utc``."""
        return (utc + timedelta(minutes=self.offset_at(utc))).replace(tzinfo=None)

    def to_utc(self, local: datetime) -> datetime | None:
        """The earliest instant at which the pump shows ``local``, or None if it never does.

        A time can be shown twice (clock set back) or never (clock set forward).
        """
        for i, segment in enumerate(self._segments):
            candidate = (local - timedelta(minutes=segment.offset_minutes)).replace(tzinfo=UTC)
            ends = self._segments[i + 1].starts_at if i + 1 < len(self._segments) else None
            starts = segment.starts_at if i > 0 else None
            if (starts is None or candidate >= starts) and (ends is None or candidate < ends):
                return candidate
        return None


def fixed_clock(offset_minutes: int, start: datetime) -> PumpClock:
    """A pump that never changes its clock."""
    return PumpClock([ClockSegment(start, offset_minutes)])


def zone_offset_minutes(zone: ZoneInfo, moment: datetime) -> int:
    """The zone's UTC offset in minutes at an aware ``moment``."""
    return round(((moment.astimezone(zone).utcoffset() or timedelta(0)).total_seconds()) / 60)


def follow_zone(zone: ZoneInfo, start: datetime, end: datetime) -> PumpClock:
    """A pump that follows ``zone``'s daylight saving changes (found to 5-minute resolution)."""
    if end <= start:
        raise ValueError("end must be after start")
    segments = [ClockSegment(start, zone_offset_minutes(zone, start))]
    moment = start + timedelta(minutes=5)
    while moment < end:
        offset = zone_offset_minutes(zone, moment)
        if segments[-1].offset_minutes != offset:
            segments.append(ClockSegment(moment, offset))
        moment += timedelta(minutes=5)
    return PumpClock(segments)


def set_back(clock: PumpClock, at: datetime, minutes: int) -> PumpClock:
    """Return a clock that is set back by ``minutes`` at instant ``at``, and stays shifted."""
    kept = [s for s in clock.segments if s.starts_at < at]
    shifted = [
        ClockSegment(s.starts_at, s.offset_minutes - minutes)
        for s in clock.segments
        if s.starts_at > at
    ]
    return PumpClock([*kept, ClockSegment(at, clock.offset_at(at) - minutes), *shifted])
