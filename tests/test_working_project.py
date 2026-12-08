import shutil
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from eda_sentinel.cli import do_editor_step
from eda_sentinel.model import canonical, digest, read_json, write_json
from tests.fixtures import edit
from tests.test_cli import ROOT, cli


class WorkingProjectTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        demo = Path(temporary.name) / "demo-a"
        shutil.copytree(ROOT / "demos/A-approved-modification", demo)
        self.task = demo / "task"
        self.run = self.task / "runs/run-01"
        self.native = self.run / "native"
        self.receipt = self.run / "receipts/run-01.receipt.json"
        pins = read_json((demo / "owner-pins/pins.json").read_bytes())
        self.args = ("--task", str(self.task), "--run", str(self.run),
                     "--scope-sha256", pins["scope_sha256"], "--trace-head", pins["trace_head"],
                     "--operation-registry", str(demo / pins["operation_registry"]),
                     "--requirements-sha256", pins["requirements_sha256"])

    def test_final_snapshot_cannot_hide_unrecorded_pcb_move(self):
        before = self.receipt.read_bytes()
        edit(self.native, "x_mil", "R11", 999)
        result = cli("verify", *self.args, expect=(2,))
        self.assertEqual(result["verification_mode"], "CURRENT_WORKING_PROJECT")
        self.assertEqual(result["overall"]["status"], "BLOCK")
        self.assertEqual(result["history"], "PASS")
        self.assertEqual(result["working_project"]["relationship"], "SEMANTIC_DRIFT")
        self.assertEqual([(change["before"], change["after"]) for change in result["violations"]],
                         [("250", "999")])
        self.assertEqual(self.receipt.read_bytes(), before)

    def test_drift_within_a_grant_is_still_unrecorded(self):
        edit(self.native, "x_mil", "R11", 999)
        violation, = cli("verify", *self.args, expect=(2,))["violations"]
        scope_path = self.task / "approval/scope.json"
        scope = read_json(scope_path.read_bytes())
        scope["changes"].append(violation)
        write_json(scope_path, scope)
        requirements_path = self.task / "approval/requirements.json"
        requirements = read_json(requirements_path.read_bytes())
        requirements["scope_hash"] = digest(scope)
        write_json(requirements_path, requirements)
        args = list(self.args)
        args[args.index("--scope-sha256") + 1] = digest(scope)
        args[args.index("--requirements-sha256") + 1] = digest(requirements)
        result = cli("verify", *args, expect=(3,))
        self.assertEqual(result["violations"], [])
        self.assertTrue(result["overall"]["scope_verified"])
        self.assertTrue(result["overall"]["trace_verified"])
        self.assertEqual(result["fulfillment"], "FULFILLED")

    def test_missing_working_project_is_unknown(self):
        shutil.rmtree(self.native)
        result = cli("verify", *self.args, expect=(3,))
        self.assertEqual(result["overall"]["status"], "UNKNOWN")
        self.assertEqual(result["working_project"]["relationship"], "UNVERIFIABLE")

    def test_save_noise_keeps_the_working_project_link(self):
        pcb, = self.native.rglob("*.epcb2")
        first, rest = pcb.read_bytes().split(b"\n", 1)
        header, payload = first.rstrip(b"\r").split(b"||", 1)
        metadata = read_json(payload.removesuffix(b"|"))
        metadata["updateTime"] = 987
        first = header + b"||" + canonical(metadata).rstrip(b"\n") + b"|"
        pcb.write_bytes(first + b"\r\n" + rest.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        result = cli("verify", *self.args)
        self.assertEqual(result["working_project"]["relationship"], "SAVE_NOISE")

    def test_unsupported_raw_change_is_unknown(self):
        manifest, = self.native.glob("*.eprj3")
        source = manifest.read_bytes()
        manifest.write_bytes(source.replace(b'"name"', b'"customUnknown":true,"name"', 1))
        result = cli("verify", *self.args, expect=(3,))
        self.assertEqual(result["working_project"]["relationship"], "UNVERIFIABLE")

    def test_offline_receipt_uses_only_historical_evidence(self):
        original = self.receipt.read_bytes()
        shutil.rmtree(self.native)
        verified = cli("receipt", "check", "--receipt", str(self.receipt), *self.args)
        self.assertTrue(verified["receipt_matches"])
        self.assertEqual(verified["verification_mode"], "HISTORICAL_RECEIPT")
        self.assertIsNone(verified["working_project"])
        self.assertEqual(self.receipt.read_bytes(), original)
        self.assertFalse((self.run / "verification.json").exists())

    def test_preflight_blocks_unrecorded_changes_between_editor_steps(self):
        script = self.run / "next.js"
        script.write_text("return true;", encoding="utf-8")
        args = Namespace(run=str(self.run), code_file=str(script), claims=None,
                         action="fixture", no_record=False, wait=[], timeout=1000,
                         observation_out=None)
        with patch("eda_sentinel.cli.run_code", return_value={"ok": True}) as editor:
            code, _ = do_editor_step(args)
            self.assertEqual(code, 0)
            editor.assert_called_once()
            editor.reset_mock()
            previous_trace = (self.run / "trace.jsonl").read_bytes()
            edit(self.native, "x_mil", "R11", 999)
            code, details = do_editor_step(args)
            self.assertEqual(code, 2)
            self.assertEqual(details["reference_revision"], "R02")
            self.assertEqual(details["unrecorded_changes"][0]["after"], "999")
            editor.assert_not_called()
        self.assertEqual((self.run / "trace.jsonl").read_bytes(), previous_trace)
        self.assertFalse((self.run / "revisions/R03").exists())
