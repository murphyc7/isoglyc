"""Isoglyc: research and education toolkit for closed-loop insulin delivery and glucose data.

Not a medical device. Not for dosing decisions.
"""

from importlib.metadata import PackageNotFoundError, version


def _installed_version() -> str:
    """The installed package version, or a marker when running from an uninstalled source tree."""
    try:
        return version("isoglyc")
    except PackageNotFoundError:
        return "0.0.0+unknown"


__version__ = _installed_version()

__all__ = ["__version__"]
