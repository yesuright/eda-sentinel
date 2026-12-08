"""P1-R1's eight cross-project controls, recomputed from native baselines."""

import shutil
import uuid
from dataclasses import asdict
from pathlib import Path

from eda_sentinel.engine import audit, diff, revisions_for
from eda_sentinel.easyeda import project_snapshot
from eda_sentinel.model import (AgentActionTrace, ApprovedScope, DesignIntent, Run,
                                SemanticDelta, digest, identity, read_json, write_json)
from tests.fixtures import copy_project, edit

EXPECT = {
    "schema": "eda-sentinel.cross-project-expectations/1",
    "projects": [
        {"id": "r1-555", "component": "R2", "component_count": 18,
         "approved_value": "UNKNOWN", "gaps": ["C5", "D1", "J1", "J2", "U1"]},
        {"id": "independent-passive-rc", "component": "R11", "component_count": 3,
         "approved_value": "PASS", "gaps": []},
    ],
    "cases": [
        {"id": "approved_value", "field": "value", "after": "12k", "approved": True},
        {"id": "denied_value", "field": "value", "after": "15k", "approved": False},
        {"id": "denied_pad", "field": "pad_net", "after": "EVIDENCE_ONLY_NET", "approved": False},
        {"id": "denied_footprint", "field": "footprint_ref", "after": "EVIDENCE_ONLY_FP",
         "approved": False},
    ],
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def declared_delta(baseline, case, component):
    field = case["field"]
    obj = identity("pad", component, "1") if field == "pad_net" else component
    keys = [key for key in baseline.observed if read_json(key)[1:] == [obj, field]]
    require(len(keys) == 1, f"unobservable cross-project field {field}: {component}")
    return SemanticDelta(keys[0], baseline.observed[keys[0]], case["after"])


def materialize(root, sources):
    root = Path(root)
    if root.exists():
        shutil.rmtree(root)
    for project in EXPECT["projects"]:
        project_id = project["id"]
        source = Path(sources[project_id])
        if not source.is_dir():
            raise ValueError(f"missing external cross-project source: {source}")
        native = root / project_id / "baseline"
        copy_project(source, native)
        baseline = project_snapshot(native, project_id)
        for case in EXPECT["cases"]:
            change = declared_delta(baseline, case, project["component"])
            target = root / project_id / case["id"]
            copy_project(native, target)
            edit(target, case["field"], project["component"], case["after"])
            task = project_id + "/" + case["id"]
            intent = DesignIntent(task, project_id, "Same exact-delta scope control")
            scope = ApprovedScope(digest(asdict(intent)), baseline.snapshot_hash,
                                  "fixture-reviewer", (change,) if case["approved"] else ())
            run = Run(task + "/run", task, "cross-fixture-executor")
            after = project_snapshot(target, project_id)
            revisions = revisions_for(run, [baseline, after])
            observation = {"source": "cross-fixture", "case": task}
            operation = AgentActionTrace(
                str(uuid.uuid5(uuid.NAMESPACE_URL, "eda-sentinel/cross/" + task)),
                run.task_id, run.run_id, run.executor, 0, None,
                revisions[0].revision_id, revisions[1].revision_id,
                baseline.snapshot_hash, after.snapshot_hash, "cross-fixture",
                digest(observation), diff(baseline, after))
            write_json(target / "offline-fixture.json", {
                "expected_delta": asdict(change), "scope_sha256": digest(asdict(scope)),
                "source": "offline mutation of a dedicated baseline copy"})
            write_json(target / "trace.json", [asdict(operation)])
            write_json(target / "pins.json", {"head": operation.entry_hash, "registry": []})


def run_cross(root):
    root = Path(root)
    rows = []
    for project in EXPECT["projects"]:
        project_id, component = project["id"], project["component"]
        folder = root / project_id
        native = folder / "baseline"
        baseline = project_snapshot(native, project_id)
        require(baseline.comparable, f"{project_id}: baseline is not comparable")
        components = {read_json(k)[1] for k in baseline.observed if read_json(k)[2] == "x_mil"}
        sites = [read_json(k)[1] for k in baseline.uncertain_keys
                 if read_json(k)[2] == "footprint_ref"]
        require(len(components) == project["component_count"], "component inventory differs")
        require(sorted(sites) == project["gaps"], "footprint coverage differs")
        results = []
        for case in EXPECT["cases"]:
            change = declared_delta(baseline, case, component)
            target = folder / case["id"]
            task = project_id + "/" + case["id"]
            intent = DesignIntent(task, project_id, "Same exact-delta scope control")
            run = Run(task + "/run", task, "cross-fixture-executor")
            scope = ApprovedScope(digest(asdict(intent)), baseline.snapshot_hash,
                                  "fixture-reviewer", (change,) if case["approved"] else ())
            control = read_json((target / "offline-fixture.json").read_bytes())
            require(control["expected_delta"] == asdict(change), f"{task}: fixture intention mismatch")
            after = project_snapshot(target, project_id)
            observed = diff(baseline, after)
            require(observed == (change,), f"{task}: raw delta is not exact")
            pins = read_json((target / "pins.json").read_bytes())
            operations = []
            for entry in read_json((target / "trace.json").read_bytes()):
                entry["claims"] = tuple(SemanticDelta(**claim) for claim in entry["claims"])
                operations.append(AgentActionTrace(**entry))
            receipt = audit(intent, run, [baseline, after], scope, control["scope_sha256"],
                            operations, pins["head"], pins["registry"])
            expected = project["approved_value"] if case["approved"] else "BLOCK"
            overall_expected = ("BLOCK" if expected == "BLOCK"
                                else "UNKNOWN" if expected == "UNKNOWN" else "PASS")
            passed = (receipt.current.status == expected
                      and receipt.overall.status == overall_expected
                      and receipt.overall.exit_code == {"PASS": 0, "BLOCK": 2,
                                                        "UNKNOWN": 3}[overall_expected])
            results.append({"case": case["id"], "expected": expected, "passed": passed,
                            "actual": receipt.current.status,
                            "overall": receipt.overall.status,
                            "exit_code": receipt.overall.exit_code,
                            "delta": asdict(change), "receipt": asdict(receipt)})
        rows.append({"project": project_id, "component_count": len(components),
                     "footprint_gaps": sorted(sites),
                     "baseline_semantic_hash": baseline.semantic_hash, "results": results})
    return {"schema": "eda-sentinel.cross-project-results/2", "projects": rows,
            "passed": sum(result["passed"] for row in rows for result in row["results"]),
            "total": sum(len(row["results"]) for row in rows)}
