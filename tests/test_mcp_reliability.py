"""P2-R2 regression tests on project-owned fixtures and disposable directories."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from eda_sentinel.model import digest, write_json
from tests.mcp_client import McpClient
from tests.test_mcp import McpCase, tree_hashes


class TraceRecoveryTests(McpCase):
    def default_client(self):
        client = McpClient(self.ws.root, enable_test_tools=False).start()
        self.ws.clients.append(client)
        return client

    def test_f08_two_sessions_and_reconnect_after_graceful_and_forced_exit(self):
        first = self.default_client()
        second = self.default_client()
        for client in (first, second):
            self.assertIn("result", client.initialize())
            client.request("tools/list")
        pending = [client.send_request("tools/call", {"name": "server_status"})
                   for client in (first, second)]
        for client, request in zip((first, second), pending):
            self.assertTrue(client.wait(request)["result"]["structuredContent"]["trace"]["chain_valid"])
        self.assertEqual(first.close(), 0)
        third = self.default_client()
        self.assertIn("result", third.initialize())
        self.assertTrue(third.tool_data("server_status")["trace"]["chain_valid"])
        second.process.kill()
        self.assertNotEqual(second.close(), 0)
        fourth = self.default_client()
        self.assertIn("result", fourth.initialize())
        self.assertTrue(fourth.tool_data("server_status")["trace"]["chain_valid"])
        third.close()
        fourth.close()
        directory = self.ws.root / ".mcp-trace"
        rows = [json.loads(line) for line in (directory / "trace.jsonl").read_bytes().splitlines()]
        previous = None
        for index, row in enumerate(rows):
            self.assertEqual((row["seq"], row["previous"]), (index, previous))
            previous = row.pop("entry_hash")
            self.assertEqual(digest(row), previous)
        head = json.loads((directory / "head.json").read_bytes())
        self.assertEqual((head["entries"], head["head"]), (len(rows), previous))

    def test_f08_recovers_complete_append_with_stale_head_and_imports_clean_legacy_chain(self):
        self.client().close()
        head = self.ws.trace_dir / "head.json"
        trace = self.ws.trace_dir / "trace.jsonl"
        lock = self.ws.trace_dir / "trace.lock"
        # A P2-R1 trace has the same entries and head but no lock marker.
        lock.unlink()
        client = self.client()
        self.assertTrue(client.tool_data("server_status")["trace"]["chain_valid"])
        anchor = head.read_bytes()
        self.assertTrue(client.tool_data("server_status")["trace"]["chain_valid"])
        client.close()
        recovered_prefix = trace.read_bytes()
        head.write_bytes(anchor)
        client = self.client()
        self.assertTrue(client.tool_data("server_status")["trace"]["chain_valid"])
        client.close()
        self.assertTrue(trace.read_bytes().startswith(recovered_prefix))

    def test_f08_missing_and_partial_evidence_fails_closed(self):
        client = self.client()
        self.assertTrue(client.tool_data("server_status")["trace"]["chain_valid"])
        trace = self.ws.trace_dir / "trace.jsonl"
        head = self.ws.trace_dir / "head.json"
        before = (trace.read_bytes(), head.read_bytes())
        trace.unlink()
        response = client.call_tool("server_status")
        self.assertEqual(response["error"]["data"]["code"], "TRACE_INVALID")
        client.close()
        for trace_bytes, head_bytes in ((None, before[1]), (before[0], None),
                                       (None, None), (before[0] + b"{", before[1]),
                                       (b"", before[1])):
            with self.subTest(trace=trace_bytes is not None, head=head_bytes is not None):
                for path, data in zip((trace, head), (trace_bytes, head_bytes)):
                    if data is None:
                        path.unlink(missing_ok=True)
                    else:
                        path.write_bytes(data)
                process = subprocess.run(
                    [sys.executable, "-B", "-m", "eda_sentinel.mcp_server",
                     "--root", str(self.ws.root), "--trace-dir", str(self.ws.trace_dir)],
                    cwd=Path(__file__).resolve().parents[1], input=b"", capture_output=True,
                    timeout=15)
                self.assertEqual(process.returncode, 2, process.stderr)
                self.assertEqual(process.stdout, b"")
                for path, data in zip((trace, head), (trace_bytes, head_bytes)):
                    self.assertEqual(path.read_bytes() if path.exists() else None, data)


class EvidenceSafetyTests(McpCase):
    def test_f09_read_only_verify_and_create_only_receipt(self):
        client, task = self.bootstrap()
        self.assertTrue(self.ws.apply(client, task, "set_value", "R11", value="20k")["ok"])
        self.ws.approve(task, [self.value_change()], [self.value_change()], pin_name="A")
        args = {"task": "task-a", "run_id": "run-01"}
        pinned = {**args, "pin_set": "A"}
        run = self.ws.run_dir(task)
        receipt_path = run / "receipts/run-01.receipt.json"
        self.assertEqual(client.call_tool("receipt_save", args)["error"]["code"], -32602)
        write_json(self.ws.pins / "wrong.json",
                   {**json.loads((self.ws.pins / "A.json").read_bytes()), "scope_sha256": "a" * 64})
        self.assert_tool_error(client.tool_data("receipt_save", {**args, "pin_set": "wrong"}),
                               "CLI_FAILED")
        self.assertFalse(receipt_path.exists())
        verify = client.tool_data("verify", {**pinned, "include_receipt": True})
        self.assertEqual(verify["overall"]["status"], "PASS")
        self.assertFalse(receipt_path.exists())
        self.assertEqual(verify["receipt_sha256"], digest(verify["receipt_document"]))
        saved = client.tool_data("receipt_save", pinned)
        self.assertEqual(saved["receipt_sha256"], verify["receipt_sha256"])
        write_json(run / "verification.json", {"retained": "original verification"})
        before = tree_hashes(task)
        for request in (args, {"task": "task-a"}):
            unknown = client.tool_data("verify", {**request, "include_receipt": True})
            self.assertEqual(unknown["overall"]["status"], "UNKNOWN")
            self.assertNotEqual(unknown["receipt_sha256"], saved["receipt_sha256"])
        self.assertTrue(client.tool_data("receipt_get", pinned)["matches"])
        self.assertTrue(client.tool_data("receipt_save", pinned)["ok"])
        self.assertEqual(tree_hashes(task), before)
        # A new verification result never replaces an existing receipt.
        self.ws.delete_observation(task, 0)
        original = receipt_path.read_bytes()
        self.assert_tool_error(client.tool_data("receipt_save", pinned), "CLI_FAILED")
        self.assertEqual(receipt_path.read_bytes(), original)

    def test_f10_implicit_and_explicit_evidence_paths_cannot_cross_root(self):
        client, task = self.bootstrap()
        run = self.ws.run_dir(task)
        self.ws.apply(client, task, "set_value", "R11", value="20k")
        self.ws.approve(task, [self.value_change()], [self.value_change()], pin_name="A")
        args = {"task": "task-a", "run_id": "run-01"}
        pinned = {**args, "pin_set": "A"}
        self.assertTrue(client.tool_data("receipt_save", pinned)["ok"])
        external = self.ws.base / "outside"
        # Keep the server root narrower than the parent holding the detached evidence.
        client.close()
        scoped = self.ws.base / "scoped"
        scoped.mkdir()
        task = task.rename(scoped / task.name)
        run = self.ws.run_dir(task)
        client = McpClient(scoped, pins_dir=self.ws.pins).start()
        self.ws.clients.append(client)
        self.assertIn("result", client.initialize())
        paths = [(task, "task_get", {"task": "task-a"}),
                 (task / "runs", "run_start", {**args, "run_id": "next"}),
                 (run, "run_status", args),
                 (task / "baseline", "task_get", {"task": "task-a"}),
                 (task / "approval", "verify", pinned),
                 (run / "native", "apply_native_operation",
                  {**args, "operation": "set_value", "designator": "R11", "value": "25k"}),
                 (run / "revisions/R01", "semantic_diff", {"task": "task-a"}),
                 (run / "observations", "evidence_locate", pinned),
                 (run / "receipts", "receipt_get", pinned),
                 (run / "receipts", "receipt_save", pinned)]
        if os.name != "nt":
            paths += [(run / "trace.jsonl", "run_status", args),
                      (run / "native/Page.esch2", "snapshot_capture", args)]
        for path, tool, request in paths:
            with self.subTest(path=path.name, tool=tool):
                path.rename(external)
                junction = os.name == "nt"
                if junction:
                    subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J",
                                    str(path), str(external)], check=True, capture_output=True)
                else:
                    path.symlink_to(external, target_is_directory=external.is_dir())
                try:
                    data = client.tool_data(tool, request)
                    self.assert_tool_error(data, "PATH_OUTSIDE_ROOT")
                finally:
                    if junction:
                        path.rmdir()
                    else:
                        path.unlink()
                    external.rename(path)
        self.assertTrue(client.tool_data("receipt_get", pinned)["matches"])
        manifest = task / "task.json"
        write_json(manifest, {**json.loads(manifest.read_bytes()), "baseline": "../.."})
        self.assert_tool_error(client.tool_data("task_get", {"task": "task-a"}), "PATH_OUTSIDE_ROOT")
