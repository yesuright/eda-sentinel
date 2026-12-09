# MCP Tool Contracts (P2-R2)

All tools use JSON Schema objects with `additionalProperties: false`. Unknown
fields are rejected with JSON-RPC `-32602`. Tool failures return a normal
JSON-RPC result with `ok:false`, `isError:true`, and a bounded error object; they
are never presented as success.

Common path rule: every `task`, `project`, `task_dir` and `receipt` path must
resolve under the server `--root`. Relative paths are resolved from `--root`.
The server checks derived paths before invoking the core, including runs,
working native projects, revisions, approvals, observations, trace and receipts.
Symlinks and Windows reparse points within an evidence tree are rejected.

## Task and baseline

### `task_create` (mutating)

Creates a task, copies the native baseline and writes an unapproved Design
Intent proposal. It does not approve any change.

| Parameter | Type | Required | Notes |
|---|---|---|---|
| `project` | string | yes | `.eprj3` folder or file under root |
| `task_dir` | string | yes | new or empty directory under root |
| `task_id` | string | yes | `[A-Za-z0-9._-]{1,64}` |
| `objective` | string | yes | ≤2000 chars |
| `executor` | string | yes | agent identity |
| `project_id` | string | no | defaults to the project folder name |

Result: task id, project id, baseline/semantic hashes, intent hash,
`intent_is_proposal:true`, `approval_required:true`.

### `task_get` (read-only)

| Parameter | Type | Required |
|---|---|---|
| `task` | string | yes |

Result: task manifest, Design Intent proposal, recomputed baseline hash, approval
summary (scope/requirements digests and whether the local pin file matches), and
run summaries. Local pin files shown here are **not** a trust anchor.

## Run and snapshots

### `run_start` (mutating)

| Parameter | Type | Required | Notes |
|---|---|---|---|
| `task` | string | yes | |
| `run_id` | string | yes | `[A-Za-z0-9._-]{1,64}`; duplicate is an error |
| `executor` | string | no | defaults to the task executor |

Result: run path, revision 0, snapshot/semantic hashes. A duplicate `run_id` is
rejected (`CLI_FAILED`) and does not alter the existing run.

### `run_status` (read-only)

| Parameter | Type | Required |
|---|---|---|
| `task` | string | yes |
| `run_id` | string | yes |

Result: revision count, operation count, trace head hint, last trace entry.

### `snapshot_capture` (mutating)

| Parameter | Type | Required | Notes |
|---|---|---|---|
| `task` | string | yes | |
| `run_id` | string | yes | |
| `wait` | string[] | no | ≤20 `field:designator[:pad]=value` conditions |
| `wait_timeout` | number | no | 0.5–300 s |

Appends a revision from the run's native working project. The core engine polls
and waits; the MCP layer does not reimplement snapshot semantics.

## Controlled edits

### `apply_native_operation` (mutating)

Deterministic native-format adapter for fixture/CI projects. It is not the real
EasyEDA editor.

| Parameter | Type | Required | Notes |
|---|---|---|---|
| `task` | string | yes | |
| `run_id` | string | yes | |
| `operation` | enum | yes | `set_value` or `move_pcb` |
| `designator` | string | yes | `[A-Za-z0-9._-]{1,64}` |
| `value` | string | for `set_value` | ≤128 chars, no control chars |
| `x_mil`, `y_mil` | number | for `move_pcb` | ±1e9, at least one |

Behavior: preflight working project vs last revision; apply the whitelisted
record update; recompute the snapshot; reject unexpected semantic changes and
roll back; append a revision; record the operation with claims derived from the
observed delta. A no-op is rejected (`OPERATION_REJECTED`).

### `editor_step` (mutating)

| Parameter | Type | Required | Notes |
|---|---|---|---|
| `task` | string | yes | |
| `run_id` | string | yes | |
| `code` | string | yes | ≤48 KiB UTF-8 |
| `timeout_ms` | integer | no | 1000–120000, default 60000 |
| `wait` | string[] | no | ≤20 conditions |
| `wait_timeout` | number | no | 0.5–300 s |

Behavior: preflight working project; store the code under
`<run>/mcp/code/<sha256>.js`; invoke the existing one-open/invoke/close EasyEDA
adapter with the identity prefix; capture a revision; derive claims from the
observed semantic diff; record the operation. `editor-log.json` records the code
SHA-256 and size. The code is not an OS sandbox.

## Evidence analysis

### `semantic_diff` (read-only)

| Parameter | Type | Required | Notes |
|---|---|---|---|
| `task` | string | yes | |
| `run_id` | string | no | defaults to the latest run |
| `before`, `after` | integer | no | revision ordinals; default 0..last |
| `identity` | string | no | exact canonical identity |
| `designator` | string | no | component or pad parent |
| `field` | enum | no | registered field |
| `pin_set` | string | no | owner pin set name |

Result: `deltas`, per-edge `localization` with `level` (`OPERATION`, `INTERVAL`,
`UNKNOWN`), `trace_verified`, `evidence_status` (`PINNED_VERIFIED`, `UNPINNED`,
`PIN_INVALID`), observation problems and unknown evidence.

### `evidence_locate` (read-only)

Same parameters as `semantic_diff`. Adds `revision_paths` and, for OPERATION
entries, the operation id and `observations/<seq>.json` path.

## Verification

### `verify` (read-only)

| Parameter | Type | Required | Notes |
|---|---|---|---|
| `task` | string | yes | |
| `run_id` | string | no | defaults to the latest run |
| `pin_set` | string | no | owner pin file stem |
| `include_receipt` | boolean | no | include the full receipt document |

Without `pin_set`, the scope is untrusted and `overall` is UNKNOWN. If the pin
set has no trace head, trace-dependent history is UNKNOWN. The result includes
current, history, overall, fulfillment, violations, localization, observation
problems and the computed historical receipt SHA-256 when available. This tool
leaves task and run files untouched. Its call is recorded in the MCP action trace.
BLOCK and UNKNOWN are valid verification verdicts.

### `receipt_save` (creates a new file)

Requires `task`, `run_id` and `pin_set`. Recomputes historical evidence, verifies
the independently pinned scope and saves `receipts/<run_id>.receipt.json`.
Returns the saved path and SHA-256. The same bytes can be requested again.
When an existing file differs, the tool returns an error and preserves it.
The annotations report `readOnlyHint: false`, `destructiveHint: false` and
`idempotentHint: true`.

### `receipt_get` (read-only)

| Parameter | Type | Required | Notes |
|---|---|---|---|
| `task` | string | yes | |
| `run_id` | string | no | required unless `receipt` is supplied |
| `receipt` | string | no | explicit receipt path under root |
| `pin_set` | string | no | owner pin set name |
| `include_receipt` | boolean | no | default true |

Recomputes the receipt from evidence and compares it byte-for-byte with the
claimed receipt. A mismatch is `RECEIPT_MISMATCH` with `isError:true`.

### `server_status` (read-only)

No parameters. Returns server name/version, supported protocol versions, root,
configured pin set names, MCP action trace head/entries/chain validity, client
info and the production tool list.

## Error codes

JSON-RPC:

| Code | Meaning |
|---|---|
| `-32700` | parse error / invalid UTF-8 / oversized line |
| `-32600` | invalid request |
| `-32601` | method not found |
| `-32602` | invalid params, unknown tool, schema failure |
| `-32603` | internal dispatch error or action trace integrity failure (`data.code: TRACE_INVALID` when calling a tool) |
| `-32002` | server not initialized |

Tool `error.code` values include: `INVALID_ARGUMENT`, `INVALID_PATH`,
`PATH_OUTSIDE_ROOT`, `PATH_LINK_UNSUPPORTED`, `PATH_NOT_FOUND`, `TASK_EXISTS`, `RUN_NOT_FOUND`,
`EVIDENCE_INVALID`, `WORKING_PROJECT_DRIFT`, `OPERATION_REJECTED`,
`OPERATION_NO_CHANGE`, `SNAPSHOT_MISMATCH`, `RECORD_FAILED`, `CODE_REJECTED`,
`EDITOR_STEP_REJECTED`, `CLI_FAILED`, `CLI_TIMEOUT`, `CLI_UNAVAILABLE`,
`INVALID_PIN_SET`, `PIN_SET_UNAVAILABLE`, `PIN_SET_NOT_FOUND`,
`RECEIPT_NOT_FOUND`, `RECEIPT_MISMATCH`, `RESULT_TOO_LARGE`, `INTERNAL`.

## Example: approved verification

```json
{"jsonrpc":"2.0","id":7,"method":"tools/call","params":{
  "name":"verify",
  "arguments":{"task":"task-a","run_id":"run-01","pin_set":"A"}}}
```

```json
{"ok":true,"current":"PASS","history":"PASS",
 "overall":{"status":"PASS","exit_code":0,"reasons":["NO_VIOLATION_AND_EVIDENCE_COMPLETE"],
            "scope_verified":true,"trace_verified":true,"evidence_complete":true},
 "fulfillment":"FULFILLED","pins":{"scope_supplied":true,"trace_head_supplied":true}}
```

## Example: editor step

```json
{"name":"editor_step","arguments":{
  "task":"task","run_id":"run-01",
  "code":"const p=await eda.sch_SourcePrimitiveComponent.get(source); ...",
  "timeout_ms":120000}}
```

The caller does not supply claims or an action name. The server derives the
claim from the observed native delta and records the code digest.
