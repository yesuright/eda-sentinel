import os
import unittest
from pathlib import Path

from tests.cross_project import run_cross

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT.parent / "evidence" / "cross"


class CrossProjectTests(unittest.TestCase):
    def test_all_8_cross_project_cases(self):
        root = Path(os.environ.get("EDA_SENTINEL_CROSS", DEFAULT))
        if not (root / "r1-555" / "baseline").is_dir():
            self.skipTest("external cross-project evidence is not present")
        result = run_cross(root)
        self.assertEqual(result["total"], 8)
        self.assertEqual(result["passed"], 8, [
            (row["project"], case["case"], case["actual"])
            for row in result["projects"] for case in row["results"] if not case["passed"]])


if __name__ == "__main__":
    unittest.main()
