import shutil
import unittest
from pathlib import Path

from tests.expanded import run_all

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "tests" / ".expanded"


class ExpandedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        shutil.rmtree(EVIDENCE, ignore_errors=True)

    def test_all_13_expanded_cases(self):
        result = run_all(EVIDENCE)
        self.assertEqual(result["total"], 13)
        self.assertEqual(result["passed"], 13)


if __name__ == "__main__":
    unittest.main()
