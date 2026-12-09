"""Shared plumbing for the EDA Sentinel MCP server.

The server deliberately keeps a small, explicit surface:

* every path is resolved under a single ``--root``;
* approval digests and trace heads live in an owner-controlled pin directory and
  are never accepted as free-form tool arguments;
* every ``tools/call`` produces a hash-chained entry in a local action trace;
* core work is delegated to the existing ``eda-sentinel`` CLI, so there is no
  second policy engine.
"""

import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from .model import canonical, digest, is_hash, read_json, read_json_file
from .storage import utc_now

SERVER_NAME = "eda-sentinel-mcp"
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
PIN_SCHEMA = "eda-sentinel.owner-pins/1"
TRACE_SCHEMA = "eda-sentinel.mcp-trace/1"
MAX_TRACE_BYTES = 16 * 1024 * 1024
MAX_RESULT_BYTES = 2 * 1024 * 1024
MAX_LINE_BYTES = 8 * 1024 * 1024
PIN_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,63}\Z")


class ToolError(Exception):
    """A bounded, user-facing tool failure."""

    def __init__(self, code, message, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


class ProtocolError(Exception):
    """A JSON-RPC protocol failure."""

    def __init__(self, code, message, data=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


class TraceIntegrityError(RuntimeError):
    pass


def norm(path):
    return os.path.normcase(os.path.abspath(str(path)))


def is_under(root, path):
    root, path = norm(root), norm(path)
    return path == root or path.startswith(os.path.join(root, ""))


def is_link(info):
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def _now():
    return utc_now()


@dataclass
class CliResult:
    code: int
    payload: object
    stdout: str
    stderr: str


class CliRunner:
    """Invoke the existing CLI in an isolated subprocess."""

    def __init__(self, repo_root: Path):
        self.repo_root = Path(repo_root)

    def run(self, *args, timeout=180):
        command = [sys.executable, "-B", "-m", "eda_sentinel", *map(str, args)]
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(self.repo_root) + os.pathsep + environment.get(
            "PYTHONPATH", "")
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["PYTHONIOENCODING"] = "utf-8"
        cwd = self.repo_root if (self.repo_root / "eda_sentinel").is_dir() else None
        try:
            process = subprocess.run(command, cwd=cwd, env=environment,
                                     stdin=subprocess.DEVNULL, capture_output=True,
                                     text=True, encoding="utf-8", errors="replace",
                                     timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise ToolError("CLI_TIMEOUT", "the core CLI timed out") from exc
        except OSError as exc:
            raise ToolError("CLI_UNAVAILABLE", "the core CLI could not be started") from exc
        return CliResult(process.returncode, self._payload(process.stdout)
                         or self._payload(process.stderr), process.stdout, process.stderr)

    @staticmethod
    def _payload(text):
        for line in reversed(text.splitlines()):
            line = line.strip()
            if not line:
                continue
            try:
                value = read_json(line)
            except ValueError:
                continue
            if isinstance(value, dict) and "ok" in value:
                return value
        return None


def _sanitize(value, root, depth=0):
    if depth > 6:
        return "<depth-limit>"
    if isinstance(value, str):
        text = value
        try:
            text = re.sub(re.escape(str(root)), ".", text, flags=re.IGNORECASE)
        except re.error:
            pass
        if len(text) > 512:
            text = text[:512] + "…"
        try:
            if Path(value).is_absolute() and is_under(root, value):
                return os.path.relpath(os.path.abspath(value),
                                       os.path.abspath(root)).replace(os.sep, "/")
        except (OSError, ValueError):
            pass
        return text
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, dict):
        result = {}
        for key, item in list(value.items())[:64]:
            result[str(key)[:64]] = _sanitize(item, root, depth + 1)
        return result
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, root, depth + 1) for item in list(value)[:32]]
    return f"<{type(value).__name__}>"


class TraceRecorder:
    """Append-only, hash-chained action trace for actual MCP calls."""

    KEYS = {"schema", "seq", "ts", "request_id", "method", "tool", "params_hash",
            "params_summary", "outcome", "result_hash", "error", "duration_ms",
            "code_sha256", "cancel_requested", "client", "previous", "entry_hash"}

    def __init__(self, directory: Path, root: Path):
        self.directory = Path(directory)
        self.root = Path(root)
        self.path = self.directory / "trace.jsonl"
        self.head_path = self.directory / "head.json"
        self.lock_path = self.directory / "trace.lock"
        self.lock = threading.Lock()
        self.head = None
        self.entries = 0
        self.directory.mkdir(parents=True, exist_ok=True)
        with self._locked() as lock_file:
            if lock_file.read(1) != b"1":
                if not self.path.exists() and not self.head_path.exists():
                    self.path.touch(exist_ok=False)
                    self._write_head(None, 0)
                self._load(recover=False)
                lock_file.write(b"1")
                lock_file.flush()
                os.fsync(lock_file.fileno())
            else:
                self._load()

    @contextmanager
    def _locked(self):
        # Keep the same inode for the OS lock so process termination releases it.
        with self.lock:
            try:
                for path in (self.lock_path, self.path, self.head_path):
                    if os.path.lexists(path) and is_link(path.lstat()):
                        raise TraceIntegrityError("MCP action trace refuses linked evidence files")
                with self.lock_path.open("a+b") as lock_file:
                    lock_file.seek(0)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
                        try:
                            yield lock_file
                        finally:
                            lock_file.seek(0)
                            msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                        yield lock_file
            except (OSError, ValueError) as exc:
                raise TraceIntegrityError("MCP action trace cannot be validated or written") from exc

    def _write_head(self, head, count):
        with tempfile.NamedTemporaryFile(dir=self.directory, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(canonical({"head": head, "entries": count,
                                        "origin": "recorder-hint"}))
                stream.flush()
                os.fsync(stream.fileno())
                stream.close()
                temporary.replace(self.head_path)
            finally:
                stream.close()
                temporary.unlink(missing_ok=True)

    def _load(self, *, recover=True):
        anchor = read_json_file(self.head_path)
        if (not isinstance(anchor, dict) or set(anchor) != {"head", "entries", "origin"}
                or type(anchor["entries"]) is not int or anchor["entries"] < 0
                or anchor["origin"] != "recorder-hint"):
            raise TraceIntegrityError("MCP action trace head is invalid")
        with self.path.open("rb") as stream:
            raw = stream.read(MAX_TRACE_BYTES + 1)
        if len(raw) > MAX_TRACE_BYTES:
            raise TraceIntegrityError("MCP action trace exceeds the evidence budget")
        if raw and not raw.endswith(b"\n"):
            raise TraceIntegrityError("MCP action trace has a partial entry")
        heads = [None]
        for line in raw.splitlines():
            if not line:
                continue
            record = read_json(line)
            if (not isinstance(record, dict) or set(record) != self.KEYS
                    or record["schema"] != TRACE_SCHEMA
                    or record["seq"] != len(heads) - 1 or record["previous"] != heads[-1]):
                raise TraceIntegrityError("MCP action trace chain is not contiguous")
            body = {key: value for key, value in record.items() if key != "entry_hash"}
            if digest(body) != record["entry_hash"]:
                raise TraceIntegrityError("MCP action trace entry hash mismatch")
            heads.append(record["entry_hash"])
        count = len(heads) - 1
        anchored = anchor["entries"]
        if (count < self.entries or heads[self.entries] != self.head
                or anchored > count or heads[anchored] != anchor["head"]):
            raise TraceIntegrityError("MCP action trace head does not match the chain")
        if anchored != count:
            if not recover or count != anchored + 1:
                raise TraceIntegrityError("MCP action trace tail does not match the head")
            # The durable append completed before the atomic head update.
            self._write_head(heads[-1], count)
        self.head, self.entries = heads[-1], count

    def record(self, *, request_id, method, tool, params, outcome, result=None,
               error=None, duration_ms=None, code_sha256=None, client=None,
               cancel_requested=False):
        summary = params
        if isinstance(params, dict) and isinstance(params.get("code"), str):
            raw_code = params["code"].encode("utf-8")
            summary = dict(params)
            summary["code"] = {"sha256": hashlib.sha256(raw_code).hexdigest(),
                               "bytes": len(raw_code)}
        with self._locked():
            self._load()
            entry = {
                "schema": TRACE_SCHEMA,
                "seq": self.entries,
                "ts": _now(),
                "request_id": request_id,
                "method": method,
                "tool": tool,
                "params_hash": digest(params) if params is not None else None,
                "params_summary": _sanitize(summary, self.root),
                "outcome": outcome,
                "result_hash": digest(result) if result is not None else None,
                "error": _sanitize(error, self.root) if error is not None else None,
                "duration_ms": duration_ms,
                "code_sha256": code_sha256,
                "cancel_requested": bool(cancel_requested),
                "client": _sanitize(client, self.root) if client is not None else None,
                "previous": self.head,
            }
            entry["entry_hash"] = digest(entry)
            encoded = canonical(entry)
            if self.path.stat().st_size + len(encoded) > MAX_TRACE_BYTES:
                raise TraceIntegrityError("MCP action trace exceeds the evidence budget")
            with self.path.open("ab") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            self._write_head(entry["entry_hash"], self.entries + 1)
            self.head, self.entries = entry["entry_hash"], self.entries + 1
            return entry

    def status(self):
        try:
            with self._locked():
                self._load()
                head, entries = self.head, self.entries
            valid = True
        except TraceIntegrityError:
            head, entries, valid = None, None, False
        return {"trace_head": head, "entries": entries, "chain_valid": valid,
                "path": self.path.relative_to(self.root).as_posix()
                if is_under(self.root, self.path) else self.path.name}


@dataclass
class ServerContext:
    root: Path
    repo_root: Path
    pins_dir: Path | None = None
    trace_dir: Path = None
    debug: bool = False
    enable_test_tools: bool = False
    runner: CliRunner = field(init=False)
    recorder: TraceRecorder | None = None
    client: dict | None = None
    cancel_token: object | None = None
    started_at: float = field(default_factory=time.monotonic)

    def __post_init__(self):
        self.root = Path(self.root).resolve()
        self.repo_root = Path(self.repo_root).resolve()
        self.trace_dir = Path(self.trace_dir or (self.root / ".mcp-trace")).resolve()
        if self.pins_dir is not None:
            self.pins_dir = Path(self.pins_dir).resolve()
        self.runner = CliRunner(self.repo_root)

    def resolve(self, value, *, must_exist=False, kind="path"):
        if not isinstance(value, str) or not value or "\x00" in value:
            raise ToolError("INVALID_PATH", f"{kind} must be a non-empty string")
        path = Path(value)
        try:
            resolved = (self.root / path).resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise ToolError("INVALID_PATH", f"{kind} cannot be resolved") from exc
        if not is_under(self.root, resolved):
            raise ToolError("PATH_OUTSIDE_ROOT", f"{kind} is outside the server root")
        if must_exist and not resolved.exists():
            raise ToolError("PATH_NOT_FOUND", f"{kind} does not exist")
        return resolved

    def check_tree(self, directory):
        # The core sometimes discovers paths internally. Walk their existing tree
        # without recursing through symlinks or Windows reparse points.
        def on_error(exc):
            raise exc

        try:
            for parent, dirs, files in os.walk(directory, onerror=on_error):
                for name in dirs + files:
                    child = Path(parent) / name
                    if is_link(child.lstat()):
                        self.resolve(str(child), kind="evidence path")
                        raise ToolError("PATH_LINK_UNSUPPORTED",
                                        "evidence paths must use ordinary files and directories")
        except OSError as exc:
            raise ToolError("EVIDENCE_INVALID", "the evidence tree cannot be inspected") from exc

    def relative(self, path):
        try:
            return Path(path).resolve().relative_to(self.root).as_posix()
        except (OSError, ValueError):
            return Path(path).name

    def public(self, value, depth=0):
        if depth > 8:
            return "<depth-limit>"
        if isinstance(value, str):
            text = value
            try:
                text = re.sub(re.escape(str(self.root)), ".", text, flags=re.IGNORECASE)
            except re.error:
                pass
            try:
                if Path(value).is_absolute() and is_under(self.root, value):
                    return os.path.relpath(os.path.abspath(value),
                                           os.path.abspath(self.root)).replace(os.sep, "/")
            except (OSError, ValueError):
                pass
            return text
        if value is None or isinstance(value, (bool, int, float)):
            return value
        if isinstance(value, dict):
            return {str(key): self.public(item, depth + 1) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.public(item, depth + 1) for item in value]
        return f"<{type(value).__name__}>"

    def load_pins(self, name):
        if name is None:
            return None
        if not isinstance(name, str) or PIN_NAME.fullmatch(name) is None:
            raise ToolError("INVALID_PIN_SET", "pin_set must be a short file stem")
        if self.pins_dir is None or not self.pins_dir.is_dir():
            raise ToolError("PIN_SET_UNAVAILABLE",
                            "this server was not launched with an owner pins directory")
        filename = name if name.endswith(".json") else name + ".json"
        stem = filename[:-5]
        if not stem or stem in {".", ".."}:
            raise ToolError("INVALID_PIN_SET", "pin_set must be a short file stem")
        path = (self.pins_dir / filename).resolve()
        if not is_under(self.pins_dir, path) or not path.is_file():
            raise ToolError("PIN_SET_NOT_FOUND", "the owner pin set was not found")
        try:
            source = read_json_file(path)
        except (OSError, ValueError, TypeError) as exc:
            raise ToolError("INVALID_PIN_SET", "the owner pin set is not valid JSON") from exc
        if not isinstance(source, dict) or source.get("schema") != PIN_SCHEMA:
            raise ToolError("INVALID_PIN_SET", "the owner pin set has an unknown schema")
        if not is_hash(source.get("scope_sha256")):
            raise ToolError("INVALID_PIN_SET", "the owner pin set has no scope digest")
        trace_head = source.get("trace_head")
        if trace_head is not None and not is_hash(trace_head):
            raise ToolError("INVALID_PIN_SET", "the owner trace head is not a SHA-256 digest")
        requirements = source.get("requirements_sha256")
        if requirements is not None and not is_hash(requirements):
            raise ToolError("INVALID_PIN_SET", "the requirements digest is not a SHA-256 digest")
        registry = source.get("operation_registry")
        registry_path = None
        if registry is not None:
            if not isinstance(registry, str) or not registry:
                raise ToolError("INVALID_PIN_SET", "the operation registry path is invalid")
            registry_path = (self.pins_dir / registry).resolve()
            if not is_under(self.pins_dir, registry_path) or not registry_path.is_file():
                raise ToolError("INVALID_PIN_SET", "the operation registry was not found")
        return {"name": stem, "path": path, "scope_sha256": source["scope_sha256"],
                "trace_head": trace_head, "requirements_sha256": requirements,
                "operation_registry": registry_path,
                "pin_origin": source.get("pin_origin", "unspecified")}

    def pin_sets(self):
        if self.pins_dir is None or not self.pins_dir.is_dir():
            return []
        return sorted(path.stem for path in self.pins_dir.glob("*.json"))[:50]
