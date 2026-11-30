"""Isoglyc: research and education toolkit for closed-loop insulin delivery and glucose data.

Not a medical device. Not for dosing decisions.
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("isoglyc")
except PackageNotFoundError:  # running from a source tree without installation
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
