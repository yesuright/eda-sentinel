"""Recompute every P1-R2 regression family and write the review result file."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run_cli(*args, expect=(0,)):
    process = subprocess.run([sys.executable, "-m", "eda_sentinel", *args], cwd=ROOT,
                             capture_output=True, text=True, encoding="utf-8",
                             errors="replace")
    if process.returncode not in expect:
        raise RuntimeError(f"CLI {' '.join(args)} -> {process.returncode}\n{process.stdout}")
    lines = [line for line in process.stdout.splitlines() if line.strip()]
    return json.loads(lines[-1]) if lines else None


def materialize_p1r1(root):
    from tests import regressions
    shutil.rmtree(root, ignore_errors=True)
    registered = regressions.get(regressions.GROUND_TRUTH)
    for case in registered["cases"]:
        regressions.fixture(root / case["id"], case)


def materialize_expanded(root):
    from tests import expanded
    shutil.rmtree(root, ignore_errors=True)
    return expanded.run_all(root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", default=str(ROOT.parent / "evidence"))
    parser.add_argument("--out", default=str(ROOT.parent / "REGRESSION_TEST_RESULTS.json"))
    parser.add_argument("--skip-cross", action="store_true")
    args = parser.parse_args()
    evidence = Path(args.evidence)
    p1r1_root = evidence / "regressions/p1r1"
    expanded_root = evidence / "regressions/expanded"
    os.environ["EDA_SENTINEL_EVIDENCE"] = str(p1r1_root)

    from tests import expanded, findings, regressions
    from tests.cross_project import run_cross

    materialize_p1r1(p1r1_root)
    p1r1 = regressions.run_all(p1r1_root)
    expanded_result = materialize_expanded(expanded_root)
    expanded_result = {"schema": expanded_result["schema"],
                       "passed": expanded_result["passed"],
                       "total": expanded_result["total"],
                       "cases": expanded_result["cases"]}
    cross = None
    if not args.skip_cross:
        cross_root = evidence / "cross"
        if (cross_root / "r1-555/baseline").is_dir():
            cross = run_cross(cross_root)
        else:
            raise RuntimeError("cross-project evidence is missing")
    f04 = findings.f04()
    f05 = findings.f05()

    demo_rows = []
    for folder in sorted(path for path in (ROOT / "demos").iterdir()
                         if (path / "demo.json").is_file()):
        payload = run_cli("demo", "verify", "--demo", str(folder))
        receipt = payload["receipt"]
        demo_rows.append({
            "id": payload["demo"], "folder": folder.name, "matched": payload["matched"],
            "current": receipt["current"]["status"],
            "history": receipt["history"]["status"],
            "overall": receipt["overall"]["status"],
            "exit_code": receipt["overall"]["exit_code"],
            "fulfillment": receipt["fulfillment"]["status"],
            "pin_origin": payload["pin_origin"],
        })

    loader = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    suite = unittest.TextTestRunner(stream=sys.stderr, verbosity=1).run(loader)
    unit = {"tests_run": suite.testsRun, "failures": len(suite.failures),
            "errors": len(suite.errors), "skipped": len(suite.skipped)}

    demos_passed = sum(row["matched"] for row in demo_rows)
    live_demos = [row["id"] for row in demo_rows if row["id"] in ("A", "B")]
    result = {
        "schema": "eda-sentinel.regression-results/3",
        "p1r1": p1r1,
        "expanded": expanded_result,
        "cross_project": cross,
        "findings": {"F04": f04, "F05": f05},
        "demos": {"passed": demos_passed, "total": len(demo_rows), "cases": demo_rows},
        "live": {"editor_api_demos": live_demos,
                 "close_reopen_verified": any(row["id"] == "A" for row in demo_rows),
                 "note": "Demos A and B were captured through the EasyEDA Editor API; "
                         "re-verification is offline."},
        "unit": unit,
        "totals": {
            "p1r1_passed": p1r1["passed"], "p1r1_total": p1r1["total"],
            "expanded_passed": expanded_result["passed"],
            "expanded_total": expanded_result["total"],
            "cross_passed": cross["passed"] if cross else 0,
            "cross_total": cross["total"] if cross else 0,
            "demos_passed": demos_passed, "demos_total": len(demo_rows),
            "unit_passed": unit["tests_run"] - unit["failures"] - unit["errors"],
            "unit_total": unit["tests_run"],
        },
    }
    from eda_sentinel.model import write_json
    write_json(Path(args.out), result)
    ok = (p1r1["passed"] == 29 and expanded_result["passed"] == 13
          and cross is not None and cross["passed"] == 8
          and demos_passed == len(demo_rows) and unit["failures"] == 0
          and unit["errors"] == 0 and f04["passed"] and f05["passed"])
    print(json.dumps({"ok": ok, "totals": result["totals"], "unit": unit}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
