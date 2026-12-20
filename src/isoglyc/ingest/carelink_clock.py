"""Placing a pump's wall-clock times on the UTC timeline when its clock was set by hand.

A pump records local time with no offset, and its owner changes the clock by hand, for daylight
saving or after travel. Each change leaves one row that holds the reading before the change
(in ``Date`` and ``Time``) and the reading after it (in ``New Device Time``). Between two
changes the clock is steady, so each stretch has one fixed offset from UTC.

The model, newest stretch first:

* the newest stretch follows the time zone, as a clock that has just been set to local time
  does (``isoglyc.ingest.clock`` handles its own daylight saving changes)
* the change instant is the "after" reading placed in the zone
* an older stretch has a fixed offset: its "before" reading minus that instant

Readings with one-minute drift are placed with the clock as it was set, so a clock set to a
minute off local time puts every stretch about a minute out together. Rows are given in file
order, newest first, and a change is located by its position (the pump section, where its row
is) or by the step it leaves in a stream (the sensor section, see ``locate_boundary``).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from isoglyc.core.timestamps import Timestamp
from isoglyc.ingest.clock import ClockResolution, resolve_following_zone


@dataclass(frozen=True, slots=True)
class ClockChange:
    """One hand-set clock change: the reading just before it and the reading set."""

    before: datetime
    after: datetime

    @property
    def delta(self) -> timedelta:
        """Positive when the clock was moved forward, negative when set back."""
        return self.after - self.before


@dataclass(frozen=True, slots=True)
class Placement:
    """Instants for rows given in file order, and how the newest stretch resolved."""

    stamps: tuple[Timestamp, ...]
    newest: ClockResolution


def locate_boundary(walls: Sequence[datetime], change: ClockChange, start: int = 0) -> int | None:
    """Index of the first older-clock row in a newest-first stream, or ``None`` if unclear.

    Between the last row on the new clock and the first on the old clock, the wall time steps by
    the true gap between readings minus the change. The true gap must not be negative and should
    look like a usual step, so the boundary is the step whose implied true gap is closest to the
    middle step. If two steps tie, or none is plausible, the boundary is not located.
    """
    steps = [walls[i] - walls[i + 1] for i in range(start, len(walls) - 1)]
    if not steps:
        return None
    typical = sorted(steps)[len(steps) // 2]
    if typical <= timedelta(0):
        return None
    scored = sorted(
        (abs(step - change.delta - typical), start + i + 1)
        for i, step in enumerate(steps)
        if step - change.delta >= timedelta(0)
    )
    if not scored or scored[0][0] > typical:
        return None
    if len(scored) > 1 and scored[1][0] == scored[0][0]:
        return None
    return scored[0][1]


def place(
    walls: Sequence[datetime],
    changes: Sequence[ClockChange],
    boundaries: Sequence[int],
    zone: ZoneInfo,
) -> Placement:
    """Resolve ``walls`` (file order) given located changes, newest first.

    ``boundaries[k]`` is the index of the first row on the clock that was in use before
    ``changes[k]``. They must rise, and there must be one per change.
    """
    if len(boundaries) != len(changes) or list(boundaries) != sorted(set(boundaries)):
        raise ValueError("boundaries must rise and match the changes one to one")
    cuts = [0, *boundaries, len(walls)]
    if cuts[-2] > len(walls):
        raise ValueError("a boundary lies outside the rows")
    stamps: list[Timestamp | None] = [None] * len(walls)
    # Resolution needs chronological order, so the newest stretch is reversed and put back.
    newest = resolve_following_zone(list(walls[: cuts[1]])[::-1], zone)
    for row, stamp in zip(range(cuts[1] - 1, -1, -1), newest.stamps, strict=True):
        stamps[row] = stamp
    newer_offset: timedelta | None = None
    for k, change in enumerate(changes):
        if newer_offset is None:
            instant = resolve_following_zone([change.after], zone).stamps[0].utc
        else:
            instant = change.after.replace(tzinfo=UTC) - newer_offset
        offset = change.before.replace(tzinfo=UTC) - instant
        minutes = round(offset.total_seconds() / 60)
        for row in range(cuts[k + 1], cuts[k + 2]):
            stamps[row] = Timestamp(walls[row].replace(tzinfo=UTC) - offset, minutes)
        newer_offset = offset
    return Placement(tuple(s for s in stamps if s is not None), newest)
