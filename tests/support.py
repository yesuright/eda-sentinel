"""Shared test configuration.  Generated evidence stays outside the package."""

import os
import shutil
from pathlib import Path

from tests import regressions

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "tests" / ".evidence"


def regression_evidence():
    configured = os.environ.get("EDA_SENTINEL_EVIDENCE")
    root = Path(configured) if configured else DEFAULT
    if not (root / "A01").is_dir():
        shutil.rmtree(root, ignore_errors=True)
        materialize(root)
    return root


def materialize(root):
    registered = regressions.get(regressions.GROUND_TRUTH)
    for case in registered["cases"]:
        regressions.fixture(Path(root) / case["id"], case)
    return Path(root)
