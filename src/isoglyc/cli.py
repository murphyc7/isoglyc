"""Command-line entry point. Subcommands arrive in later slices."""

import argparse
from collections.abc import Sequence

from isoglyc import __version__
from isoglyc.core.disclaimer import DISCLAIMER


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level argument parser."""
    parser = argparse.ArgumentParser(
        prog="isoglyc",
        description="Research and education toolkit for closed-loop insulin delivery.",
        epilog=DISCLAIMER,
    )
    parser.add_argument("--version", action="version", version=f"isoglyc {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return a process exit code."""
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
