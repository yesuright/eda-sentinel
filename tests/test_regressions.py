import unittest

from tests.regressions import run_all
from tests.support import regression_evidence

EVIDENCE = regression_evidence()


class RegressionTests(unittest.TestCase):
    def test_all_29_registered_cases(self):
        result = run_all(EVIDENCE)
        self.assertEqual(result["total"], 29)
        self.assertEqual(result["passed"], 29, [
            case["id"] for case in result["cases"] if not case["passed"]])
        self.assertGreaterEqual(result["counts"]["unapproved"], 12)
        self.assertGreaterEqual(result["counts"]["approved"], 4)
        self.assertGreaterEqual(result["counts"]["indeterminate"], 3)


if __name__ == "__main__":
    unittest.main()
