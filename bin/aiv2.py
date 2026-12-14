# -*- coding: utf-8 -*-
"""Run aiv2 without installing it: python bin/aiv2.py ..."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aiv2.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
