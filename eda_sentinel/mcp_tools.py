"""MCP tool contracts and handlers.

The handlers are thin: policy, snapshots, receipts and replay remain in the
existing core engine.  The MCP layer adds path containment, owner pin handling,
claim derivation, and a small set of task/run operations.

Design rules:

* No shell tool and no general file read/write tool.
* Approval digests and trace heads are read only from the owner pin directory.
* Mutating tools never accept caller-supplied claims or action names.
* A failed call returns ``ok: false`` and ``isError: true``; it is never
  presented as a successful observation.
"""

import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .easyeda import project_snapshot, working_relationship
from .engine import diff
from .mcp_common import PROTOCOL_VERSIONS, SERVER_NAME, ToolError, is_under
from .model import FIELDS, raw_hash, read_json_file
from .operations import apply_operation
from .storage import (WorkspaceError, load_run, load_task, load_trace, native_only,
                      record_operation, revision_dirs)

IDENT = re.compile(r"[A-Za-z0-9._-]{1,64}\Z")
MAX_CODE_BYTES = 48 * 1024


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict
    handler: object
    mutating: bool = False
    read_only: bool = False
    create_if_absent: bool = False


def _object(properties, required=()):
    return {"type": "object", "additionalProperties": False,
            "properties": properties, "required": list(required)}


PATH = {"type": "string", "minLength": 1, "maxLength": 1024}
SHORT = {"type": "string", "minLength": 1, "maxLength": 128}
WAIT = {"type": "array", "maxItems": 20,
        "items": {"type": "string", "minLength": 1, "maxLength": 200}}


def _identifier(value, name):
    if not isinstance(value, str) or IDENT.fullmatch(value) is None or value in {".", ".."}:
        raise ToolError("INVALID_ARGUMENT", f"{name} must be a short identifier")
    return value


def _text(value, name, limit):
    if not isinstance(value, str) or not value or len(value) > limit:
        raise ToolError("INVALID_ARGUMENT", f"{name} must be a bounded non-empty string")
    return value


def _require(result, allowed=(0,)):
    if result.code not in allowed:
        payload = result.payload if isinstance(result.payload, dict) else {}
        message = payload.get("error")
        if not isinstance(message, str) or not message:
            message = result.stderr.strip().splitlines()[-1][:300] if result.stderr.strip() else ""
        raise ToolError("CLI_FAILED", message or f"core CLI exited {result.code}",
                        {"exit_code": result.code, "payload": payload})
    return result.payload if isinstance(result.payload, dict) else {}


def _task_dir(ctx, args):
    task_dir = ctx.resolve(args["task"], must_exist=True, kind="task directory")
    ctx.check_tree(task_dir)
    try:
        baseline = load_task(task_dir)["baseline"]
    except WorkspaceError as exc:
        raise ToolError("EVIDENCE_INVALID", str(exc)) from exc
    baseline = ctx.resolve(str(task_dir / baseline), kind="task baseline")
    if not is_under(task_dir, baseline):
        raise ToolError("PATH_OUTSIDE_ROOT", "task baseline is outside the task directory")
    return task_dir


def _run_dir(ctx, task_dir, run_id):
    _identifier(run_id, "run_id")
    path = ctx.resolve(str(task_dir / "runs" / run_id), kind="run directory")
    if not path.is_dir():
        raise ToolError("RUN_NOT_FOUND", "the run does not exist in this task")
    return path


def _latest_run(task_dir):
    root = task_dir / "runs"
    runs = sorted((path for path in root.iterdir() if path.is_dir()), key=lambda p: p.name)
    if not runs:
        raise ToolError("RUN_NOT_FOUND", "the task has no runs")
    return runs[-1]


def _preflight(run_dir, task_dir):
    try:
        run = load_run(run_dir, task_dir)
        revisions = revision_dirs(run_dir)
        if not revisions:
            raise WorkspaceError("run has no revisions")
        previous = revisions[-1]
        native = run_dir / run["native"]
        reference = project_snapshot(previous, run["project_id"])
        working = project_snapshot(native, run["project_id"])
        relationship = working_relationship(previous, reference, native, working)
    except (WorkspaceError, OSError, ValueError) as exc:
        raise ToolError("EVIDENCE_INVALID", str(exc)) from exc
    return run, native, previous, reference, working, relationship


def _require_match(relationship, reference, working):
    if relationship in {"MATCH", "SAVE_NOISE"}:
        return
    changes = [asdict(change) for change in diff(reference, working)]
    raise ToolError(
        "WORKING_PROJECT_DRIFT",
        "the working project does not match the last recorded revision",
        {"working_relationship": relationship, "unrecorded_changes": changes,
         "unknown": list(working.unknown)})


def task_create(ctx, args):
    project = ctx.resolve(args["project"], must_exist=True, kind="project")
    task_dir = ctx.resolve(args["task_dir"], kind="task directory")
    try:
        ctx.check_tree(native_only(project))
    except WorkspaceError as exc:
        raise ToolError("EVIDENCE_INVALID", str(exc)) from exc
    if task_dir.exists() and any(task_dir.iterdir()):
        raise ToolError("TASK_EXISTS", "the task directory exists and is not empty")
    task_id = _identifier(args["task_id"], "task_id")
    objective = _text(args["objective"], "objective", 2000)
    executor = _text(args["executor"], "executor", 128)
    command = ["task", "create", "--project", str(project), "--task-id", task_id,
               "--objective", objective, "--executor", executor, "--out", str(task_dir)]
    if args.get("project_id") is not None:
        command += ["--project-id", _text(args["project_id"], "project_id", 128)]
    created = _require(ctx.runner.run(*command))
    proposal = _require(ctx.runner.run(
        "intent", "create", "--task", str(task_dir),
        "--file", str(task_dir / "intent.json")))
    return {"ok": True, "task": ctx.relative(task_dir), "task_id": created.get("task_id"),
            "project_id": created.get("project_id"),
            "baseline_hash": created.get("baseline_hash"),
            "semantic_hash": created.get("semantic_hash"),
            "intent_hash": proposal.get("intent_hash"),
            "intent_is_proposal": True, "approval_required": True,
            "next": "An Owner must import an approved scope and requirements with "
                    "`eda-sentinel scope import`; this server cannot approve changes."}


def task_get(ctx, args):
    task_dir = _task_dir(ctx, args)
    payload = _require(ctx.runner.run("task", "show", "--task", str(task_dir)))
    return payload


def run_start(ctx, args):
    task_dir = _task_dir(ctx, args)
    run_id = _identifier(args["run_id"], "run_id")
    command = ["run", "start", "--task", str(task_dir), "--run-id", run_id]
    if args.get("executor") is not None:
        command += ["--executor", _text(args["executor"], "executor", 128)]
    return _require(ctx.runner.run(*command))


def run_status(ctx, args):
    task_dir = _task_dir(ctx, args)
    run_dir = _run_dir(ctx, task_dir, args["run_id"])
    return _require(ctx.runner.run("run", "status", "--run", str(run_dir)))


def snapshot_capture(ctx, args):
    task_dir = _task_dir(ctx, args)
    run_dir = _run_dir(ctx, task_dir, args["run_id"])
    command = ["run", "snapshot", "--run", str(run_dir)]
    for condition in args.get("wait", []):
        _text(condition, "wait condition", 200)
        command += ["--wait", condition]
    if args.get("wait_timeout") is not None:
        timeout = args["wait_timeout"]
        if isinstance(timeout, bool) or not 0.5 <= timeout <= 300:
            raise ToolError("INVALID_ARGUMENT", "wait_timeout must be between 0.5 and 300")
        command += ["--wait-timeout", str(timeout)]
    return _require(ctx.runner.run(*command, timeout=360))


def apply_native_operation(ctx, args):
    task_dir = _task_dir(ctx, args)
    run_dir = _run_dir(ctx, task_dir, args["run_id"])
    run, native, previous, reference, working, relationship = _preflight(run_dir, task_dir)
    _require_match(relationship, reference, working)
    operation = args["operation"]
    designator = args["designator"]
    try:
        observation = apply_operation(native, operation, designator,
                                      value=args.get("value"), x_mil=args.get("x_mil"),
                                      y_mil=args.get("y_mil"))
    except WorkspaceError as exc:
        raise ToolError("OPERATION_REJECTED", str(exc)) from exc
    after = project_snapshot(native, run["project_id"])
    claims = diff(reference, after)
    if not claims:
        raise ToolError("OPERATION_NO_CHANGE", "the operation produced no semantic change")
    snapshot_result = _require(ctx.runner.run("run", "snapshot", "--run", str(run_dir)))
    ordinal = snapshot_result.get("revision")
    if not isinstance(ordinal, int) or snapshot_result.get("snapshot_hash") != after.snapshot_hash:
        raise ToolError("SNAPSHOT_MISMATCH", "the captured revision does not match the operation")
    action = f"mcp.apply_native_operation.{operation}"
    try:
        record = record_operation(run_dir, action, observation, claims, ordinal - 1, ordinal)
    except WorkspaceError as exc:
        raise ToolError("RECORD_FAILED", str(exc), {"revision": ordinal}) from exc
    return {"ok": True, "action": action, "operation_id": record.operation_id,
            "entry_hash": record.entry_hash, "revision": ordinal,
            "snapshot_hash": snapshot_result.get("snapshot_hash"),
            "semantic_hash": snapshot_result.get("semantic_hash"),
            "claims": [asdict(change) for change in claims],
            "observation": observation, "working_relationship": relationship,
            "note": "claims are derived from the observed native delta; the caller did not "
                    "supply an action name or claims"}


def editor_step(ctx, args):
    task_dir = _task_dir(ctx, args)
    run_dir = _run_dir(ctx, task_dir, args["run_id"])
    run, native, previous, reference, working, relationship = _preflight(run_dir, task_dir)
    _require_match(relationship, reference, working)
    code = args["code"]
    if not isinstance(code, str):
        raise ToolError("INVALID_ARGUMENT", "code must be a string")
    raw = code.encode("utf-8")
    if not 0 < len(raw) <= MAX_CODE_BYTES:
        raise ToolError("CODE_REJECTED", f"code must be at most {MAX_CODE_BYTES} bytes")
    timeout = args.get("timeout_ms", 60000)
    if type(timeout) is not int or not 1000 <= timeout <= 120000:
        raise ToolError("INVALID_ARGUMENT", "timeout_ms must be between 1000 and 120000")
    wait = args.get("wait", [])
    if len(wait) > 20:
        raise ToolError("INVALID_ARGUMENT", "at most 20 wait conditions are allowed")
    for condition in wait:
        _text(condition, "wait condition", 200)
    code_sha256 = raw_hash(raw)
    code_dir = run_dir / "mcp" / "code"
    code_dir.mkdir(parents=True, exist_ok=True)
    code_path = code_dir / f"{code_sha256}.js"
    code_path.write_text(code, encoding="utf-8", newline="\n")
    action = f"mcp.editor_step.{code_sha256[:16]}"
    command = ["editor", "step", "--run", str(run_dir), "--code-file", str(code_path),
               "--action", action, "--timeout", str(timeout), "--derive-claims"]
    for condition in wait:
        command += ["--wait", condition]
    if args.get("wait_timeout") is not None:
        wait_timeout = args["wait_timeout"]
        if isinstance(wait_timeout, bool) or not 0.5 <= wait_timeout <= 300:
            raise ToolError("INVALID_ARGUMENT", "wait_timeout must be between 0.5 and 300")
        command += ["--wait-timeout", str(wait_timeout)]
    result = ctx.runner.run(*command, timeout=timeout / 1000.0 + 90)
    if result.code != 0:
        payload = result.payload if isinstance(result.payload, dict) else {}
        message = payload.get("error") if isinstance(payload.get("error"), str) else ""
        raise ToolError("EDITOR_STEP_REJECTED",
                        message or "the EasyEDA editor step failed",
                        {"exit_code": result.code, "payload": payload,
                         "code_sha256": code_sha256,
                         "editor_log": ctx.relative(run_dir / "editor-log.json")})
    payload = _require(result)
    return {"ok": True, **payload, "code_sha256": code_sha256,
            "code_bytes": len(raw), "code_path": ctx.relative(code_path),
            "action": action, "editor_log": ctx.relative(run_dir / "editor-log.json"),
            "note": "the code is stored as evidence; claims were derived from the observed "
                    "semantic diff. EasyEDA API code is not an OS sandbox."}


def _diff_command(ctx, args, task_dir):
    command = ["diff", "--task", str(task_dir)]
    if args.get("run_id") is not None:
        command += ["--run", str(_run_dir(ctx, task_dir, args["run_id"]))]
    for name in ("before", "after"):
        if args.get(name) is not None:
            command += [f"--{name}", str(args[name])]
    for name in ("identity", "designator"):
        if args.get(name) is not None:
            command += [f"--{name}", _text(args[name], name, 512)]
    if args.get("field") is not None:
        command += ["--field", args["field"]]
    pin = ctx.load_pins(args.get("pin_set"))
    if pin is not None:
        if pin["trace_head"] is not None:
            command += ["--trace-head", pin["trace_head"]]
        if pin["operation_registry"] is not None:
            command += ["--operation-registry", str(pin["operation_registry"])]
    return command, pin


def semantic_diff(ctx, args):
    task_dir = _task_dir(ctx, args)
    command, pin = _diff_command(ctx, args, task_dir)
    payload = _require(ctx.runner.run(*command))
    payload["pin_set"] = pin["name"] if pin else None
    payload["pin_origin"] = pin["pin_origin"] if pin else None
    return payload


def evidence_locate(ctx, args):
    task_dir = _task_dir(ctx, args)
    command, pin = _diff_command(ctx, args, task_dir)
    payload = _require(ctx.runner.run(*command))
    run_dir = (_run_dir(ctx, task_dir, args["run_id"]) if args.get("run_id")
               else _latest_run(task_dir))
    try:
        operations = load_trace(run_dir)
    except (WorkspaceError, OSError, ValueError) as exc:
        raise ToolError("EVIDENCE_INVALID", str(exc)) from exc
    sequences = {operation.operation_id: operation.sequence for operation in operations}
    for item in payload.get("localization", []):
        ordinals = item.get("ordinals") or []
        item["revision_paths"] = [f"revisions/R{ordinal:02d}" for ordinal in ordinals]
        item["evidence"] = [
            {"operation_id": operation_id,
             "observation": f"observations/{sequences[operation_id]:02d}.json"}
            for operation_id in item.get("attributed_ops", [])
            if operation_id in sequences
        ]
    payload["pin_set"] = pin["name"] if pin else None
    payload["pin_origin"] = pin["pin_origin"] if pin else None
    payload["task"] = ctx.relative(task_dir)
    payload["run"] = ctx.relative(run_dir)
    return payload


def _pin_args(pin):
    result = ["--scope-sha256", pin["scope_sha256"]]
    if pin["trace_head"] is not None:
        result += ["--trace-head", pin["trace_head"]]
    if pin["requirements_sha256"] is not None:
        result += ["--requirements-sha256", pin["requirements_sha256"]]
    if pin["operation_registry"] is not None:
        result += ["--operation-registry", str(pin["operation_registry"])]
    return result


def verify(ctx, args):
    task_dir = _task_dir(ctx, args)
    pin = ctx.load_pins(args.get("pin_set"))
    command = ["verify", "--task", str(task_dir)]
    if args.get("run_id") is not None:
        run_dir = _run_dir(ctx, task_dir, args["run_id"])
        command += ["--run", str(run_dir)]
    if pin is not None:
        command += _pin_args(pin)
    if args.get("include_receipt"):
        command += ["--include-receipt"]
    payload = _require(ctx.runner.run(*command), allowed=(0, 2, 3))
    payload["pin_set"] = pin["name"] if pin else None
    payload["pin_origin"] = pin["pin_origin"] if pin else None
    return payload


def receipt_save(ctx, args):
    task_dir = _task_dir(ctx, args)
    run_dir = _run_dir(ctx, task_dir, args["run_id"])
    pin = ctx.load_pins(args["pin_set"])
    path = run_dir / "receipts" / f"{run_dir.name}.receipt.json"
    payload = _require(ctx.runner.run(
        "receipt", "save", "--task", str(task_dir), "--run", str(run_dir),
        "--receipt-out", str(path), *_pin_args(pin)), allowed=(0, 2, 3))
    return {**payload, "receipt_path": ctx.relative(path),
            "pin_set": pin["name"], "pin_origin": pin["pin_origin"]}


def receipt_get(ctx, args):
    task_dir = _task_dir(ctx, args)
    pin = ctx.load_pins(args.get("pin_set"))
    run_dir = None
    if args.get("run_id") is not None:
        run_dir = _run_dir(ctx, task_dir, args["run_id"])
    if args.get("receipt") is not None:
        receipt_path = ctx.resolve(args["receipt"], must_exist=True, kind="receipt")
    else:
        if run_dir is None:
            raise ToolError("INVALID_ARGUMENT", "receipt or run_id is required")
        receipt_path = run_dir / "receipts" / f"{run_dir.name}.receipt.json"
        if not receipt_path.is_file():
            raise ToolError("RECEIPT_NOT_FOUND", "the run has no stored receipt")
    if run_dir is None and receipt_path.parent.name == "receipts":
        candidate = receipt_path.parent.parent
        if candidate.parent == task_dir / "runs" and (candidate / "run.json").is_file():
            run_dir = _run_dir(ctx, task_dir, candidate.name)
    command = ["receipt", "check", "--receipt", str(receipt_path),
               "--task", str(task_dir)]
    if run_dir is not None:
        command += ["--run", str(run_dir)]
    if pin is not None:
        command += _pin_args(pin)
    result = ctx.runner.run(*command)
    if result.code == 1:
        payload = result.payload if isinstance(result.payload, dict) else {}
        raise ToolError("RECEIPT_MISMATCH",
                        payload.get("error") or "receipt does not match the evidence",
                        {"payload": payload, "receipt": ctx.relative(receipt_path)})
    payload = _require(result, allowed=(0, 2, 3))
    document = read_json_file(receipt_path)
    output = {"ok": True, **payload, "matches": True,
              "receipt_path": ctx.relative(receipt_path),
              "receipt_sha256": raw_hash(receipt_path.read_bytes()),
              "pin_set": pin["name"] if pin else None,
              "pin_origin": pin["pin_origin"] if pin else None}
    if args.get("include_receipt", True):
        output["receipt_document"] = document
    return output


def server_status(ctx, args):
    from . import __version__
    return {"ok": True,
            "server": {"name": SERVER_NAME, "version": __version__,
                        "protocol_versions": list(PROTOCOL_VERSIONS),
                        "root": ".", "pins_dir_configured": ctx.pins_dir is not None,
                        "pin_sets": ctx.pin_sets(), "test_tools": ctx.enable_test_tools,
                        "client": ctx.client,
                        "uptime_seconds": round(time.monotonic() - ctx.started_at, 3)},
            "trace": ctx.recorder.status() if ctx.recorder is not None else None,
            "tools": [tool.name for tool in TOOLS]}


def _test_delay(ctx, args):
    seconds = float(args.get("seconds", 1.0))
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        token = ctx.cancel_token
        if token is not None and getattr(token, "cancelled", False):
            return {"ok": True, "cancelled": True}
        time.sleep(0.05)
    return {"ok": True, "delayed_seconds": seconds}


TOOLS = [
    Tool("task_create",
         "Create a task and baseline snapshot from a native .eprj3 folder under the server "
         "root. Writes an unapproved Design Intent proposal. It does not approve changes.",
         _object({"project": PATH, "task_dir": PATH, "task_id": SHORT, "objective":
                  {"type": "string", "minLength": 1, "maxLength": 2000},
                  "executor": SHORT, "project_id": SHORT},
                 ("project", "task_dir", "task_id", "objective", "executor")),
         task_create, mutating=True),
    Tool("task_get",
         "Read-only view of the task, Design Intent proposal, approved scope and "
         "requirements summaries, and runs. Pin files shown here are not a trust anchor.",
         _object({"task": PATH}, ("task",)), task_get, read_only=True),
    Tool("run_start",
         "Start a run from the task baseline and capture revision R00. Fails if the run "
         "identifier already exists in this task.",
         _object({"task": PATH, "run_id": SHORT, "executor": SHORT},
                 ("task", "run_id")), run_start, mutating=True),
    Tool("run_status",
         "Read revision count, operation count, trace head hint and last trace entry.",
         _object({"task": PATH, "run_id": SHORT}, ("task", "run_id")),
         run_status, read_only=True),
    Tool("snapshot_capture",
         "Append a revision snapshot from the run's native working project. Optional wait "
         "conditions are polled by the core engine before capture.",
         _object({"task": PATH, "run_id": SHORT, "wait": WAIT,
                  "wait_timeout": {"type": "number", "minimum": 0.5, "maximum": 300}},
                 ("task", "run_id")), snapshot_capture, mutating=True),
    Tool("apply_native_operation",
         "Apply one whitelisted native-format operation (set_value on the schematic, "
         "move_pcb on the PCB) to the run's working project, capture a revision and record "
         "the observed delta. Deterministic adapter for fixture/CI projects; use "
         "editor_step for the real EasyEDA editor.",
         _object({"task": PATH, "run_id": SHORT,
                  "operation": {"type": "string", "enum": ["set_value", "move_pcb"]},
                  "designator": SHORT, "value": {"type": "string", "maxLength": 128},
                  "x_mil": {"type": "number", "minimum": -1000000000,
                            "maximum": 1000000000},
                  "y_mil": {"type": "number", "minimum": -1000000000,
                            "maximum": 1000000000}},
                 ("task", "run_id", "operation", "designator")),
         apply_native_operation, mutating=True),
    Tool("editor_step",
         "Run one EasyEDA Editor API code step against the run's working project. Code is "
         "bound to that project, size and timeout limited, hashed and stored as evidence. "
         "Claims are derived from the observed semantic diff; caller claims are not "
         "accepted. This is not an OS sandbox.",
         _object({"task": PATH, "run_id": SHORT,
                  "code": {"type": "string", "minLength": 1, "maxLength": 50000},
                  "timeout_ms": {"type": "integer", "minimum": 1000, "maximum": 120000},
                  "wait": WAIT,
                  "wait_timeout": {"type": "number", "minimum": 0.5, "maximum": 300}},
                 ("task", "run_id", "code")), editor_step, mutating=True),
    Tool("semantic_diff",
         "Semantic diff plus OPERATION/INTERVAL/UNKNOWN evidence localization for a "
         "revision range. OPERATION requires an owner pin set with a verified trace head.",
         _object({"task": PATH, "run_id": SHORT, "before": {"type": "integer", "minimum": 0},
                  "after": {"type": "integer", "minimum": 0}, "identity": {"type": "string"},
                  "designator": SHORT, "field": {"type": "string", "enum": list(FIELDS)},
                  "pin_set": SHORT}, ("task",)), semantic_diff, read_only=True),
    Tool("evidence_locate",
         "Locate evidence for an identity, designator or pad: deltas, localization levels, "
         "operation ids, observation files and revision paths.",
         _object({"task": PATH, "run_id": SHORT, "before": {"type": "integer", "minimum": 0},
                  "after": {"type": "integer", "minimum": 0}, "identity": {"type": "string"},
                  "designator": SHORT, "field": {"type": "string", "enum": list(FIELDS)},
                  "pin_set": SHORT}, ("task",)), evidence_locate, read_only=True),
    Tool("verify",
         "Read-only recomputation of current, historical and overall verification from "
         "the working project, native revisions and "
         "the owner pin set. Returns PASS/BLOCK/UNKNOWN; BLOCK or UNKNOWN is a valid "
         "verification result, not a tool error. Without pin_set, scope is untrusted and "
         "the overall result is UNKNOWN. Returns a computed receipt digest without writing files.",
         _object({"task": PATH, "run_id": SHORT, "pin_set": SHORT,
                  "include_receipt": {"type": "boolean"}}, ("task",)),
         verify, read_only=True),
    Tool("receipt_save",
         "Save a new historical Design Receipt using an independently pinned Owner scope. "
         "An identical saved receipt is reused; different bytes are never overwritten.",
         _object({"task": PATH, "run_id": SHORT, "pin_set": SHORT},
                 ("task", "run_id", "pin_set")),
         receipt_save, mutating=True, create_if_absent=True),
    Tool("receipt_get",
         "Recompute a stored Design Receipt from evidence and compare it byte-for-byte "
         "with the claimed receipt. A mismatch is a tool error.",
         _object({"task": PATH, "run_id": SHORT, "receipt": PATH, "pin_set": SHORT,
                  "include_receipt": {"type": "boolean"}}, ("task",)),
         receipt_get, read_only=True),
    Tool("server_status",
         "Server version, protocol versions, root, configured pin sets, MCP action trace "
         "head and chain validity.",
         _object({}), server_status, read_only=True),
]

TOOLS_BY_NAME = {tool.name: tool for tool in TOOLS}


def test_tools():
    return [Tool("_test_delay", "Test-only delay tool; registered only with "
                 "--enable-test-tools.", _object({"seconds": {"type": "number", "minimum": 0,
                                                              "maximum": 10}}),
                 _test_delay, read_only=True)]
