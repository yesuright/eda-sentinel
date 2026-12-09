"""Build ten offline review demos from native evidence.

The four public demos are read directly.  Additional review states are built
from the same synthetic native fixtures in a scratch directory.  The tool
never modifies the packaged demos.
"""

import argparse
import html
import json
import shutil
import subprocess
import sys
import webbrowser
from dataclasses import asdict
from pathlib import Path

from eda_sentinel.easyeda import project_snapshot
from eda_sentinel.model import (ApprovedScope, DesignIntent, SemanticDelta, TaskRequirements,
                                digest, read_json, write_json)
from eda_sentinel.review import build_review, render_html
from eda_sentinel.review.contract import SCHEMA_PATH
from tests.fixtures import edit, key, seed

ROOT = Path(__file__).resolve().parents[1]
PIN_ORIGIN = "fixture-simulated-owner"
SPECIAL_VALUE = '"><script>alert("x")</script> & \u2028 quote\'s'
SPECIAL_OBJECTIVE = ('<img src=x onerror="alert(1)"> 特殊字符 <b>review</b> & "quoted" '
                     "{{TITLE}} {{CSS}} {{DATA}} {{JS}} \u2028 \u2029")

BASE_DEMOS = [
    ("A", "A-approved-modification", "Approved change with complete evidence"),
    ("B", "B-unauthorized-side-effect", "Unauthorized placement change"),
    ("C", "C-incomplete-evidence", "Missing operation evidence"),
    ("C2", "C2-unauthorized-despite-gap", "Unauthorized footprint change with missing trace"),
]

SCENARIOS = [
    ("D-no-trusted-pins", "No trusted owner pins",
     "The local approval files exist, but no external owner pins are supplied. "
     "Scope trust and receipt verification fail closed."),
    ("E-receipt-mismatch", "Stored receipt mismatch",
     "The stored receipt is altered in a copied fixture. Recomputation from the "
     "same revisions and pins no longer matches it."),
    ("F-working-project-drift", "Working project drift",
     "The native working project is changed after the final recorded revision. "
     "The historical receipt remains unchanged; the working verdict blocks."),
    ("G-partial-observation", "Incomplete operation evidence",
     "The operation record remains, but its observation file is missing. Trace "
     "verification and receipt recomputation fail closed."),
    ("H-special-characters", "Special characters in project fields",
     "The objective, designator and value contain HTML, quotes and a line "
     "separator. All values are rendered as text, never as markup."),
    ("I-receipt-missing", "Stored receipt missing",
     "The historical evidence still recomputes, but no stored receipt exists. "
     "The report marks the receipt as missing instead of inventing one."),
]

ZH_TITLES = {
    "A": "获批变更，证据完整",
    "B": "越权的 PCB 位置变更",
    "C": "缺少操作证据",
    "C2": "缺少轨迹时仍可确认越权封装变更",
    "D-no-trusted-pins": "未提供可信信任锚点",
    "E-receipt-mismatch": "已存回执不匹配",
    "F-working-project-drift": "工作工程漂移",
    "G-partial-observation": "操作证据不完整",
    "H-special-characters": "工程字段包含特殊字符",
    "I-receipt-missing": "缺少已存回执",
}


def run_cli(*args, expect=(0,)):
    command = [sys.executable, "-m", "eda_sentinel", *map(str, args)]
    process = subprocess.run(command, cwd=ROOT, capture_output=True, text=True,
                             encoding="utf-8", errors="replace")
    lines = [line for line in process.stdout.splitlines() if line.strip()]
    payload = json.loads(lines[-1]) if lines else None
    if process.returncode not in expect:
        raise RuntimeError(f"command failed ({process.returncode}): {' '.join(map(str, args))}\n"
                           f"{process.stdout}\n{process.stderr}")
    return payload


def fresh_copy(work: Path, name: str) -> Path:
    target = work / "scenarios" / name
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(ROOT / "demos/A-approved-modification", target)
    return target


def build_special(work: Path):
    root = work / "scenarios/H-special-characters"
    if root.exists():
        shutil.rmtree(root)
    source = root / "source"
    source.mkdir(parents=True)
    seed(source, components=(("<R11>", "10k"), ("C11", "100nF")))
    task = root / "task"
    run_cli("task", "create", "--project", source, "--task-id", "DEMO-H",
            "--objective", SPECIAL_OBJECTIVE, "--executor", "fixture-executor",
            "--out", task, "--project-id", "FIXTURE")
    intent_path = task / "intent.json"
    run_cli("intent", "create", "--task", task, "--file", intent_path)
    intent = DesignIntent(**read_json(intent_path.read_bytes()))
    baseline = project_snapshot(task / "baseline", intent.project_id)
    value = SemanticDelta(key("value", "<R11>"), "10k", SPECIAL_VALUE)
    scope = ApprovedScope(digest(asdict(intent)), baseline.snapshot_hash, "fixture-owner",
                          (value,))
    requirements = TaskRequirements(scope.intent_hash, scope.baseline_hash,
                                    digest(asdict(scope)), scope.approver, (value,))
    scope_path = root / "proposal-scope.json"
    requirements_path = root / "requirements.json"
    write_json(scope_path, asdict(scope))
    write_json(requirements_path, asdict(requirements))
    scope_hash, requirements_hash = digest(asdict(scope)), digest(asdict(requirements))
    run_cli("scope", "import", "--task", task, "--file", scope_path,
            "--expect-sha256", scope_hash, "--requirements", requirements_path,
            "--requirements-sha256", requirements_hash, "--pin-origin", PIN_ORIGIN)
    run_cli("run", "start", "--task", task, "--run-id", "run-01")
    run = task / "runs/run-01"
    edit(run / "native", "value", "<R11>", SPECIAL_VALUE)
    run_cli("run", "snapshot", "--run", run)
    observation, claims = run / "observation.json", run / "claims.json"
    write_json(observation, {"source": "synthetic-fixture", "changed": "<R11>"})
    write_json(claims, [asdict(value)])
    head = run_cli("run", "record", "--run", run, "--action", "fixture-edit",
                   "--observation", observation, "--claims", claims)["entry_hash"]
    pins_dir = root / "owner-pins"
    registry = pins_dir / "registry.json"
    write_json(registry, [])
    pins_path = pins_dir / "pins.json"
    write_json(pins_path, {
        "schema": "eda-sentinel.owner-pins/1", "pin_origin": PIN_ORIGIN,
        "scope_sha256": scope_hash, "requirements_sha256": requirements_hash,
        "trace_head": head, "operation_registry": "owner-pins/registry.json",
    })
    verify = ["verify", "--task", task, "--run", run,
              "--scope-sha256", scope_hash, "--requirements-sha256", requirements_hash,
              "--operation-registry", registry, "--trace-head", head]
    run_cli(*verify, expect=(0,))
    run_cli("receipt", "save", *verify[1:],
            "--receipt-out", run / "receipts/run-01.receipt.json", expect=(0,))
    return root, pins_path


def prepare_scenarios(work: Path):
    for name in ("D-no-trusted-pins", "E-receipt-mismatch", "F-working-project-drift",
                 "G-partial-observation", "I-receipt-missing"):
        fresh_copy(work, name)
    receipt = work / "scenarios/E-receipt-mismatch/task/runs/run-01/receipts/run-01.receipt.json"
    document = read_json(receipt.read_bytes())
    document["intent_hash"] = "0" * 64
    write_json(receipt, document)
    edit(work / "scenarios/F-working-project-drift/task/runs/run-01/native",
         "x_mil", "R11", 999)
    (work / "scenarios/G-partial-observation/task/runs/run-01/observations/00.json").unlink()
    (work / "scenarios/I-receipt-missing/task/runs/run-01/receipts/run-01.receipt.json").unlink()
    build_special(work)


def scenario_inputs(work: Path):
    scenarios = work / "scenarios"
    return {
        "D-no-trusted-pins": dict(task_dir=scenarios / "D-no-trusted-pins/task"),
        "E-receipt-mismatch": dict(
            task_dir=scenarios / "E-receipt-mismatch/task",
            owner_pins=scenarios / "E-receipt-mismatch/owner-pins/pins.json"),
        "F-working-project-drift": dict(
            task_dir=scenarios / "F-working-project-drift/task",
            owner_pins=scenarios / "F-working-project-drift/owner-pins/pins.json"),
        "G-partial-observation": dict(
            task_dir=scenarios / "G-partial-observation/task",
            owner_pins=scenarios / "G-partial-observation/owner-pins/pins.json"),
        "H-special-characters": dict(
            task_dir=scenarios / "H-special-characters/task",
            owner_pins=scenarios / "H-special-characters/owner-pins/pins.json"),
        "I-receipt-missing": dict(
            task_dir=scenarios / "I-receipt-missing/task",
            owner_pins=scenarios / "I-receipt-missing/owner-pins/pins.json"),
    }


def write_outputs(out: Path, identifier: str, document: dict):
    data_dir, preview_dir = out / "DEMO_DATA", out / "PREVIEW"
    data_dir.mkdir(parents=True, exist_ok=True)
    preview_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / f"{identifier}.review.json").write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8", newline="\n")
    (preview_dir / f"{identifier}.html").write_text(
        render_html(document), encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path,
                        help="scratch directory for additional scenarios")
    parser.add_argument("--out", required=True, type=Path,
                        help="output directory for DEMO_DATA and PREVIEW")
    parser.add_argument("--open", action="store_true",
                        help="open the offline demo index after building")
    args = parser.parse_args()
    work, out = args.work.resolve(), args.out.resolve()
    work.mkdir(parents=True, exist_ok=True)
    prepare_scenarios(work)

    index = []
    for identifier, folder, title in BASE_DEMOS:
        demo = ROOT / "demos" / folder
        document = build_review(demo / "task", owner_pins=demo / "owner-pins/pins.json",
                                base_dir=ROOT)
        write_outputs(out, identifier, document)
        index.append({"id": identifier, "title": title, "source": document["source"]["task_path"],
                      "review": f"DEMO_DATA/{identifier}.review.json",
                      "preview": f"PREVIEW/{identifier}.html", "document": document})

    for identifier, title, description in SCENARIOS:
        document = build_review(**scenario_inputs(work)[identifier], base_dir=work)
        write_outputs(out, identifier, document)
        index.append({"id": identifier, "title": title, "description": description,
                      "source": document["source"]["task_path"],
                      "review": f"DEMO_DATA/{identifier}.review.json",
                      "preview": f"PREVIEW/{identifier}.html", "document": document})

    summary = []
    for entry in index:
        document = entry.pop("document")
        summary.append({
            "id": entry["id"], "title": entry["title"],
            "description": entry.get("description"),
            "source": entry["source"], "review": entry["review"], "preview": entry["preview"],
            "overall": document["overview"]["overall"]["status"],
            "current": document["overview"]["current"]["status"],
            "history": document["overview"]["history"]["status"],
            "fulfillment": document["overview"]["task_fulfillment"]["status"],
            "scope_trust": document["overview"]["scope_trust"]["state"],
            "trace_trust": document["overview"]["trace_trust"]["state"],
            "receipt_verification": document["receipt"]["verification"],
            "working_project": document["overview"]["working_project"]["status"],
            "evidence_gaps": [gap["code"] for gap in document["overview"]["evidence_gaps"]],
        })
    (out / "DEMO_DATA" / "index.json").write_text(
        json.dumps({"schema": "eda-sentinel.review-demos/1", "demos": summary},
                   ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8", newline="\n")
    shutil.copyfile(SCHEMA_PATH, out / "REVIEW_SCHEMA.json")

    links = "\n".join(
        f'<li><a href="{html.escape(item["preview"].split("/", 1)[1])}" '
        f'data-en="{html.escape(item["title"])}" data-zh="{html.escape(ZH_TITLES[item["id"]])}" '
        f'data-id="{html.escape(item["id"])}">'
        f'{html.escape(item["id"])} · {html.escape(item["title"])}</a>'
        f' <span class="status">{html.escape(item["overall"])}</span></li>'
        for item in summary)
    (out / "PREVIEW" / "index.html").write_text(f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>EDA Sentinel · Offline Review Demos</title>
<style>
body {{ font: 15px/1.5 system-ui, sans-serif; max-width: 54rem; margin: 2rem auto; padding: 0 1rem; }}
li {{ margin: 0.35rem 0; }}
.status {{ margin-left: 0.5rem; font-family: monospace; }}
</style>
</head>
<body>
<h1 id="demo-title">EDA Sentinel · Offline Review Demos</h1>
<label id="language-label" for="language-select">Language</label>
<select id="language-select">
  <option value="en" lang="en">English</option>
  <option value="zh-CN" lang="zh-CN">简体中文</option>
</select>
<p id="demo-explainer">Each HTML file opens directly from disk. These scenarios use synthetic native evidence and simulated Owner pins.</p>
<ul>
{links}
</ul>
<script>
(() => {{
  const select = document.getElementById("language-select");
  const explicit = new URLSearchParams(location.search).get("lang");
  const preferred = (navigator.languages || [navigator.language]).find(tag => /^(zh|en)(-|$)/i.test(tag));
  select.value = ["en", "zh-CN"].includes(explicit) ? explicit : (/^zh(-|$)/i.test(preferred || "") ? "zh-CN" : "en");
  function render() {{
    const chinese = select.value === "zh-CN";
    const title = chinese ? "EDA Sentinel · 离线复核演示" : "EDA Sentinel · Offline Review Demos";
    document.documentElement.lang = select.value;
    document.title = document.getElementById("demo-title").textContent = title;
    document.getElementById("language-label").textContent = chinese ? "语言" : "Language";
    document.getElementById("demo-explainer").textContent = chinese
      ? "各 HTML 文件可直接从磁盘打开。演示使用自建原生证据和模拟所有者信任锚点。"
      : "Each HTML file opens directly from disk. These scenarios use synthetic native evidence and simulated Owner pins.";
    for (const link of document.querySelectorAll("a[data-id]")) {{
      link.textContent = link.dataset.id + " · " + (chinese ? link.dataset.zh : link.dataset.en);
      link.href = link.dataset.id + ".html?lang=" + select.value;
    }}
  }}
  select.addEventListener("change", render);
  render();
}})();
</script>
</body>
</html>
""", encoding="utf-8", newline="\n")
    write_json(out / "BUILD_SUMMARY.json", {"schema": "eda-sentinel.review-demos/1",
                                            "demos": summary})
    print(json.dumps({"ok": True, "out": str(out), "demos": len(summary),
                      "ids": [item["id"] for item in summary]}))
    if args.open and not webbrowser.open((out / "PREVIEW/index.html").as_uri()):
        print(f"Open {out / 'PREVIEW/index.html'} in a browser.", file=sys.stderr)


if __name__ == "__main__":
    main()
