"""MCP protocol, trust-boundary and end-to-end tests (offline)."""

import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

from eda_sentinel.mcp_common import TRACE_SCHEMA
from eda_sentinel.model import canonical, digest, raw_hash
from eda_sentinel.operations import apply_operation
from tests.mcp_harness import (ROOT, Workspace, run_cli, sch_change)

TOOL_NAMES = {
    "task_create", "task_get", "run_start", "run_status", "snapshot_capture",
    "apply_native_operation", "editor_step", "semantic_diff", "evidence_locate",
    "verify", "receipt_save", "receipt_get", "server_status",
}


def tree_hashes(root):
    result = {}
    for path in sorted(Path(root).rglob("*")):
        if path.is_file():
            result[path.relative_to(root).as_posix()] = raw_hash(path.read_bytes())
    return result


class McpCase(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace(prefix="mcp-test-")
        self.addCleanup(self.ws.cleanup)

    def client(self, debug=False):
        client = self.ws.client(debug=debug)
        response = client.initialize()
        self.assertIn("result", response, response)
        return client

    def bootstrap(self, name="task-a", task_id="T-A"):
        client = self.client()
        task = self.ws.create_task(client, name=name, task_id=task_id)
        self.ws.start_run(client, task)
        return client, task

    def value_change(self, before="10k", after="20k"):
        return sch_change("R11", "value", before, after)

    def assert_tool_error(self, data, code):
        self.assertIs(data.get("ok"), False, data)
        self.assertEqual(data["error"]["code"], code, data)
        return data["error"]

    def read_trace(self):
        path = self.ws.trace_dir / "trace.jsonl"
        self.assertTrue(path.is_file())
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip()]


class ProtocolTests(McpCase):
    def test_initialize_and_tool_catalog(self):
        client = self.ws.client(enable_test_tools=False)
        self.assertEqual(client.request("server/discover")["error"]["code"], -32601)
        self.assertIn("result", client.initialize())
        tools = client.request("tools/list")["result"]["tools"]
        names = {tool["name"] for tool in tools}
        self.assertEqual(names, TOOL_NAMES)
        for tool in tools:
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertIn("description", tool)
            self.assertIsInstance(tool.get("annotations", {}).get("readOnlyHint"), bool)
            self.assertNotIn("shell", tool["name"])
        verify_tool = next(tool for tool in tools if tool["name"] == "verify")
        self.assertTrue(verify_tool["annotations"]["readOnlyHint"])
        save = next(tool for tool in tools if tool["name"] == "receipt_save")
        self.assertEqual(save["annotations"], {"readOnlyHint": False, "destructiveHint": False,
                                               "idempotentHint": True, "openWorldHint": False})
        self.assertIn("pin_set", verify_tool["inputSchema"]["properties"])
        self.assertNotIn("scope_sha256", verify_tool["inputSchema"]["properties"])
        self.assertNotIn("trace_head", verify_tool["inputSchema"]["properties"])
        status = client.tool_data("server_status")
        self.assertTrue(status["ok"])
        self.assertTrue(status["trace"]["chain_valid"])
        self.assertEqual(status["server"]["protocol_versions"][0], "2025-11-25")
        self.assertEqual(client.pollution, [])
        self.assertEqual(client.close(), 0)

    def test_calls_before_initialize_are_rejected(self):
        client = self.ws.client()
        self.assertEqual(client.call_tool("server_status")["error"]["code"], -32002)
        self.assertEqual(client.request("tools/list")["error"]["code"], -32002)
        self.assertIn("result", client.initialize())
        self.assertTrue(client.tool_data("server_status")["ok"])
        self.assertEqual(client.close(), 0)

    def test_invalid_parameters_are_protocol_errors(self):
        client = self.client()
        self.assertEqual(client.call_tool("task_get", {})["error"]["code"], -32602)
        self.assertEqual(client.call_tool("task_get", {"task": "x", "extra": 1})["error"]
                         ["code"], -32602)
        self.assertEqual(client.call_tool("no_such_tool", {})["error"]["code"], -32602)
        self.assertEqual(client.call_tool("server_status", {"x": 1})["error"]["code"], -32602)
        self.assertEqual(client.call_tool("apply_native_operation", {
            "task": "x", "run_id": "r", "operation": "delete",
            "designator": "R11"})["error"]["code"], -32602)
        self.assertEqual(client.call_tool("editor_step", {
            "task": "x", "run_id": "r", "code": "x", "timeout_ms": 10})["error"]["code"],
            -32602)
        self.assertFalse((self.ws.root / "x").exists())
        self.assertEqual(client.close(), 0)

    def test_malformed_json_and_invalid_request(self):
        client = self.client()
        client.send_raw("{bad json}\n")
        self.assertEqual(client.wait(None)["error"]["code"], -32700)
        client.send_raw("[]\n")
        self.assertEqual(client.wait(None)["error"]["code"], -32600)
        self.assertEqual(client.request("no/such")["error"]["code"], -32601)
        client.send_raw('{"jsonrpc":"1.0","id":77,"method":"ping"}\n')
        self.assertEqual(client.wait(77)["error"]["code"], -32600)
        self.assertEqual(client.request("ping")["result"], {})
        self.assertEqual(client.close(), 0)

    def test_stdout_is_protocol_only_with_debug_enabled(self):
        client = self.ws.client(debug=True)
        self.assertIn("result", client.initialize())
        self.assertTrue(client.tool_data("server_status")["ok"])
        client.send_raw("{not-json}\n")
        self.assertEqual(client.wait(None)["error"]["code"], -32700)
        self.assertEqual(client.pollution, [])
        self.assertIn("listening", client.stderr_text())
        self.assertEqual(client.close(), 0)

    def test_cancellation_suppresses_read_only_response(self):
        client = self.client()
        request_id = client.send_request("tools/call", {
            "name": "_test_delay", "arguments": {"seconds": 5}})
        time.sleep(0.3)
        client.notify("notifications/cancelled",
                      {"requestId": request_id, "reason": "test"})
        time.sleep(1.0)
        self.assertFalse(client.has_response(request_id))
        self.assertEqual(client.request("ping")["result"], {})
        entries = [entry for entry in self.read_trace()
                   if entry["request_id"] == request_id]
        self.assertEqual(entries[-1]["outcome"], "cancelled")
        self.assertEqual(client.close(), 0)

    def test_stdin_close_shuts_down_cleanly_mid_call(self):
        client = self.client()
        client.send_request("tools/call", {"name": "_test_delay",
                                           "arguments": {"seconds": 2}})
        time.sleep(0.2)
        self.assertEqual(client.close(), 0)
        self.assertEqual(client.pollution, [])

    def test_path_containment_and_pin_names(self):
        client, task = self.bootstrap()
        error = self.assert_tool_error(
            client.tool_data("task_get", {"task": "../outside"}), "PATH_OUTSIDE_ROOT")
        self.assertNotIn(str(self.ws.root), json.dumps(error))
        self.assert_tool_error(
            client.tool_data("task_get", {"task": str(self.ws.base.parent)}),
            "PATH_OUTSIDE_ROOT")
        self.assert_tool_error(client.tool_data("task_create", {
            "project": "../outside", "task_dir": "new-task", "task_id": "T",
            "objective": "o", "executor": "e"}), "PATH_OUTSIDE_ROOT")
        self.assert_tool_error(client.tool_data("verify", {
            "task": "task-a", "pin_set": "../evil"}), "INVALID_PIN_SET")
        self.assert_tool_error(client.tool_data("receipt_get", {
            "task": "task-a", "receipt": "../../outside.json"}),
            "PATH_OUTSIDE_ROOT")
        self.assertEqual(client.close(), 0)

    def test_cross_task_and_run_binding(self):
        client, task_a = self.bootstrap("task-a", "T-A")
        task_b = self.ws.create_task(client, name="task-b", task_id="T-B")
        self.ws.start_run(client, task_b)
        self.ws.apply(client, task_a, "set_value", "R11", value="20k")
        self.ws.apply(client, task_b, "set_value", "R11", value="20k")
        pin_a = self.ws.approve(task_a, [self.value_change()], [self.value_change()],
                                pin_name="A")
        self.ws.approve(task_b, [self.value_change()], [self.value_change()], pin_name="B")
        shutil.copytree(self.ws.run_dir(task_b), self.ws.run_dir(task_a).parent / "run-b")
        status = client.tool_data("run_status", {"task": "task-a", "run_id": "run-b"})
        self.assert_tool_error(status, "CLI_FAILED")
        self.assertIn("not bound", status["error"]["message"])
        verify = client.tool_data("verify", {"task": "task-a", "run_id": "run-b",
                                             "pin_set": "A"})
        self.assert_tool_error(verify, "CLI_FAILED")
        cross = client.tool_data("verify", {"task": "task-a", "run_id": "run-01",
                                            "pin_set": "B"})
        self.assertEqual(cross["overall"]["status"], "UNKNOWN")
        self.assertNotEqual(cross["overall"]["status"], "PASS")
        reverse = client.tool_data("verify", {"task": "task-b", "run_id": "run-01",
                                              "pin_set": "A"})
        self.assertEqual(reverse["overall"]["status"], "UNKNOWN")
        self.assertTrue(pin_a["trace_head"])
        self.assertEqual(client.close(), 0)

    def test_verify_requires_owner_pins_and_rejects_raw_digests(self):
        client, task = self.bootstrap()
        self.ws.apply(client, task, "set_value", "R11", value="20k")
        pin = self.ws.approve(task, [self.value_change()], [self.value_change()],
                              pin_name="A")
        unpinned = client.tool_data("verify", {"task": "task-a", "run_id": "run-01"})
        self.assertEqual(unpinned["overall"]["status"], "UNKNOWN")
        self.assertFalse(unpinned["pins"]["scope_supplied"])
        self.assertIn("SCOPE_UNTRUSTED", unpinned["overall"]["reasons"])
        raw = client.call_tool("verify", {"task": "task-a", "run_id": "run-01",
                                          "scope_sha256": pin["scope_sha256"]})
        self.assertEqual(raw["error"]["code"], -32602)
        raw_head = client.call_tool("verify", {"task": "task-a", "run_id": "run-01",
                                               "trace_head": pin["trace_head"]})
        self.assertEqual(raw_head["error"]["code"], -32602)
        self.assert_tool_error(client.tool_data("verify", {
            "task": "task-a", "run_id": "run-01", "pin_set": "missing"}),
            "PIN_SET_NOT_FOUND")
        self.assertEqual(client.close(), 0)

    def test_duplicate_run_and_noop_operation_are_rejected(self):
        client, task = self.bootstrap()
        duplicate = client.tool_data("run_start", {"task": "task-a", "run_id": "run-01"})
        self.assert_tool_error(duplicate, "CLI_FAILED")
        self.assertNotIn(str(self.ws.root), json.dumps(duplicate))
        self.assertEqual(client.tool_data("run_status", {"task": "task-a",
                                                        "run_id": "run-01"})["revisions"], 1)
        self.assertTrue(self.ws.apply(client, task, "set_value", "R11", value="20k")["ok"])
        noop = self.ws.apply(client, task, "set_value", "R11", value="20k")
        self.assert_tool_error(noop, "OPERATION_REJECTED")
        status = client.tool_data("run_status", {"task": "task-a", "run_id": "run-01"})
        self.assertEqual(status["revisions"], 2)
        self.assertEqual(status["operations"], 1)
        self.assertEqual(client.close(), 0)

    def test_action_trace_is_hash_chained_and_records_errors(self):
        client, task = self.bootstrap()
        self.assertTrue(self.ws.apply(client, task, "set_value", "R11", value="20k")["ok"])
        client.tool_data("run_start", {"task": "task-a", "run_id": "run-01"})
        entries = self.read_trace()
        previous = None
        for index, entry in enumerate(entries):
            self.assertEqual(entry["schema"], TRACE_SCHEMA)
            self.assertEqual(entry["seq"], index)
            self.assertEqual(entry["previous"], previous)
            body = {key: value for key, value in entry.items() if key != "entry_hash"}
            self.assertEqual(entry["entry_hash"], digest(body))
            previous = entry["entry_hash"]
        apply_entry = next(entry for entry in entries
                           if entry["tool"] == "apply_native_operation")
        self.assertEqual(apply_entry["outcome"], "ok")
        self.assertEqual(apply_entry["params_summary"]["designator"], "R11")
        self.assertEqual(apply_entry["params_summary"]["value"], "20k")
        self.assertIsNotNone(apply_entry["params_hash"])
        self.assertIsNotNone(apply_entry["result_hash"])
        error_entry = next(entry for entry in entries
                           if entry["tool"] == "run_start" and entry["outcome"] == "error")
        self.assertEqual(error_entry["error"]["code"], "CLI_FAILED")
        self.assertNotIn(str(self.ws.root), self.ws.trace_dir.joinpath(
            "trace.jsonl").read_text(encoding="utf-8"))
        status = client.tool_data("server_status")
        entries = self.read_trace()
        self.assertEqual(status["trace"]["trace_head"], entries[-1]["previous"])
        self.assertTrue(status["trace"]["chain_valid"])
        self.assertEqual(client.close(), 0)

    def test_corrupt_action_trace_fails_closed(self):
        client = self.client()
        client.close()
        path = self.ws.trace_dir / "trace.jsonl"
        lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
                 if line.strip()]
        self.assertTrue(lines)
        lines[0]["outcome"] = "forged"
        path.write_bytes(b"\n".join(canonical(record) for record in lines))
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(ROOT) + os.pathsep + environment.get(
            "PYTHONPATH", "")
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        process = subprocess.run(
            [sys.executable, "-B", "-m", "eda_sentinel.mcp_server",
             "--root", str(self.ws.root), "--trace-dir", str(self.ws.trace_dir)],
            cwd=ROOT, env=environment, input="", capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=30)
        self.assertEqual(process.returncode, 2)
        self.assertIn("trace", process.stderr.lower())

    def test_editor_step_preflight_and_limits(self):
        client, task = self.bootstrap()
        large = client.tool_data("editor_step", {
            "task": "task-a", "run_id": "run-01", "code": "x" * 50000})
        self.assert_tool_error(large, "CODE_REJECTED")
        self.assertFalse((self.ws.run_dir(task) / "mcp").exists())
        apply_operation(self.ws.run_dir(task) / "native", "set_value", "R11", value="15k")
        drift = client.tool_data("editor_step", {
            "task": "task-a", "run_id": "run-01", "code": "return 1;"})
        error = self.assert_tool_error(drift, "WORKING_PROJECT_DRIFT")
        self.assertTrue(any(change["key"].endswith('"value"]')
                            for change in error["details"]["unrecorded_changes"]))
        self.assertFalse((self.ws.run_dir(task) / "editor-log.json").exists())
        self.assertEqual(client.close(), 0)

    def test_task_get_is_read_only(self):
        client, task = self.bootstrap()
        self.ws.apply(client, task, "set_value", "R11", value="20k")
        self.ws.approve(task, [self.value_change()], [self.value_change()], pin_name="A")
        before = tree_hashes(task)
        data = client.tool_data("task_get", {"task": "task-a"})
        after = tree_hashes(task)
        self.assertTrue(data["ok"])
        self.assertEqual(data["intent"]["task_id"], data["task"]["task_id"])
        self.assertTrue(data["intent_hash"])
        self.assertTrue(data["approval"]["scope"]["pin_matches"])
        self.assertEqual(data["approval"]["scope"]["changes"][0]["after"], "20k")
        self.assertEqual(before, after)
        self.assertNotIn(str(self.ws.root), json.dumps(data))
        self.assertEqual(client.close(), 0)


class WorkflowTests(McpCase):
    def test_a_approved_change_passes_and_receipt_recomputes(self):
        client, task = self.bootstrap()
        self.assertTrue(self.ws.apply(client, task, "set_value", "R11", value="20k")["ok"])
        pin = self.ws.approve(task, [self.value_change()], [self.value_change()],
                              pin_name="A")
        verify = client.tool_data("verify", {"task": "task-a", "run_id": "run-01",
                                             "pin_set": "A"})
        self.assertEqual(verify["current"], "PASS")
        self.assertEqual(verify["history"], "PASS")
        self.assertEqual(verify["overall"]["status"], "PASS")
        self.assertEqual(verify["overall"]["exit_code"], 0)
        self.assertEqual(verify["fulfillment"], "FULFILLED")
        self.assertTrue(verify["overall"]["trace_verified"])
        self.assertTrue(verify["overall"]["scope_verified"])
        self.assertNotIn(str(self.ws.root), json.dumps(verify))
        saved = client.tool_data("receipt_save", {
            "task": "task-a", "run_id": "run-01", "pin_set": "A"})
        self.assertTrue(saved["ok"], saved)
        self.assertEqual(saved["receipt_sha256"], verify["receipt_sha256"])
        receipt = client.tool_data("receipt_get", {
            "task": "task-a", "run_id": "run-01", "pin_set": "A"})
        self.assertTrue(receipt["matches"])
        self.assertEqual(receipt["overall"]["status"], "PASS")
        receipt_path = self.ws.root / receipt["receipt_path"]
        self.assertEqual(receipt["receipt_sha256"], raw_hash(receipt_path.read_bytes()))
        self.assertEqual(receipt["receipt_document"]["overall"]["status"], "PASS")
        code, payload = run_cli(
            "receipt", "check", "--receipt", str(receipt_path), "--task", str(task),
            "--run", str(self.ws.run_dir(task)),
            "--scope-sha256", pin["scope_sha256"],
            "--requirements-sha256", pin["requirements_sha256"],
            "--trace-head", pin["trace_head"],
            "--operation-registry", str(self.ws.pins / "registry.json"), expect=(0,))
        self.assertTrue(payload["receipt_matches"])
        self.assertEqual(client.close(), 0)

    def test_b_unauthorized_move_blocks(self):
        client, task = self.bootstrap()
        self.assertTrue(self.ws.apply(client, task, "set_value", "R11", value="20k")["ok"])
        self.assertTrue(self.ws.apply(client, task, "move_pcb", "R11", x_mil=999)["ok"])
        self.ws.approve(task, [self.value_change()], [self.value_change()], pin_name="B")
        verify = client.tool_data("verify", {"task": "task-a", "run_id": "run-01",
                                             "pin_set": "B"})
        self.assertEqual(verify["current"], "BLOCK")
        self.assertEqual(verify["history"], "BLOCK")
        self.assertEqual(verify["overall"]["status"], "BLOCK")
        self.assertEqual(verify["overall"]["exit_code"], 2)
        self.assertTrue(any("x_mil" in change["key"] for change in verify["violations"]))
        self.assertEqual(verify["fulfillment"], "FULFILLED")
        saved = client.tool_data("receipt_save", {
            "task": "task-a", "run_id": "run-01", "pin_set": "B"})
        self.assertTrue(saved["ok"], saved)
        self.assertEqual(saved["receipt_sha256"], verify["receipt_sha256"])
        receipt = client.tool_data("receipt_get", {
            "task": "task-a", "run_id": "run-01", "pin_set": "B"})
        self.assertTrue(receipt["matches"])
        self.assertEqual(receipt["overall"]["status"], "BLOCK")
        self.assertEqual(client.close(), 0)

    def test_c_missing_observation_is_unknown(self):
        client, task = self.bootstrap()
        self.assertTrue(self.ws.apply(client, task, "set_value", "R11", value="20k")["ok"])
        self.ws.approve(task, [self.value_change()], [self.value_change()], pin_name="C")
        self.ws.delete_observation(task, 0)
        verify = client.tool_data("verify", {"task": "task-a", "run_id": "run-01",
                                             "pin_set": "C"})
        self.assertEqual(verify["current"], "PASS")
        self.assertEqual(verify["history"], "UNKNOWN")
        self.assertEqual(verify["overall"]["status"], "UNKNOWN")
        self.assertEqual(verify["overall"]["exit_code"], 3)
        self.assertTrue(verify["observation_problems"])
        self.assertEqual(verify["fulfillment"], "FULFILLED")
        saved = client.tool_data("receipt_save", {
            "task": "task-a", "run_id": "run-01", "pin_set": "C"})
        self.assertTrue(saved["ok"], saved)
        self.assertEqual(saved["receipt_sha256"], verify["receipt_sha256"])
        receipt = client.tool_data("receipt_get", {
            "task": "task-a", "run_id": "run-01", "pin_set": "C"})
        self.assertTrue(receipt["matches"])
        self.assertEqual(receipt["overall"]["status"], "UNKNOWN")
        diff = client.tool_data("semantic_diff", {
            "task": "task-a", "run_id": "run-01", "pin_set": "C"})
        self.assertEqual(diff["evidence_status"], "PIN_INVALID")
        self.assertEqual([item["level"] for item in diff["localization"]], ["INTERVAL"])
        self.assertTrue(any("does not verify" in item for item in diff["unknown"]))
        self.assertEqual(client.close(), 0)

    def test_c2_confirmed_violation_beats_gap(self):
        client, task = self.bootstrap()
        self.assertTrue(self.ws.apply(client, task, "set_value", "R11", value="20k")["ok"])
        self.assertTrue(self.ws.apply(client, task, "move_pcb", "R11", x_mil=999)["ok"])
        self.ws.approve(task, [self.value_change()], [self.value_change()], pin_name="C2")
        self.ws.delete_observation(task, 1)
        verify = client.tool_data("verify", {"task": "task-a", "run_id": "run-01",
                                             "pin_set": "C2"})
        self.assertEqual(verify["current"], "BLOCK")
        self.assertEqual(verify["history"], "BLOCK")
        self.assertEqual(verify["overall"]["status"], "BLOCK")
        self.assertEqual(verify["overall"]["exit_code"], 2)
        self.assertTrue(verify["observation_problems"])
        self.assertTrue(any("x_mil" in change["key"] for change in verify["violations"]))
        saved = client.tool_data("receipt_save", {
            "task": "task-a", "run_id": "run-01", "pin_set": "C2"})
        self.assertTrue(saved["ok"], saved)
        self.assertEqual(saved["receipt_sha256"], verify["receipt_sha256"])
        receipt = client.tool_data("receipt_get", {
            "task": "task-a", "run_id": "run-01", "pin_set": "C2"})
        self.assertTrue(receipt["matches"])
        self.assertEqual(receipt["overall"]["status"], "BLOCK")
        self.assertEqual(client.close(), 0)

    def test_semantic_diff_and_evidence_locate(self):
        client, task = self.bootstrap()
        self.ws.apply(client, task, "set_value", "R11", value="20k")
        self.ws.apply(client, task, "move_pcb", "R11", x_mil=999)
        self.ws.approve(task, [self.value_change()], [self.value_change()], pin_name="B")
        pinned = client.tool_data("semantic_diff", {
            "task": "task-a", "run_id": "run-01", "pin_set": "B"})
        self.assertEqual(pinned["evidence_status"], "PINNED_VERIFIED")
        self.assertTrue(pinned["trace_verified"])
        self.assertEqual([item["level"] for item in pinned["localization"]],
                         ["OPERATION", "OPERATION"])
        unpinned = client.tool_data("semantic_diff", {"task": "task-a", "run_id": "run-01"})
        self.assertEqual(unpinned["evidence_status"], "UNPINNED")
        self.assertEqual({item["level"] for item in unpinned["localization"]},
                         {"INTERVAL"})
        locate = client.tool_data("evidence_locate", {
            "task": "task-a", "run_id": "run-01", "designator": "R11", "pin_set": "B"})
        self.assertEqual(len(locate["localization"]), 2)
        for item in locate["localization"]:
            self.assertEqual(item["level"], "OPERATION")
            self.assertTrue(item["evidence"])
            self.assertTrue(item["evidence"][0]["observation"].startswith("observations/"))
            self.assertEqual(len(item["revision_paths"]), 2)
        self.assertNotIn(str(self.ws.root), json.dumps(locate))
        self.assertEqual(client.close(), 0)

    def test_unknown_localization_for_evidence_gap(self):
        client, task = self.bootstrap("task-gap", "T-GAP")
        native = self.ws.run_dir(task) / "native"
        shutil.copyfile(native / "Page.esch2", native / "Extra.esch2")
        first = client.tool_data("snapshot_capture", {"task": "task-gap",
                                                      "run_id": "run-01"})
        self.assertEqual(first["revision"], 1)
        self.assertFalse(first["comparable"])
        (native / "Extra.esch2").unlink()
        second = client.tool_data("snapshot_capture", {"task": "task-gap",
                                                       "run_id": "run-01"})
        self.assertEqual(second["revision"], 2)
        self.assertTrue(second["comparable"])
        diff = client.tool_data("semantic_diff", {"task": "task-gap", "run_id": "run-01"})
        unknowns = [item for item in diff["localization"] if item["level"] == "UNKNOWN"]
        self.assertTrue(unknowns)
        self.assertTrue(any(item["change"] is None for item in unknowns))
        locate = client.tool_data("evidence_locate", {"task": "task-gap",
                                                      "run_id": "run-01"})
        self.assertTrue(any(item["level"] == "UNKNOWN"
                            for item in locate["localization"]))
        self.assertEqual(client.close(), 0)

    def test_receipt_mismatch_after_evidence_tamper(self):
        client, task = self.bootstrap()
        self.ws.apply(client, task, "set_value", "R11", value="20k")
        self.ws.approve(task, [self.value_change()], [self.value_change()], pin_name="A")
        self.assertTrue(client.tool_data("receipt_save", {
            "task": "task-a", "run_id": "run-01", "pin_set": "A"})["ok"])
        self.assertTrue(client.tool_data("receipt_get", {
            "task": "task-a", "run_id": "run-01", "pin_set": "A"})["matches"])
        revision = self.ws.run_dir(task) / "revisions" / "R01"
        original = (revision / "Page.esch2").read_bytes()
        try:
            apply_operation(revision, "set_value", "R11", value="21k")
            mismatch = client.tool_data("receipt_get", {
                "task": "task-a", "run_id": "run-01", "pin_set": "A"})
            self.assert_tool_error(mismatch, "RECEIPT_MISMATCH")
            self.assertNotIn(str(self.ws.root), json.dumps(mismatch))
        finally:
            (revision / "Page.esch2").write_bytes(original)
        restored = client.tool_data("receipt_get", {
            "task": "task-a", "run_id": "run-01", "pin_set": "A"})
        self.assertTrue(restored["matches"])
        self.assertEqual(restored["overall"]["status"], "PASS")
        self.assertEqual(client.close(), 0)


if __name__ == "__main__":
    unittest.main()
