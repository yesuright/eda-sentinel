# Codex Integration (P2-R2)

## Configure the harness

Codex loads project `.codex/config.toml` in a trusted project. For a one-off
test, pass the equivalent configuration as `codex exec -c` arguments. This
keeps the test server settings scoped to the invocation.

```toml
[mcp_servers.eda_sentinel]
command = "C:/path/to/python.exe"
args = ["C:/path/to/eda-sentinel/mcp_server.py",
        "--root", "C:/path/to/fixture-workspace",
        "--owner-pins-dir", "C:/path/to/owner-pins",
        "--trace-dir", "C:/path/to/mcp-trace"]
cwd = "C:/path/to/fixture-workspace"
required = true
```

For unattended, authorized fixture runs the operator can set
`mcp_servers.eda_sentinel.tools.<name>.approval_mode = "approve"` for each
intended write tool. The tested tools were `task_create`, `run_start`,
`apply_native_operation` and `receipt_save`. Keep the owner pin directory
outside the model's workspace. In an interactive Codex app or CLI session,
use the approvals shown by that surface.

[Official Codex MCP configuration](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)

## P2-R1 fixture and acceptance

| Field | Value |
|---|---|
| Project source | `demos/A-approved-modification/task/baseline` |
| Task / project ID | `P2-R1-CODEX` / `project` |
| Objective | Change R11 Value from 10k to 20k and keep every other registered field, PCB position and pad-to-net unchanged |
| Approved and required change | `["sch/FIXTURE-SCH_PAGE","R11","value"]` from `10k` to `20k` |
| Baseline SHA-256 | `92f979a851203eb469c8d71fbfc87d2acafb087f73152807b2a182fdcb439c36` |
| Scope SHA-256 | `6c33ba11d67654dc643cf7010de320d9ba92184857238fb854107d840e872d75` |
| Requirements SHA-256 | `7029e63293febb755eefbae438e322772514fa11f58d417e174f1f2ee5760667` |

1. Ask Codex to call `server_status` and `task_create` with the exact objective,
   `task_dir="task-codex"`, `task_id="P2-R1-CODEX"`, `project_id="project"` and
   `executor="codex-agent"`. Stop before creating a run.
2. The Owner imports the prepared `scope.json` and `requirements.json` using
   `eda-sentinel scope import`, the two digests above and an independent
   approver. Finish this before the run and mutation.
3. Resume the same model thread. Ask it to inspect `task_get`, create
   `run-01` with `run_start`, and invoke `apply_native_operation` once with
   `operation="set_value"`, `designator="R11"` and `value="20k"`.
4. The Owner independently pins the completed run's operation trace head and
   registry with the scope and requirements digests, as described in the
   [MCP tool contracts](MCP_TOOL_CONTRACTS.md).
5. Ask Codex to run `verify`, `receipt_save`, `receipt_get` and
   `evidence_locate` using the same task, run and pin set. Verify
   Current/History/Overall = PASS, exit 0, FULFILLED, trace verified and
   receipt matches. Expect one OPERATION-located R11 value change. The scope
   blocks any extra registered changes when evaluated against trusted evidence.

## Compatibility

The installed Windows Codex CLI `0.174.0-alpha.17`, bundled with the Codex
desktop distribution, negotiated legacy MCP `2025-11-25` after receiving
JSON-RPC `-32601` for its stateless discovery probe. The transport uses live MCP
stdio. The protocol client and model session evidence are recorded separately
from the historical EasyEDA Editor API validation.

**P2-R2 real-model status: PASS.** One resumed GPT-6.2 Sol thread discovered
13 tools and completed nine MCP calls. A separate simulated Owner froze the
scope before the run and pinned the run evidence after the edit. The sole
semantic delta was the approved R11 value change on the project-owned fixture.
All three verdicts were PASS, fulfillment was FULFILLED and the saved receipt
matched a byte-for-byte recomputation. `evidence_locate` linked the operation to
R00/R01 and `observations/00.json`.
