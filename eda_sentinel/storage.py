"""Workspace layout, native evidence capture and trace persistence."""

import json
import shutil
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from .easyeda import native_paths, project_snapshot
from .model import (AgentActionTrace, ApprovedScope, DesignIntent, ProjectSnapshot,
                    SemanticDelta, TaskRequirements, canonical, digest, is_hash, read_json,
                    write_json)

SCHEMA = "eda-sentinel.workspace/1"
NATIVE = {".eprj3", ".esch2", ".epcb2", ".ecfg", ".epan2"}
MAX_TRACE_BYTES = 8 * 1024 * 1024


class WorkspaceError(Exception):
    """A bounded, user-facing workspace error."""


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ensure_new(path: Path, what="output"):
    if path.exists() and any(path.iterdir()):
        raise WorkspaceError(f"{what} already exists and is not empty: {path}")
    path.mkdir(parents=True, exist_ok=True)


def native_only(path: Path):
    if path.is_file():
        if path.suffix.lower() != ".eprj3":
            raise WorkspaceError("project path must be an .eprj3 folder or file")
        return path.parent
    if not path.is_dir():
        raise WorkspaceError(f"project folder not found: {path}")
    return path


def copy_native(source: Path, target: Path):
    """Copy only native design files and preserve their relative paths."""
    source = native_only(source)
    target.mkdir(parents=True, exist_ok=True)
    copied = 0
    for path in native_paths(source):
        if path.is_symlink() or not path.resolve().is_relative_to(source.resolve()):
            raise WorkspaceError(f"refusing external or symbolic native path: {path}")
        relative = path.relative_to(source)
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
        copied += 1
    if not copied:
        raise WorkspaceError(f"no native project files found in {source}")
    return copied


def load_json_file(path: Path, what="JSON"):
    try:
        return read_json(Path(path).read_bytes())
    except (OSError, ValueError, TypeError) as exc:
        raise WorkspaceError(f"cannot read {what}: {path}") from exc


def task_manifest(task_dir: Path):
    return load_json_file(task_dir / "task.json", "task manifest")


def load_task(task_dir: Path):
    task = task_manifest(task_dir)
    required = {"schema", "task_id", "project_id", "objective", "executor", "baseline",
                "baseline_hash", "created_at"}
    if (not isinstance(task, dict) or set(task) != required
            or task["schema"] != "eda-sentinel.task/1"
            or not all(isinstance(task[key], str) and task[key]
                       for key in ("task_id", "project_id", "objective", "executor", "baseline"))
            or not is_hash(task["baseline_hash"])):
        raise WorkspaceError("invalid task manifest")
    return task


def load_intent(task_dir: Path):
    source = load_json_file(task_dir / "intent.json", "design intent")
    if not isinstance(source, dict) or set(source) != {
            "task_id", "project_id", "objective", "acceptance_fields"}:
        raise WorkspaceError("invalid design intent")
    fields = source["acceptance_fields"]
    if not isinstance(fields, list) or not all(isinstance(item, str) for item in fields):
        raise WorkspaceError("invalid design intent acceptance fields")
    intent = DesignIntent(source["task_id"], source["project_id"], source["objective"],
                          tuple(fields))
    return intent


def load_scope(path: Path):
    source = load_json_file(path, "approved scope")
    if not isinstance(source, dict) or set(source) != {
            "intent_hash", "baseline_hash", "approver", "changes"}:
        raise WorkspaceError("invalid approved scope")
    changes = source["changes"]
    if not isinstance(changes, list):
        raise WorkspaceError("invalid approved scope changes")
    deltas = []
    for change in changes:
        if not isinstance(change, dict) or set(change) != {"key", "before", "after"}:
            raise WorkspaceError("invalid approved change")
        deltas.append(SemanticDelta(change["key"], change["before"], change["after"]))
    return ApprovedScope(source["intent_hash"], source["baseline_hash"],
                         source["approver"], tuple(deltas))


def load_requirements(path: Path):
    source = load_json_file(path, "task requirements")
    if not isinstance(source, dict) or set(source) != {
            "intent_hash", "baseline_hash", "scope_hash", "approver", "required_changes"}:
        raise WorkspaceError("invalid task requirements")
    changes = source["required_changes"]
    if not isinstance(changes, list):
        raise WorkspaceError("invalid required changes")
    deltas = []
    for change in changes:
        if not isinstance(change, dict) or set(change) != {"key", "before", "after"}:
            raise WorkspaceError("invalid required change")
        deltas.append(SemanticDelta(change["key"], change["before"], change["after"]))
    return TaskRequirements(source["intent_hash"], source["baseline_hash"],
                            source["scope_hash"], source["approver"], tuple(deltas))


def load_run(run_dir: Path, task_dir: Path):
    run = load_json_file(run_dir / "run.json", "run manifest")
    expected = {"schema", "run_id", "task_id", "executor", "project_id", "created_at",
                "native", "revisions", "trace"}
    if (not isinstance(run, dict) or set(run) != expected
            or run["schema"] != "eda-sentinel.run/1"
            or not all(isinstance(run[key], str) and run[key]
                       for key in ("run_id", "task_id", "executor", "project_id", "created_at"))
            or run["native"] != "native" or run["revisions"] != "revisions"
            or run["trace"] != "trace.jsonl"):
        raise WorkspaceError("invalid run manifest")
    if run["task_id"] != load_task(task_dir)["task_id"]:
        raise WorkspaceError("run is not bound to this task")
    return run


def revision_dirs(run_dir: Path):
    root = run_dir / "revisions"
    if not root.is_dir():
        raise WorkspaceError("run has no revision directory")
    dirs = sorted((path for path in root.iterdir() if path.is_dir()),
                  key=lambda path: path.name)
    ordinals = []
    for path in dirs:
        if len(path.name) != 3 or not path.name.startswith("R") or not path.name[1:].isdigit():
            raise WorkspaceError("invalid revision directory name")
        ordinals.append((int(path.name[1:]), path))
    ordinals.sort()
    if [index for index, _ in ordinals] != list(range(len(ordinals))):
        raise WorkspaceError("revision ordinals are not contiguous")
    return [path for _, path in ordinals]


def load_snapshots(run_dir: Path, project_id: str):
    """Recompute every snapshot from stored native revisions; never trust metadata."""
    snapshots = [project_snapshot(path, project_id) for path in revision_dirs(run_dir)]
    if len(snapshots) < 2:
        raise WorkspaceError("a run requires at least two revisions")
    return snapshots


def append_revision(run_dir: Path):
    run = load_json_file(run_dir / "run.json", "run manifest")
    root = run_dir / "revisions"
    existing = revision_dirs(run_dir) if root.is_dir() and any(root.iterdir()) else []
    ordinal = len(existing)
    target = root / f"R{ordinal:02d}"
    if target.exists():
        raise WorkspaceError("revision directory already exists")
    copy_native(run_dir / run["native"], target)
    snapshot = project_snapshot(target, run["project_id"])
    write_json(run_dir / "revisions.json", {
        "schema": "eda-sentinel.revisions/1",
        "project_id": run["project_id"],
        "count": ordinal + 1,
        "revisions": [
            {"ordinal": index, "directory": f"R{index:02d}",
             "snapshot_hash": project_snapshot(root / f"R{index:02d}",
                                               run["project_id"]).snapshot_hash}
            for index in range(ordinal + 1)
        ],
    })
    return ordinal, snapshot


def load_trace(run_dir: Path):
    path = run_dir / "trace.jsonl"
    if not path.is_file():
        return []
    raw = path.read_bytes()
    if len(raw) > MAX_TRACE_BYTES:
        raise WorkspaceError("trace exceeds the evidence budget")
    operations = []
    for line in raw.splitlines():
        if not line:
            continue
        try:
            record = read_json(line)
        except ValueError as exc:
            raise WorkspaceError("invalid trace JSON") from exc
        expected = {"operation_id", "task_id", "run_id", "executor", "sequence", "previous",
                    "before_revision", "after_revision", "before_snapshot", "after_snapshot",
                    "action", "observed_result_hash", "claims"}
        if not isinstance(record, dict) or set(record) != expected:
            raise WorkspaceError("invalid trace entry")
        claims = record["claims"]
        if not isinstance(claims, list):
            raise WorkspaceError("invalid trace claims")
        deltas = []
        for claim in claims:
            if not isinstance(claim, dict) or set(claim) != {"key", "before", "after"}:
                raise WorkspaceError("invalid trace claim")
            deltas.append(SemanticDelta(claim["key"], claim["before"], claim["after"]))
        record["claims"] = tuple(deltas)
        operations.append(AgentActionTrace(**record))
    return operations


def load_observations(run_dir: Path, operations):
    """Return (usable_operations, problems). Observations are re-hashed, not trusted."""
    problems, usable = [], []
    for operation in operations:
        path = run_dir / "observations" / f"{operation.sequence:02d}.json"
        try:
            observation = read_json(path.read_bytes())
        except (OSError, ValueError, TypeError):
            problems.append(f"missing observation for sequence {operation.sequence}")
            continue
        if digest(observation) != operation.observed_result_hash:
            problems.append(f"observation hash mismatch at sequence {operation.sequence}")
            continue
        usable.append(operation)
    return tuple(usable), tuple(problems)


def record_operation(run_dir: Path, action, observation, claims, before_ordinal=None,
                     after_ordinal=None, operation_id=None, executor=None):
    run = load_json_file(run_dir / "run.json", "run manifest")
    if not isinstance(action, str) or not action:
        raise WorkspaceError("operation action must be a non-empty string")
    revisions = revision_dirs(run_dir)
    operations = load_trace(run_dir)
    sequence = len(operations)
    after_index = len(revisions) - 1 if after_ordinal is None else int(after_ordinal)
    before_index = after_index - 1 if before_ordinal is None else int(before_ordinal)
    if before_index < 0 or after_index >= len(revisions) or before_index + 1 != after_index:
        raise WorkspaceError("operation must bind adjacent revisions")
    snapshots = [project_snapshot(path, run["project_id"]) for path in revisions]
    from .engine import revisions_for
    from .model import Run
    run_record = Run(run["run_id"], run["task_id"], executor or run["executor"])
    revision_records = revisions_for(run_record, snapshots)
    if not isinstance(observation, (dict, list, str, int, float, bool)) and observation is not None:
        raise WorkspaceError("observation must be JSON data")
    observed_hash = digest(observation)
    if operation_id is None:
        operation_id = operation_id_for(run["task_id"], run["run_id"], sequence)
    operation = AgentActionTrace(
        operation_id, run["task_id"], run["run_id"], run_record.executor, sequence,
        operations[-1].entry_hash if operations else None,
        revision_records[before_index].revision_id,
        revision_records[after_index].revision_id,
        snapshots[before_index].snapshot_hash, snapshots[after_index].snapshot_hash,
        action, observed_hash, tuple(claims))
    run_dir.joinpath("observations").mkdir(exist_ok=True)
    write_json(run_dir / "observations" / f"{sequence:02d}.json", observation)
    path = run_dir / "trace.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as stream:
        stream.write(canonical(asdict(operation)))
    write_json(run_dir / "trace.head", {"head": operation.entry_hash,
                                        "operations": len(operations) + 1,
                                        "origin": "recorder-hint"})
    return operation


def operation_id_for(task_id, run_id, sequence):
    import uuid
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"eda-sentinel/{task_id}/{run_id}/{sequence}"))


def load_pin_file(path: Path):
    """Load an owner-retained pin file.  The caller decides whether to trust it."""
    source = load_json_file(path, "pin file")
    if not isinstance(source, dict):
        raise WorkspaceError("invalid pin file")
    return source


def trace_head_hint(run_dir: Path):
    path = run_dir / "trace.head"
    if not path.is_file():
        return None
    source = load_json_file(path, "trace head hint")
    return source.get("head") if isinstance(source, dict) else None


def aggregate_registry(run_dirs, exclude_run=None):
    ids = []
    for run_dir in run_dirs:
        run_dir = Path(run_dir)
        try:
            run = load_json_file(run_dir / "run.json", "run manifest")
            if exclude_run and run.get("run_id") == exclude_run:
                continue
            ids.extend(operation.operation_id for operation in load_trace(run_dir))
        except WorkspaceError:
            continue
    return sorted(set(ids))


def wait_snapshot(folder: Path, project_id: str, conditions, timeout=30.0, interval=0.25):
    """Poll disk until each field:designator[:pad]=value condition is stable twice."""
    import time
    parsed = []
    for condition in conditions:
        left, sep, expected = condition.partition("=")
        if not sep:
            raise WorkspaceError(f"invalid wait condition: {condition}")
        parts = left.split(":")
        if len(parts) not in (2, 3):
            raise WorkspaceError(f"invalid wait condition: {condition}")
        if parts[0] == "locked":
            if expected not in ("true", "false"):
                raise WorkspaceError("locked expects true or false")
            expected_value = expected == "true"
        else:
            expected_value = expected
        parsed.append((parts[0], parts[1], parts[2] if len(parts) == 3 else None, expected_value))
    deadline = time.monotonic() + timeout
    previous = None
    while time.monotonic() < deadline:
        snapshot = project_snapshot(folder, project_id)
        if snapshot.comparable:
            matched = True
            for field, designator, pad, expected_value in parsed:
                candidates = []
                for key, value in snapshot.observed.items():
                    try:
                        document, obj, name = read_json(key)
                    except ValueError:
                        continue
                    if name != field:
                        continue
                    if field == "pad_net":
                        try:
                            parent, number = read_json(obj)
                        except ValueError:
                            continue
                        if parent == designator and number == pad:
                            candidates.append(value)
                    elif obj == designator:
                        candidates.append(value)
                if len(candidates) != 1 or canonical(candidates[0]) != canonical(expected_value):
                    matched = False
                    break
            if matched:
                if previous == snapshot.snapshot_hash:
                    return snapshot
                previous = snapshot.snapshot_hash
            else:
                previous = None
        time.sleep(interval)
    raise WorkspaceError("timed out waiting for native state")


def snapshot_from_folder(folder: Path, project_id: str):
    """Read-only snapshot helper used by demos and tests."""
    return project_snapshot(folder, project_id)
