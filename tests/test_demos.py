import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMOS = ROOT / "demos"
EXPECTED = {"A": ("PASS", 0), "B": ("BLOCK", 2),
            "C": ("UNKNOWN", 3), "C2": ("BLOCK", 2)}


class DemoTests(unittest.TestCase):
    def test_all_packaged_demos_reverify_offline(self):
        folders = sorted(path for path in DEMOS.iterdir()
                         if (path / "demo.json").is_file())
        seen = {}
        for folder in folders:
            process = subprocess.run(
                [sys.executable, "-m", "eda_sentinel", "demo", "verify", "--demo", str(folder)],
                cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
            self.assertEqual(process.returncode, 0, f"{folder.name}: {process.stdout}")
            payload = json.loads([line for line in process.stdout.splitlines()
                                  if line.strip()][-1])
            self.assertTrue(payload["matched"], folder.name)
            overall = payload["receipt"]["overall"]
            seen[payload["demo"]] = (overall["status"], overall["exit_code"])
            if payload["demo"] == "A":
                path_check, = [item for item in payload["checks"]
                               if item["name"] == "reopen_evidence"]
                self.assertEqual(path_check["actual"], "task/runs/run-01/reopen.json")
        self.assertEqual(seen, EXPECTED)


if __name__ == "__main__":
    unittest.main()
