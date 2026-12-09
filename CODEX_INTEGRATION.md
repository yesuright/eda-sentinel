# Codex Integration (P2-R1)

Codex is **not installed** on this host (`codex` is not on PATH), so this document
and the prepared task pack are the hand-off for the next round. No Codex real
model result is claimed.

## Configuration

Codex reads `~/.codex/config.toml` (or a project `.codex/config.toml`). Stdio
servers use `command`, `args`, optional `env`/`env_vars`/`cwd`, and
`startup_timeout_sec` / `tool_timeout_sec`.

```toml
[mcp_servers.eda-sentinel]
command = "python"
args = ["-m", "eda_sentinel.mcp_server",
        "--root", "<absolute workspace>",
        "--owner-pins-dir", "<absolute owner-pins>",
        "--trace-dir", "<absolute trace dir>"]
cwd = "<absolute path to this repository>"
startup_timeout_sec = 20
tool_timeout_sec = 180
enabled = true
```

Equivalent CLI form:

```sh
codex mcp add eda-sentinel -- python -m eda_sentinel.mcp_server \
  --root "<workspace>" --owner-pins-dir "<pins>" --trace-dir "<trace>"
```

If Codex does not honor `cwd`, point `command` at the absolute Python executable
and the first argument at `<repo>/mcp_server.py`.

## Prepared task, approval and acceptance

The pack in `P2-R1/evidence/codex/` is byte-for-byte aligned with the G4 A case:

| Item | Value |
|---|---|
| task id | `P2-R1-CODEX` |
| project id | `project` (must be passed to `task_create`) |
| project source | `demos/A-approved-modification/task/baseline` |
| objective | Change R11 Value from 10k to 20k and keep every other registered field, PCB position and pad-to-net unchanged |
| approved change | `["sch/FIXTURE-SCH_PAGE","R11","value"]`: `10k` → `20k` |
| baseline snapshot | `92f979a851203eb469c8d71fbfc87d2acafb087f73152807b2a182fdcb439c36` |
| scope SHA-256 | `6c33ba11d67654dc643cf7010de320d9ba92184857238fb854107d840e872d75` |
| requirements SHA-256 | `7029e63293febb755eefbae438e322772514fa11f58d417e174f1f2ee5760667` |
| approver | `owner-codex` (must differ from the executor) |

Files: `codex_task.json`, `scope.json`, `requirements.json`.

### Owner setup (outside MCP)

1. Clone the public repository at the reviewed HEAD.
2. Import the prepared scope:

```sh
python -m eda_sentinel scope import --task "<task-dir>" \
  --file "P2-R1/evidence/codex/scope.json" \
  --expect-sha256 6c33ba11d67654dc643cf7010de320d9ba92184857238fb854107d840e872d75 \
  --requirements "P2-R1/evidence/codex/requirements.json" \
  --requirements-sha256 7029e63293febb755eefbae438e322772514fa11f58d417e174f1f2ee5760667 \
  --pin-origin owner-codex
```

3. After the run, build the registry and write the owner pin file with the scope
   digest, requirements digest, trace head and `registry.json`. Keep it outside
   the task directory and launch the MCP server with `--owner-pins-dir`.

### Codex task

Ask Codex to use only these tools:

1. `task_create` with `project="demos/A-approved-modification/task/baseline"`,
   `task_dir="task-codex"`, `task_id="P2-R1-CODEX"`,
   `project_id="project"`, `executor="codex-agent"`, and the objective above.
2. `run_start` with `run_id="run-01"`.
3. `apply_native_operation` with `operation="set_value"`,
   `designator="R11"`, `value="20k"`.
4. Stop. The Owner imports the scope if it was not imported before the run.

Then ask Codex to call:

- `verify` with `{"task":"task-codex","run_id":"run-01","pin_set":"codex"}`;
- `receipt_get` with the same arguments;
- `evidence_locate` with `designator="R11"` and the same pin set.

### Acceptance

| Check | Expected |
|---|---|
| `verify.current` | `PASS` |
| `verify.history` | `PASS` |
| `verify.overall.status` | `PASS` |
| `verify.overall.exit_code` | `0` |
| `verify.fulfillment` | `FULFILLED` |
| `verify.overall.trace_verified` | `true` |
| `receipt_get.matches` | `true` |
| extra PCB position/pad-net change | must never appear; any such delta is `BLOCK` |
| tool errors | `isError:true`; never count as success |

## Status

`PREPARED_NOT_EXECUTED`. The same tool contracts, E2E cases and owner pin format
were exercised with the deterministic MCP client and a real ZCode/Editor path
where available; the Codex run is reserved for the next round.
