import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMOS = ROOT / "demos"


class DemoTests(unittest.TestCase):
    def test_all_packaged_demos_reverify_offline(self):
        folders = sorted(path for path in DEMOS.iterdir()
                         if (path / "demo.json").is_file())
        self.assertGreaterEqual(len(folders), 4)
        for folder in folders:
            process = subprocess.run(
                [sys.executable, "-m", "eda_sentinel", "demo", "verify", "--demo", str(folder)],
                cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
            self.assertEqual(process.returncode, 0, f"{folder.name}: {process.stdout}")
            payload = json.loads([line for line in process.stdout.splitlines()
                                  if line.strip()][-1])
            self.assertTrue(payload["matched"], folder.name)


if __name__ == "__main__":
    unittest.main()
