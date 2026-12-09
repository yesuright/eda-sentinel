"""A small protocol-level MCP stdio client used by the offline tests.

This is a deterministic JSON-RPC client, not a language model and not the
official SDK.  It exists to exercise framing, lifecycle, tool schemas and
cancellation without network access.
"""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class McpClient:
    def __init__(self, root, pins_dir=None, trace_dir=None, enable_test_tools=True,
                 debug=False):
        self.root = Path(root)
        self.pins_dir = Path(pins_dir) if pins_dir else None
        self.trace_dir = Path(trace_dir) if trace_dir else None
        self.enable_test_tools = enable_test_tools
        self.debug = debug
        self.process = None
        self.pollution = []
        self.notifications = []
        self.stderr = []
        self.received = {}
        self.condition = threading.Condition()
        self.counter = 0
        self.lock = threading.Lock()
        self.returncode = None
        self.transcript = []
        self.transcript_lock = threading.Lock()

    def _record(self, direction, payload):
        with self.transcript_lock:
            self.transcript.append({"direction": direction, **payload})

    def write_transcript(self, path):
        with self.transcript_lock:
            lines = [json.dumps(item, ensure_ascii=False, separators=(",", ":"))
                     for item in self.transcript]
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text("\n".join(lines) + ("\n" if lines else ""),
                              encoding="utf-8", newline="\n")

    def start(self):
        command = [sys.executable, "-B", "-m", "eda_sentinel.mcp_server",
                   "--root", str(self.root)]
        if self.pins_dir is not None:
            command += ["--owner-pins-dir", str(self.pins_dir)]
        if self.trace_dir is not None:
            command += ["--trace-dir", str(self.trace_dir)]
        if self.enable_test_tools:
            command.append("--enable-test-tools")
        if self.debug:
            command.append("--debug")
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(ROOT) + os.pathsep + environment.get("PYTHONPATH", "")
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["PYTHONIOENCODING"] = "utf-8"
        self.process = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        env=environment)
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()
        return self

    def _read_stdout(self):
        for raw in self.process.stdout:
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except ValueError:
                self.pollution.append(line)
                self._record("server->client", {"type": "unparsed", "text": line})
                continue
            if not isinstance(message, dict):
                self.pollution.append(line)
                self._record("server->client", {"type": "unparsed", "text": line})
                continue
            self._record("server->client", {"type": "jsonrpc", "message": message})
            if "id" in message and ("result" in message or "error" in message):
                key = json.dumps(message["id"], ensure_ascii=False)
                with self.condition:
                    self.received[key] = message
                    self.condition.notify_all()
            else:
                self.notifications.append(message)

    def _read_stderr(self):
        for raw in self.process.stderr:
            self.stderr.append(raw.decode("utf-8", "replace").rstrip())

    def send(self, message):
        self._record("client->server", {"type": "jsonrpc", "message": message})
        data = (json.dumps(message, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
        self.process.stdin.write(data)
        self.process.stdin.flush()

    def send_raw(self, text):
        self._record("client->server", {"type": "raw", "text": text})
        self.process.stdin.write(text.encode("utf-8"))
        self.process.stdin.flush()

    def send_request(self, method, params=None, request_id=None):
        with self.lock:
            if request_id is None:
                self.counter += 1
                request_id = self.counter
        message = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        self.send(message)
        return request_id

    def wait(self, request_id, timeout=60):
        key = json.dumps(request_id, ensure_ascii=False)
        deadline = time.monotonic() + timeout
        with self.condition:
            while key not in self.received:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"no response for id {request_id}; "
                                       f"stderr={self.stderr_text()[-400:]}")
                self.condition.wait(remaining)
            return self.received.pop(key)

    def has_response(self, request_id):
        key = json.dumps(request_id, ensure_ascii=False)
        with self.condition:
            return key in self.received

    def request(self, method, params=None, timeout=60):
        return self.wait(self.send_request(method, params), timeout)

    def notify(self, method, params=None):
        message = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        self.send(message)

    def initialize(self, version="2025-11-25"):
        response = self.request("initialize", {
            "protocolVersion": version,
            "capabilities": {},
            "clientInfo": {"name": "eda-sentinel-test-client", "version": "1.0"},
        })
        if "result" in response:
            self.notify("notifications/initialized")
        return response

    def call_tool(self, name, arguments=None, timeout=120):
        return self.request("tools/call", {"name": name,
                                           "arguments": arguments or {}}, timeout)

    def tool_data(self, name, arguments=None, timeout=120):
        response = self.call_tool(name, arguments, timeout)
        if "error" in response:
            return {"ok": False, "rpc_error": response["error"]}
        return response["result"]["structuredContent"]

    def stderr_text(self):
        return "\n".join(self.stderr)

    def close(self):
        if self.process is None:
            return self.returncode
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.returncode = self.process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            try:
                self.returncode = self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.returncode = self.process.wait(timeout=5)
        for stream in (self.process.stdout, self.process.stderr):
            try:
                stream.close()
            except (AttributeError, OSError):
                pass
        return self.returncode
