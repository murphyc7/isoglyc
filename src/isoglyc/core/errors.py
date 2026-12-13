"""Exception hierarchy. Every error Isoglyc raises on purpose derives from IsoglycError."""


class IsoglycError(Exception):
    """Base class for errors raised by Isoglyc."""


class TimeError(IsoglycError, ValueError):
    """A timestamp or local time could not be interpreted."""


class AmbiguousLocalTimeError(TimeError):
    """A local wall-clock time occurs twice because clocks went back. A fold must be chosen."""


class NonexistentLocalTimeError(TimeError):
    """A local wall-clock time was skipped because clocks went forward."""


class SchemaError(IsoglycError, ValueError):
    """A table, session or dataset violates the canonical schema (ADR-0002)."""
