"""Fail if files that look like personal health data are staged or tracked.

Allowed locations for data-like files: tests/fixtures/synthetic/ (generated, not real).
Used by pre-commit and CI. See SECURITY.md and ADR-0001.
"""

import subprocess
import sys
from pathlib import PurePosixPath

DATA_SUFFIXES = frozenset(
    {".csv", ".tsv", ".parquet", ".feather", ".xlsx", ".xls", ".zip", ".json", ".ndjson"}
)
ALLOWED_PREFIXES = ("tests/fixtures/synthetic/",)
ALLOWED_NAMES = frozenset({"uv.lock"})


def tracked_or_staged() -> list[str]:
    """Return tracked and staged file paths."""
    out = subprocess.run(
        ["git", "ls-files", "--cached"],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    )
    return [line for line in out.stdout.splitlines() if line]


def is_offending(path: str) -> bool:
    """Return True if the path looks like data outside the allowed locations."""
    posix = PurePosixPath(path)
    if posix.name in ALLOWED_NAMES or path.startswith(ALLOWED_PREFIXES):
        return False
    return posix.suffix.lower() in DATA_SUFFIXES or path.startswith("data/")


def offending(paths: list[str]) -> list[str]:
    """Filter paths that look like data outside the allowed locations."""
    return [path for path in paths if is_offending(path)]


def main() -> int:
    """Return non-zero if offending files are present."""
    bad = offending(tracked_or_staged())
    if bad:
        sys.stderr.write("Refusing: possible health data in repository:\n")
        for path in bad:
            sys.stderr.write(f"  {path}\n")
        sys.stderr.write("Keep real data outside the repo. Use tests/fixtures/synthetic/.\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
