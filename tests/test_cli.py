import json
import shutil
import subprocess
import sys
import unittest
from dataclasses import asdict
from pathlib import Path

from eda_sentinel.easyeda import project_snapshot
from eda_sentinel.model import (ApprovedScope, DesignIntent, SemanticDelta, canonical, digest,
                                read_json, write_json)
from tests.fixtures import edit, key, seed

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "tests" / ".cli"


def cli(*args, expect=(0,)):
    process = subprocess.run([sys.executable, "-m", "eda_sentinel", *args], cwd=ROOT,
                             capture_output=True, text=True, encoding="utf-8",
                             errors="replace")
    if process.returncode not in expect:
        raise AssertionError(f"{' '.join(args)} -> {process.returncode}\n"
                             f"{process.stdout}\n{process.stderr}")
    lines = [line for line in process.stdout.splitlines() if line.strip()]
    return json.loads(lines[-1]) if lines else None


class CliWorkflowTests(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(WORK, ignore_errors=True)
        seed(WORK / "native")

    def test_operational_workflow_and_offline_reacceptance(self):
        task = WORK / "task"
        cli("task", "create", "--project", str(WORK / "native"), "--task-id", "CLI",
            "--objective", "Change R11", "--executor", "agent", "--out", str(task),
            "--project-id", "FIXTURE")
        cli("intent", "create", "--task", str(task), "--file", str(task / "intent.json"))
        source = read_json((task / "intent.json").read_bytes())
        intent = DesignIntent(source["task_id"], source["project_id"], source["objective"],
                              tuple(source["acceptance_fields"]))
        baseline = project_snapshot(task / "baseline", "FIXTURE")
        scope = ApprovedScope(digest(asdict(intent)), baseline.snapshot_hash, "reviewer",
                              (SemanticDelta(key("value"), "10k", "20k"),))
        pin = digest(asdict(scope))
        write_json(WORK / "scope.json", asdict(scope))
        cli("scope", "import", "--task", str(task), "--file", str(WORK / "scope.json"),
            "--expect-sha256", pin, "--pin-origin", "unit-test-fixture")
        cli("run", "start", "--task", str(task), "--run-id", "run-01")
        run = task / "runs" / "run-01"
        edit(run / "native", "value", "R11", "20k")
        cli("run", "snapshot", "--run", str(run), "--wait", "value:R11=20k")
        write_json(WORK / "claims.json", [asdict(SemanticDelta(key("value"), "10k", "20k"))])
        write_json(WORK / "observation.json", {"api": "fixture", "ok": True})
        record = cli("run", "record", "--run", str(run), "--action", "fixture",
                     "--observation", str(WORK / "observation.json"),
                     "--claims", str(WORK / "claims.json"))
        write_json(WORK / "registry.json", [])
        result = cli("verify", "--task", str(task), "--run", str(run),
                     "--scope-sha256", pin, "--trace-head", record["entry_hash"],
                     "--operation-registry", str(WORK / "registry.json"))
        self.assertEqual((result["current"], result["history"], result["overall"]["status"]),
                         ("PASS", "PASS", "PASS"))
        self.assertEqual(result["overall"]["exit_code"], 0)
        receipt = run / "receipts" / "run-01.receipt.json"
        self.assertFalse(receipt.exists())
        saved = cli("receipt", "save", "--receipt-out", str(receipt), "--task", str(task),
                    "--run", str(run), "--scope-sha256", pin,
                    "--trace-head", record["entry_hash"],
                    "--operation-registry", str(WORK / "registry.json"))
        self.assertEqual(saved["receipt_sha256"], result["receipt_sha256"])
        checked = cli("receipt", "check", "--receipt", str(receipt), "--task", str(task),
                      "--run", str(run), "--scope-sha256", pin,
                      "--trace-head", record["entry_hash"],
                      "--operation-registry", str(WORK / "registry.json"))
        self.assertTrue(checked["receipt_matches"])
        replay = cli("replay", "compare", "--reference", str(receipt),
                     "--candidate", str(receipt))
        self.assertEqual(replay["assessment"]["fidelity"], "MATCH")
        unavailable = cli("verify", "--task", str(task), "--run", str(run),
                          "--scope-sha256", pin,
                          "--operation-registry", str(WORK / "registry.json"), expect=(3,))
        self.assertEqual(unavailable["overall"]["status"], "UNKNOWN")

    def test_self_approval_is_rejected_at_import(self):
        task = WORK / "task"
        cli("task", "create", "--project", str(WORK / "native"), "--task-id", "SELF",
            "--objective", "Self approval", "--executor", "agent", "--out", str(task),
            "--project-id", "FIXTURE")
        cli("intent", "create", "--task", str(task), "--file", str(task / "intent.json"))
        source = read_json((task / "intent.json").read_bytes())
        intent = DesignIntent(source["task_id"], source["project_id"], source["objective"],
                              tuple(source["acceptance_fields"]))
        baseline = project_snapshot(task / "baseline", "FIXTURE")
        scope = ApprovedScope(digest(asdict(intent)), baseline.snapshot_hash, "agent",
                              (SemanticDelta(key("value"), "10k", "20k"),))
        write_json(WORK / "scope.json", asdict(scope))
        cli("scope", "import", "--task", str(task), "--file", str(WORK / "scope.json"),
            "--expect-sha256", digest(asdict(scope)), expect=(1,))
        self.assertFalse((task / "approval" / "scope.json").exists())


if __name__ == "__main__":
    unittest.main()
