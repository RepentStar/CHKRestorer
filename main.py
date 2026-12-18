"""Compatibility executable entry point for the CHKRestorer CLI."""

from collections.abc import Sequence
from pathlib import Path
import sys


_SOURCE_ROOT = Path(__file__).resolve().parent / "src"
if _SOURCE_ROOT.is_dir():
    sys.path.insert(0, str(_SOURCE_ROOT))

from chkrestorer.cli.app import main as cli_main


def main(argv: Sequence[str] | None = None) -> int:
    return cli_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
