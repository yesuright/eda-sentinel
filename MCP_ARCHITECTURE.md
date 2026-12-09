# MCP Architecture (P2-R2)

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
- `server/discover` returns JSON-RPC Method Not Found (`-32601`). Codex can
  use that signal to retry with `initialize` and negotiate the legacy revision.
- ZCode 0.18.4 negotiated **legacy 2025-11-25** with a built-in stdio server in
  the observed session, so the negotiated era matches a revision ZCode uses.
- `stdout` carries protocol messages only. Diagnostics go to `stderr`.

## Tool surface

Thirteen production tools. The delay tool requires `--enable-test-tools`.

| Area | Tools |
|---|---|
| Task and baseline | `task_create`, `task_get` |
| Run and snapshots | `run_start`, `run_status`, `snapshot_capture` |
| Controlled edits | `apply_native_operation`, `editor_step` |
| Evidence analysis | `semantic_diff`, `evidence_locate` |
| Verification and receipts | `verify`, `receipt_save`, `receipt_get` |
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
| External approval digest and trace head | Verification and evidence tools take a `pin_set` name. Digests and heads come from `--owner-pins-dir`. The schema rejects caller-supplied `scope_sha256` and `trace_head` fields. |
| Path containment | The server resolves tool paths under `--root` and checks the task and project trees before core traversal. Nested linked evidence is rejected, including POSIX symlinks and Windows junctions/reparse points. Task manifests also bind baselines to the task directory. |
| Operation ↔ run/revision/snapshot binding | Both edit tools preflight the working project against the last recorded revision. The core `record_operation` binds adjacent revisions, snapshot hashes and the previous trace entry. |
| Caller claims are not trusted | MCP does not accept claims or an action name. `apply_native_operation` derives claims from the observed native delta; `editor_step` uses `--derive-claims`, so the trace records the semantic delta read back from the native project. |
| Errors are not success | JSON-RPC errors are used for malformed requests, unknown methods/tools and schema failures. Domain failures return `ok:false`, `isError:true`. A verification result of BLOCK or UNKNOWN is a successful verification with a negative/unknown verdict, not a tool error. |
| Actual MCP calls are recorded | Completed calls record the request ID, tool, parameter digest and summary, result digest, outcome and client info. Trace integrity failures return an error. |
| Editor code boundary | Code is bound to the run's project folder, max 48 KiB, timeout 1–120 s, one open/invoke/close, identity prefix enforced by the existing adapter. Code SHA-256 and the code file are stored under the run as evidence. |
| No shell / broad filesystem | There is no shell tool, no arbitrary file read/write tool, and no network tool. |

### Action trace lifecycle

Concurrent server processes sharing one trace directory serialize trace reads
and appends with an OS file lock on `trace.lock`. The recorder validates the
previous prefix and head, syncs each append, then atomically replaces
`head.json`. A reconnect retains the sequence and last head. If a process
stops between the append and head update, the next process can recover one
complete, valid tail entry anchored to the previous head. Partial records,
incorrect digests and missing established files fail closed. Preserve the
directory for inspection if recovery fails. An intact P2-R1 JSONL/head pair is
accepted after validation and the entry schema remains unchanged.

### Trust limits

- Path validation covers the existing workspace layout at dispatch. Protect
  it from concurrent filesystem changes by other local processes. Editor API
  code runs with the editor's own API permissions. An OS sandbox is a separate
  control.
- Keep an external copy of the action trace head for independent integrity
  checks. The local recorder head is a recorder hint. Owner pins for the Design
  Receipt anchor the separate per-run operation trace.
- Owner pin files must be protected by the Owner. If an agent can write the pin
  directory, the trust boundary is lost.
- BLOCK/UNKNOWN verdicts are not electrical correctness, DRC/ERC or fabrication
  release.

## Verification semantics

`verify` recomputes the current working-project verdict and the historical
receipt in memory. `receipt_save` publishes a new historical receipt with a
verified scope digest. Identical bytes are reused and conflicting files are
preserved. `receipt_get` compares stored bytes with a fresh recomputation.

| Field | Meaning |
|---|---|
| `current` | working project, baseline and final recorded revision |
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
