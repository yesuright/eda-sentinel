"""Build the public, synthetic native-format demos into a new directory."""

import argparse
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from run_regressions import run_cli

from eda_sentinel.easyeda import project_snapshot
from eda_sentinel.model import (ApprovedScope, DesignIntent, SemanticDelta, TaskRequirements,
                                digest, read_json, write_json)
from tests.fixtures import edit, key, seed

PIN_ORIGIN = "fixture-simulated-owner"
VALUE = SemanticDelta(key("value"), "10k", "12k")
MOVE = SemanticDelta(key("x_mil"), "250", "280")
FOOTPRINT = SemanticDelta(key("footprint_ref", "C11"), "FP-C11", "FP-OTHER")
CASES = {
    "A": ("approved-modification", "Approved change with complete evidence", None, True),
    "B": ("unauthorized-side-effect", "Unauthorized placement change", MOVE, True),
    "C": ("incomplete-evidence", "Missing operation evidence", None, False),
    "C2": ("unauthorized-despite-gap", "Unauthorized footprint change with missing trace",
           FOOTPRINT, False),
}


def build_demo(root, base, demo_id, name, title, extra, recorded):
    folder = root / f"{demo_id}-{name}"
    task = folder / "task"
    run_cli("task", "create", "--project", str(base), "--task-id", f"DEMO-{demo_id}",
            "--objective", title, "--executor", "fixture-executor", "--out", str(task),
            "--project-id", "FIXTURE")
    intent_file = task / "intent.json"
    run_cli("intent", "create", "--task", str(task), "--file", str(intent_file))
    intent = DesignIntent(**read_json(intent_file.read_bytes()))
    baseline = project_snapshot(task / "baseline", intent.project_id)
    scope = ApprovedScope(digest(asdict(intent)), baseline.snapshot_hash, "fixture-owner", (VALUE,))
    requirements = TaskRequirements(scope.intent_hash, scope.baseline_hash, digest(asdict(scope)),
                                   scope.approver, (VALUE,))
    proposal, required = folder / "proposal-scope.json", folder / "requirements.json"
    write_json(proposal, asdict(scope))
    write_json(required, asdict(requirements))
    scope_hash, requirements_hash = digest(asdict(scope)), digest(asdict(requirements))
    run_cli("scope", "import", "--task", str(task), "--file", str(proposal),
            "--expect-sha256", scope_hash, "--requirements", str(required),
            "--requirements-sha256", requirements_hash, "--pin-origin", PIN_ORIGIN)
    run_cli("run", "start", "--task", str(task), "--run-id", "run-01")
    run = task / "runs/run-01"
    native = run / "native"
    edit(native, "value", "R11", "12k")
    if extra:
        _, ref, field = read_json(extra.key)
        edit(native, field, ref, int(extra.after) if field == "x_mil" else extra.after)
    run_cli("run", "snapshot", "--run", str(run))
    head = None
    registry = "owner-pins/registry.json" if recorded else None
    if recorded:
        observation, claims = run / "observation.json", run / "claims.json"
        write_json(observation, {"source": "synthetic-fixture", "changed": "R11"})
        write_json(claims, [asdict(VALUE)])
        head = run_cli("run", "record", "--run", str(run), "--action", "fixture-edit",
                       "--observation", str(observation), "--claims", str(claims))["entry_hash"]
        write_json(folder / registry, [])
    write_json(folder / "owner-pins/pins.json", {
        "schema": "eda-sentinel.owner-pins/1", "pin_origin": PIN_ORIGIN,
        "scope_sha256": scope_hash, "requirements_sha256": requirements_hash,
        "trace_head": head, "operation_registry": registry,
    })
    verify = ["verify", "--task", str(task), "--run", str(run), "--scope-sha256", scope_hash,
              "--requirements-sha256", requirements_hash]
    if recorded:
        verify.extend(["--operation-registry", str(folder / registry), "--trace-head", head])
    exit_code = {"A": 0, "B": 2, "C": 3, "C2": 2}[demo_id]
    result = run_cli(*verify, expect=(exit_code,))
    run_cli("receipt", "save", *verify[1:],
            "--receipt-out", str(run / "receipts/run-01.receipt.json"), expect=(exit_code,))
    expected = {key: result[key] for key in ("current", "history", "fulfillment", "violations",
                                             "attribution", "localization")}
    expected["overall"] = result["overall"]["status"]
    expected["exit_code"] = result["overall"]["exit_code"]
    spec = {
        "schema": "eda-sentinel.demo/1", "id": demo_id, "title": title, "task": "task",
        "run": run.relative_to(folder).as_posix(), "pins": "owner-pins/pins.json",
        "expected": expected, "source": "synthetic-native-format-fixture",
    }
    if demo_id == "A":
        snapshot = project_snapshot(run / "revisions/R01", intent.project_id)
        evidence = run / "reopen.json"
        write_json(evidence, {
            "schema": "eda-sentinel.reopen-evidence/1", "source": "offline-native-readback",
            "semantic_hash": snapshot.semantic_hash,
            "readback": {"value": snapshot.observed[key("value")],
                         "x": snapshot.observed[key("x_mil")]},
        })
        spec["reopen_evidence"] = evidence.relative_to(folder).as_posix()
        expected["reopen"] = [["value", "R11", "12k"], ["x_mil", "R11", "250"]]
    write_json(folder / "demo.json", spec)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    out = parser.parse_args().out.resolve()
    out.mkdir(parents=True)
    with TemporaryDirectory() as temporary:
        base = Path(temporary)
        seed(base)
        edit(base, "x_mil", "R11", 250)
        for demo_id, case in CASES.items():
            build_demo(out, base, demo_id, *case)


if __name__ == "__main__":
    main()
