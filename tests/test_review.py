import copy
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from eda_sentinel.model import read_json, write_json
from eda_sentinel.review import (ReviewContractError, build_review, render_html,
                                 validate_review)
from eda_sentinel.review.render import embed_json
from tests.fixtures import edit

ROOT = Path(__file__).resolve().parents[1]
DEMOS = ROOT / "demos"
EXPECTED = {"A": ("PASS", 0), "B": ("BLOCK", 2), "C": ("UNKNOWN", 3), "C2": ("BLOCK", 2)}


def run_cli(*args, expect=(0,)):
    process = subprocess.run([sys.executable, "-m", "eda_sentinel", *map(str, args)],
                             cwd=ROOT, capture_output=True, text=True,
                             encoding="utf-8", errors="replace")
    lines = [line for line in process.stdout.splitlines() if line.strip()]
    payload = json.loads(lines[-1]) if lines else None
    if process.returncode not in expect:
        raise AssertionError(f"command failed ({process.returncode}): {' '.join(map(str, args))}\n"
                             f"stdout: {process.stdout}\nstderr: {process.stderr}")
    return payload, process


def demo_folder(identifier):
    return sorted(DEMOS.glob(f"{identifier}-*"))[0]


def build_for_demo(identifier, **kwargs):
    demo = demo_folder(identifier)
    return build_review(demo / "task", owner_pins=demo / "owner-pins/pins.json", **kwargs)


def tree_hashes(root: Path):
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*")) if path.is_file()}


def embedded_document(html: str):
    match = re.search(r'<script type="application/json" id="review-data">(.*?)</script>',
                      html, re.S)
    if match is None:
        raise AssertionError("embedded review data was not found")
    return json.loads(match.group(1))


class VerdictParityTests(unittest.TestCase):
    def test_every_demo_matches_the_core_engine_receipt(self):
        for identifier, (status, exit_code) in EXPECTED.items():
            with self.subTest(demo=identifier):
                demo = demo_folder(identifier)
                verified, _ = run_cli("demo", "verify", "--demo", demo)
                document = build_for_demo(identifier)
                receipt = verified["receipt"]
                self.assertEqual(document["receipt"]["recomputed"]["document"], receipt)
                self.assertEqual(document["overview"]["overall"], receipt["overall"])
                self.assertEqual(document["overview"]["current"], receipt["current"])
                self.assertEqual(document["overview"]["history"], receipt["history"])
                self.assertEqual(document["overview"]["task_fulfillment"],
                                 receipt["fulfillment"])
                self.assertEqual(document["overview"]["overall"]["status"], status)
                self.assertEqual(document["overview"]["overall"]["exit_code"], exit_code)
                self.assertEqual(document["receipt"]["verification"], "MATCH")

    def test_report_cli_json_and_html_are_the_same_document(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            html_path, json_path = root / "review.html", root / "review.json"
            payload, _ = run_cli("report", "build", "--task",
                                 demo_folder("B") / "task", "--owner-pins",
                                 demo_folder("B") / "owner-pins/pins.json",
                                 "--out", html_path, "--json-out", json_path)
            self.assertEqual(payload["overall"], "BLOCK")
            self.assertEqual(payload["verdict_exit_code"], 2)
            document = read_json(json_path.read_bytes())
            html = html_path.read_text(encoding="utf-8")
            self.assertEqual(embedded_document(html), document)
            self.assertEqual(document["overview"]["overall"]["status"], "BLOCK")
            self.assertIn("application/json", html)
            self.assertNotIn("http://", html)
            self.assertNotIn("https://", html)
            self.assertNotIn("innerHTML", html)
            self.assertNotIn("<img src=", html)

    def test_output_paths_cannot_touch_evidence(self):
        demo = demo_folder("A")
        task = demo / "task"
        with tempfile.TemporaryDirectory() as temporary:
            existing = Path(temporary) / "exists.html"
            existing.write_text("x", encoding="utf-8")
            _, process = run_cli("report", "build", "--task", task, "--owner-pins",
                                 demo / "owner-pins/pins.json", "--out", existing,
                                 expect=(1,))
            self.assertIn("already exists", process.stderr)
            inside = task / "forbidden-report.html"
            _, process = run_cli("report", "build", "--task", task, "--owner-pins",
                                 demo / "owner-pins/pins.json", "--out", inside,
                                 expect=(1,))
            self.assertIn("must not be written inside", process.stderr)
            self.assertFalse(inside.exists())
            same = Path(temporary) / "same.html"
            _, process = run_cli("report", "build", "--task", task, "--owner-pins",
                                 demo / "owner-pins/pins.json", "--out", same,
                                 "--json-out", same, expect=(1,))
            self.assertIn("different files", process.stderr)
            _, process = run_cli("report", "build", "--task", task, "--owner-pins",
                                 demo / "owner-pins/pins.json", expect=(1,))
            self.assertIn("requires --out", process.stderr)


class ScenarioTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.demo = self.root / "demo-a"
        shutil.copytree(demo_folder("A"), self.demo)
        self.task = self.demo / "task"
        self.run = self.task / "runs/run-01"
        self.pins = self.demo / "owner-pins/pins.json"

    def build(self, **kwargs):
        return build_review(self.task, owner_pins=self.pins, **kwargs)

    def test_generation_is_read_only(self):
        before = tree_hashes(self.task)
        document = self.build()
        html = render_html(document)
        self.assertIn(document["schema"], html)
        self.assertEqual(tree_hashes(self.task), before)
        self.assertFalse((self.task / "report.html").exists())

    def test_no_trusted_pins_fails_closed(self):
        document = build_review(self.task)
        overview = document["overview"]
        self.assertEqual(overview["scope_trust"]["state"], "UNTRUSTED")
        self.assertEqual(overview["overall"]["status"], "UNKNOWN")
        self.assertEqual(document["receipt"]["verification"], "NOT_CHECKED")
        codes = {gap["code"] for gap in overview["evidence_gaps"]}
        self.assertIn("SCOPE_UNTRUSTED", codes)
        self.assertIn("RECEIPT_NOT_CHECKED", codes)
        self.assertFalse(any(change["authorization"] == "APPROVED"
                             for change in document["changes"]))

    def test_receipt_mismatch_is_flagged_without_rewriting_verdicts(self):
        receipt = self.run / "receipts/run-01.receipt.json"
        document = read_json(receipt.read_bytes())
        document["intent_hash"] = "0" * 64
        write_json(receipt, document)
        report = self.build()
        self.assertEqual(report["receipt"]["verification"], "MISMATCH")
        self.assertEqual(report["overview"]["overall"]["status"], "PASS")
        codes = {gap["code"] for gap in report["overview"]["evidence_gaps"]}
        self.assertIn("RECEIPT_MISMATCH", codes)

    def test_working_project_drift_is_separate_from_the_receipt(self):
        edit(self.run / "native", "x_mil", "R11", 999)
        report = self.build()
        self.assertEqual(report["overview"]["overall"]["status"], "PASS")
        self.assertEqual(report["overview"]["working_project"]["status"], "SEMANTIC_DRIFT")
        self.assertEqual(report["overview"]["working_project"]["overall"]["status"], "BLOCK")
        self.assertEqual(report["receipt"]["verification"], "MATCH")
        codes = {gap["code"] for gap in report["overview"]["evidence_gaps"]}
        self.assertIn("WORKING_PROJECT_DRIFT", codes)

    def test_missing_observation_is_explicit_and_fails_closed(self):
        (self.run / "observations/00.json").unlink()
        report = self.build()
        overview = report["overview"]
        self.assertEqual(overview["trace_trust"]["state"], "UNVERIFIED")
        self.assertTrue(overview["trace_trust"]["observation_problems"])
        self.assertEqual(overview["overall"]["status"], "UNKNOWN")
        self.assertEqual(report["receipt"]["verification"], "MISMATCH")
        codes = {gap["code"] for gap in overview["evidence_gaps"]}
        self.assertIn("OBSERVATION_UNUSABLE", codes)
        self.assertIn("OBSERVATION_MISSING", codes)
        operation, = report["timeline"]["edges"][0]["operations"]
        self.assertFalse(operation["usable"])
        self.assertFalse(operation["verified"])

    def test_missing_receipt_is_explicit(self):
        (self.run / "receipts/run-01.receipt.json").unlink()
        report = self.build()
        self.assertEqual(report["receipt"]["verification"], "MISSING")
        self.assertFalse(report["receipt"]["stored"]["available"])
        self.assertIsNone(report["receipt"]["independent_recheck"])
        self.assertEqual(report["overview"]["overall"]["status"], "PASS")
        codes = {gap["code"] for gap in report["overview"]["evidence_gaps"]}
        self.assertIn("RECEIPT_MISSING", codes)

    def test_off_schema_stored_receipt_is_reported_as_mismatch(self):
        receipt = self.run / "receipts/run-01.receipt.json"
        write_json(receipt, {"schema": "eda-sentinel.receipt/1", "note": "older claim"})
        report = self.build()
        self.assertEqual(report["receipt"]["verification"], "MISMATCH")
        self.assertEqual(report["receipt"]["stored"]["document"],
                         {"schema": "eda-sentinel.receipt/1", "note": "older claim"})
        self.assertEqual(report["overview"]["overall"]["status"], "PASS")

    def test_malformed_stored_receipt_is_invalid_not_a_build_failure(self):
        receipt = self.run / "receipts/run-01.receipt.json"
        receipt.write_text("not json\n", encoding="utf-8")
        report = self.build()
        self.assertEqual(report["receipt"]["verification"], "INVALID")
        self.assertIsNone(report["receipt"]["stored"]["document"])
        self.assertTrue(report["receipt"]["stored"]["parse_error"])
        self.assertIn("RECEIPT_INVALID",
                      {gap["code"] for gap in report["overview"]["evidence_gaps"]})

    def test_untrusted_trace_head_hint_is_displayed_but_does_not_break_validation(self):
        (self.run / "trace.head").write_text('{"head":"not-a-sha256"}\n', encoding="utf-8")
        report = self.build()
        self.assertEqual(report["run"]["trace_head_hint"], "not-a-sha256")
        self.assertEqual(report["overview"]["trace_trust"]["recorded_head_hint"], "not-a-sha256")
        self.assertEqual(report["overview"]["trace_trust"]["state"], "VERIFIED")


class ContractAndEscapingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = build_for_demo("A")

    def test_valid_document_and_schema(self):
        self.assertIs(validate_review(self.document), self.document)
        self.assertEqual(self.document["schema"], "eda-sentinel.review/1")
        self.assertEqual(len(self.document["timeline"]["edges"]),
                         len(self.document["timeline"]["revisions"]) - 1)

    def test_contract_rejects_structural_and_semantic_tampering(self):
        cases = []
        document = copy.deepcopy(self.document)
        document["overview"]["overall"]["exit_code"] = 3
        cases.append(document)
        document = copy.deepcopy(self.document)
        del document["task"]["task_id"]
        cases.append(document)
        document = copy.deepcopy(self.document)
        document["overview"]["overall"]["status"] = "MAYBE"
        cases.append(document)
        document = copy.deepcopy(self.document)
        document["overview"]["scope_trust"]["state"] = "NOT_SUPPLIED"
        cases.append(document)
        document = copy.deepcopy(self.document)
        document["timeline"]["edges"].pop()
        cases.append(document)
        document = copy.deepcopy(self.document)
        document["receipt"]["stored"]["sha256"] = "1" * 64
        cases.append(document)
        for index, case in enumerate(cases):
            with self.subTest(case=index):
                with self.assertRaises(ReviewContractError):
                    validate_review(case)

    def test_special_characters_round_trip_and_never_become_markup(self):
        document = copy.deepcopy(self.document)
        payload = '<script>alert("x")</script> & "quoted" \u2028 <img src=x onerror=alert(1)>'
        document["intent"]["objective"] = payload
        document["task"]["task_id"] = "<script>title</script>"
        document["changes"][0]["before"] = payload
        document["changes"][0]["after"] = "</script><script>alert(2)</script>"
        html = render_html(document)
        embedded = embedded_document(html)
        self.assertEqual(embedded["intent"]["objective"], payload)
        self.assertEqual(embedded["changes"][0]["before"], payload)
        self.assertEqual(embedded["changes"][0]["after"], "</script><script>alert(2)</script>")
        self.assertNotIn("<script>alert(", html)
        self.assertNotIn("<img src=x", html)
        self.assertIn("&lt;script&gt;title&lt;/script&gt;", html)
        self.assertNotIn("innerHTML", html)
        self.assertNotIn("fetch(", html)
        self.assertNotIn("XMLHttpRequest", html)

    def test_embed_json_escapes_json_and_html_separators(self):
        value = {"a": "<script> & > \u2028 \u2029", "b": True}
        encoded = embed_json(value)
        self.assertEqual(json.loads(encoded), value)
        self.assertNotIn("<", encoded)
        self.assertNotIn(">", encoded)
        self.assertNotIn("&", encoded)
        self.assertNotIn("\u2028", encoded)
        self.assertNotIn("\u2029", encoded)

    def test_f11_review_text_is_not_processed_as_template(self):
        for objective in ("{{TITLE}}", "{{CSS}}", "{{DATA}}", "{{JS}}",
                          '</script> <b>工程</b> & "double" \'single\' \u2028 \u2029'):
            with self.subTest(objective=objective):
                document = copy.deepcopy(self.document)
                document["task"]["objective"] = objective
                validate_review(document)
                heading = f"{{{{TITLE}}}} {{{{CSS}}}} {{{{DATA}}}} {{{{JS}}}} <工程>"
                rendered = render_html(document, title=heading)
                self.assertEqual(embedded_document(rendered), document)
                self.assertIn("<title>{{TITLE}} {{CSS}} {{DATA}} {{JS}} &lt;工程&gt;</title>",
                              rendered)
                self.assertNotIn("</script> <b>工程</b>", rendered)


if __name__ == "__main__":
    unittest.main()
