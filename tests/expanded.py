"""P1-R2 expanded regressions and finding controls (X01-X13, F04, F05)."""

import shutil
import uuid
from dataclasses import asdict
from pathlib import Path

from eda_sentinel.engine import assess_replay, audit, diff, revisions_for
from eda_sentinel.easyeda import project_snapshot
from eda_sentinel.model import (AgentActionTrace, ApprovedScope, DesignIntent, Run,
                                SemanticDelta, TaskRequirements, canonical, digest, read_json,
                                write_json)
from tests.fixtures import copy_project, edit, key, seed

PROJECT = "FIXTURE"
REGISTRY = []


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _scope(intent, baseline, changes, approver="reviewer"):
    return ApprovedScope(digest(asdict(intent)), baseline.snapshot_hash, approver,
                         tuple(changes))


def build(folder: Path, mutations, scope_changes=(), required_changes=None,
          claims=None, trace=True, head="valid", registry=REGISTRY, approver="reviewer",
          task_id=None, project_ids=None):
    """Create a native dossier with exact revisions, scope and trace."""
    folder = Path(folder)
    if folder.exists():
        shutil.rmtree(folder)
    seed(folder / "R00")
    last = folder / "R00"
    paths = [last]
    for index, mutation in enumerate(mutations, 1):
        target = folder / f"R{index:02d}"
        copy_project(last, target)
        if mutation:
            mutation(target)
        paths.append(target)
        last = target
    project_ids = project_ids or [PROJECT] * len(paths)
    snapshots = [project_snapshot(path, project_id)
                 for path, project_id in zip(paths, project_ids)]
    task_id = task_id or folder.name.upper().replace("-", "")
    intent = DesignIntent(task_id, PROJECT, "P1-R2 expanded regression")
    run = Run(task_id + "-run", task_id, "executor")
    revisions = revisions_for(run, snapshots)
    baseline = snapshots[0]
    scope = _scope(intent, baseline, scope_changes, approver) if scope_changes else None
    scope_pin = digest(asdict(scope)) if scope is not None else None
    requirements = None
    requirements_pin = None
    if required_changes:
        requirements = TaskRequirements(digest(asdict(intent)), baseline.snapshot_hash,
                                        scope_pin, "reviewer", tuple(required_changes))
        requirements_pin = digest(asdict(requirements))
    operations, observations = [], []
    if trace:
        for index, (before, after) in enumerate(zip(revisions, revisions[1:])):
            if claims is not None and index < len(claims) and claims[index] is not None:
                edge_claims = tuple(claims[index])
            else:
                edge_claims = diff(before.snapshot, after.snapshot)
            observation = {"source": "expanded-regression", "index": index}
            observations.append(observation)
            operations.append(AgentActionTrace(
                str(uuid.uuid5(uuid.NAMESPACE_URL, f"eda-sentinel/{task_id}/{index}")),
                run.task_id, run.run_id, run.executor, index,
                operations[-1].entry_hash if operations else None,
                before.revision_id, after.revision_id,
                before.snapshot.snapshot_hash, after.snapshot.snapshot_hash,
                "fixture", digest(observation), edge_claims))
    if head == "valid":
        trace_head = operations[-1].entry_hash if operations else None
    elif head == "forged":
        trace_head = "0" * 64
    else:
        trace_head = None
    write_json(folder / "input.json", {
        "intent": asdict(intent), "run": asdict(run),
        "scope": asdict(scope) if scope else None,
        "requirements": asdict(requirements) if requirements else None,
        "trace": [asdict(operation) for operation in operations],
        "observations": observations, "project_ids": project_ids})
    write_json(folder / "pins.json", {
        "scope": scope_pin, "head": trace_head,
        "other_operation_ids": registry, "requirements": requirements_pin})
    return folder


def load(folder):
    source = read_json((Path(folder) / "input.json").read_bytes())
    pins = read_json((Path(folder) / "pins.json").read_bytes())
    intent = source["intent"]
    intent["acceptance_fields"] = tuple(intent["acceptance_fields"])
    scope = source["scope"]
    if scope is not None:
        scope["changes"] = tuple(SemanticDelta(**change) for change in scope["changes"])
    requirements = source["requirements"]
    if requirements is not None:
        requirements["required_changes"] = tuple(
            SemanticDelta(**change) for change in requirements["required_changes"])
    snapshots = [project_snapshot(Path(folder) / f"R{i:02}", project_id)
                 for i, project_id in enumerate(source["project_ids"])]
    operations = []
    for operation, observation in zip(source["trace"], source["observations"]):
        require(operation["observed_result_hash"] == digest(observation),
                "observation hash mismatch")
        operation["claims"] = tuple(SemanticDelta(**claim) for claim in operation["claims"])
        operations.append(AgentActionTrace(**operation))
    return (DesignIntent(**intent), Run(**source["run"]), snapshots,
            ApprovedScope(**scope) if scope else None, pins["scope"], operations,
            pins["head"], pins["other_operation_ids"],
            TaskRequirements(**requirements) if requirements else None,
            pins["requirements"])


def audit_case(folder):
    return audit(*load(folder))


def _violations(receipt):
    return receipt.current.violations or receipt.history.violations


def scenario_x01(root):
    folder = build(root / "X01", [lambda p: edit(p, "value", "R11", "20k"),
                                  lambda p: copy_project(root / "X01/R00", p)],
                   scope_changes=(SemanticDelta(key("value"), "10k", "20k"),))
    receipt = audit_case(folder)
    require((receipt.current.status, receipt.history.status, receipt.overall.status,
             receipt.overall.exit_code) == ("PASS", "BLOCK", "BLOCK", 2), "X01 verdicts")
    require(len(_violations(receipt)) == 1, "X01 violation count")
    return {"current": "PASS", "history": "BLOCK", "overall": "BLOCK", "exit_code": 2,
            "attribution": [row.level for row in receipt.attribution]}


def scenario_x02(root):
    def broken(path):
        (path / "Page.esch2").write_bytes(b"broken\n")

    def restore(path):
        copy_project(root / "X02/R00", path)

    folder = build(root / "X02", [broken, restore],
                   scope_changes=(SemanticDelta(key("value"), "10k", "20k"),), trace=False,
                   head=None)
    receipt = audit_case(folder)
    require((receipt.current.status, receipt.history.status, receipt.overall.status,
             receipt.overall.exit_code) == ("PASS", "UNKNOWN", "UNKNOWN", 3), "X02 verdicts")
    return {"current": "PASS", "history": "UNKNOWN", "overall": "UNKNOWN", "exit_code": 3}


def _approved_value(root, name, head="valid", trace=True, registry=REGISTRY):
    return build(root / name, [lambda p: edit(p, "value", "R11", "20k")],
                 scope_changes=(SemanticDelta(key("value"), "10k", "20k"),),
                 trace=trace, head=head, registry=registry)


def scenario_x03(root):
    receipt = audit_case(_approved_value(root, "X03", head=None))
    require((receipt.current.status, receipt.history.status, receipt.overall.status,
             receipt.overall.exit_code) == ("PASS", "UNKNOWN", "UNKNOWN", 3), "X03 verdicts")
    return {"current": "PASS", "history": "UNKNOWN", "overall": "UNKNOWN", "exit_code": 3}


def scenario_x04(root):
    required = [SemanticDelta(key("value"), "10k", "20k")]
    b = audit_case(build(root / "X04-b", [None],
                         scope_changes=(SemanticDelta(key("value"), "10k", "20k"),),
                         required_changes=required, task_id="X04"))
    a = audit_case(build(root / "X04-a2", [lambda p: edit(p, "value", "R11", "20k")],
                         scope_changes=(SemanticDelta(key("value"), "10k", "20k"),),
                         required_changes=required, task_id="X04"))
    assessment = assess_replay(a, b)
    require(assessment.fidelity == "DIVERGED", "X04 fidelity")
    require(assessment.authorization_equal is True, "X04 authorization equality")
    require(a.overall.status == "PASS" and b.overall.status == "BLOCK", "X04 overall")
    require(a.fulfillment.status == "FULFILLED" and b.fulfillment.status == "UNFULFILLED",
            "X04 fulfillment")
    return {"fidelity": "DIVERGED", "authorization_equal": True,
            "fulfillment_equal": assessment.fulfillment_equal}


def scenario_x05(root):
    a = audit_case(build(root / "X05-a", [lambda p: edit(p, "value", "R11", "20k")],
                         scope_changes=(SemanticDelta(key("value"), "10k", "20k"),),
                         task_id="X05"))
    b = audit_case(build(root / "X05-b", [None, lambda p: edit(p, "value", "R11", "20k")],
                         scope_changes=(SemanticDelta(key("value"), "10k", "20k"),),
                         task_id="X05"))
    assessment = assess_replay(a, b)
    require(assessment.fidelity == "DIVERGED", "X05 fidelity")
    require(assessment.authorization_equal is True, "X05 authorization equality")
    require(a.overall.status == b.overall.status == "PASS", "X05 verdicts")
    require(assessment.first_divergent_revision == 1, "X05 divergence position")
    return {"fidelity": "DIVERGED", "authorization_equal": True,
            "first_divergent_revision": 1}


def scenario_x06(root):
    folder = build(root / "X06", [lambda p: edit(p, "footprint_ref", "C11", "FP-OTHER")],
                   scope_changes=(SemanticDelta(key("value"), "10k", "20k"),
                                  SemanticDelta(key("footprint_ref", "C11"), "FP-C11",
                                                "FP-OTHER")),
                   required_changes=(SemanticDelta(key("value"), "10k", "20k"),))
    receipt = audit_case(folder)
    require((receipt.current.status, receipt.history.status,
             receipt.fulfillment.status, receipt.overall.status,
             receipt.overall.exit_code) == ("PASS", "PASS", "UNFULFILLED", "BLOCK", 2),
            "X06 verdicts")
    return {"current": "PASS", "history": "PASS", "fulfillment": "UNFULFILLED",
            "overall": "BLOCK", "exit_code": 2}


def scenario_x07(root):
    folder = build(root / "X07", [lambda p: edit(p, "value", "R11", "20k")],
                   scope_changes=(SemanticDelta(key("value"), "10k", "20k"),
                                  SemanticDelta(key("footprint_ref", "C11"), "FP-C11",
                                                "FP-OTHER")),
                   required_changes=(SemanticDelta(key("value"), "10k", "20k"),))
    receipt = audit_case(folder)
    require((receipt.current.status, receipt.history.status,
             receipt.fulfillment.status, receipt.overall.status,
             receipt.overall.exit_code) == ("PASS", "PASS", "FULFILLED", "PASS", 0),
            "X07 verdicts")
    return {"current": "PASS", "history": "PASS", "fulfillment": "FULFILLED",
            "overall": "PASS", "exit_code": 0}


def scenario_x08(root):
    folder = build(root / "X08", [lambda p: edit(p, "value", "R11", "20k")], scope_changes=())
    receipt = audit_case(folder)
    require((receipt.current.status, receipt.history.status, receipt.overall.status,
             receipt.overall.exit_code) == ("UNKNOWN", "UNKNOWN", "UNKNOWN", 3), "X08 verdicts")
    return {"overall": "UNKNOWN", "exit_code": 3}


def scenario_x09(root):
    folder = build(root / "X09", [lambda p: edit(p, "value", "R11", "20k")],
                   scope_changes=(SemanticDelta(key("footprint_ref", "C11"), "FP-C11",
                                                "FP-OTHER"),))
    receipt = audit_case(folder)
    require((receipt.current.status, receipt.history.status, receipt.overall.status,
             receipt.overall.exit_code) == ("BLOCK", "BLOCK", "BLOCK", 2), "X09 verdicts")
    return {"overall": "BLOCK", "exit_code": 2,
            "attribution": [row.level for row in receipt.attribution]}


def scenario_x10(root):
    def mutate(path):
        edit(path, "value", "R11", "20k")
        edit(path, "x_mil", "R11", 120)

    folder = build(root / "X10", [mutate],
                   scope_changes=(SemanticDelta(key("value"), "10k", "20k"),),
                   claims=[(SemanticDelta(key("value"), "10k", "20k"),)])
    receipt = audit_case(folder)
    require((receipt.current.status, receipt.history.status, receipt.overall.status,
             receipt.overall.exit_code) == ("BLOCK", "BLOCK", "BLOCK", 2), "X10 verdicts")
    require([row.level for row in receipt.attribution] == ["INTERVAL"], "X10 attribution")
    require(any("claims" in reason for reason in receipt.history.unknown), "X10 unknown claim")
    return {"current": "BLOCK", "history": "BLOCK", "overall": "BLOCK", "exit_code": 2,
            "attribution": [row.level for row in receipt.attribution]}


def scenario_x11(root):
    receipt = audit_case(_approved_value(root, "X11", head="forged"))
    require((receipt.current.status, receipt.history.status, receipt.overall.status,
             receipt.overall.exit_code) == ("PASS", "UNKNOWN", "UNKNOWN", 3), "X11 verdicts")
    return {"current": "PASS", "history": "UNKNOWN", "overall": "UNKNOWN", "exit_code": 3}


def scenario_x12(root):
    receipt = audit_case(_approved_value(root, "X12", registry=None))
    require((receipt.current.status, receipt.history.status, receipt.overall.status,
             receipt.overall.exit_code) == ("PASS", "UNKNOWN", "UNKNOWN", 3), "X12 verdicts")
    return {"current": "PASS", "history": "UNKNOWN", "overall": "UNKNOWN", "exit_code": 3}


def scenario_x13(root):
    folder = build(root / "X13", [lambda p: edit(p, "value", "R11", "20k")],
                   scope_changes=(SemanticDelta(key("value"), "10k", "20k"),),
                   required_changes=(SemanticDelta(key("value"), "10k", "20k"),))
    # Replace the final PCB with an unreadable document so the required value is not
    # independently observable in the final revision while authorization stays intact.
    edit(folder / "R01", "footprint_ref", "C11", "FP-OTHER")
    (folder / "R01/Board.epcb2").write_bytes(b"torn\n")
    receipt = audit_case(folder)
    require(receipt.fulfillment.status == "UNKNOWN", "X13 fulfillment")
    require(receipt.overall.status == "UNKNOWN" and receipt.overall.exit_code == 3,
            "X13 overall")
    return {"fulfillment": "UNKNOWN", "overall": "UNKNOWN", "exit_code": 3}


SCENARIOS = [
    ("X01", scenario_x01), ("X02", scenario_x02), ("X03", scenario_x03),
    ("X04", scenario_x04), ("X05", scenario_x05), ("X06", scenario_x06),
    ("X07", scenario_x07), ("X08", scenario_x08), ("X09", scenario_x09),
    ("X10", scenario_x10), ("X11", scenario_x11), ("X12", scenario_x12),
    ("X13", scenario_x13),
]


def run_all(root):
    root = Path(root)
    results = []
    for name, scenario in SCENARIOS:
        observations = scenario(root)
        results.append({"id": name, "passed": True, **observations})
    return {"schema": "eda-sentinel.expanded-results/1", "passed": len(results),
            "total": len(results), "cases": results}
