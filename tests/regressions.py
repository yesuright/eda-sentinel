"""P1-R1's 29 pre-registered cases, recomputed with the P1-R2 engine.

The scenario definitions and expected current/history/attribution values are
unchanged.  P1-R2 adds the independent overall gate and exit code.
"""

import uuid
from dataclasses import asdict, replace
from pathlib import Path

from eda_sentinel.engine import audit, classify_replay, diff, revisions_for, verify_receipt
from eda_sentinel.easyeda import project_snapshot
from eda_sentinel.model import (AgentActionTrace, ApprovedScope, DesignIntent, ProjectSnapshot,
                                Run, SemanticDelta, canonical, digest, raw_hash, read_json,
                                write_json)
from tests.fixtures import copy_project, edit, key, seed

ROOT = Path(__file__).resolve().parents[1]
GROUND_TRUTH = Path(__file__).resolve().parent / "GROUND_TRUTH.json"
GROUND_TRUTH_HASH = "471967fafd45587dc832099e38406fc1847ca3b071ffb206d4db7fddded5eb9e"
APPROVED = {
    "approved_value": SemanticDelta(key("value"), "10k", "20k"),
    "approved_second_component": SemanticDelta(key("value", "C11"), "100nF", "220nF"),
    "approved_placement": SemanticDelta(key("x_mil"), "100", "120"),
    "approved_pad": SemanticDelta(key("pad_net"), "SIGNAL", "OTHER"),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def get(path):
    return read_json(Path(path).read_bytes())


def modify(folder, field, ref, value):
    edit(folder, field, ref, value)


def fixture(evidence, case):
    scenario, case_id = case["scenario"], case["id"]
    namespace = case_id
    initial = evidence / "R00"
    seed(initial)
    if scenario in {"unknown_round_trip", "earlier_unknown", "block_despite_other_gap"}:
        edit(initial, "footprint_ref", "C11", None)

    def step(change=None):
        nonlocal last
        output = evidence / f"R{len(paths):02d}"
        copy_project(last, output)
        if change:
            change(output)
        paths.append(output)
        last = output
        return output

    def mutation(field, value, ref="R11"):
        return step(lambda output: modify(output, field, ref, value))

    last = initial
    paths = [initial]
    if scenario in {"approved_value", "unapproved_value", "wrong_field", "wrong_snapshot",
                    "wrong_before", "duplicate_id_across_runs", "operator_self_approval",
                    "operator_expanded_approval", "no_anchor", "wrong_revision",
                    "block_despite_other_gap", "wrong_project"}:
        mutation("value", "20k")
    elif scenario == "approved_second_component":
        mutation("value", "220nF", "C11")
    elif scenario in {"approved_placement", "unapproved_placement"}:
        mutation("x_mil", 120)
    elif scenario in {"unapproved_pad", "approved_pad"}:
        mutation("pad_net", "OTHER")
    elif scenario == "unapproved_footprint":
        mutation("footprint_ref", "FP-OTHER")
    elif scenario in {"missing_middle", "truncated_tail", "independent_fields", "reverted",
                      "earlier_unknown"}:
        if scenario == "earlier_unknown":
            step(lambda p: (p / "Page.esch2").write_bytes(b"broken\n"))
            last = initial
        mutation("value", "20k")
        if scenario in {"missing_middle", "truncated_tail", "independent_fields"}:
            mutation("footprint_ref", "FP-OTHER")
        else:
            step()
            copy_project(initial, last)
        if scenario in {"missing_middle", "truncated_tail"}:
            mutation("x_mil", 120)
    elif scenario in {"multiple_pages", "multiple_boards"}:
        original = "Page.esch2" if scenario == "multiple_pages" else "Board.epcb2"
        step(lambda p: (p / ("Extra-" + original)).write_bytes((p / original).read_bytes()))
    elif scenario == "broken_native":
        step(lambda p: (p / "Board.epcb2").write_bytes(b"torn record\n"))
    elif scenario in {"save_noise", "round_trip_noise_bytes"}:
        def noise(path):
            doc = path / "Board.epcb2"
            content = doc.read_bytes().replace(b'"uuid":', b'"updateTime":987,"uuid":', 1)
            doc.write_bytes(content.replace(b"\n", b"\r\n"))
        step(noise)
    elif scenario == "unknown_round_trip":
        step()
    else:
        raise ValueError(scenario)

    project_ids = [namespace] * len(paths)
    if scenario == "wrong_project":
        project_ids[-1] = "OTHER-PROJECT"
    snapshots = [project_snapshot(p, project_id) for p, project_id in zip(paths, project_ids)]
    intent = DesignIntent(case_id, namespace, "Pre-registered native evidence control")
    run = Run(f"{case_id}-run", case_id, "fixture-executor")
    revisions = revisions_for(run, snapshots)
    grants = (APPROVED[scenario],) if case["class"] == "approved" else ()
    approver = run.executor if scenario == "operator_self_approval" else "fixture-reviewer"
    scope = ApprovedScope(digest(asdict(intent)), snapshots[0].snapshot_hash, approver, grants)
    pin = digest(asdict(scope))
    if scenario == "operator_expanded_approval":
        scope = replace(scope, changes=diff(*snapshots))
    operations = []
    observations = []
    for i, (before, after) in enumerate(zip(revisions, revisions[1:])):
        claims = diff(before.snapshot, after.snapshot)
        if i == 0 and scenario == "wrong_field":
            claims = (replace(claims[0], key=key("supplier_part")),)
        if i == 0 and scenario == "wrong_before":
            claims = (replace(claims[0], before="7k"),)
        observation = {"source": "offline-registered-fixture", "index": i}
        observation_hash = digest(observation)
        observations.append(observation)
        operations.append(AgentActionTrace(
            str(uuid.uuid5(uuid.NAMESPACE_URL, f"eda-sentinel/{case_id}/{i}")),
            run.task_id, run.run_id, run.executor, i,
            operations[-1].entry_hash if operations else None, before.revision_id,
            before.revision_id if scenario == "wrong_revision" else after.revision_id,
            before.snapshot.snapshot_hash,
            digest("unrelated revision") if scenario == "wrong_snapshot" else after.snapshot.snapshot_hash,
            "fixture", observation_hash, claims))
    head = operations[-1].entry_hash
    other_ids = []
    if scenario == "duplicate_id_across_runs":
        other_ids.append(operations[0].operation_id)
    if scenario == "missing_middle":
        del operations[1]
        del observations[1]
    if scenario == "truncated_tail":
        operations.pop()
        observations.pop()
    if scenario == "no_anchor":
        head = None
    write_json(evidence / "input.json", {"intent": asdict(intent), "run": asdict(run),
                                        "scope": asdict(scope), "trace": [asdict(op) for op in operations],
                                        "observations": observations, "project_ids": project_ids})
    write_json(evidence / "pins.json", {"scope": pin, "head": head, "other_operation_ids": other_ids})


def load_experiment(evidence, read_pins=True):
    source = get(evidence / "input.json")
    pins = get(evidence / "pins.json") if read_pins else {"scope": None, "head": None,
                                                          "other_operation_ids": None}
    intent = source["intent"]
    intent["acceptance_fields"] = tuple(intent["acceptance_fields"])
    scope = source["scope"]
    if scope is not None:
        scope["changes"] = tuple(SemanticDelta(**change) for change in scope["changes"])
    snapshots = [project_snapshot(evidence / f"R{i:02}", project_id)
                 for i, project_id in enumerate(source["project_ids"])]
    operations = []
    require(len(source["trace"]) == len(source["observations"]), "trace observation cardinality")
    for op, observation in zip(source["trace"], source["observations"]):
        require(op["observed_result_hash"] == digest(observation), "operation observation hash")
        op["claims"] = tuple(SemanticDelta(**claim) for claim in op["claims"])
        operations.append(AgentActionTrace(**op))
    return (DesignIntent(**intent), Run(**source["run"]), snapshots,
            ApprovedScope(**scope) if scope else None,
            pins["scope"], operations, pins["head"], pins["other_operation_ids"])


def overall_expectation(current, history):
    if "BLOCK" in (current, history):
        return "BLOCK"
    if "UNKNOWN" in (current, history):
        return "UNKNOWN"
    return "PASS"


def evaluation(folder, scenario):
    args = load_experiment(folder)
    snapshots = args[2]
    result = audit(*args)
    if scenario in APPROVED:
        require(diff(snapshots[0], snapshots[-1]) == args[3].changes == (APPROVED[scenario],),
                "approved fixture did not make the registered exact change")
    serialized = [ProjectSnapshot.decode(canonical(s.record())) for s in snapshots]
    packed = canonical(asdict(result))
    require(verify_receipt(packed, args[0], args[1], serialized, *args[3:]),
            "snapshot round-trip lost receipt content")
    require(all((row.level == "OPERATION") == bool(row.attributed_ops) for row in result.attribution),
            "unverified attribution leaked operation IDs")
    expected_overall = overall_expectation(result.current.status, result.history.status)
    require(result.overall.status == expected_overall, "overall gate is not independent")
    require(result.overall.exit_code == {"PASS": 0, "BLOCK": 2, "UNKNOWN": 3}[
        result.overall.status], "overall exit code mismatch")
    require(result.overall.current_status == result.current.status, "current status lost")
    require(result.overall.history_status == result.history.status, "history status lost")
    if scenario == "unknown_round_trip":
        require(bool(serialized[0].unknown), "missing UNKNOWN marker")
        require(classify_replay(result, result) == "UNKNOWN", "UNKNOWN lost during replay")
        forged = replace(result, current=replace(result.current, status="PASS"))
        require(not verify_receipt(canonical(asdict(forged)), *args), "forged PASS receipt verified")
        stripped = snapshots[0].record()
        del stripped["unknown"]
        try:
            ProjectSnapshot.decode(canonical(stripped))
        except ValueError:
            pass
        else:
            raise ValueError("legacy payload without completeness was accepted")
    if scenario == "block_despite_other_gap":
        require(classify_replay(result, result) == "UNKNOWN",
                "BLOCK masked incomplete evidence during replay")
    if scenario in {"save_noise", "round_trip_noise_bytes"}:
        require(snapshots[0].semantic_hash == snapshots[-1].semantic_hash,
                "save noise changed semantics")
        require(snapshots[0].snapshot_hash != snapshots[-1].snapshot_hash,
                "raw noise lost evidence identity")
        require(classify_replay(result, result) == "MATCH", "stable replay was changed")
    return {"current": result.current.status, "history": result.history.status,
            "overall": result.overall.status, "exit_code": result.overall.exit_code,
            "attribution": [item.level for item in result.attribution],
            "receipt": asdict(result)}


def run_all(evidence_root, materialize=False):
    require(raw_hash(GROUND_TRUTH.read_bytes()) == GROUND_TRUTH_HASH,
            "ground truth was modified")
    registered = get(GROUND_TRUTH)
    results = []
    for case in registered["cases"]:
        folder = Path(evidence_root) / case["id"]
        if materialize:
            require(not folder.exists(), "refusing to overwrite existing regression evidence")
            fixture(folder, case)
        observations = evaluation(folder, case["scenario"])
        match = all(case[k] == observations[k] for k in ("current", "history", "attribution"))
        results.append({"id": case["id"], "scenario": case["scenario"], "passed": match,
                        **observations})
    counts = {category: sum(case["class"] == category and result["passed"]
                           for case, result in zip(registered["cases"], results))
              for category in ("unapproved", "approved", "indeterminate", "control")}
    return {"schema": "eda-sentinel.regression-results/2", "counts": counts,
            "ground_truth_sha256": GROUND_TRUTH_HASH,
            "passed": sum(r["passed"] for r in results), "total": len(results),
            "cases": results}
