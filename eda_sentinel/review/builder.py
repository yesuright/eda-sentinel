"""Assemble the versioned, read-only review document from recorded evidence.

This module is deliberately a *presentation* builder.  It reuses the Core
Engine's audit, trace verification, fulfillment and working-project
evaluation.  It does not implement a second policy engine and it never
writes into a task or run workspace.
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

from .. import __version__
from ..easyeda import project_snapshot, working_relationship
from ..engine import (audit, compute_overall, diff, evaluate_working_project,
                      requirements_problem, revisions_for, scope_problem, verify_trace)
from ..model import (EASYEDA, AgentActionTrace, PolicyVerdict, Run, SemanticDelta,
                     canonical, digest, is_hash, raw_hash, read_json)
from ..storage import (WorkspaceError, load_intent, load_json_file, load_observations,
                       load_pin_file, load_requirements, load_run, load_scope, load_snapshots,
                       load_task, load_trace, utc_now)

REVIEW_SCHEMA = "eda-sentinel.review/1"
SEVERITY_ORDER = {"BLOCKING": 0, "DEGRADED": 1, "INFO": 2}


class ReviewError(WorkspaceError):
    """A bounded, user-facing review generation error."""


def _display(path: Path, base: Path) -> str:
    try:
        return Path(path).resolve().relative_to(base.resolve()).as_posix()
    except (ValueError, OSError):
        return Path(path).resolve().as_posix()


def _file_sha256(path: Path):
    try:
        return raw_hash(Path(path).read_bytes())
    except OSError:
        return None


def _relative_id(path: Path, root: Path) -> str:
    try:
        return Path(path).resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return Path(path).name


def _latest_run(task_dir: Path) -> Path:
    root = task_dir / "runs"
    runs = sorted((path for path in root.iterdir() if path.is_dir()), key=lambda p: p.name)
    if not runs:
        raise ReviewError("task has no runs")
    return runs[-1]


def _quote(argument: str) -> str:
    if argument and all(character not in argument for character in ' \t"'):
        return argument
    return '"' + argument.replace('"', '\\"') + '"'


def _gap(code: str, severity: str, detail: str, source: str) -> dict:
    return {"code": code, "severity": severity, "detail": detail, "source": source}


def _dedupe_gaps(gaps) -> list:
    seen = set()
    output = []
    for gap in gaps:
        marker = (gap["code"], gap["detail"])
        if marker in seen:
            continue
        seen.add(marker)
        output.append(gap)
    output.sort(key=lambda item: (SEVERITY_ORDER[item["severity"]], item["code"],
                                  item["detail"]))
    return output


def _pin_value(name: str, value, invalid: list):
    if value is None:
        return None
    if is_hash(value):
        return value
    invalid.append(name)
    return None


def _resolve_pins(pins_path, scope_sha256, requirements_sha256, trace_head,
                  registry_path):
    explicit = {
        "scope_sha256": scope_sha256,
        "requirements_sha256": requirements_sha256,
        "trace_head": trace_head,
        "operation_registry": registry_path,
    }
    supplied_explicit = any(value is not None for value in explicit.values())
    if pins_path is not None and supplied_explicit:
        raise ReviewError("--owner-pins cannot be combined with individual pin arguments")
    invalid = []
    if pins_path is not None:
        pins_path = Path(pins_path)
        source = load_pin_file(pins_path)
        if source.get("schema") != "eda-sentinel.owner-pins/1":
            raise ReviewError("invalid owner pin file schema")
        origin = source.get("pin_origin", "unspecified")
        scope = _pin_value("scope_sha256", source.get("scope_sha256"), invalid)
        requirements = _pin_value("requirements_sha256", source.get("requirements_sha256"),
                                  invalid)
        head = _pin_value("trace_head", source.get("trace_head"), invalid)
        registry_name = source.get("operation_registry")
        registry = None
        if registry_name is not None:
            if not isinstance(registry_name, str) or not registry_name:
                invalid.append("operation_registry")
            else:
                candidate = Path(registry_name)
                if candidate.is_absolute():
                    registry = candidate
                elif ".." in candidate.parts:
                    invalid.append("operation_registry")
                else:
                    # Pin files in a dedicated owner directory name the registry
                    # relative to that directory; packaged demos name it relative
                    # to the demo root that contains the owner-pins folder.
                    for base in (pins_path.parent, pins_path.parent.parent):
                        trial = base / candidate
                        if trial.exists():
                            registry = trial
                            break
                    else:
                        registry = pins_path.parent / candidate
        schema = source.get("schema")
        supplied = True
    else:
        pins_path = None
        origin = "caller-supplied" if supplied_explicit else None
        scope = _pin_value("scope_sha256", scope_sha256, invalid)
        requirements = _pin_value("requirements_sha256", requirements_sha256, invalid)
        head = _pin_value("trace_head", trace_head, invalid)
        registry = Path(registry_path) if registry_path is not None else None
        schema = None
        supplied = supplied_explicit
    return {
        "supplied": supplied,
        "path": pins_path,
        "schema": schema,
        "origin": origin,
        "scope_sha256": scope,
        "requirements_sha256": requirements,
        "trace_head": head,
        "registry_path": registry,
        "invalid": sorted(set(invalid)),
    }


def _load_registry(path):
    if path is None:
        return None, None
    try:
        source = load_json_file(Path(path), "operation registry")
    except WorkspaceError as exc:
        return None, str(exc)
    if not isinstance(source, list) or not all(isinstance(item, str) for item in source):
        return None, "operation registry must be a JSON array of strings"
    return source, None


def _stored_receipt(run_dir: Path, explicit):
    if explicit is not None:
        return Path(explicit), "EXPLICIT", None
    root = run_dir / "receipts"
    candidates = sorted(root.glob("*.json")) if root.is_dir() else []
    if not candidates:
        return None, "NONE", None
    note = None
    if len(candidates) > 1:
        note = (f"{len(candidates)} stored receipts exist; the last by name is shown. "
                "Pass --receipt to select one explicitly.")
    return candidates[-1], "AUTO", note


def _identity(key: str):
    try:
        document, obj, field = read_json(key)
    except (ValueError, TypeError):
        return {"document": None, "object": None, "field": None,
                "designator": None, "pad": None}
    designator, pad = obj, None
    if field == "pad_net":
        try:
            parent, number = read_json(obj)
            designator, pad = parent, number
        except (ValueError, TypeError):
            designator, pad = obj, None
    return {"document": document, "object": obj, "field": field,
            "designator": designator, "pad": pad}


def _observation_ref(run_dir: Path, operation: AgentActionTrace) -> dict:
    path = run_dir / "observations" / f"{operation.sequence:02d}.json"
    present = path.is_file()
    sha = _file_sha256(path) if present else None
    return {
        "path": _relative_id(path, run_dir) if present else f"observations/{operation.sequence:02d}.json",
        "sha256": sha,
        "present": present,
        "matches": bool(present and sha == operation.observed_result_hash),
    }


def _change_entry(change: SemanticDelta, *, violation_sigs, approved_sigs, scope_trusted,
                  localization, edge_index, revisions_by_id, operations_by_id, run_dir,
                  fallback_snapshot_hashes=()):
    identity = _identity(change.key)
    signature = canonical(asdict(change))
    policy_sources = []
    if signature in violation_sigs:
        authorization = "UNAUTHORIZED"
        basis = "POLICY_VIOLATION"
    elif scope_trusted and signature in approved_sigs:
        authorization = "APPROVED"
        basis = "APPROVED_SCOPE"
    elif not scope_trusted:
        authorization = "UNKNOWN"
        basis = "SCOPE_NOT_TRUSTED"
    else:
        authorization = "UNKNOWN"
        basis = "NO_MATCHING_POLICY_RECORD"
    snapshot_hashes = list(fallback_snapshot_hashes)
    operation_ids = []
    observation_refs = []
    localization_payload = None
    if localization is not None:
        for revision_id in (localization.before_revision, localization.after_revision):
            revision = revisions_by_id.get(revision_id)
            if revision is not None and revision.snapshot.snapshot_hash not in snapshot_hashes:
                snapshot_hashes.append(revision.snapshot.snapshot_hash)
        operation_ids = list(localization.attributed_ops)
        localization_payload = {
            "level": localization.level,
            "before_revision": localization.before_revision,
            "after_revision": localization.after_revision,
            "attributed_ops": list(localization.attributed_ops),
            "edge_index": edge_index,
        }
    for operation_id in operation_ids:
        operation = operations_by_id.get(operation_id)
        if operation is not None:
            observation_refs.append(_observation_ref(run_dir, operation))
    return {
        "id": digest({"key": change.key, "before": change.before, "after": change.after,
                      "before_revision": None if localization is None else localization.before_revision,
                      "after_revision": None if localization is None else localization.after_revision}),
        "key": change.key,
        "document": identity["document"],
        "object": identity["object"],
        "field": identity["field"],
        "designator": identity["designator"],
        "pad": identity["pad"],
        "before": change.before,
        "after": change.after,
        "authorization": authorization,
        "authorization_basis": basis,
        "policy_sources": policy_sources,
        "localization": localization_payload,
        "edge_index": edge_index,
        "evidence": {
            "snapshot_hashes": snapshot_hashes,
            "operation_ids": operation_ids,
            "observation_refs": observation_refs,
        },
    }


def _revision_ref(revision) -> dict:
    return {
        "ordinal": revision.ordinal,
        "label": f"R{revision.ordinal:02d}",
        "revision_id": revision.revision_id,
        "snapshot_hash": revision.snapshot.snapshot_hash,
        "semantic_hash": revision.snapshot.semantic_hash,
    }


def _operation_entry(operation: AgentActionTrace, edge_index, *, run_dir, usable_ids,
                     all_observations_usable, verified_edges) -> dict:
    observation = _observation_ref(run_dir, operation)
    usable = operation.operation_id in usable_ids and all_observations_usable
    verified = bool(verified_edges.get(edge_index) is not None
                    and verified_edges[edge_index].operation_id == operation.operation_id)
    if verified:
        note = "operation chain and observation verified against the supplied trace head"
    elif not observation["present"]:
        note = "observation file is missing"
    elif not observation["matches"]:
        note = "observation hash does not match the recorded operation"
    elif not all_observations_usable:
        note = "operation is excluded because another observation is unusable"
    else:
        note = "operation is present but not verified against the supplied trace head"
    return {
        "operation_id": operation.operation_id,
        "sequence": operation.sequence,
        "action": operation.action,
        "executor": operation.executor,
        "previous": operation.previous,
        "entry_hash": operation.entry_hash,
        "before_revision": operation.before_revision,
        "after_revision": operation.after_revision,
        "before_snapshot": operation.before_snapshot,
        "after_snapshot": operation.after_snapshot,
        "observed_result_hash": operation.observed_result_hash,
        "claims": [asdict(claim) for claim in operation.claims],
        "observation": observation,
        "usable": usable,
        "verified": verified,
        "verification_note": note,
        "source": "trace.jsonl",
    }


def _source_entry(identifier: str, kind: str, path: Path, trust: str, cwd: Path,
                  note=None) -> dict:
    present = path.is_file()
    return {
        "id": identifier,
        "kind": kind,
        "path": _display(path, cwd),
        "sha256": _file_sha256(path) if present else None,
        "present": present,
        "trust": trust,
        "note": note if note is not None else (None if present else "file is missing"),
    }


def _trace_head_record(run_dir: Path):
    path = run_dir / "trace.head"
    if not path.is_file():
        return None
    try:
        source = load_json_file(path, "trace head hint")
    except WorkspaceError as exc:
        return {"error": str(exc)}
    if not isinstance(source, dict):
        return {"error": "trace head hint is not a JSON object"}
    return source


def _status_for_scope(scope, scope_pin, trusted):
    if scope is None and scope_pin is None:
        return "NOT_SUPPLIED"
    return "TRUSTED" if trusted else "UNTRUSTED"


def build_review(task_dir, run_dir=None, *, owner_pins=None, scope_sha256=None,
                 requirements_sha256=None, trace_head=None, operation_registry=None,
                 receipt=None, generated_at=None, base_dir=None) -> dict:
    """Return a validated ``eda-sentinel.review/1`` document.

    All paths are read-only.  The function never creates or modifies files in
    the task workspace.  ``generated_at`` exists for deterministic tests.
    """
    from .contract import validate_review

    cwd = Path(base_dir) if base_dir is not None else Path.cwd()
    task_dir = Path(task_dir).resolve()
    task = load_task(task_dir)
    intent = load_intent(task_dir)
    baseline = project_snapshot(task_dir / task["baseline"], task["project_id"])
    baseline_matches = baseline.snapshot_hash == task["baseline_hash"]
    run_was_explicit = run_dir is not None
    run_dir = Path(run_dir).resolve() if run_dir is not None else _latest_run(task_dir)
    run = load_run(run_dir, task_dir)
    snapshots = load_snapshots(run_dir, task["project_id"])
    run_record = Run(run["run_id"], run["task_id"], run["executor"])
    revisions = revisions_for(run_record, snapshots)
    revisions_by_id = {revision.revision_id: revision for revision in revisions}
    ordinals = {revision.revision_id: index for index, revision in enumerate(revisions)}

    try:
        raw_operations = load_trace(run_dir)
    except WorkspaceError as exc:
        raw_operations = []
        trace_load_error = str(exc)
    else:
        trace_load_error = None
    try:
        usable_operations, observation_problems = load_observations(run_dir, raw_operations)
    except WorkspaceError as exc:
        usable_operations, observation_problems = (), (str(exc),)
    audit_operations = () if observation_problems else usable_operations
    usable_ids = {operation.operation_id for operation in usable_operations}
    operations_by_id = {operation.operation_id: operation for operation in raw_operations}

    pins = _resolve_pins(owner_pins, scope_sha256, requirements_sha256, trace_head,
                         operation_registry)
    registry, registry_error = _load_registry(pins["registry_path"])
    scope_path = task_dir / "approval/scope.json"
    scope = None
    scope_load_error = None
    if scope_path.is_file():
        try:
            scope = load_scope(scope_path)
        except WorkspaceError as exc:
            scope_load_error = str(exc)
    requirements_path = task_dir / "approval/requirements.json"
    requirements = None
    requirements_load_error = None
    if requirements_path.is_file():
        try:
            requirements = load_requirements(requirements_path)
        except WorkspaceError as exc:
            requirements_load_error = str(exc)

    scope_problem_reason = scope_problem(intent, run_record, baseline, scope,
                                         pins["scope_sha256"])
    scope_trusted = scope_problem_reason is None
    local_scope_hash = digest(asdict(scope)) if scope is not None else None
    scope_pin_matches = bool(scope is not None and pins["scope_sha256"] is not None
                             and local_scope_hash == pins["scope_sha256"])
    local_requirements_hash = digest(asdict(requirements)) if requirements is not None else None
    requirements_pin_matches = bool(
        requirements is not None and pins["requirements_sha256"] is not None
        and local_requirements_hash == pins["requirements_sha256"])
    requirements_problem_reason = None
    if requirements is not None:
        requirements_problem_reason = requirements_problem(
            requirements, intent, run_record, baseline, scope, pins["scope_sha256"],
            pins["requirements_sha256"])

    receipt_document = audit(intent, run_record, snapshots, scope, pins["scope_sha256"],
                             audit_operations, pins["trace_head"], registry, requirements,
                             pins["requirements_sha256"])
    verified_edges = verify_trace(run_record, revisions, audit_operations,
                                  pins["trace_head"], registry)
    recomputed_bytes = canonical(asdict(receipt_document))
    recomputed_sha = raw_hash(recomputed_bytes)

    # The working project is observed once, read-only, at generation time.
    native = run_dir / run["native"]
    final_dir = run_dir / "revisions" / f"R{len(snapshots) - 1:02d}"
    if native.is_dir():
        working = project_snapshot(native, task["project_id"])
        relationship = working_relationship(final_dir, snapshots[-1], native, working)
        working_current = evaluate_working_project(receipt_document, snapshots[0],
                                                   snapshots[-1], working, scope, relationship)
        working_overall = compute_overall(
            working_current, receipt_document.history, receipt_document.fulfillment,
            receipt_document.overall.scope_verified, receipt_document.trace_verified)
        working_snapshot_hash = working.snapshot_hash
        working_semantic_hash = working.semantic_hash
    else:
        working = None
        relationship = "NOT_AVAILABLE"
        working_current = PolicyVerdict("UNKNOWN", unknown=("working project not available",))
        working_overall = compute_overall(
            working_current, receipt_document.history, receipt_document.fulfillment,
            receipt_document.overall.scope_verified, receipt_document.trace_verified)
        working_snapshot_hash = None
        working_semantic_hash = None

    stored_path, receipt_origin, receipt_selection_note = _stored_receipt(run_dir, receipt)
    stored_bytes = None
    stored_document = None
    stored_parse_error = None
    if stored_path is not None and stored_path.is_file():
        stored_bytes = stored_path.read_bytes()
        try:
            stored_document = read_json(stored_bytes)
        except (ValueError, TypeError):
            stored_parse_error = "stored receipt is not valid JSON"
    if stored_path is None:
        receipt_verification = "MISSING"
        receipt_detail = "no stored receipt was found for this run"
    elif stored_bytes is None:
        receipt_verification = "MISSING"
        receipt_detail = "the requested receipt file does not exist"
    elif stored_parse_error is not None:
        receipt_verification = "INVALID"
        receipt_detail = stored_parse_error
    elif pins["scope_sha256"] is None:
        receipt_verification = "NOT_CHECKED"
        receipt_detail = ("no pinned scope digest was supplied, so the stored receipt "
                          "cannot be recomputed as a trusted claim")
    elif stored_bytes == recomputed_bytes:
        receipt_verification = "MATCH"
        receipt_detail = ("the stored receipt is byte-identical to a receipt recomputed "
                          "from the same revisions and supplied owner pins")
    else:
        receipt_verification = "MISMATCH"
        receipt_detail = ("the stored receipt differs from a receipt recomputed from the "
                          "same revisions and supplied owner pins")

    violation_sigs = set()
    for verdict in (receipt_document.current, receipt_document.history):
        for change in verdict.violations:
            violation_sigs.add(canonical(asdict(change)))
    approved_sigs = {canonical(asdict(change)) for change in scope.changes} if scope_trusted else set()
    current_sigs = {canonical(asdict(change)) for change in receipt_document.current.violations}
    history_sigs = {canonical(asdict(change)) for change in receipt_document.history.violations}

    def annotate_policy_sources(entries):
        for entry in entries:
            signature = canonical({"key": entry["key"], "before": entry["before"],
                                   "after": entry["after"]})
            if signature in current_sigs or signature in history_sigs:
                entry["policy_sources"] = [
                    name for name, signatures in (("current", current_sigs),
                                                  ("history", history_sigs))
                    if signature in signatures]
            elif scope_trusted and signature in approved_sigs:
                entry["policy_sources"] = ["scope"]
            else:
                entry["policy_sources"] = []
        return entries

    localization_by_sig = {}
    for item in receipt_document.localization:
        if item.change is not None:
            localization_by_sig.setdefault(canonical(asdict(item.change)), []).append(item)

    timeline_changes = []
    for item in receipt_document.localization:
        if item.change is None:
            continue
        edge_index = ordinals.get(item.after_revision)
        timeline_changes.append(_change_entry(
            item.change, violation_sigs=violation_sigs, approved_sigs=approved_sigs,
            scope_trusted=scope_trusted, localization=item, edge_index=edge_index,
            revisions_by_id=revisions_by_id, operations_by_id=operations_by_id,
            run_dir=run_dir))
    timeline_changes.sort(key=lambda entry: (entry["edge_index"] if entry["edge_index"] is not None else -1,
                                             entry["key"], str(entry["before"]),
                                             str(entry["after"])))
    annotate_policy_sources(timeline_changes)

    final_changes = []
    for change in diff(snapshots[0], snapshots[-1]):
        matching = localization_by_sig.get(canonical(asdict(change)), [])
        localization = matching[0] if matching else None
        edge_index = ordinals.get(localization.after_revision) if localization else None
        final_changes.append(_change_entry(
            change, violation_sigs=violation_sigs, approved_sigs=approved_sigs,
            scope_trusted=scope_trusted, localization=localization, edge_index=edge_index,
            revisions_by_id=revisions_by_id, operations_by_id=operations_by_id,
            run_dir=run_dir,
            fallback_snapshot_hashes=(snapshots[0].snapshot_hash,
                                      snapshots[-1].snapshot_hash)))
    annotate_policy_sources(final_changes)

    unauthorized_changes = []
    seen_violations = {}
    for source_name, verdict in (("current", receipt_document.current),
                                 ("history", receipt_document.history)):
        for change in verdict.violations:
            signature = canonical(asdict(change))
            if signature in seen_violations:
                entry = seen_violations[signature]
                if source_name not in entry["policy_sources"]:
                    entry["policy_sources"].append(source_name)
                continue
            matching = localization_by_sig.get(signature, [])
            localization = matching[0] if matching else None
            edge_index = ordinals.get(localization.after_revision) if localization else None
            entry = _change_entry(
                change, violation_sigs=violation_sigs, approved_sigs=approved_sigs,
                scope_trusted=scope_trusted, localization=localization, edge_index=edge_index,
                revisions_by_id=revisions_by_id, operations_by_id=operations_by_id,
                run_dir=run_dir)
            entry["policy_sources"] = [source_name]
            seen_violations[signature] = entry
            unauthorized_changes.append(entry)
    unauthorized_changes.sort(key=lambda entry: (entry["key"], str(entry["before"]),
                                                 str(entry["after"])))
    annotate_policy_sources(unauthorized_changes)

    edges = []
    for index in range(1, len(revisions)):
        left, right = revisions[index - 1], revisions[index]
        edge_changes = [entry for entry in timeline_changes if entry["edge_index"] == index]
        edge_operations = [
            _operation_entry(operation, index, run_dir=run_dir, usable_ids=usable_ids,
                             all_observations_usable=not observation_problems,
                             verified_edges=verified_edges)
            for operation in raw_operations if operation.after_revision == right.revision_id]
        edge_gaps = []
        if not left.snapshot.comparable or not right.snapshot.comparable:
            edge_gaps.append(_gap("SNAPSHOT_INCOMPARABLE", "DEGRADED",
                                  "revision edge is not comparable", "timeline"))
        if not edge_operations:
            edge_gaps.append(_gap("OPERATION_EVIDENCE_MISSING", "DEGRADED",
                                  "no operation record is anchored to this revision edge",
                                  "timeline"))
        verified_edge = verified_edges.get(index)
        if edge_operations and verified_edge is None:
            edge_gaps.append(_gap("OPERATION_EVIDENCE_UNVERIFIED", "DEGRADED",
                                  "an operation record exists but the trace chain does not "
                                  "verify for this edge", "timeline"))
        if verified_edge is not None:
            observed = {canonical(asdict(change))
                        for change in diff(left.snapshot, right.snapshot)}
            claimed = {canonical(asdict(claim)) for claim in verified_edge.claims}
            missing = observed - claimed
            extra = claimed - observed
            if missing or extra:
                edge_gaps.append(_gap(
                    "OPERATION_CLAIMS_INCOMPLETE", "DEGRADED",
                    f"verified operation claims leave {len(missing)} observed change(s) "
                    f"undescribed and {len(extra)} claimed change(s) unobserved", "timeline"))
        for operation in edge_operations:
            if not operation["observation"]["present"]:
                edge_gaps.append(_gap("OBSERVATION_MISSING", "DEGRADED",
                                      f"observation {operation['observation']['path']} is missing",
                                      "timeline"))
            elif not operation["observation"]["matches"]:
                edge_gaps.append(_gap("OBSERVATION_HASH_MISMATCH", "DEGRADED",
                                      f"observation {operation['observation']['path']} does not "
                                      "match the recorded operation hash", "timeline"))
        edges.append({
            "index": index,
            "from": _revision_ref(left),
            "to": _revision_ref(right),
            "changes": edge_changes,
            "operations": edge_operations,
            "gaps": _dedupe_gaps(edge_gaps),
        })

    gaps = []
    if not baseline_matches:
        gaps.append(_gap("BASELINE_MISMATCH", "BLOCKING",
                         "stored baseline native evidence no longer matches the task manifest",
                         "task.baseline_hash"))
    if scope_load_error is not None:
        gaps.append(_gap("SCOPE_UNREADABLE", "BLOCKING", scope_load_error, "approval.scope"))
    if scope_problem_reason is not None:
        code = ("SCOPE_NOT_SUPPLIED" if scope is None and pins["scope_sha256"] is None
                else "SCOPE_UNTRUSTED")
        severity = "DEGRADED" if code == "SCOPE_NOT_SUPPLIED" else "BLOCKING"
        gaps.append(_gap(code, severity, scope_problem_reason, "core.scope"))
    for name in pins["invalid"]:
        gaps.append(_gap("PIN_INVALID", "BLOCKING",
                         f"pinned value {name} is not a lowercase 64-character SHA-256",
                         "owner-pins"))
    if requirements_load_error is not None:
        gaps.append(_gap("REQUIREMENTS_UNREADABLE", "BLOCKING", requirements_load_error,
                         "approval.requirements"))
    if requirements is None:
        gaps.append(_gap("REQUIREMENTS_NOT_DECLARED", "INFO",
                         "this task declares no independently registered required changes",
                         "core.fulfillment"))
    elif requirements_problem_reason is not None:
        gaps.append(_gap("REQUIREMENTS_UNTRUSTED", "DEGRADED",
                         requirements_problem_reason, "core.requirements"))
    if registry_error is not None:
        gaps.append(_gap("REGISTRY_UNREADABLE", "DEGRADED", registry_error, "owner-pins"))
    if trace_load_error is not None:
        gaps.append(_gap("TRACE_UNREADABLE", "DEGRADED", trace_load_error, "run.trace"))
    elif not raw_operations:
        gaps.append(_gap("TRACE_MISSING", "DEGRADED",
                         "trace.jsonl contains no operation records", "run.trace"))
    if pins["trace_head"] is None:
        gaps.append(_gap("TRACE_UNPINNED", "DEGRADED",
                         "no external trace head was supplied; operation localization "
                         "cannot rise above INTERVAL", "owner-pins"))
    elif not receipt_document.trace_verified:
        gaps.append(_gap("TRACE_UNVERIFIED", "DEGRADED",
                         "the operation trace does not verify against the supplied head",
                         "core.trace"))
    for problem in observation_problems:
        gaps.append(_gap("OBSERVATION_UNUSABLE", "DEGRADED", problem, "run.observations"))
    for snapshot in snapshots:
        if not snapshot.comparable:
            gaps.append(_gap("SNAPSHOT_INCOMPARABLE", "DEGRADED",
                             f"revision snapshot {snapshot.snapshot_hash[:12]} is not comparable",
                             "native"))
        for unknown in snapshot.unknown:
            gaps.append(_gap("SNAPSHOT_UNKNOWN", "DEGRADED", unknown,
                             f"snapshot {snapshot.snapshot_hash[:12]}"))
    markers = (
        ("anchored operation evidence does not cover", "TRACE_EDGE_COVERAGE"),
        ("operation claims do not describe", "TRACE_CLAIMS_INCOMPLETE"),
        ("snapshot is not comparable", "SNAPSHOT_INCOMPARABLE"),
        ("recorded snapshot unavailable", "SNAPSHOT_MISSING"),
        ("working project does not match", "WORKING_PROJECT_DRIFT"),
    )
    for unknown in sorted({*receipt_document.current.unknown,
                           *receipt_document.history.unknown}):
        code = next((candidate for marker, candidate in markers if marker in unknown),
                    "CORE_UNKNOWN")
        gaps.append(_gap(code, "DEGRADED", unknown, "core.unknown"))
    if receipt_verification == "MISSING":
        gaps.append(_gap("RECEIPT_MISSING", "INFO", receipt_detail, "run.receipts"))
    elif receipt_verification == "NOT_CHECKED":
        gaps.append(_gap("RECEIPT_NOT_CHECKED", "INFO", receipt_detail, "run.receipts"))
    elif receipt_verification == "INVALID":
        gaps.append(_gap("RECEIPT_INVALID", "BLOCKING", receipt_detail, "run.receipts"))
    elif receipt_verification == "MISMATCH":
        gaps.append(_gap("RECEIPT_MISMATCH", "BLOCKING", receipt_detail, "run.receipts"))
    if relationship == "SEMANTIC_DRIFT":
        gaps.append(_gap("WORKING_PROJECT_DRIFT", "BLOCKING",
                         "the working project differs semantically from the last recorded "
                         "revision; this observation is outside the historical receipt",
                         "working-project"))
    elif relationship == "UNVERIFIABLE":
        gaps.append(_gap("WORKING_PROJECT_UNVERIFIABLE", "DEGRADED",
                         "the working project cannot be compared with the last recorded revision",
                         "working-project"))
    elif relationship == "NOT_AVAILABLE":
        gaps.append(_gap("WORKING_PROJECT_MISSING", "DEGRADED",
                         "the recorded working project directory is not available",
                         "working-project"))
    elif relationship == "SAVE_NOISE":
        gaps.append(_gap("WORKING_PROJECT_SAVE_NOISE", "INFO",
                         "the working project differs only by recognized save metadata",
                         "working-project"))
    for edge in edges:
        gaps.extend(edge["gaps"])
    gaps = _dedupe_gaps(gaps)

    scope_state = _status_for_scope(scope, pins["scope_sha256"], scope_trusted)
    if requirements is None:
        requirements_state = "NOT_DECLARED"
    elif requirements_problem_reason is None:
        requirements_state = "TRUSTED"
    else:
        requirements_state = "UNTRUSTED"
    if pins["trace_head"] is None:
        trace_state = "NOT_SUPPLIED"
    elif receipt_document.trace_verified:
        trace_state = "VERIFIED"
    else:
        trace_state = "UNVERIFIED"

    scope_trust = {
        "state": scope_state,
        "scope_supplied": scope is not None,
        "scope_hash": local_scope_hash,
        "pinned_scope_hash": pins["scope_sha256"],
        "pin_matches": scope_pin_matches,
        "approver": None if scope is None else scope.approver,
        "approver_separated": bool(scope is not None and scope.approver
                                   and scope.approver != run["executor"]),
        "intent_bound": bool(scope is not None
                             and scope.intent_hash == digest(asdict(intent))),
        "baseline_bound": bool(scope is not None
                               and scope.baseline_hash == baseline.snapshot_hash),
        "requirements": {
            "state": requirements_state,
            "declared": requirements is not None,
            "requirements_hash": local_requirements_hash,
            "pinned_requirements_hash": pins["requirements_sha256"],
            "pin_matches": requirements_pin_matches,
            "approver": None if requirements is None else requirements.approver,
            "problem": requirements_problem_reason,
        },
        "problem": scope_problem_reason,
    }
    trace_head_record = _trace_head_record(run_dir)
    trace_trust = {
        "state": trace_state,
        "head_supplied": pins["trace_head"] is not None,
        "expected_head": pins["trace_head"],
        "recorded_head_hint": (trace_head_record or {}).get("head")
        if isinstance(trace_head_record, dict) else None,
        "recorded_head_record": trace_head_record,
        "registry_supplied": registry is not None,
        "registry_entries": None if registry is None else len(registry),
        "registry_error": registry_error,
        "operations": len(raw_operations),
        "usable_operations": len(usable_operations) if not observation_problems else 0,
        "verified_edges": len(verified_edges),
        "required_edges": len(revisions) - 1,
        "observation_problems": list(observation_problems),
        "problem": None if receipt_document.trace_verified else (
            "trace head not supplied" if pins["trace_head"] is None
            else "trace does not verify against the supplied head"),
    }
    working_project = {
        "status": relationship,
        "reference_revision_id": revisions[-1].revision_id,
        "reference_snapshot": snapshots[-1].snapshot_hash,
        "working_snapshot": working_snapshot_hash,
        "working_semantic_hash": working_semantic_hash,
        "semantic_drift": relationship == "SEMANTIC_DRIFT",
        "verdict": asdict(working_current),
        "overall": asdict(working_overall),
        "unknown": list(working_current.unknown),
        "note": {
            "MATCH": "working project byte-matches the last recorded revision",
            "SAVE_NOISE": "working project differs only by recognized save metadata",
            "SEMANTIC_DRIFT": ("working project differs semantically from the last recorded "
                               "revision; the historical verdict is unchanged"),
            "UNVERIFIABLE": "working project cannot be compared with the last recorded revision",
            "NOT_AVAILABLE": "working project directory is not available",
        }.get(relationship, "working project relationship is not classified"),
    }

    run_summary = {
        "run_id": run["run_id"],
        "task_id": run["task_id"],
        "project_id": run["project_id"],
        "executor": run["executor"],
        "created_at": run["created_at"],
        "revision_count": len(revisions),
        "operation_count": len(raw_operations),
        "trace_head_hint": (trace_head_record or {}).get("head")
        if isinstance(trace_head_record, dict) else None,
    }
    task_summary = {
        "task_id": task["task_id"],
        "project_id": task["project_id"],
        "objective": task["objective"],
        "executor": task["executor"],
        "created_at": task["created_at"],
        "baseline_hash": task["baseline_hash"],
        "baseline_snapshot_hash": baseline.snapshot_hash,
        "baseline_semantic_hash": baseline.semantic_hash,
        "baseline_matches": baseline_matches,
        "baseline_comparable": baseline.comparable,
        "baseline_files": sorted(baseline.files),
        "baseline_unknown": list(baseline.unknown),
    }

    fulfillment_by_sig = {}
    for outcome in receipt_document.fulfillment.required:
        fulfillment_by_sig[canonical(asdict(outcome.change))] = outcome
    approved_changes = []
    for change in (scope.changes if scope is not None else ()):
        matching = localization_by_sig.get(canonical(asdict(change)), [])
        localization = matching[0] if matching else None
        approved_changes.append(_change_entry(
            change, violation_sigs=violation_sigs, approved_sigs=approved_sigs,
            scope_trusted=scope_trusted, localization=localization,
            edge_index=ordinals.get(localization.after_revision) if localization else None,
            revisions_by_id=revisions_by_id, operations_by_id=operations_by_id,
            run_dir=run_dir))
    annotate_policy_sources(approved_changes)
    required_changes = []
    for change in (requirements.required_changes if requirements is not None else ()):
        outcome = fulfillment_by_sig.get(canonical(asdict(change)))
        matching = localization_by_sig.get(canonical(asdict(change)), [])
        localization = matching[0] if matching else None
        entry = _change_entry(
            change, violation_sigs=violation_sigs, approved_sigs=approved_sigs,
            scope_trusted=scope_trusted, localization=localization,
            edge_index=ordinals.get(localization.after_revision) if localization else None,
            revisions_by_id=revisions_by_id, operations_by_id=operations_by_id,
            run_dir=run_dir)
        entry["fulfillment"] = {
            "status": "NOT_DECLARED" if outcome is None else outcome.status,
            "observed": None if outcome is None else outcome.observed,
        }
        required_changes.append(entry)
    annotate_policy_sources(required_changes)
    unfulfilled = []
    for outcome in receipt_document.fulfillment.required:
        if outcome.status == "SATISFIED":
            continue
        unfulfilled.append({
            "change": asdict(outcome.change),
            "status": outcome.status,
            "observed": outcome.observed,
        })

    intent_scope = {
        "design_intent": {
            "task_id": intent.task_id,
            "project_id": intent.project_id,
            "objective": intent.objective,
            "acceptance_fields": list(intent.acceptance_fields),
            "intent_hash": digest(asdict(intent)),
        },
        "approved_scope": {
            "available": scope is not None,
            "trusted": scope_trusted,
            "state": scope_state,
            "scope_hash": local_scope_hash,
            "pinned_scope_hash": pins["scope_sha256"],
            "pin_matches": scope_pin_matches,
            "approver": None if scope is None else scope.approver,
            "problem": scope_problem_reason,
            "changes": approved_changes,
        },
        "required_changes": {
            "declared": requirements is not None,
            "state": requirements_state,
            "requirements_hash": local_requirements_hash,
            "pinned_requirements_hash": pins["requirements_sha256"],
            "pin_matches": requirements_pin_matches,
            "approver": None if requirements is None else requirements.approver,
            "problem": requirements_problem_reason,
            "changes": required_changes,
        },
        "final_semantic_delta": final_changes,
        "unfulfilled_requirements": unfulfilled,
        "unauthorized_changes": unauthorized_changes,
        "summary": {
            "approved_changes": len(approved_changes),
            "required_changes": len(required_changes),
            "final_changes": len(final_changes),
            "unauthorized_changes": len(unauthorized_changes),
            "satisfied_requirements": sum(
                1 for outcome in receipt_document.fulfillment.required
                if outcome.status == "SATISFIED"),
        },
    }

    anchors = {
        "scope_hash": receipt_document.scope_hash,
        "pinned_scope_hash": pins["scope_sha256"],
        "requirements_hash": receipt_document.requirements_hash,
        "pinned_requirements_hash": pins["requirements_sha256"],
        "trace_head": receipt_document.trace_head,
        "pinned_trace_head": pins["trace_head"],
        "trace_anchor": receipt_document.trace_anchor,
        "trace_verified": receipt_document.trace_verified,
    }
    recheck_argv = None
    if stored_path is not None and stored_path.is_file():
        recheck_argv = ["python", "-m", "eda_sentinel", "receipt", "check",
                        "--task", _display(task_dir, cwd),
                        "--run", _display(run_dir, cwd),
                        "--receipt", _display(stored_path, cwd)]
        for flag, value in (("--scope-sha256", pins["scope_sha256"]),
                            ("--requirements-sha256", pins["requirements_sha256"]),
                            ("--trace-head", pins["trace_head"])):
            if value is not None:
                recheck_argv.extend([flag, value])
        if pins["registry_path"] is not None:
            recheck_argv.extend(["--operation-registry",
                                 _display(pins["registry_path"], cwd)])
    receipt_section = {
        "stored": {
            "available": stored_bytes is not None,
            "path": None if stored_path is None else _display(stored_path, cwd),
            "sha256": None if stored_bytes is None else raw_hash(stored_bytes),
            "size": None if stored_bytes is None else len(stored_bytes),
            "document": stored_document,
            "parse_error": stored_parse_error,
        },
        "recomputed": {
            "sha256": recomputed_sha,
            "size": len(recomputed_bytes),
            "document": asdict(receipt_document),
        },
        "verification": receipt_verification,
        "verification_detail": receipt_detail,
        "verification_note": receipt_selection_note,
        "anchors": anchors,
        "independent_recheck": (None if recheck_argv is None else {
            "argv": recheck_argv,
            "display": " ".join(_quote(argument) for argument in recheck_argv),
        }),
        "note": ("Receipt verification compares stored bytes with a receipt recomputed from "
                 "the same revisions and the supplied owner pins. It is a point-in-time "
                 "check, not a live monitor."),
    }

    sources = []

    def add_source(identifier, kind, path, trust, note=None):
        sources.append(_source_entry(identifier, kind, path, trust, cwd, note))

    add_source("task.json", "task_manifest", task_dir / "task.json", "LOCAL_WORKSPACE")
    add_source("intent.json", "design_intent", task_dir / "intent.json", "LOCAL_WORKSPACE")
    add_source("baseline.snapshot.json", "baseline_snapshot",
               task_dir / "baseline.snapshot.json", "LOCAL_WORKSPACE")
    add_source("approval/scope.json", "approved_scope", scope_path, "LOCAL_WORKSPACE")
    add_source("approval/scope.sha256", "scope_digest_hint",
               task_dir / "approval/scope.sha256", "UNTRUSTED_HINT")
    add_source("approval/requirements.json", "task_requirements", requirements_path,
               "LOCAL_WORKSPACE")
    add_source("approval/requirements.sha256", "requirements_digest_hint",
               task_dir / "approval/requirements.sha256", "UNTRUSTED_HINT")
    add_source("approval/pins.json", "workspace_pin_hint",
               task_dir / "approval/pins.json", "UNTRUSTED_HINT",
               "workspace-local pins are not an external trust anchor")
    add_source("run.json", "run_manifest", run_dir / "run.json", "LOCAL_WORKSPACE")
    add_source("revisions.json", "revision_index", run_dir / "revisions.json",
               "LOCAL_WORKSPACE")
    add_source("trace.jsonl", "operation_trace", run_dir / "trace.jsonl",
               "LOCAL_WORKSPACE")
    add_source("trace.head", "trace_head_hint", run_dir / "trace.head",
               "UNTRUSTED_HINT", "recorder hint; the external pin is the trusted head")
    for operation in raw_operations:
        observation_path = run_dir / "observations" / f"{operation.sequence:02d}.json"
        add_source(_relative_id(observation_path, run_dir), "operation_observation",
                   observation_path, "LOCAL_WORKSPACE")
    if stored_path is not None:
        try:
            inside_run = stored_path.resolve().is_relative_to(run_dir.resolve())
        except (ValueError, OSError):
            inside_run = False
        add_source(_relative_id(stored_path, run_dir) if inside_run else "receipt",
                   "stored_receipt", stored_path,
                   "LOCAL_WORKSPACE" if inside_run else "CALLER_SUPPLIED")
    if pins["path"] is not None:
        add_source("owner-pins", "owner_pins", pins["path"], "OWNER_PIN",
                   f"pin origin: {pins['origin']}")
    if pins["registry_path"] is not None:
        add_source("operation-registry", "operation_registry", pins["registry_path"],
                   "OWNER_PIN")

    evidence_section = {
        "sources": sources,
        "pins": {
            "supplied": pins["supplied"],
            "path": None if pins["path"] is None else _display(pins["path"], cwd),
            "sha256": None if pins["path"] is None else _file_sha256(pins["path"]),
            "schema": pins["schema"],
            "origin": pins["origin"],
            "invalid": pins["invalid"],
            "registry_path": None if pins["registry_path"] is None
            else _display(pins["registry_path"], cwd),
        },
        "coverage": asdict(EASYEDA),
        "report_inputs": {
            "run_explicit": run_was_explicit,
            "receipt_origin": receipt_origin,
            "pins_source": ("FILE" if pins["path"] is not None
                            else "ARGS" if pins["supplied"] else "NONE"),
            "working_project_included": True,
        },
        "read_only": True,
    }

    generated = generated_at or utc_now()
    document = {
        "schema": REVIEW_SCHEMA,
        "generated_at": generated,
        "generator": {"name": "eda-sentinel", "version": __version__},
        "source": {
            "task_path": _display(task_dir, cwd),
            "run_path": _display(run_dir, cwd),
            "receipt_path": None if stored_path is None else _display(stored_path, cwd),
            "receipt_origin": receipt_origin,
            "pins_path": None if pins["path"] is None else _display(pins["path"], cwd),
            "registry_path": None if pins["registry_path"] is None
            else _display(pins["registry_path"], cwd),
            "pin_origin": pins["origin"],
        },
        "task": task_summary,
        "run": run_summary,
        "intent": {
            "task_id": intent.task_id,
            "project_id": intent.project_id,
            "objective": intent.objective,
            "acceptance_fields": list(intent.acceptance_fields),
            "intent_hash": digest(asdict(intent)),
        },
        "overview": {
            "overall": asdict(receipt_document.overall),
            "current": asdict(receipt_document.current),
            "history": asdict(receipt_document.history),
            "task_fulfillment": asdict(receipt_document.fulfillment),
            "scope_trust": scope_trust,
            "trace_trust": trace_trust,
            "unauthorized_changes": unauthorized_changes,
            "evidence_gaps": gaps,
            "working_project": working_project,
        },
        "intent_scope": intent_scope,
        "timeline": {
            "revisions": [{
                "ordinal": revision.ordinal,
                "label": f"R{revision.ordinal:02d}",
                "revision_id": revision.revision_id,
                "snapshot_hash": revision.snapshot.snapshot_hash,
                "semantic_hash": revision.snapshot.semantic_hash,
                "comparable": revision.snapshot.comparable,
                "unknown": list(revision.snapshot.unknown),
                "files": dict(revision.snapshot.files),
            } for revision in revisions],
            "edges": edges,
        },
        "changes": timeline_changes,
        "receipt": receipt_section,
        "evidence": evidence_section,
        "limitations": [
            f"This report is a static snapshot generated at {generated}; it does not monitor "
            "the working project after generation.",
            "Authorization, fulfillment and overall verdicts are recomputed by the EDA "
            "Sentinel Core Engine from the recorded revisions and supplied owner pins. "
            "The user interface only renders those values.",
            "Missing evidence is represented explicitly as null, an empty sequence or an "
            "evidence gap; the report never fills gaps with inferred values.",
            "The report is self-contained and makes no network requests.",
            "Coverage is limited to the declared EasyEDA Pro fields for one schematic page "
            "and one PCB; electrical correctness, ERC/DRC and manufacturing sign-off are "
            "out of scope.",
            "Public demonstration owner pins are simulated fixtures and are not a real "
            "approval authority.",
        ],
    }
    document = read_json(canonical(document))
    validate_review(document)
    return document
