# MCP Architecture (P2-R1)

EDA Sentinel exposes the existing operational MVP as a local MCP server. The MCP
layer is an adapter; it is not a second policy engine.

```
MCP client (ZCode / Codex / deterministic test client)
        │  JSON-RPC 2.0 over stdio, newline-delimited UTF-8
        ▼
eda_sentinel.mcp_server
  ├─ lifecycle, tools/list, tools/call, cancellation, stdout discipline
  ├─ path containment under --root
  ├─ owner pin loader (--owner-pins-dir)
  ├─ hash-chained MCP action trace
  └─ tool handlers
        │  subprocess: python -m eda_sentinel <command>
        ▼
existing CLI / core engine
  ├─ task / intent / approval / run / snapshot / trace / verify / receipt
  ├─ native snapshot projection and semantic diff
  └─ overall gate, fulfillment, replay fidelity
```

## Protocol revision

- The server implements the session-based MCP **2025-11-25** revision, and also
  accepts `2025-06-18`, `2025-03-26` and `2024-11-05` initialize requests.
- `server/discover` advertises only those legacy versions. A dual-era client
  falls back to `initialize`; the server does not claim the stateless 2026
  revision.
- ZCode 0.18.4 negotiated **legacy 2025-11-25** with a built-in stdio server in
  the observed session, so the negotiated era matches a revision ZCode uses.
- `stdout` carries protocol messages only. Diagnostics go to `stderr`.

## Tool surface

Twelve production tools; one test-only delay tool exists only when
`--enable-test-tools` is passed.

| Area | Tools |
|---|---|
| Task and baseline | `task_create`, `task_get` |
| Run and snapshots | `run_start`, `run_status`, `snapshot_capture` |
| Controlled edits | `apply_native_operation`, `editor_step` |
| Evidence analysis | `semantic_diff`, `evidence_locate` |
| Verification | `verify`, `receipt_get` |
| Server state | `server_status` |

`apply_native_operation` is a deterministic native-format adapter for fixture and
CI projects (`set_value`, `move_pcb`). `editor_step` drives the real EasyEDA
Editor API through the existing one-open/invoke/close adapter.

## Trust boundary

The MCP server must not become a new trust hole. The following rules are
enforced in code and covered by tests.

| Property | Implementation |
|---|---|
| Agent proposal ≠ Owner approval | No approval/scope-import tool exists. Owner approval stays in `eda-sentinel scope import`, outside MCP. `task_create` writes an explicitly unapproved intent proposal. |
| External approval digest and trace head | `verify`, `receipt_get`, `semantic_diff` and `evidence_locate` accept only a `pin_set` name. Digests and heads are read from `--owner-pins-dir`, never from tool arguments. Raw `scope_sha256`/`trace_head` fields are rejected by the strict schema. |
| Path containment | Every task/project/receipt path resolves under `--root`; `..`, outside absolute paths and symlink escapes are rejected. The server exposes no general file read/write tool. |
| Operation ↔ run/revision/snapshot binding | Both edit tools preflight the working project against the last recorded revision. The core `record_operation` binds adjacent revisions, snapshot hashes and the previous trace entry. |
| Caller claims are not trusted | MCP does not accept claims or an action name. `apply_native_operation` derives claims from the observed native delta; `editor_step` uses `--derive-claims`, so the trace records the semantic delta read back from the native project. |
| Errors are not success | JSON-RPC errors are used for malformed requests, unknown methods/tools and schema failures. Domain failures return `ok:false`, `isError:true`. A verification result of BLOCK or UNKNOWN is a successful verification with a negative/unknown verdict, not a tool error. |
| Actual MCP calls are recorded | Every `tools/call` writes a hash-chained MCP action trace entry: request id, tool, params hash, sanitized params, outcome, result hash, error, duration, code SHA-256 and client info. `server_status` exposes the head and chain validity. |
| Editor code boundary | Code is bound to the run's project folder, max 48 KiB, timeout 1–120 s, one open/invoke/close, identity prefix enforced by the existing adapter. Code SHA-256 and the code file are stored under the run as evidence. |
| No shell / broad filesystem | There is no shell tool, no arbitrary file read/write tool, and no network tool. |

### What this is not

- The MCP server is **not an OS sandbox**. EasyEDA Editor API code runs with the
  editor's own API permissions. A malicious script could attempt host-level
  effects the editor exposes. The design reduces accidental damage and records
  evidence; it does not contain a hostile local process.
- The MCP action trace is tamper-evident, not tamper-proof. An attacker who can
  rewrite the whole trace and the head file can forge a new chain; the owner pin
  file and an external copy of the trace head are the independent anchors.
- Owner pin files must be protected by the Owner. If an agent can write the pin
  directory, the trust boundary is lost.
- BLOCK/UNKNOWN verdicts are not electrical correctness, DRC/ERC or fabrication
  release.

## Verification semantics

`verify` recomputes the receipt from native revisions and returns:

| Field | Meaning |
|---|---|
| `current` | baseline vs final registered semantic fields |
| `history` | every adjacent revision edge |
| `overall.status` | independent gate: any confirmed violation → BLOCK; insufficient evidence/scope → UNKNOWN; otherwise PASS |
| `overall.exit_code` | PASS 0, BLOCK 2, UNKNOWN 3 |
| `fulfillment` | required changes that actually happened |
| `localization` | OPERATION (verified trace), INTERVAL (revision interval only), UNKNOWN (evidence gap) |

A current PASS never masks a historical BLOCK. A confirmed violation is not
downgraded by a missing observation.

## Resource profile

- Python standard library only; no MCP SDK dependency and no network.
- The server delegates each tool to a short-lived CLI subprocess; there is no
  persistent editor or database process.
- The test suite is offline and runs on Windows and Linux CI.
