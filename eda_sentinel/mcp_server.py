"""Lightweight MCP stdio server for EDA Sentinel.

The implementation is intentionally small and dependency-free: JSON-RPC 2.0
messages are framed by newlines on stdin/stdout as required by the MCP stdio
transport, and stdout carries protocol messages only.  Debug and error output
goes to stderr.

The negotiated protocol is the session-based 2025-11-25 revision (with earlier
versions accepted). A stateless discovery probe gets JSON-RPC Method Not Found,
allowing dual-era clients to retry with the legacy initialize handshake.
"""

import argparse
import json
import queue
import re
import sys
import threading
import time
from pathlib import Path

from . import __version__
from .mcp_common import (MAX_LINE_BYTES, MAX_RESULT_BYTES, PROTOCOL_VERSIONS,
                         SERVER_NAME, ProtocolError, ServerContext, ToolError,
                         TraceIntegrityError, TraceRecorder, canonical, is_link)
from .mcp_tools import TOOLS, TOOLS_BY_NAME, test_tools

INSTRUCTIONS = (
    "EDA Sentinel verifies scoped EasyEDA design edits. It is a verifier, not an "
    "authorizer: approvals and trace heads are held outside the task workspace and "
    "are read only from the server's owner pin directory. Use editor_step or "
    "apply_native_operation to change a run's working project, then verify. "
    "Use receipt_save to save the historical receipt explicitly. A PASS, "
    "BLOCK or UNKNOWN verification is a valid result; BLOCK and UNKNOWN are not "
    "tool failures. A tool error or an unrecorded change is never a success. The "
    "server exposes no shell and no general file read/write tool."
)


class CancelToken:
    def __init__(self):
        self.cancelled = False
        self.reason = None

    def cancel(self, reason=None):
        self.cancelled = True
        self.reason = reason


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _reject(token):
    raise ValueError(f"nonfinite JSON number: {token}")


def validate(value, schema, path="$"):
    """Validate a tool argument object against the small JSON Schema subset used here."""
    expected = schema.get("type")
    if expected == "object":
        if not isinstance(value, dict):
            raise ProtocolError(-32602, "Invalid params",
                                {"path": path, "reason": "expected object"})
        properties = schema.get("properties", {})
        missing = [name for name in schema.get("required", []) if name not in value]
        if missing:
            raise ProtocolError(-32602, "Invalid params",
                                {"path": path, "reason": "missing required field",
                                 "fields": missing})
        if schema.get("additionalProperties") is False:
            extra = sorted(set(value) - set(properties))
            if extra:
                raise ProtocolError(-32602, "Invalid params",
                                    {"path": path, "reason": "unknown field",
                                     "fields": extra})
        for name, item in value.items():
            if name in properties:
                validate(item, properties[name], f"{path}.{name}")
    elif expected == "array":
        if not isinstance(value, list):
            raise ProtocolError(-32602, "Invalid params",
                                {"path": path, "reason": "expected array"})
        if len(value) < schema.get("minItems", 0):
            raise ProtocolError(-32602, "Invalid params",
                                {"path": path, "reason": "too few items"})
        if len(value) > schema.get("maxItems", 10 ** 9):
            raise ProtocolError(-32602, "Invalid params",
                                {"path": path, "reason": "too many items"})
        if "items" in schema:
            for index, item in enumerate(value):
                validate(item, schema["items"], f"{path}[{index}]")
    elif expected == "string":
        if not isinstance(value, str):
            raise ProtocolError(-32602, "Invalid params",
                                {"path": path, "reason": "expected string"})
        if len(value) < schema.get("minLength", 0):
            raise ProtocolError(-32602, "Invalid params",
                                {"path": path, "reason": "string too short"})
        if len(value) > schema.get("maxLength", 10 ** 9):
            raise ProtocolError(-32602, "Invalid params",
                                {"path": path, "reason": "string too long"})
        if "pattern" in schema and re.fullmatch(schema["pattern"], value) is None:
            raise ProtocolError(-32602, "Invalid params",
                                {"path": path, "reason": "string does not match pattern"})
    elif expected == "integer":
        if type(value) is not int:
            raise ProtocolError(-32602, "Invalid params",
                                {"path": path, "reason": "expected integer"})
    elif expected == "number":
        if type(value) not in (int, float):
            raise ProtocolError(-32602, "Invalid params",
                                {"path": path, "reason": "expected number"})
    elif expected == "boolean":
        if type(value) is not bool:
            raise ProtocolError(-32602, "Invalid params",
                                {"path": path, "reason": "expected boolean"})
    if "enum" in schema and value not in schema["enum"]:
        raise ProtocolError(-32602, "Invalid params",
                            {"path": path, "reason": "value is not in the enum"})
    if expected in ("integer", "number"):
        if "minimum" in schema and value < schema["minimum"]:
            raise ProtocolError(-32602, "Invalid params",
                                {"path": path, "reason": "below minimum"})
        if "maximum" in schema and value > schema["maximum"]:
            raise ProtocolError(-32602, "Invalid params",
                                {"path": path, "reason": "above maximum"})


class McpServer:
    def __init__(self, context: ServerContext, stdin, stdout, stderr):
        self.ctx = context
        self.stdin = stdin
        self.stdout = stdout
        self.stderr = stderr
        self.tools = dict(TOOLS_BY_NAME)
        if context.enable_test_tools:
            for tool in test_tools():
                self.tools[tool.name] = tool
        self.recorder = TraceRecorder(context.trace_dir, context.root)
        context.recorder = self.recorder
        self.initialized = False
        self.initialized_notification = False
        self.pending = {}
        self.queue = queue.Queue()
        self.write_lock = threading.Lock()
        self.pending_lock = threading.Lock()
        self.worker = threading.Thread(target=self._work, name="mcp-tools", daemon=True)

    # -- transport ---------------------------------------------------------
    def _write(self, message):
        data = (json.dumps(message, ensure_ascii=False, allow_nan=False,
                           separators=(",", ":"), default=str) + "\n").encode("utf-8")
        try:
            with self.write_lock:
                self.stdout.write(data)
                self.stdout.flush()
        except (BrokenPipeError, OSError):
            return False
        return True

    def _result(self, request_id, result):
        self._write({"jsonrpc": "2.0", "id": request_id, "result": result})

    def _error(self, request_id, code, message, data=None):
        error = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        self._write({"jsonrpc": "2.0", "id": request_id, "error": error})

    def _log(self, message):
        if self.ctx.debug:
            print(f"eda-sentinel-mcp: {message}", file=self.stderr, flush=True)

    # -- lifecycle ---------------------------------------------------------
    def serve(self):
        self.worker.start()
        self._log(f"listening root={self.ctx.root}")
        try:
            while True:
                line = self.stdin.readline(MAX_LINE_BYTES + 1)
                if not line:
                    break
                if len(line) > MAX_LINE_BYTES:
                    self._error(None, -32700, "Parse error: message too large")
                    if not line.endswith(b"\n"):
                        break
                    continue
                self._handle_line(line)
        finally:
            self.queue.put(None)
            self.worker.join(timeout=15)

    def _handle_line(self, line):
        try:
            message = json.loads(line.decode("utf-8"), object_pairs_hook=_unique,
                                 parse_constant=_reject)
        except (UnicodeDecodeError, ValueError):
            self._error(None, -32700, "Parse error")
            return
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            self._error(message.get("id") if isinstance(message, dict) else None,
                        -32600, "Invalid Request")
            return
        if "method" not in message:
            # Responses to server-initiated requests are ignored; we send none.
            return
        method = message.get("method")
        if not isinstance(method, str):
            self._error(message.get("id"), -32600, "Invalid Request")
            return
        params = message.get("params")
        request_id = message.get("id")
        if "id" not in message:
            self._notification(method, params)
            return
        if type(request_id) not in (str, int, type(None)):
            self._error(None, -32600, "Invalid Request: id must be a string, number or null")
            return
        if params is not None and not isinstance(params, dict):
            self._error(request_id, -32602, "Invalid params: params must be an object")
            return
        try:
            if method == "initialize":
                self._initialize(request_id, params or {})
            elif method == "ping":
                self._result(request_id, {})
            elif method == "tools/list":
                if not self.initialized:
                    self._error(request_id, -32002, "Server not initialized")
                else:
                    self._list_tools(request_id)
            elif method == "tools/call":
                if not self.initialized:
                    self._error(request_id, -32002, "Server not initialized")
                else:
                    self._call_tool(request_id, params or {})
            else:
                self._error(request_id, -32601, "Method not found")
        except ProtocolError as exc:
            self._error(request_id, exc.code, exc.message, exc.data)
        except Exception as exc:  # never let a dispatch bug kill the stream
            self._error(request_id, -32603, f"Internal error: {type(exc).__name__}")

    def _initialize(self, request_id, params):
        requested = params.get("protocolVersion")
        if not isinstance(requested, str):
            raise ProtocolError(-32602, "Invalid params",
                                {"path": "$.protocolVersion",
                                 "reason": "expected string"})
        version = requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        client = params.get("clientInfo")
        if isinstance(client, dict):
            self.ctx.client = {
                "name": str(client.get("name", ""))[:64],
                "version": str(client.get("version", ""))[:64],
            }
        self.initialized = True
        result = {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": __version__},
            "instructions": INSTRUCTIONS,
        }
        self.recorder.record(request_id=request_id, method="initialize", tool=None,
                             params=params, outcome="ok", result=result,
                             client=self.ctx.client)
        self._result(request_id, result)

    def _tool_annotations(self, tool):
        return {"readOnlyHint": tool.read_only,
                "destructiveHint": tool.mutating and not tool.create_if_absent,
                "idempotentHint": tool.read_only or tool.create_if_absent,
                "openWorldHint": False}

    def _list_tools(self, request_id):
        tools = [{"name": tool.name, "description": tool.description,
                  "inputSchema": tool.input_schema,
                  "annotations": self._tool_annotations(tool)}
                 for tool in self.tools.values()]
        self.recorder.record(request_id=request_id, method="tools/list", tool=None,
                             params={}, outcome="ok", result={"tools": len(tools)},
                             client=self.ctx.client)
        self._result(request_id, {"tools": tools})

    def _call_tool(self, request_id, params):
        name = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(name, str) or not name:
            raise ProtocolError(-32602, "Invalid params",
                                {"path": "$.name", "reason": "expected string"})
        tool = self.tools.get(name)
        if tool is None:
            raise ProtocolError(-32602, "Invalid params",
                                {"reason": "unknown tool", "tool": name})
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            raise ProtocolError(-32602, "Invalid params",
                                {"path": "$.arguments", "reason": "expected object"})
        validate(arguments, tool.input_schema, "$.arguments")
        with self.pending_lock:
            if request_id in self.pending:
                raise ProtocolError(-32600, "Invalid Request: duplicate in-flight id")
            token = CancelToken()
            self.pending[request_id] = token
        self.queue.put((request_id, tool, arguments, token))

    def _notification(self, method, params):
        if method == "notifications/initialized":
            self.initialized_notification = True
            self.recorder.record(request_id=None, method=method, tool=None,
                                 params=params or {}, outcome="ok",
                                 client=self.ctx.client)
        elif method == "notifications/cancelled":
            if not isinstance(params, dict):
                return
            request_id = params.get("requestId")
            with self.pending_lock:
                token = self.pending.get(request_id)
            if token is not None:
                token.cancel(params.get("reason"))
        else:
            self._log(f"ignored notification {method}")

    # -- worker ------------------------------------------------------------
    def _work(self):
        while True:
            item = self.queue.get()
            if item is None:
                break
            request_id, tool, arguments, token = item
            if token.cancelled:
                with self.pending_lock:
                    self.pending.pop(request_id, None)
                try:
                    self.recorder.record(request_id=request_id, method="tools/call",
                                         tool=tool.name, params=arguments,
                                         outcome="cancelled", duration_ms=0,
                                         code_sha256=self._code_sha(arguments),
                                         client=self.ctx.client, cancel_requested=True)
                except TraceIntegrityError as exc:
                    self._log(str(exc))
                continue
            self.ctx.cancel_token = token
            started = time.monotonic()
            outcome, error = "ok", None
            self._log(f"tool {tool.name} start")
            try:
                if not self.recorder.status()["chain_valid"]:
                    raise TraceIntegrityError("MCP action trace failed validation before dispatch")
                structured = tool.handler(self.ctx, arguments)
                if not isinstance(structured, dict):
                    raise ToolError("INTERNAL", "tool handler returned a non-object result")
            except TraceIntegrityError as exc:
                with self.pending_lock:
                    self.pending.pop(request_id, None)
                self._error(request_id, -32603, str(exc), {"code": "TRACE_INVALID"})
                continue
            except ToolError as exc:
                structured = {"ok": False,
                              "error": {"code": exc.code, "message": exc.message}}
                if exc.details is not None:
                    structured["error"]["details"] = exc.details
                outcome, error = "error", structured["error"]
            except Exception as exc:  # noqa: BLE001 - bounded tool boundary
                structured = {"ok": False,
                              "error": {"code": "INTERNAL",
                                        "message": f"{type(exc).__name__}: {str(exc)[:300]}"}}
                outcome, error = "error", structured["error"]
            finally:
                self.ctx.cancel_token = None
            duration = round((time.monotonic() - started) * 1000, 3)
            self._log(f"tool {tool.name} finish outcome={outcome} ms={duration}")
            if token.cancelled and not tool.mutating:
                outcome = "cancelled"
                structured["cancel_requested"] = True
            structured = self.ctx.public(structured)
            try:
                structured = json.loads(json.dumps(structured, ensure_ascii=False,
                                                   allow_nan=False, default=str))
            except (TypeError, ValueError):
                structured = {"ok": False,
                              "error": {"code": "INTERNAL",
                                        "message": "tool result is not JSON data"}}
                outcome, error = "error", structured["error"]
            if len(canonical(structured)) > MAX_RESULT_BYTES:
                structured = {"ok": False,
                              "error": {"code": "RESULT_TOO_LARGE",
                                        "message": "tool result exceeds the MCP budget"}}
                outcome, error = "error", structured["error"]
            try:
                entry = self.recorder.record(request_id=request_id, method="tools/call",
                                             tool=tool.name, params=arguments,
                                             outcome=outcome, result=structured,
                                             error=error, duration_ms=duration,
                                             code_sha256=self._code_sha(arguments),
                                             client=self.ctx.client,
                                             cancel_requested=token.cancelled)
            except TraceIntegrityError:
                if not token.cancelled:
                    self._error(request_id, -32603, "tool result could not be recorded",
                                {"code": "TRACE_INVALID"})
                continue
            finally:
                with self.pending_lock:
                    self.pending.pop(request_id, None)
            if outcome == "cancelled":
                continue
            result = {
                "content": [{"type": "text",
                             "text": json.dumps(structured, ensure_ascii=False,
                                                allow_nan=False, separators=(",", ":"),
                                                default=str)}],
                "structuredContent": structured,
                "isError": structured.get("ok") is False,
                "_meta": {"eda-sentinel/trace": {
                    "request_id": request_id, "entry_hash": entry["entry_hash"],
                    "head": entry["entry_hash"]}},
            }
            self._result(request_id, result)

    @staticmethod
    def _code_sha(arguments):
        code = arguments.get("code")
        if not isinstance(code, str):
            return None
        import hashlib
        return hashlib.sha256(code.encode("utf-8")).hexdigest()


def _parser():
    parser = argparse.ArgumentParser(
        prog="eda-sentinel-mcp",
        description="MCP stdio server for EDA Sentinel.")
    parser.add_argument("--root", default=None,
                        help="workspace root; all task and project paths must stay here")
    parser.add_argument("--owner-pins-dir", default=None,
                        help="owner-controlled pin directory (default: <root>/owner-pins)")
    parser.add_argument("--trace-dir", default=None,
                        help="MCP action trace directory (default: <root>/.mcp-trace)")
    parser.add_argument("--enable-test-tools", action="store_true",
                        help="register the test-only delay tool (never for agent use)")
    parser.add_argument("--debug", action="store_true", help="log diagnostics to stderr")
    parser.add_argument("--version", action="version", version=__version__)
    return parser


def main(argv=None):
    args = _parser().parse_args(argv)
    repo_root = Path(__file__).resolve().parents[1]
    root = Path(args.root).resolve() if args.root else Path.cwd().resolve()
    if not root.is_dir():
        print("eda-sentinel-mcp: --root is not a directory", file=sys.stderr)
        return 2
    pins = (Path(args.owner_pins_dir).resolve() if args.owner_pins_dir
            else root / "owner-pins")
    trace = Path(args.trace_dir).resolve() if args.trace_dir else root / ".mcp-trace"
    for path in (pins, trace):
        if path.is_symlink() or (path.exists() and is_link(path.lstat())):
            print("eda-sentinel-mcp: default evidence directories cannot be linked", file=sys.stderr)
            return 2
    context = ServerContext(root=root, repo_root=repo_root, pins_dir=pins,
                            trace_dir=trace, debug=args.debug,
                            enable_test_tools=args.enable_test_tools)
    try:
        server = McpServer(context, sys.stdin.buffer, sys.stdout.buffer, sys.stderr)
    except TraceIntegrityError as exc:
        print(f"eda-sentinel-mcp: {exc}", file=sys.stderr)
        return 2
    try:
        server.serve()
    except TraceIntegrityError as exc:
        print(f"eda-sentinel-mcp: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - server boundary
        print(f"eda-sentinel-mcp: fatal: {type(exc).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
