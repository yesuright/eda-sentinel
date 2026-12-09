"""Unified operational CLI for EDA Sentinel."""

import argparse
import json
import os
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path, PurePosixPath

from . import __version__
from .easyeda import project_snapshot, working_relationship
from .editor import find_project_file, run_code
from .engine import (assess_replay, attribute_observations, audit, compute_overall, diff,
                     evaluate_working_project, requirements_problem, revisions_for,
                     scope_problem, verify_trace)
from .model import (EASYEDA, FIELDS, REPLAY_EXIT_CODES, AgentActionTrace, ApprovedScope,
                    DesignIntent, DesignReceipt, OverallVerdict, PolicyVerdict,
                    ProjectSnapshot, RegressionAttribution, ReplayAssessment, RequiredOutcome,
                    Run, SemanticDelta, TaskFulfillment, TaskRequirements, canonical, digest,
                    is_hash, raw_hash, read_json, valid_identity, write_json)
from .storage import (WorkspaceError, aggregate_registry, append_revision, copy_native,
                      ensure_new, load_intent, load_json_file, load_observations, load_pin_file,
                      load_requirements, load_run, load_scope, load_snapshots, load_task,
                      load_trace, native_only, record_operation, revision_dirs,
                      task_manifest, trace_head_hint, utc_now, wait_snapshot)


def emit(value, stream=sys.stdout):
    stream.buffer.write(canonical(value))
    stream.flush()


def fail(message, code=1):
    emit({"ok": False, "error": message}, sys.stderr)
    return code


def receipt_from_dict(source):
    expected = {
        "schema", "task_id", "intent_hash", "run_id", "run_hash", "scope_hash",
        "requirements_hash", "revision_ids", "snapshot_hashes", "semantic_hashes",
        "trace_head", "trace_anchor", "trace_verified", "current", "history",
        "attribution", "localization", "fulfillment", "overall",
    }
    if not isinstance(source, dict) or set(source) != expected:
        raise WorkspaceError("invalid receipt envelope")

    def payload(value):
        if not isinstance(value, dict):
            raise WorkspaceError("invalid receipt payload")
        return value

    def policy(value):
        value = payload(value)
        if set(value) != {"status", "violations", "unknown"}:
            raise WorkspaceError("invalid policy verdict")
        violations = []
        for change in value["violations"]:
            change = payload(change)
            if set(change) != {"key", "before", "after"}:
                raise WorkspaceError("invalid violation")
            violations.append(SemanticDelta(change["key"], change["before"], change["after"]))
        return PolicyVerdict(value["status"], tuple(violations), tuple(value["unknown"]))

    def attribution(value):
        value = payload(value)
        if set(value) != {"change", "level", "before_revision", "after_revision",
                          "attributed_ops"}:
            raise WorkspaceError("invalid attribution")
        change = value["change"]
        if change is not None:
            change = payload(change)
            if set(change) != {"key", "before", "after"}:
                raise WorkspaceError("invalid attributed change")
            change = SemanticDelta(change["key"], change["before"], change["after"])
        return RegressionAttribution(change, value["level"], value["before_revision"],
                                     value["after_revision"], tuple(value["attributed_ops"]))

    def fulfillment(value):
        value = payload(value)
        if set(value) != {"status", "required", "unknown"}:
            raise WorkspaceError("invalid fulfillment")
        required = []
        for item in value["required"]:
            item = payload(item)
            if set(item) != {"change", "status", "observed"}:
                raise WorkspaceError("invalid required outcome")
            change = payload(item["change"])
            if set(change) != {"key", "before", "after"}:
                raise WorkspaceError("invalid required change")
            required.append(RequiredOutcome(
                SemanticDelta(change["key"], change["before"], change["after"]),
                item["status"], item["observed"]))
        return TaskFulfillment(value["status"], tuple(required), tuple(value["unknown"]))

    def overall(value):
        value = payload(value)
        if set(value) != {"status", "exit_code", "reasons", "current_status",
                          "history_status", "evidence_complete", "scope_verified",
                          "trace_verified"}:
            raise WorkspaceError("invalid overall verdict")
        if value["status"] not in ("PASS", "BLOCK", "UNKNOWN"):
            raise WorkspaceError("invalid overall status")
        if value["exit_code"] != {"PASS": 0, "BLOCK": 2, "UNKNOWN": 3}[value["status"]]:
            raise WorkspaceError("overall status and exit code disagree")
        return OverallVerdict(value["status"], value["exit_code"], tuple(value["reasons"]),
                              value["current_status"], value["history_status"],
                              value["evidence_complete"], value["scope_verified"],
                              value["trace_verified"])

    receipt = DesignReceipt(
        source["schema"], source["task_id"], source["intent_hash"], source["run_id"],
        source["run_hash"], source["scope_hash"], source["requirements_hash"],
        tuple(source["revision_ids"]), tuple(source["snapshot_hashes"]),
        tuple(source["semantic_hashes"]), source["trace_head"], source["trace_anchor"],
        source["trace_verified"], policy(source["current"]), policy(source["history"]),
        tuple(attribution(item) for item in source["attribution"]),
        tuple(attribution(item) for item in source["localization"]),
        fulfillment(source["fulfillment"]), overall(source["overall"]))
    if receipt.overall.current_status != receipt.current.status:
        raise WorkspaceError("overall current status differs from the current verdict")
    if receipt.overall.history_status != receipt.history.status:
        raise WorkspaceError("overall history status differs from the history verdict")
    if len({len(receipt.revision_ids), len(receipt.snapshot_hashes),
            len(receipt.semantic_hashes)}) != 1:
        raise WorkspaceError("receipt revision sequences have different lengths")
    return receipt


def claims_from_file(path):
    if path is None:
        return ()
    source = load_json_file(Path(path), "claims")
    if not isinstance(source, list):
        raise WorkspaceError("claims file must be a JSON array")
    claims = []
    for change in source:
        if not isinstance(change, dict) or set(change) != {"key", "before", "after"}:
            raise WorkspaceError("invalid claim")
        if not valid_identity(change["key"]):
            raise WorkspaceError("invalid claim identity")
        claims.append(SemanticDelta(change["key"], change["before"], change["after"]))
    if len({claim.key for claim in claims}) != len(claims):
        raise WorkspaceError("duplicate claim identity")
    return tuple(claims)


def latest_run(task_dir):
    root = task_dir / "runs"
    runs = sorted((path for path in root.iterdir() if path.is_dir()), key=lambda p: p.name)
    if not runs:
        raise WorkspaceError("task has no runs")
    return runs[-1]


def pin_value(args, name):
    value = getattr(args, name)
    return value if is_hash(value) else None


def read_registry(path):
    if path is None:
        return None
    source = load_json_file(Path(path), "operation registry")
    if not isinstance(source, list) or not all(isinstance(item, str) for item in source):
        raise WorkspaceError("operation registry must be a JSON array of strings")
    return source


def do_task_create(args):
    project = native_only(Path(args.project))
    out = Path(args.out)
    ensure_new(out, "task directory")
    copy_native(project, out / "baseline")
    project_id = args.project_id or project.name
    baseline = project_snapshot(out / "baseline", project_id)
    manifest = {
        "schema": "eda-sentinel.task/1",
        "task_id": args.task_id,
        "project_id": project_id,
        "objective": args.objective,
        "executor": args.executor,
        "baseline": "baseline",
        "baseline_hash": baseline.snapshot_hash,
        "created_at": utc_now(),
    }
    write_json(out / "task.json", manifest)
    write_json(out / "baseline.snapshot.json", baseline.record())
    return 0, {"ok": True, "task": str(out), "task_id": args.task_id,
               "project_id": project_id, "baseline_hash": baseline.snapshot_hash,
               "semantic_hash": baseline.semantic_hash, "files": len(baseline.files)}


def do_intent_create(args):
    task_dir = Path(args.task)
    task = load_task(task_dir)
    intent = DesignIntent(task["task_id"], task["project_id"],
                          args.objective or task["objective"],
                          tuple(args.acceptance_fields or FIELDS))
    write_json(Path(args.file), asdict(intent))
    if args.review_md:
        Path(args.review_md).write_text(
            "# Design Intent\n\n"
            f"- Task: `{intent.task_id}`\n"
            f"- Project: `{intent.project_id}`\n"
            f"- Objective: {intent.objective}\n"
            f"- Acceptance fields: {', '.join(intent.acceptance_fields)}\n"
            f"- Intent digest: `{digest(asdict(intent))}`\n\n"
            "This file is the Agent's proposal for review. It does not approve any change.\n",
            encoding="utf-8", newline="\n")
    return 0, {"ok": True, "intent": str(args.file),
               "intent_hash": digest(asdict(intent)),
               "review": args.review_md or None}


def do_intent_show(args):
    source = load_json_file(Path(args.file), "design intent")
    return 0, {"ok": True, "intent": source, "intent_hash": digest(source)}


def do_scope_import(args):
    task_dir = Path(args.task)
    task = load_task(task_dir)
    intent = load_intent(task_dir)
    baseline = project_snapshot(task_dir / task["baseline"], task["project_id"])
    scope = load_scope(Path(args.file))
    if not is_hash(args.expect_sha256):
        raise WorkspaceError("--expect-sha256 must be a trusted scope digest")
    if digest(asdict(scope)) != args.expect_sha256:
        raise WorkspaceError("approved scope does not match the supplied digest")
    check_run = Run("scope-import", task["task_id"], task["executor"])
    problem = scope_problem(intent, check_run, baseline, scope, args.expect_sha256)
    if problem is not None:
        raise WorkspaceError("approved scope rejected: " + problem)
    approval = task_dir / "approval"
    if approval.exists() and any(approval.iterdir()) and not args.replace:
        raise WorkspaceError("approval already exists; pass --replace to replace it")
    if approval.exists():
        import shutil
        shutil.rmtree(approval)
    approval.mkdir(parents=True)
    write_json(approval / "scope.json", asdict(scope))
    (approval / "scope.sha256").write_text(args.expect_sha256 + "\n", encoding="ascii",
                                           newline="\n")
    pins = {"schema": "eda-sentinel.owner-pins/1", "pin_origin": args.pin_origin,
            "scope_sha256": args.expect_sha256}
    if args.requirements:
        requirements = load_requirements(Path(args.requirements))
        if not is_hash(args.requirements_sha256):
            raise WorkspaceError("requirements require --requirements-sha256")
        req_problem = requirements_problem(
            requirements, intent, check_run, baseline, scope, args.expect_sha256,
            args.requirements_sha256)
        if req_problem is not None:
            raise WorkspaceError("task requirements rejected: " + req_problem)
        write_json(approval / "requirements.json", asdict(requirements))
        (approval / "requirements.sha256").write_text(
            args.requirements_sha256 + "\n", encoding="ascii", newline="\n")
        pins["requirements_sha256"] = args.requirements_sha256
    write_json(approval / "pins.json", pins)
    return 0, {"ok": True, "approval": str(approval), "scope_sha256": args.expect_sha256,
               "approver": scope.approver, "changes": len(scope.changes),
               "requirements_sha256": pins.get("requirements_sha256")}


def do_run_start(args):
    task_dir = Path(args.task)
    task = load_task(task_dir)
    load_intent(task_dir)
    run_dir = task_dir / "runs" / args.run_id
    ensure_new(run_dir, "run directory")
    (run_dir / "native").mkdir(parents=True)
    copy_native(task_dir / task["baseline"], run_dir / "native")
    run = {
        "schema": "eda-sentinel.run/1",
        "run_id": args.run_id,
        "task_id": task["task_id"],
        "executor": args.executor or task["executor"],
        "project_id": task["project_id"],
        "created_at": utc_now(),
        "native": "native",
        "revisions": "revisions",
        "trace": "trace.jsonl",
    }
    write_json(run_dir / "run.json", run)
    (run_dir / "trace.jsonl").write_bytes(b"")
    ordinal, snapshot = append_revision(run_dir)
    return 0, {"ok": True, "run": str(run_dir), "run_id": args.run_id,
               "revision": ordinal, "snapshot_hash": snapshot.snapshot_hash,
               "semantic_hash": snapshot.semantic_hash}


def do_run_snapshot(args):
    run_dir = Path(args.run)
    run = load_run(run_dir, run_dir.parents[1])
    if args.wait:
        wait_snapshot(run_dir / "native", run["project_id"], args.wait,
                      timeout=args.wait_timeout)
    ordinal, snapshot = append_revision(run_dir)
    return 0, {"ok": True, "revision": ordinal, "snapshot_hash": snapshot.snapshot_hash,
               "semantic_hash": snapshot.semantic_hash, "unknown": list(snapshot.unknown),
               "comparable": snapshot.comparable}


def do_run_record(args):
    run_dir = Path(args.run)
    run = load_run(run_dir, run_dir.parents[1])
    observation = load_json_file(Path(args.observation), "operation observation")
    claims = claims_from_file(args.claims)
    operation = record_operation(run_dir, args.action, observation, claims,
                                 args.before, args.after, args.operation_id, args.executor)
    return 0, {"ok": True, "operation_id": operation.operation_id,
               "sequence": operation.sequence, "entry_hash": operation.entry_hash,
               "claims": len(operation.claims)}


def do_run_status(args):
    run_dir = Path(args.run)
    task_dir = run_dir.parents[1]
    run = load_run(run_dir, task_dir)
    revisions = revision_dirs(run_dir)
    operations = load_trace(run_dir)
    return 0, {"ok": True, "run_id": run["run_id"], "revisions": len(revisions),
               "operations": len(operations), "trace_head_hint": trace_head_hint(run_dir),
               "last_entry": operations[-1].entry_hash if operations else None}


def do_task_show(args):
    """Read-only inspection of a task, its proposal, approval and runs."""
    task_dir = Path(args.task)
    task = load_task(task_dir)
    baseline_info = {"snapshot_hash": None, "semantic_hash": None, "files": [],
                     "matches_manifest": False, "error": None}
    try:
        baseline = project_snapshot(task_dir / task["baseline"], task["project_id"])
        baseline_info = {
            "snapshot_hash": baseline.snapshot_hash,
            "semantic_hash": baseline.semantic_hash,
            "files": sorted(baseline.files),
            "comparable": baseline.comparable,
            "unknown": list(baseline.unknown),
            "matches_manifest": baseline.snapshot_hash == task["baseline_hash"],
            "error": None,
        }
    except (OSError, ValueError, WorkspaceError) as exc:
        baseline_info["error"] = str(exc)
    intent = None
    intent_hash = None
    if (task_dir / "intent.json").is_file():
        proposal = load_intent(task_dir)
        intent = asdict(proposal)
        intent_hash = digest(asdict(proposal))
    approval = {"present": (task_dir / "approval").is_dir(), "scope": None,
                "requirements": None, "pins": None}
    scope_path = task_dir / "approval/scope.json"
    if scope_path.is_file():
        scope = load_scope(scope_path)
        scope_hash = digest(asdict(scope))
        pins = {}
        if (task_dir / "approval/pins.json").is_file():
            pins = load_pin_file(task_dir / "approval/pins.json")
        approval["scope"] = {
            "scope_hash": scope_hash,
            "intent_hash": scope.intent_hash,
            "baseline_hash": scope.baseline_hash,
            "approver": scope.approver,
            "changes": [asdict(change) for change in scope.changes],
            "pinned_sha256": pins.get("scope_sha256"),
            "pin_matches": pins.get("scope_sha256") == scope_hash,
        }
        approval["pins"] = {"schema": pins.get("schema"),
                            "pin_origin": pins.get("pin_origin")}
    requirements_path = task_dir / "approval/requirements.json"
    if requirements_path.is_file():
        requirements = load_requirements(requirements_path)
        requirements_hash = digest(asdict(requirements))
        pins = approval.get("pins") or {}
        if (task_dir / "approval/pins.json").is_file():
            pins = load_pin_file(task_dir / "approval/pins.json")
        approval["requirements"] = {
            "requirements_hash": requirements_hash,
            "approver": requirements.approver,
            "required_changes": [asdict(change) for change in requirements.required_changes],
            "pinned_sha256": pins.get("requirements_sha256"),
            "pin_matches": pins.get("requirements_sha256") == requirements_hash,
        }
    runs = []
    root = task_dir / "runs"
    if root.is_dir():
        for run_dir in sorted(path for path in root.iterdir() if path.is_dir()):
            entry = {"run_id": run_dir.name}
            try:
                run = load_run(run_dir, task_dir)
                revisions = revision_dirs(run_dir)
                operations = load_trace(run_dir)
                receipts = sorted(
                    path.relative_to(run_dir).as_posix()
                    for path in (run_dir / "receipts").glob("*.json"))
                entry.update({
                    "run_id": run["run_id"], "executor": run["executor"],
                    "project_id": run["project_id"], "created_at": run["created_at"],
                    "revisions": len(revisions), "operations": len(operations),
                    "trace_head_hint": trace_head_hint(run_dir),
                    "last_entry": operations[-1].entry_hash if operations else None,
                    "receipts": receipts,
                    "verification": (run_dir / "verification.json").is_file(),
                })
            except (OSError, ValueError, WorkspaceError) as exc:
                entry["error"] = str(exc)
            runs.append(entry)
    return 0, {"ok": True, "task": task, "baseline": baseline_info, "intent": intent,
               "intent_hash": intent_hash, "approval": approval, "runs": runs,
               "note": "read-only view; approved scope and trace pins must be held outside "
                       "the task workspace for verification"}


def _diff_change_matches(change, args):
    if args.identity is not None and change.key != args.identity:
        return False
    try:
        _doc, obj, field = read_json(change.key)
    except ValueError:
        return False
    if args.field is not None and field != args.field:
        return False
    if args.designator is not None:
        if field == "pad_net":
            try:
                parent, _pad = read_json(obj)
            except ValueError:
                return False
            if parent != args.designator:
                return False
        elif obj != args.designator:
            return False
    return True


def do_diff(args):
    """Semantic diff and evidence localization for a revision range."""
    task_dir = Path(args.task)
    task = load_task(task_dir)
    run_dir = Path(args.run) if args.run else latest_run(task_dir)
    run = load_run(run_dir, task_dir)
    snapshots = load_snapshots(run_dir, task["project_id"])
    if len(snapshots) < 2:
        raise WorkspaceError("a run requires at least two revisions")
    before = 0 if args.before is None else args.before
    after = len(snapshots) - 1 if args.after is None else args.after
    if not 0 <= before < after < len(snapshots):
        raise WorkspaceError("before/after revision ordinals are out of range")
    run_record = Run(run["run_id"], run["task_id"], run["executor"])
    revisions = revisions_for(run_record, snapshots)
    registry = read_registry(args.operation_registry)
    expected_head = pin_value(args, "trace_head")
    problems = ()
    try:
        operations = load_trace(run_dir)
        operations, problems = load_observations(run_dir, operations)
    except WorkspaceError as exc:
        operations, problems = (), (str(exc),)
    if problems:
        operations = ()
    verified = verify_trace(run_record, revisions, operations, expected_head, registry)
    edges = set(range(before + 1, after + 1))
    trace_verified = bool(verified) and edges.issubset(set(verified))
    localization = attribute_observations(run_record, snapshots, operations,
                                          expected_head, registry)
    ordinals = {revision.revision_id: index for index, revision in enumerate(revisions)}
    selected = []
    for item in localization:
        index = ordinals.get(item.after_revision)
        if index is None or not before < index <= after:
            continue
        if item.change is None:
            if args.identity is not None or args.designator is not None or args.field is not None:
                continue
        elif not _diff_change_matches(item.change, args):
            continue
        selected.append({**asdict(item), "ordinals": [index - 1, index]})
    for index in range(before + 1, after + 1):
        if snapshots[index - 1].comparable and snapshots[index].comparable:
            continue
        if args.identity is not None or args.designator is not None or args.field is not None:
            continue
        selected.append({
            "change": None, "level": "UNKNOWN",
            "before_revision": revisions[index - 1].revision_id,
            "after_revision": revisions[index].revision_id,
            "attributed_ops": [], "ordinals": [index - 1, index],
            "reason": "snapshot is not comparable",
        })
    selected.sort(key=lambda item: tuple(item["ordinals"]))
    deltas = [asdict(change) for change in diff(snapshots[before], snapshots[after])
              if _diff_change_matches(change, args)]
    unknown = set()
    for index in range(before, after + 1):
        unknown.update(snapshots[index].unknown)
    unknown.update(problems)
    if expected_head is not None and not trace_verified:
        unknown.add("trace evidence does not verify for the selected revision range")
    if expected_head is None:
        evidence_status = "UNPINNED"
    elif trace_verified:
        evidence_status = "PINNED_VERIFIED"
    else:
        evidence_status = "PIN_INVALID"
    return 0, {
        "ok": True, "task_id": task["task_id"], "run_id": run["run_id"],
        "before": before, "after": after,
        "before_revision": revisions[before].revision_id,
        "after_revision": revisions[after].revision_id,
        "deltas": deltas,
        "localization": selected,
        "trace_verified": trace_verified,
        "evidence_status": evidence_status,
        "observation_problems": list(problems),
        "unknown": sorted(unknown),
        "note": "OPERATION requires a verified trace anchored by an external head; "
                "INTERVAL means the change is localized only between revisions",
    }



def _verify(args, receipt_path=None, *, working_project=False):
    task_dir = Path(args.task)
    task = load_task(task_dir)
    intent = load_intent(task_dir)
    baseline = project_snapshot(task_dir / task["baseline"], task["project_id"])
    if baseline.snapshot_hash != task["baseline_hash"]:
        raise WorkspaceError("task baseline native evidence changed")
    run_dir = Path(args.run) if args.run else latest_run(task_dir)
    run = load_run(run_dir, task_dir)
    try:
        snapshots = load_snapshots(run_dir, task["project_id"])
    except (WorkspaceError, OSError) as exc:
        if not working_project:
            raise
        unknown = PolicyVerdict("UNKNOWN", unknown=("recorded snapshot unavailable",))
        overall = compute_overall(unknown, unknown, None, False, False)
        return None, {"ok": True, "verification_mode": "CURRENT_WORKING_PROJECT",
                      "overall": asdict(overall), "current": "UNKNOWN", "history": "UNKNOWN",
                      "working_project": {"relationship": "UNVERIFIABLE", "unknown": [str(exc)]}}
    scope, scope_hash = None, pin_value(args, "scope_sha256")
    if (task_dir / "approval/scope.json").is_file():
        scope = load_scope(task_dir / "approval/scope.json")
    requirements, requirements_hash = None, pin_value(args, "requirements_sha256")
    if (task_dir / "approval/requirements.json").is_file():
        requirements = load_requirements(task_dir / "approval/requirements.json")
    observations_problems = ()
    try:
        operations = load_trace(run_dir)
        operations, observations_problems = load_observations(run_dir, operations)
    except WorkspaceError as exc:
        operations, observations_problems = (), (str(exc),)
    if observations_problems:
        operations = ()
    registry = read_registry(args.operation_registry)
    expected_head = pin_value(args, "trace_head")
    receipt = audit(intent, Run(run["run_id"], run["task_id"], run["executor"]),
                    snapshots, scope, scope_hash, operations, expected_head, registry,
                    requirements, requirements_hash)
    receipt_label = None
    if receipt_path is not None:
        receipt_path = Path(receipt_path)
        try:
            receipt_label = receipt_path.resolve().relative_to(task_dir.resolve()).as_posix()
        except ValueError:
            receipt_label = receipt_path.name
    current, overall = receipt.current, receipt.overall
    working_evidence = None
    if working_project:
        native = run_dir / run["native"]
        final_dir = run_dir / run["revisions"] / f"R{len(snapshots) - 1:02d}"
        working = project_snapshot(native, task["project_id"])
        relationship = working_relationship(final_dir, snapshots[-1], native, working)
        current = evaluate_working_project(receipt, snapshots[0], snapshots[-1],
                                           working, scope, relationship)
        overall = compute_overall(current, receipt.history, receipt.fulfillment,
                                  receipt.overall.scope_verified, receipt.trace_verified)
        working_evidence = {
            "relationship": relationship,
            "reference_revision": receipt.revision_ids[-1],
            "reference_snapshot": snapshots[-1].snapshot_hash,
            "working_snapshot": working.snapshot_hash,
            "unknown": list(current.unknown),
        }
    summary = {
        "ok": True,
        "receipt": receipt_label,
        "receipt_basis": "HISTORICAL_REVISIONS",
        "verification_mode": "CURRENT_WORKING_PROJECT" if working_project else "HISTORICAL_RECEIPT",
        "working_project": working_evidence,
        "run_id": run["run_id"],
        "current": current.status,
        "history": receipt.history.status,
        "overall": asdict(overall),
        "fulfillment": receipt.fulfillment.status,
        "violations": [asdict(change) for change in
                       (current.violations or receipt.history.violations)],
        "attribution": [item.level for item in receipt.attribution],
        "localization": [item.level for item in receipt.localization],
        "observation_problems": list(observations_problems),
        "pins": {"scope_supplied": scope_hash is not None,
                 "trace_head_supplied": expected_head is not None,
                 "registry_supplied": registry is not None,
                 "requirements_supplied": requirements_hash is not None},
    }
    return receipt, summary


def _save_new_receipt(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            # Publish complete bytes atomically without replacing existing evidence.
            os.link(temporary, path)
        except FileExistsError as exc:
            if path.read_bytes() != data:
                raise WorkspaceError("receipt already exists with different bytes") from exc
        finally:
            stream.close()
            temporary.unlink(missing_ok=True)


def do_verify(args):
    receipt, summary = _verify(args, args.receipt_out, working_project=True)
    if receipt is not None:
        document = asdict(receipt)
        data = canonical(document)
        summary["receipt_sha256"] = raw_hash(data)
        if args.include_receipt:
            summary["receipt_document"] = document
        if args.receipt_out is not None:
            if not receipt.overall.scope_verified:
                raise WorkspaceError("saving a receipt requires an independently pinned scope")
            _save_new_receipt(args.receipt_out, data)
    return summary["overall"]["exit_code"], summary


def do_receipt_save(args):
    receipt, summary = _verify(args, args.receipt_out)
    if not receipt.overall.scope_verified:
        raise WorkspaceError("saving a receipt requires an independently pinned scope")
    data = canonical(asdict(receipt))
    _save_new_receipt(args.receipt_out, data)
    summary["receipt_sha256"] = raw_hash(data)
    return receipt.overall.exit_code, summary


def do_receipt_check(args):
    claimed = Path(args.receipt).read_bytes()
    receipt, summary = _verify(args, args.receipt_out)
    actual = canonical(asdict(receipt))
    if actual != claimed:
        return 1, {"ok": False,
                   "error": "receipt does not match independently recomputed evidence",
                   "receipt": str(args.receipt)}
    if args.receipt_out is not None:
        _save_new_receipt(args.receipt_out, actual)
    summary["receipt_matches"] = True
    summary["checked_receipt"] = str(args.receipt)
    return receipt.overall.exit_code, summary


def do_replay_compare(args):
    reference = receipt_from_dict(load_json_file(Path(args.reference), "reference receipt"))
    candidate = receipt_from_dict(load_json_file(Path(args.candidate), "candidate receipt"))
    assessment = assess_replay(reference, candidate)
    return REPLAY_EXIT_CODES[assessment.fidelity], {"ok": True, "assessment": asdict(assessment)}


def _demo_pins(demo_dir, pins_path):
    pins = load_pin_file(demo_dir / pins_path)
    if pins.get("schema") != "eda-sentinel.owner-pins/1":
        raise WorkspaceError("invalid owner pin file")
    result = {
        "scope_sha256": pins.get("scope_sha256"),
        "requirements_sha256": pins.get("requirements_sha256"),
        "trace_head": pins.get("trace_head"),
        "pin_origin": pins.get("pin_origin", "unspecified"),
        "registry_path": None,
    }
    registry = pins.get("operation_registry")
    if registry:
        result["registry_path"] = demo_dir / registry
    return result


def _semantic_lookup(snapshot, field, designator, pad=None):
    found = []
    for key, value in snapshot.observed.items():
        document, obj, name = read_json(key)
        if name != field:
            continue
        if field == "pad_net":
            parent, number = read_json(obj)
            if parent == designator and (pad is None or number == pad):
                found.append(value)
        elif obj == designator:
            found.append(value)
    if len(found) != 1:
        raise WorkspaceError(f"cannot resolve {field}:{designator}")
    return found[0]


def do_demo_verify(args):
    demo_dir = Path(args.demo)
    spec = load_json_file(demo_dir / "demo.json", "demo manifest")
    if spec.get("schema") != "eda-sentinel.demo/1":
        raise WorkspaceError("invalid demo manifest")
    pins = _demo_pins(demo_dir, spec["pins"])
    task_dir = demo_dir / spec["task"]
    task = load_task(task_dir)
    intent = load_intent(task_dir)
    baseline = project_snapshot(task_dir / task["baseline"], task["project_id"])
    run_dir = demo_dir / spec["run"]
    run = load_run(run_dir, task_dir)
    snapshots = load_snapshots(run_dir, task["project_id"])
    scope = load_scope(task_dir / "approval/scope.json")
    requirements = (load_requirements(task_dir / "approval/requirements.json")
                    if (task_dir / "approval/requirements.json").is_file() else None)
    operations = load_trace(run_dir)
    operations, problems = load_observations(run_dir, operations)
    if problems:
        operations = ()
    registry = read_registry(Path(pins["registry_path"])) if pins["registry_path"] else None
    receipt = audit(intent, Run(run["run_id"], run["task_id"], run["executor"]), snapshots,
                    scope, pins["scope_sha256"], operations, pins["trace_head"], registry,
                    requirements, pins["requirements_sha256"])
    expected = spec["expected"]
    checks = []

    def check(name, actual, wanted):
        checks.append({"name": name, "expected": wanted, "actual": actual,
                       "passed": actual == wanted})

    check("current", receipt.current.status, expected["current"])
    check("history", receipt.history.status, expected["history"])
    check("overall", receipt.overall.status, expected["overall"])
    check("exit_code", receipt.overall.exit_code, expected["exit_code"])
    check("fulfillment", receipt.fulfillment.status, expected["fulfillment"])
    check("violations", [asdict(change) for change in
                         (receipt.current.violations or receipt.history.violations)],
          expected["violations"])
    check("attribution", [item.level for item in receipt.attribution],
          expected["attribution"])
    check("localization", [item.level for item in receipt.localization],
          expected["localization"])
    if expected.get("reopen") is not None:
        # Older review packages recorded this field with Windows separators.
        reopen_relative = PurePosixPath(spec["reopen_evidence"].replace("\\", "/"))
        if (reopen_relative.is_absolute() or ".." in reopen_relative.parts
                or any(":" in part for part in reopen_relative.parts)):
            raise WorkspaceError("reopen evidence must be a relative demo path")
        reopen_path = demo_dir / reopen_relative
        reopen = load_json_file(reopen_path, "reopen evidence")
        final = snapshots[-1]
        check("reopen_semantic_hash", reopen.get("semantic_hash"), final.semantic_hash)
        readback = reopen.get("readback") or {}
        for field, designator, value in expected["reopen"]:
            check(f"reopen_{field}_{designator}", _semantic_lookup(final, field, designator),
                  value)
            api_field = {"value": "value", "x_mil": "x", "y_mil": "y",
                         "supplier_part": "supplier_part"}.get(field)
            if api_field is not None:
                check(f"readback_{field}_{designator}", str(readback.get(api_field)), value)
        check("reopen_evidence", reopen_path.relative_to(demo_dir).as_posix(),
              reopen_relative.as_posix())
    passed = all(item["passed"] for item in checks)
    summary = {
        "ok": True,
        "demo": spec.get("id"),
        "title": spec.get("title"),
        "matched": passed,
        "checks": checks,
        "receipt": asdict(receipt),
        "pin_origin": pins["pin_origin"],
        "observation_problems": list(problems),
    }
    write_json(demo_dir / "VERIFY_RESULT.json", summary)
    if not passed:
        return 2, summary
    return (0 if receipt.overall.exit_code == expected["exit_code"] else 2), summary


def do_registry_build(args):
    root = Path(args.runs)
    run_dirs = sorted(path for path in root.iterdir() if (path / "run.json").is_file())
    ids = aggregate_registry(run_dirs, args.exclude_run)
    write_json(Path(args.out), ids)
    return 0, {"ok": True, "operations": len(ids), "registry": str(args.out)}


def _review_output_path(raw, task_dir, run_dir):
    path = Path(raw)
    resolved = path.resolve()
    for root in (task_dir.resolve(), run_dir.resolve()):
        if resolved == root or resolved.is_relative_to(root):
            raise WorkspaceError(
                "report output must not be written inside the task or run evidence directory")
    if resolved.exists():
        raise WorkspaceError(f"report output already exists: {resolved}")
    if not resolved.name:
        raise WorkspaceError("report output must name a file")
    return resolved


def _write_new_outputs(outputs):
    """Publish one or more new files without replacing existing evidence."""
    prepared, created = [], []
    try:
        for path, data in outputs.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
                temporary = Path(stream.name)
            prepared.append((temporary, path))
        for temporary, path in prepared:
            try:
                os.link(temporary, path)
            except FileExistsError as exc:
                raise WorkspaceError(f"report output already exists: {path}") from exc
            created.append(path)
    except BaseException:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    finally:
        for temporary, _ in prepared:
            temporary.unlink(missing_ok=True)


def _review_label(path):
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except (ValueError, OSError):
        return path.resolve().as_posix()


def do_report_build(args):
    """Build a read-only, self-contained offline review report."""
    if args.out is None and args.json_out is None:
        raise WorkspaceError("report build requires --out and/or --json-out")
    from .review import build_review, render_html

    task_dir = Path(args.task).resolve()
    document = build_review(
        task_dir, args.run, owner_pins=args.owner_pins,
        scope_sha256=args.scope_sha256, requirements_sha256=args.requirements_sha256,
        trace_head=args.trace_head, operation_registry=args.operation_registry,
        receipt=args.receipt)
    run_dir = Path(document["source"]["run_path"]).resolve()
    outputs = {}
    if args.out is not None:
        html_path = _review_output_path(args.out, task_dir, run_dir)
        outputs[html_path] = render_html(document).encode("utf-8")
    if args.json_out is not None:
        json_path = _review_output_path(args.json_out, task_dir, run_dir)
        if json_path in outputs:
            raise WorkspaceError("--out and --json-out must name different files")
        outputs[json_path] = canonical(document)
    _write_new_outputs(outputs)
    overview = document["overview"]
    return 0, {
        "ok": True,
        "schema": document["schema"],
        "task_id": document["task"]["task_id"],
        "run_id": document["run"]["run_id"],
        "overall": overview["overall"]["status"],
        "verdict_exit_code": overview["overall"]["exit_code"],
        "current": overview["current"]["status"],
        "history": overview["history"]["status"],
        "fulfillment": overview["task_fulfillment"]["status"],
        "unauthorized_changes": len(overview["unauthorized_changes"]),
        "evidence_gaps": len(overview["evidence_gaps"]),
        "working_project": overview["working_project"]["status"],
        "receipt_verification": document["receipt"]["verification"],
        "html": None if args.out is None else _review_label(Path(args.out)),
        "json": None if args.json_out is None else _review_label(Path(args.json_out)),
        "note": "read-only generation; exit code 0 means the requested files were written",
    }


def do_editor_step(args):
    run_dir = Path(args.run)
    task_dir = run_dir.parents[1]
    run = load_run(run_dir, task_dir)
    native = run_dir / run["native"]
    code_bytes = Path(args.code_file).read_bytes()
    code = code_bytes.decode("utf-8")
    derive_claims = bool(getattr(args, "derive_claims", False))
    if args.claims and derive_claims:
        raise WorkspaceError("--claims and --derive-claims are mutually exclusive")
    claims = claims_from_file(args.claims)
    try:
        revisions = revision_dirs(run_dir)
    except (WorkspaceError, OSError) as exc:
        return 3, {"ok": False, "error": str(exc), "working_relationship": "UNVERIFIABLE"}
    if not revisions:
        return 3, {"ok": False, "error": "editor step requires a preceding revision"}
    previous = revisions[-1]
    reference = project_snapshot(previous, run["project_id"])
    working = project_snapshot(native, run["project_id"])
    relationship = working_relationship(previous, reference, native, working)
    if relationship not in {"MATCH", "SAVE_NOISE"}:
        changes = diff(reference, working)
        return (2 if changes else 3), {
            "ok": False, "error": "editor step requires the working project to match the last revision",
            "working_relationship": relationship, "reference_revision": previous.name,
            "unrecorded_changes": [asdict(change) for change in changes],
            "unknown": list(working.unknown),
        }
    project_file = find_project_file(native)
    manifest = load_json_file(project_file, "project manifest")
    name = manifest.get("name") if isinstance(manifest, dict) else None
    if not isinstance(name, str) or not name:
        raise WorkspaceError("project manifest has no name")
    logs = {"schema": "eda-sentinel.editor-log/1", "project": name,
            "code_file": Path(args.code_file).name,
            "code_sha256": raw_hash(code_bytes), "code_bytes": len(code_bytes),
            "events": []}
    try:
        observation = run_code(native, name, code, args.timeout)
        logs["events"].append({"step": "invoke", "ok": True})
    except WorkspaceError:
        logs["events"].append({"step": "invoke", "ok": False})
        write_json(run_dir / "editor-log.json", logs)
        raise
    write_json(run_dir / "editor-log.json", logs)
    if args.wait:
        wait_snapshot(native, run["project_id"], args.wait, timeout=args.wait_timeout)
    ordinal, snapshot = append_revision(run_dir)
    if derive_claims and not args.no_record:
        claims = diff(reference, snapshot)
    if args.no_record:
        operation = None
    else:
        operation = record_operation(run_dir, args.action, observation, claims,
                                     ordinal - 1, ordinal)
    if args.observation_out:
        write_json(Path(args.observation_out), observation)
    return 0, {"ok": True, "observation": observation, "revision": ordinal,
               "snapshot_hash": snapshot.snapshot_hash,
               "semantic_hash": snapshot.semantic_hash,
               "claims": [asdict(change) for change in claims],
               "code_sha256": raw_hash(code_bytes), "code_bytes": len(code_bytes),
               "operation_id": operation.operation_id if operation else None,
               "entry_hash": operation.entry_hash if operation else None}



def build_parser():
    parser = argparse.ArgumentParser(
        prog="eda-sentinel",
        description="Scoped evidence for agent EDA edits: intent, approval, trace, receipt.")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    task = sub.add_parser("task", help="create a task and baseline snapshot")
    task_sub = task.add_subparsers(dest="task_command", required=True)
    create = task_sub.add_parser("create")
    create.add_argument("--project", required=True)
    create.add_argument("--task-id", required=True)
    create.add_argument("--objective", required=True)
    create.add_argument("--executor", required=True)
    create.add_argument("--out", required=True)
    create.add_argument("--project-id")
    create.set_defaults(handler=do_task_create)
    task_show = task_sub.add_parser("show", help="read-only task, proposal, approval and run view")
    task_show.add_argument("--task", required=True)
    task_show.set_defaults(handler=do_task_show)

    intent = sub.add_parser("intent", help="create or inspect a design intent")
    intent_sub = intent.add_subparsers(dest="intent_command", required=True)
    intent_create = intent_sub.add_parser("create")
    intent_create.add_argument("--task", required=True)
    intent_create.add_argument("--file", required=True)
    intent_create.add_argument("--objective")
    intent_create.add_argument("--review-md")
    intent_create.add_argument("--acceptance-fields", nargs="+")
    intent_create.set_defaults(handler=do_intent_create)
    intent_show = intent_sub.add_parser("show")
    intent_show.add_argument("--file", required=True)
    intent_show.set_defaults(handler=do_intent_show)

    scope = sub.add_parser("scope", help="import an independently approved scope")
    scope_sub = scope.add_subparsers(dest="scope_command", required=True)
    scope_import = scope_sub.add_parser("import")
    scope_import.add_argument("--task", required=True)
    scope_import.add_argument("--file", required=True)
    scope_import.add_argument("--expect-sha256", required=True)
    scope_import.add_argument("--requirements")
    scope_import.add_argument("--requirements-sha256")
    scope_import.add_argument("--pin-origin", default="caller-supplied")
    scope_import.add_argument("--replace", action="store_true")
    scope_import.set_defaults(handler=do_scope_import)

    run = sub.add_parser("run", help="start a run and capture revisions")
    run_sub = run.add_subparsers(dest="run_command", required=True)
    run_start = run_sub.add_parser("start")
    run_start.add_argument("--task", required=True)
    run_start.add_argument("--run-id", required=True)
    run_start.add_argument("--executor")
    run_start.set_defaults(handler=do_run_start)
    run_snapshot = run_sub.add_parser("snapshot")
    run_snapshot.add_argument("--run", required=True)
    run_snapshot.add_argument("--wait", action="append", default=[])
    run_snapshot.add_argument("--wait-timeout", type=float, default=30.0)
    run_snapshot.set_defaults(handler=do_run_snapshot)
    run_record = run_sub.add_parser("record")
    run_record.add_argument("--run", required=True)
    run_record.add_argument("--action", required=True)
    run_record.add_argument("--observation", required=True)
    run_record.add_argument("--claims")
    run_record.add_argument("--before", type=int)
    run_record.add_argument("--after", type=int)
    run_record.add_argument("--operation-id")
    run_record.add_argument("--executor")
    run_record.set_defaults(handler=do_run_record)
    run_status = run_sub.add_parser("status")
    run_status.add_argument("--run", required=True)
    run_status.set_defaults(handler=do_run_status)

    editor = sub.add_parser("editor", help="apply one controlled EasyEDA Editor API step")
    editor_sub = editor.add_subparsers(dest="editor_command", required=True)
    editor_step = editor_sub.add_parser("step")
    editor_step.add_argument("--run", required=True)
    editor_step.add_argument("--code-file", required=True)
    editor_step.add_argument("--action", required=True)
    editor_step.add_argument("--claims")
    editor_step.add_argument("--derive-claims", action="store_true",
                             help="record the observed semantic delta instead of caller claims")
    editor_step.add_argument("--wait", action="append", default=[])
    editor_step.add_argument("--wait-timeout", type=float, default=30.0)
    editor_step.add_argument("--timeout", type=int, default=60000)
    editor_step.add_argument("--observation-out")
    editor_step.add_argument("--no-record", action="store_true")
    editor_step.set_defaults(handler=do_editor_step)

    verify = sub.add_parser("verify", help="inspect the working project against recorded evidence")
    for target in (verify,):
        target.add_argument("--task", required=True)
        target.add_argument("--run")
        target.add_argument("--scope-sha256")
        target.add_argument("--trace-head")
        target.add_argument("--operation-registry")
        target.add_argument("--requirements-sha256")
        target.add_argument("--receipt-out", help="explicitly save the historical receipt without replacing evidence")
        target.add_argument("--include-receipt", action="store_true")
    verify.set_defaults(handler=do_verify)

    diff_parser = sub.add_parser(
        "diff", help="semantic diff and evidence localization for a revision range")
    diff_parser.add_argument("--task", required=True)
    diff_parser.add_argument("--run")
    diff_parser.add_argument("--before", type=int)
    diff_parser.add_argument("--after", type=int)
    diff_parser.add_argument("--identity")
    diff_parser.add_argument("--designator")
    diff_parser.add_argument("--field", choices=FIELDS)
    diff_parser.add_argument("--trace-head")
    diff_parser.add_argument("--operation-registry")
    diff_parser.set_defaults(handler=do_diff)

    check = sub.add_parser("receipt", help="verify a stored receipt offline")
    check_sub = check.add_subparsers(dest="receipt_command", required=True)
    receipt_check = check_sub.add_parser("check")
    receipt_check.add_argument("--receipt", required=True)
    receipt_save = check_sub.add_parser("save", help="save a new historical receipt")
    for target in (receipt_check, receipt_save):
        target.add_argument("--task", required=True)
        target.add_argument("--run")
        target.add_argument("--scope-sha256")
        target.add_argument("--trace-head")
        target.add_argument("--operation-registry")
        target.add_argument("--requirements-sha256")
        target.add_argument("--receipt-out", required=target is receipt_save)
    receipt_check.set_defaults(handler=do_receipt_check)
    receipt_save.set_defaults(handler=do_receipt_save)

    replay = sub.add_parser("replay", help="compare two verified receipts")
    replay_sub = replay.add_subparsers(dest="replay_command", required=True)
    replay_compare = replay_sub.add_parser("compare")
    replay_compare.add_argument("--reference", required=True)
    replay_compare.add_argument("--candidate", required=True)
    replay_compare.set_defaults(handler=do_replay_compare)

    registry = sub.add_parser("registry", help="build an operation ID registry")
    registry_sub = registry.add_subparsers(dest="registry_command", required=True)
    registry_build = registry_sub.add_parser("build")
    registry_build.add_argument("--runs", required=True)
    registry_build.add_argument("--exclude-run")
    registry_build.add_argument("--out", required=True)
    registry_build.set_defaults(handler=do_registry_build)

    demo = sub.add_parser("demo", help="re-run a packaged demonstration offline")
    demo_sub = demo.add_subparsers(dest="demo_command", required=True)
    demo_verify = demo_sub.add_parser("verify")
    demo_verify.add_argument("--demo", required=True)
    demo_verify.set_defaults(handler=do_demo_verify)

    report = sub.add_parser("report", help="build a static offline review report")
    report_sub = report.add_subparsers(dest="report_command", required=True)
    report_build = report_sub.add_parser(
        "build", help="write a self-contained review document and/or HTML file")
    report_build.add_argument("--task", required=True)
    report_build.add_argument("--run")
    report_build.add_argument("--owner-pins")
    report_build.add_argument("--scope-sha256")
    report_build.add_argument("--requirements-sha256")
    report_build.add_argument("--trace-head")
    report_build.add_argument("--operation-registry")
    report_build.add_argument("--receipt")
    report_build.add_argument("--out", help="HTML output path; must not exist")
    report_build.add_argument("--json-out", help="review JSON output path; must not exist")
    report_build.set_defaults(handler=do_report_build)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        code, payload = args.handler(args)
        emit(payload)
        return code
    except WorkspaceError as exc:
        return fail(str(exc), 1)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return fail(f"{type(exc).__name__}: {exc}", 1)


if __name__ == "__main__":
    sys.exit(main())
