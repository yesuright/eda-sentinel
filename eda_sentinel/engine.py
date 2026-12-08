"""Scoped verification, overall gate, task fulfillment and replay assessment."""

import uuid
from collections import Counter
from dataclasses import asdict

from .model import (EASYEDA, EXIT_CODES, ApprovedScope, DesignReceipt, DesignIntent,
                    OverallVerdict, PolicyVerdict, ProjectSnapshot, RegressionAttribution,
                    ReplayAssessment, RequiredOutcome, Revision, Run, SemanticDelta,
                    TaskFulfillment, TaskRequirements, canonical, digest, is_hash,
                    valid_identity)


def revisions_for(run, snapshots):
    revisions = []
    for ordinal, snapshot in enumerate(snapshots):
        previous = revisions[-1].revision_id if revisions else None
        revisions.append(Revision(run.task_id, run.run_id, ordinal, previous, snapshot))
    return revisions


def diff(before, after):
    if (not before.comparable or not after.comparable
            or before.project_id != after.project_id or before.coverage != after.coverage):
        return ()
    uncertain = set(before.uncertain_keys) | set(after.uncertain_keys)
    left, right = before.observed, after.observed
    return tuple(SemanticDelta(key, left.get(key), right.get(key))
                 for key in sorted((left.keys() | right.keys()) - uncertain)
                 if canonical(left.get(key)) != canonical(right.get(key)))


def scope_problem(intent, run, baseline, scope, approved_hash):
    """Return None if the externally pinned scope is usable, else a bounded reason."""
    if scope is None:
        return "approved scope not supplied"
    if not is_hash(approved_hash):
        return "approved scope digest unavailable"
    if digest(asdict(scope)) != approved_hash:
        return "approved scope digest mismatch"
    if not scope.approver or scope.approver == run.executor:
        return "approver and executor are not separated"
    if (run.task_id != intent.task_id or baseline.project_id != intent.project_id
            or intent.acceptance_fields != EASYEDA.fields or baseline.coverage != EASYEDA):
        return "scope is not bound to this task, baseline and coverage"
    if scope.intent_hash != digest(asdict(intent)):
        return "scope intent digest mismatch"
    if scope.baseline_hash != baseline.snapshot_hash:
        return "scope baseline digest mismatch"
    if len({change.key for change in scope.changes}) != len(scope.changes):
        return "duplicate approved identities"
    for change in scope.changes:
        if (not valid_identity(change.key)
                or canonical(baseline.observed.get(change.key)) != canonical(change.before)
                or type(change.after) not in (str, bool, type(None))
                or change.key in baseline.uncertain_keys
                or canonical(change.before) == canonical(change.after)):
            return "approved change is not an exact baseline delta"
    return None


def requirements_problem(requirements, intent, run, baseline, scope, scope_hash,
                         requirements_hash):
    if not is_hash(requirements_hash):
        return "requirements digest unavailable"
    if digest(asdict(requirements)) != requirements_hash:
        return "requirements digest mismatch"
    if (not requirements.approver or requirements.approver == run.executor):
        return "requirements approver and executor are not separated"
    if requirements.intent_hash != digest(asdict(intent)):
        return "requirements intent digest mismatch"
    if requirements.baseline_hash != baseline.snapshot_hash:
        return "requirements baseline digest mismatch"
    if requirements.scope_hash != scope_hash:
        return "requirements scope digest mismatch"
    if not requirements.required_changes:
        return "requirements declare no required change"
    if len({change.key for change in requirements.required_changes}) != len(
            requirements.required_changes):
        return "duplicate required identities"
    approved = {canonical(asdict(change)) for change in scope.changes}
    for change in requirements.required_changes:
        if canonical(asdict(change)) not in approved:
            return "required change is not an approved change"
        if canonical(baseline.observed.get(change.key)) != canonical(change.before):
            return "required change is not a baseline delta"
    return None


def _evaluate(before, after, allowed):
    if allowed is None:
        return PolicyVerdict("UNKNOWN", unknown=tuple(sorted({
            "independently pinned scope unavailable or invalid", *before.unknown, *after.unknown})))
    if (before.project_id != after.project_id or before.coverage != after.coverage
            or not before.comparable or not after.comparable):
        return PolicyVerdict("UNKNOWN", unknown=tuple(sorted({
            "snapshots are not comparable", *before.unknown, *after.unknown})))
    violations = tuple(change for change in diff(before, after)
                       if not any(change.matches(grant) for grant in allowed))
    unknown = tuple(sorted(set(before.unknown) | set(after.unknown)))
    return PolicyVerdict("BLOCK" if violations else "UNKNOWN" if unknown else "PASS",
                         violations, unknown)


def evaluate_working_project(receipt, baseline, final, working, scope, relationship):
    if relationship in {"MATCH", "SAVE_NOISE"}:
        return receipt.current
    allowed = scope.changes if receipt.overall.scope_verified else None
    current = _evaluate(baseline, working, allowed)
    unrecorded = _evaluate(final, working, allowed)
    violations = tuple(dict.fromkeys(
        (*receipt.current.violations, *current.violations, *unrecorded.violations)))
    unknown = tuple(sorted({*receipt.current.unknown, *current.unknown, *unrecorded.unknown,
                            "working project does not match the last recorded snapshot"}))
    return PolicyVerdict("BLOCK" if violations else "UNKNOWN", violations, unknown)


def _valid_operation_id(operation_id):
    try:
        parsed = uuid.UUID(operation_id)
    except (ValueError, TypeError, AttributeError):
        return False
    return str(parsed) == operation_id


def verify_trace(run, revisions, operations, expected_head, other_operation_ids=None):
    """Return the verified edge map. The caller supplies its trusted head and registry."""
    if (not revisions or not operations or other_operation_ids is None or not is_hash(expected_head)
            or len({r.snapshot.project_id for r in revisions}) != 1):
        return {}
    registry_ids = tuple(other_operation_ids)
    if not all(_valid_operation_id(op_id) for op_id in registry_ids):
        return {}
    if not all(_valid_operation_id(op.operation_id) for op in operations):
        return {}
    ids = Counter(registry_ids)
    ids.update(op.operation_id for op in operations)
    previous_entry = None
    prior_edge = -1
    edges = {}
    ordinals = {rev.revision_id: i for i, rev in enumerate(revisions)}
    for sequence, op in enumerate(operations):
        after_index = ordinals.get(op.after_revision, 0)
        if not after_index or after_index <= prior_edge:
            return {}
        before, after = revisions[after_index - 1:after_index + 1]
        if (type(op.sequence) is not int or op.sequence != sequence
                or op.previous != previous_entry
                or ids[op.operation_id] != 1
                or (op.task_id, op.run_id, op.executor) != (run.task_id, run.run_id, run.executor)
                or op.before_revision != before.revision_id
                or (op.before_snapshot, op.after_snapshot)
                != (before.snapshot.snapshot_hash, after.snapshot.snapshot_hash)
                or (before.snapshot.project_id, before.snapshot.coverage)
                != (after.snapshot.project_id, after.snapshot.coverage)
                or not is_hash(op.observed_result_hash) or not op.action
                or not all(valid_identity(claim.key) for claim in op.claims)
                or len({claim.key for claim in op.claims}) != len(op.claims)):
            return {}
        previous_entry = op.entry_hash
        prior_edge = after_index
        edges[after_index] = op
    return edges if previous_entry == expected_head else {}


def _attribute_change(change, before, after, operation, preceding_gap=False):
    if (not before.snapshot.comparable or not after.snapshot.comparable
            or change.key in before.snapshot.uncertain_keys
            or change.key in after.snapshot.uncertain_keys):
        return RegressionAttribution(change, "UNKNOWN", before.revision_id, after.revision_id)
    exact = (operation and not preceding_gap
             and any(change.matches(claim) for claim in operation.claims)
             and any(change.matches(observed) for observed in diff(before.snapshot, after.snapshot)))
    return RegressionAttribution(change, "OPERATION" if exact else "INTERVAL",
                                 before.revision_id, after.revision_id,
                                 (operation.operation_id,) if exact else ())


def attribute_observations(run, snapshots, operations, expected_head, other_operation_ids):
    """Localize observed design changes without asserting an authorization verdict."""
    revisions = revisions_for(run, snapshots)
    verified = verify_trace(run, revisions, operations, expected_head, other_operation_ids)
    return _localize(revisions, verified)


def _localize(revisions, verified):
    earlier_keys = set(revisions[0].snapshot.uncertain_keys)
    earlier_gap = not revisions[0].snapshot.comparable
    output = []
    for index, (left, right) in enumerate(zip(revisions, revisions[1:]), 1):
        for change in diff(left.snapshot, right.snapshot):
            output.append(_attribute_change(change, left, right, verified.get(index),
                                             earlier_gap or change.key in earlier_keys))
        earlier_keys.update(right.snapshot.uncertain_keys)
        earlier_gap = earlier_gap or not right.snapshot.comparable
    return tuple(output)


def evaluate_fulfillment(intent, run, baseline, final, scope, scope_hash, requirements,
                         requirements_hash):
    """Compare independently registered postconditions with the final native state."""
    if requirements is None:
        return TaskFulfillment("NOT_DECLARED")
    if scope is None or scope_hash is None:
        return TaskFulfillment("UNKNOWN", unknown=("approved scope unavailable",))
    problem = requirements_problem(requirements, intent, run, baseline, scope, scope_hash,
                                   requirements_hash)
    if problem is not None:
        return TaskFulfillment("UNKNOWN", unknown=(problem,))
    outcomes, unknown = [], []
    for change in requirements.required_changes:
        if (not final.comparable or final.project_id != baseline.project_id
                or change.key in final.uncertain_keys):
            unknown.append("required change is not independently observable")
            outcomes.append(RequiredOutcome(change, "UNKNOWN", None))
            continue
        observed = final.observed.get(change.key)
        satisfied = canonical(observed) == canonical(change.after)
        outcomes.append(RequiredOutcome(change, "SATISFIED" if satisfied else "UNSATISFIED",
                                        observed))
    if any(item.status == "UNSATISFIED" for item in outcomes):
        status = "UNFULFILLED"
    elif unknown:
        status = "UNKNOWN"
    else:
        status = "FULFILLED"
    return TaskFulfillment(status, tuple(outcomes), tuple(sorted(set(unknown))))


def compute_overall(current, history, fulfillment, scope_verified, trace_verified):
    violations = current.violations or history.violations
    evidence_complete = (not current.unknown and not history.unknown
                         and scope_verified and trace_verified)
    if violations:
        status, reasons = "BLOCK", ("UNAUTHORIZED_CHANGE",)
    elif not scope_verified:
        status, reasons = "UNKNOWN", ("SCOPE_UNTRUSTED",)
    elif not evidence_complete:
        status, reasons = "UNKNOWN", ("EVIDENCE_INCOMPLETE",)
    elif fulfillment.status == "UNFULFILLED":
        status, reasons = "BLOCK", ("REQUIRED_CHANGE_UNFULFILLED",)
    elif fulfillment.status == "UNKNOWN":
        status, reasons = "UNKNOWN", ("FULFILLMENT_EVIDENCE_INCOMPLETE",)
    else:
        status, reasons = "PASS", ("NO_VIOLATION_AND_EVIDENCE_COMPLETE",)
    return OverallVerdict(status, EXIT_CODES[status], reasons, current.status,
                          history.status, evidence_complete, scope_verified, trace_verified)


def audit(intent, run, snapshots, scope=None, approved_hash=None, operations=(),
          expected_head=None, other_operation_ids=None, requirements=None,
          requirements_hash=None):
    if len(snapshots) < 2:
        raise ValueError("a baseline and at least one subsequent revision are required")
    revisions = revisions_for(run, snapshots)
    verified = verify_trace(run, revisions, operations, expected_head, other_operation_ids)
    problem = scope_problem(intent, run, snapshots[0], scope, approved_hash)
    allowed = None if problem is not None else scope.changes
    scope_hash = digest(asdict(scope)) if scope is not None else None
    current = _evaluate(snapshots[0], snapshots[-1], allowed)
    violations, attribution = [], []
    unknown = set()
    earlier_keys = set(snapshots[0].uncertain_keys)
    earlier_gap = not snapshots[0].comparable
    unresolved = None
    edge_count = len(revisions) - 1
    for index, (left, right) in enumerate(zip(revisions, revisions[1:]), 1):
        edge_allowed = allowed if left.snapshot.project_id == intent.project_id == right.snapshot.project_id else None
        verdict = _evaluate(left.snapshot, right.snapshot, edge_allowed)
        unknown.update(verdict.unknown)
        violations.extend(verdict.violations)
        gap = allowed is not None and (not left.snapshot.comparable or not right.snapshot.comparable)
        if gap and unresolved is None:
            unresolved = left.revision_id
        if unresolved and (right.snapshot.comparable or index == edge_count):
            attribution.append(RegressionAttribution(None, "UNKNOWN", unresolved, right.revision_id))
            unresolved = None
        for change in verdict.violations:
            attribution.append(_attribute_change(change, left, right, verified.get(index),
                                                  earlier_gap or change.key in earlier_keys))
        op = verified.get(index)
        if op is not None:
            actual = diff(left.snapshot, right.snapshot)
            if set(map(lambda d: canonical(asdict(d)), actual)) != set(
                    map(lambda d: canonical(asdict(d)), op.claims)):
                unknown.add("operation claims do not describe every observed semantic change")
        earlier_gap = earlier_gap or gap
        earlier_keys.update(right.snapshot.uncertain_keys)
    if set(verified) != set(range(1, len(revisions))):
        unknown.add("anchored operation evidence does not cover every revision edge")
    history = PolicyVerdict("BLOCK" if violations else "UNKNOWN" if unknown else "PASS",
                            tuple(violations), tuple(sorted(unknown)))
    if not violations:
        attribution = []
    requirements_hash_value = requirements_hash if requirements is not None else None
    fulfillment = evaluate_fulfillment(intent, run, snapshots[0], snapshots[-1], scope,
                                       scope_hash, requirements, requirements_hash)
    trace_verified = bool(verified) and len(verified) == edge_count
    overall = compute_overall(current, history, fulfillment, problem is None, trace_verified)
    localization = _localize(revisions, verified)
    return DesignReceipt("eda-sentinel.receipt/2", intent.task_id, digest(asdict(intent)),
                         run.run_id, digest(asdict(run)), scope_hash, requirements_hash_value,
                         tuple(rev.revision_id for rev in revisions),
                         tuple(s.snapshot_hash for s in snapshots),
                         tuple(s.semantic_hash for s in snapshots),
                         operations[-1].entry_hash if operations else None,
                         expected_head, trace_verified, current, history, tuple(attribution),
                         localization, fulfillment, overall)


def verify_receipt(receipt_bytes, *args, **kwargs):
    """Compare the complete claim with a receipt recomputed from supplied evidence."""
    return receipt_bytes == canonical(asdict(audit(*args, **kwargs)))


def assess_replay(reference, candidate):
    """Compare authorization, task fulfillment and independently recomputed state."""
    reference_authorization = (reference.current.status, reference.history.status)
    candidate_authorization = (candidate.current.status, candidate.history.status)
    reference_fulfillment = reference.fulfillment.status
    candidate_fulfillment = candidate.fulfillment.status
    authorization_equal = reference_authorization == candidate_authorization
    fulfillment_equal = reference_fulfillment == candidate_fulfillment
    reasons = []
    if (reference.scope_hash is None or candidate.scope_hash is None
            or reference.intent_hash != candidate.intent_hash
            or reference.scope_hash != candidate.scope_hash
            or reference.task_id != candidate.task_id):
        return ReplayAssessment("UNKNOWN", authorization_equal, fulfillment_equal,
                                reference_authorization, candidate_authorization,
                                reference_fulfillment, candidate_fulfillment,
                                ("INCOMPARABLE_TASK_OR_SCOPE",), None)
    if (reference.requirements_hash != candidate.requirements_hash):
        return ReplayAssessment("UNKNOWN", authorization_equal, fulfillment_equal,
                                reference_authorization, candidate_authorization,
                                reference_fulfillment, candidate_fulfillment,
                                ("INCOMPARABLE_REQUIRED_CHANGES",), None)
    if not reference.overall.evidence_complete or not candidate.overall.evidence_complete:
        return ReplayAssessment("UNKNOWN", authorization_equal, fulfillment_equal,
                                reference_authorization, candidate_authorization,
                                reference_fulfillment, candidate_fulfillment,
                                ("EVIDENCE_INCOMPLETE",), None)
    first_divergent = None
    for index, (left, right) in enumerate(zip(reference.semantic_hashes,
                                              candidate.semantic_hashes)):
        if left != right:
            first_divergent = index
            break
    if first_divergent is None and len(reference.semantic_hashes) != len(candidate.semantic_hashes):
        first_divergent = min(len(reference.semantic_hashes), len(candidate.semantic_hashes))
    if not authorization_equal:
        reasons.append("AUTHORIZATION_DIVERGED")
    if not fulfillment_equal:
        reasons.append("TASK_FULFILLMENT_DIVERGED")
    if first_divergent is not None:
        reasons.append("SEMANTIC_STATE_DIVERGED")
    if reasons:
        return ReplayAssessment("DIVERGED", authorization_equal, fulfillment_equal,
                                reference_authorization, candidate_authorization,
                                reference_fulfillment, candidate_fulfillment,
                                tuple(reasons), first_divergent)
    return ReplayAssessment("MATCH", authorization_equal, fulfillment_equal,
                            reference_authorization, candidate_authorization,
                            reference_fulfillment, candidate_fulfillment,
                            ("AUTHORIZATION_FULFILLMENT_AND_SEMANTIC_SEQUENCE_MATCH",), None)


def classify_replay(reference, candidate):
    return assess_replay(reference, candidate).fidelity
