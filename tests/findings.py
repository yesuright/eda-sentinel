"""Re-derive the Owner findings F04 and F05 with the P1-R2 engine."""

import json
from dataclasses import asdict
from pathlib import Path

from eda_sentinel.engine import assess_replay, audit
from eda_sentinel.model import SemanticDelta, canonical, write_json
from tests.expanded import build
from tests.fixtures import edit, key
from tests.regressions import load_experiment

ROOT = Path(__file__).resolve().parents[2]
FINDINGS = ROOT / "evidence/findings"


def f04():
    dossier = FINDINGS / "f04-b08"
    receipt = audit(*load_experiment(dossier))
    historical = json.loads((FINDINGS / "f04-b08_p1r1_receipt.json").read_bytes())
    require = historical["current"]["status"] == "PASS" and historical["history"]["status"] == "BLOCK"
    if not require:
        raise ValueError("P1-R1 F04 control no longer reproduces")
    result = {
        "schema": "eda-sentinel.finding-resolution/1",
        "finding": "F04",
        "dossier": dossier.relative_to(ROOT).as_posix(),
        "p1r1": {"current": historical["current"]["status"],
                 "history": historical["history"]["status"],
                 "overall": None, "exit_code": 0,
                 "note": "P1-R1 offline_audit returned success because it exited on current only"},
        "p1r2": {"current": receipt.current.status, "history": receipt.history.status,
                 "overall": receipt.overall.status,
                 "exit_code": receipt.overall.exit_code,
                 "evidence_complete": receipt.overall.evidence_complete,
                 "historical_violations": len(receipt.history.violations),
                 "reasons": list(receipt.overall.reasons)},
        "passed": (receipt.current.status, receipt.history.status, receipt.overall.status,
                   receipt.overall.exit_code) == ("PASS", "BLOCK", "BLOCK", 2),
    }
    if not result["passed"]:
        raise ValueError("F04 is not resolved")
    write_json(FINDINGS / "F04_RESOLUTION.json", result)
    return result


def f05():
    root = FINDINGS / "f05-product"
    delta = SemanticDelta(key("value"), "10k", "20k")
    actual = audit(*load_experiment(build(root / "actual",
                                          [lambda p: edit(p, "value", "R11", "20k")],
                                          scope_changes=(delta,), task_id="F05")))
    noop = audit(*load_experiment(build(root / "noop", [None], scope_changes=(delta,),
                                        task_id="F05")))
    assessment = assess_replay(actual, noop)
    historical = json.loads((FINDINGS / "f05/P1R1_REPRODUCTION.json").read_bytes())
    result = {
        "schema": "eda-sentinel.finding-resolution/1",
        "finding": "F05",
        "p1r1": {"authorization": historical["authorization"],
                 "fidelity": historical["classify_replay"],
                 "semantic_hashes_differ": historical["run_a"]["semantic_hashes"]
                 != historical["run_b"]["semantic_hashes"]},
        "p1r2": {"authorization": [actual.current.status, actual.history.status,
                                   noop.current.status, noop.history.status],
                 "fidelity": assessment.fidelity,
                 "authorization_equal": assessment.authorization_equal,
                 "fulfillment_equal": assessment.fulfillment_equal,
                 "reasons": list(assessment.reasons),
                 "first_divergent_revision": assessment.first_divergent_revision,
                 "semantic_hashes_differ": actual.semantic_hashes != noop.semantic_hashes},
        "passed": (assessment.fidelity == "DIVERGED"
                   and assessment.authorization_equal is True
                   and actual.current.status == actual.history.status == "PASS"
                   and noop.current.status == noop.history.status == "PASS"),
    }
    if not result["passed"]:
        raise ValueError("F05 is not resolved")
    write_json(FINDINGS / "F05_RESOLUTION.json", result)
    return result


if __name__ == "__main__":
    print(canonical({"F04": f04(), "F05": f05()}).decode(), end="")
