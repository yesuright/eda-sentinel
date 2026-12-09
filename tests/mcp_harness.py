"""Offline harness for MCP protocol and end-to-end tests.

The harness plays the Owner for approval: it builds the scope and requirements,
computes the external digests, imports them through the CLI (never through MCP),
and writes an owner pin set outside the task directory.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eda_sentinel.easyeda import project_snapshot  # noqa: E402
from eda_sentinel.mcp_common import PIN_SCHEMA  # noqa: E402
from eda_sentinel.model import (ApprovedScope, SemanticDelta, TaskRequirements,  # noqa: E402
                                digest, identity, write_json)
from eda_sentinel.storage import (aggregate_registry, load_intent, load_task,  # noqa: E402
                                  load_trace)

FIXTURE = ROOT / "demos" / "A-approved-modification" / "task" / "baseline"
SCH_DOC = "sch/FIXTURE-SCH_PAGE"
PCB_DOC = "pcb/FIXTURE-PCB"


def run_cli(*args, expect=(0,)):
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["PYTHONIOENCODING"] = "utf-8"
    process = subprocess.run([sys.executable, "-B", "-m", "eda_sentinel", *args],
                             cwd=ROOT, env=environment, capture_output=True, text=True,
                             encoding="utf-8", errors="replace")
    lines = [line for line in process.stdout.splitlines() if line.strip()]
    payload = None
    if lines:
        try:
            payload = json.loads(lines[-1])
        except ValueError:
            payload = None
    if process.returncode not in expect:
        raise RuntimeError(f"CLI {' '.join(args)} -> {process.returncode}\n"
                           f"stdout={process.stdout}\nstderr={process.stderr}")
    return process.returncode, payload


def sch_change(designator, field, before, after):
    return SemanticDelta(identity(SCH_DOC, designator, field), before, after)


def pcb_change(designator, field, before, after):
    return SemanticDelta(identity(PCB_DOC, designator, field), before, after)


def pad_change(designator, pad, before, after):
    return SemanticDelta(identity(PCB_DOC, identity("pad", designator, pad), "pad_net"),
                         before, after)


class Workspace:
    def __init__(self, prefix="eda-sentinel-mcp-"):
        self.base = Path(tempfile.mkdtemp(prefix=prefix))
        self.root = self.base
        self.project = self.root / "project"
        shutil.copytree(FIXTURE, self.project)
        self.pins = self.root / "owner-pins"
        self.pins.mkdir()
        self.owner = self.root / "owner"
        self.owner.mkdir()
        self.trace_dir = self.root / "trace"
        self.clients = []

    def client(self, **kwargs):
        from tests.mcp_client import McpClient
        client = McpClient(self.root, pins_dir=self.pins, trace_dir=self.trace_dir,
                           **kwargs).start()
        self.clients.append(client)
        return client

    def cleanup(self):
        for client in self.clients:
            try:
                client.close()
            except OSError:
                pass
        shutil.rmtree(self.base, ignore_errors=True)

    def task(self, name):
        return self.root / name

    def run_dir(self, task_dir, run_id="run-01"):
        return task_dir / "runs" / run_id

    def create_task(self, client, name="task-a", task_id="P2-R1-A",
                    objective="Change R11 Value from 10k to 20k", executor="agent-harness"):
        payload = client.tool_data("task_create", {
            "project": "project", "task_dir": name, "task_id": task_id,
            "objective": objective, "executor": executor})
        if not payload.get("ok"):
            raise AssertionError(f"task_create failed: {payload}")
        return self.task(name)

    def start_run(self, client, task_dir, run_id="run-01", executor=None):
        arguments = {"task": task_dir.relative_to(self.root).as_posix(),
                     "run_id": run_id}
        if executor is not None:
            arguments["executor"] = executor
        payload = client.tool_data("run_start", arguments)
        if not payload.get("ok"):
            raise AssertionError(f"run_start failed: {payload}")
        return payload

    def apply(self, client, task_dir, operation, designator, run_id="run-01", **values):
        arguments = {"task": task_dir.relative_to(self.root).as_posix(),
                     "run_id": run_id, "operation": operation,
                     "designator": designator}
        arguments.update(values)
        return client.tool_data("apply_native_operation", arguments)

    def approve(self, task_dir, scope_changes, required_changes, pin_name="p2r1",
                run_id="run-01"):
        task = load_task(task_dir)
        intent = load_intent(task_dir)
        baseline = project_snapshot(task_dir / task["baseline"], task["project_id"])
        intent_hash = digest(asdict(intent))
        scope = ApprovedScope(intent_hash, baseline.snapshot_hash, "owner-harness",
                              tuple(scope_changes))
        scope_hash = digest(asdict(scope))
        scope_path = self.owner / f"scope-{pin_name}.json"
        write_json(scope_path, asdict(scope))
        requirements = TaskRequirements(intent_hash, baseline.snapshot_hash, scope_hash,
                                        "owner-harness", tuple(required_changes))
        requirements_hash = digest(asdict(requirements))
        requirements_path = self.owner / f"requirements-{pin_name}.json"
        write_json(requirements_path, asdict(requirements))
        run_cli("scope", "import", "--task", str(task_dir), "--file", str(scope_path),
                "--expect-sha256", scope_hash, "--requirements", str(requirements_path),
                "--requirements-sha256", requirements_hash, "--pin-origin", "owner-harness")
        run_dir = self.run_dir(task_dir, run_id)
        operations = load_trace(run_dir)
        trace_head = operations[-1].entry_hash if operations else None
        registry = aggregate_registry([run_dir], exclude_run=run_id)
        write_json(self.pins / "registry.json", registry)
        pins = {"schema": PIN_SCHEMA, "pin_origin": "owner-harness",
                "scope_sha256": scope_hash, "requirements_sha256": requirements_hash,
                "trace_head": trace_head, "operation_registry": "registry.json"}
        pin_path = self.pins / f"{pin_name}.json"
        write_json(pin_path, pins)
        return {"pin_set": pin_name, "pin_path": pin_path, "scope_sha256": scope_hash,
                "requirements_sha256": requirements_hash, "trace_head": trace_head,
                "scope_path": scope_path, "requirements_path": requirements_path}

    def snapshot(self, task_dir):
        task = load_task(task_dir)
        return project_snapshot(task_dir / task["baseline"], task["project_id"])

    def delete_observation(self, task_dir, sequence, run_id="run-01"):
        path = self.run_dir(task_dir, run_id) / "observations" / f"{sequence:02d}.json"
        path.unlink()
        return path
