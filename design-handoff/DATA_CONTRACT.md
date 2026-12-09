# Frontend Data Contract

版本：`eda-sentinel.review/1`

完整字段定义：`REVIEW_SCHEMA.json`（本目录）或 `eda_sentinel/review/review.schema.json`。本文件只列前端设计所需的字段和规则；不需要阅读 Core Engine 或 MCP 源码。

## 数据从哪里来

当前参考页面在 `<script type="application/json" id="review-data">` 中嵌入完整文档：

```js
const data = JSON.parse(document.getElementById("review-data").textContent);
```

`DEMO_DATA/*.review.json` 与嵌入数据完全一致。不要在前端请求任何 API 或文件。

## 顶层

```json
{
  "schema": "eda-sentinel.review/1",
  "generated_at": "...",
  "generator": {"name": "eda-sentinel", "version": "2.2.0"},
  "source": {...},
  "task": {...},
  "run": {...},
  "intent": {...},
  "overview": {...},
  "intent_scope": {...},
  "timeline": {...},
  "changes": [...],
  "receipt": {...},
  "evidence": {...},
  "limitations": [...]
}
```

| 区块 | 前端用途 |
|---|---|
| `task` / `run` | 标题、元信息、Task/Run/Project/Executor |
| `intent` | “AI 被要求做什么” |
| `overview` | 判定、信任、缺口、工作工程 |
| `intent_scope` | Approved/Required Changes、最终 Delta |
| `timeline` | Revision 与逐边操作证据 |
| `changes` | Semantic Change Inspector 的扁平列表 |
| `receipt` | Design Receipt 页 |
| `evidence` | 证据来源表与信任级别 |
| `limitations` | 静态快照与边界说明 |

## overview

```json
{
  "overall": {"status": "PASS", "exit_code": 0, "reasons": ["..."],
              "current_status": "PASS", "history_status": "PASS",
              "evidence_complete": true, "scope_verified": true, "trace_verified": true},
  "current": {"status": "PASS", "violations": [], "unknown": []},
  "history": {"status": "PASS", "violations": [], "unknown": []},
  "task_fulfillment": {
    "status": "FULFILLED",
    "required": [{"change": Delta, "status": "SATISFIED", "observed": "12k"}],
    "unknown": []
  },
  "scope_trust": {
    "state": "TRUSTED", "scope_supplied": true,
    "scope_hash": "<sha256>", "pinned_scope_hash": "<sha256>",
    "pin_matches": true, "approver": "owner",
    "approver_separated": true, "intent_bound": true, "baseline_bound": true,
    "requirements": {"state": "TRUSTED", "declared": true, "...": "..."},
    "problem": null
  },
  "trace_trust": {
    "state": "VERIFIED", "head_supplied": true,
    "expected_head": "<sha256>", "recorded_head_hint": "<sha256>",
    "registry_supplied": true, "registry_entries": 0,
    "operations": 1, "usable_operations": 1,
    "verified_edges": 1, "required_edges": 1,
    "observation_problems": [], "problem": null
  },
  "unauthorized_changes": [Change],
  "evidence_gaps": [Gap],
  "working_project": {
    "status": "MATCH",
    "reference_revision_id": "<sha256>",
    "reference_snapshot": "<sha256>",
    "working_snapshot": "<sha256>",
    "working_semantic_hash": "<sha256>",
    "semantic_drift": false,
    "verdict": PolicyVerdict,
    "overall": OverallVerdict,
    "unknown": [],
    "note": "..."
  }
}
```

### 前端必须区分

- `overview.overall`：**历史 Receipt 的复算判定**。
- `overview.working_project.overall`：**生成时工作工程的判定**。
- `receipt.stored.document`：**外部保存的回执声明**。
- `receipt.verification`：声明与复算的关系。

不要把这三个合并成一个“总判定”。

## Change

`overview.unauthorized_changes`、`intent_scope.approved_scope.changes`、`intent_scope.required_changes.changes`、`intent_scope.final_semantic_delta`、`timeline.edges[].changes`、`changes` 都使用同一结构：

```json
{
  "id": "<sha256>",
  "key": "[\"sch/...\",\"R11\",\"value\"]",
  "document": "sch/...",
  "object": "R11",
  "field": "value",
  "designator": "R11",
  "pad": null,
  "before": "10k",
  "after": "12k",
  "authorization": "APPROVED",
  "authorization_basis": "APPROVED_SCOPE",
  "policy_sources": ["scope"],
  "localization": {
    "level": "OPERATION",
    "before_revision": "<sha256>",
    "after_revision": "<sha256>",
    "attributed_ops": ["<uuid>"],
    "edge_index": 1
  },
  "edge_index": 1,
  "evidence": {
    "snapshot_hashes": ["<sha256>", "<sha256>"],
    "operation_ids": ["<uuid>"],
    "observation_refs": [
      {"path": "observations/00.json", "sha256": "<sha256>",
       "present": true, "matches": true}
    ]
  }
}
```

Required Changes 的条目额外带：

```json
"fulfillment": {"status": "SATISFIED", "observed": "12k"}
```

字段显示建议：

| `field` | 显示 |
|---|---|
| `value` | Value |
| `supplier_part` | Supplier part |
| `device` | Device |
| `footprint_ref` | Footprint |
| `x_mil` / `y_mil` | X/Y (mil) |
| `angle` | Angle |
| `layer` | Layer |
| `locked` | Locked |
| `pad_net` | Pad net |
| `inventory` | Inventory |

`pad` 非空时，designator 显示为 `R11 · pad 2` 之类。

## timeline

```json
{
  "revisions": [
    {"ordinal": 0, "label": "R00", "revision_id": "<sha256>",
     "snapshot_hash": "<sha256>", "semantic_hash": "<sha256>",
     "comparable": true, "unknown": [],
     "files": {"Board.epcb2": "<sha256>"}}
  ],
  "edges": [
    {"index": 1,
     "from": {"ordinal": 0, "label": "R00", "revision_id": "<sha256>",
              "snapshot_hash": "<sha256>", "semantic_hash": "<sha256>"},
     "to": {...},
     "changes": [Change],
     "operations": [Operation],
     "gaps": [Gap]}
  ]
}
```

Operation：

```json
{
  "operation_id": "<uuid>",
  "sequence": 0,
  "action": "fixture-edit",
  "executor": "fixture-executor",
  "entry_hash": "<sha256>",
  "before_revision": "<sha256>",
  "after_revision": "<sha256>",
  "before_snapshot": "<sha256>",
  "after_snapshot": "<sha256>",
  "observed_result_hash": "<sha256>",
  "claims": [Delta],
  "observation": {"path": "observations/00.json", "sha256": "<sha256>",
                  "present": true, "matches": true},
  "usable": true,
  "verified": true,
  "verification_note": "...",
  "source": "trace.jsonl"
}
```

- `verified: true` 才能把变化标为 OPERATION。
- `usable: false` 表示该 Operation 未进入审计（例如 observation 缺失）。
- 缺失 Operation 时，`operations` 为空数组，`gaps` 会给出原因。

## receipt

```json
{
  "stored": {
    "available": true, "path": "...", "sha256": "<sha256>", "size": 1936,
    "document": Receipt, "parse_error": null
  },
  "recomputed": {"sha256": "<sha256>", "size": 1936, "document": Receipt},
  "verification": "MATCH",
  "verification_detail": "...",
  "verification_note": null,
  "anchors": {
    "scope_hash": "<sha256>", "pinned_scope_hash": "<sha256>",
    "requirements_hash": "<sha256>", "pinned_requirements_hash": "<sha256>",
    "trace_head": "<sha256>", "pinned_trace_head": "<sha256>",
    "trace_anchor": "<sha256>", "trace_verified": true
  },
  "independent_recheck": {"argv": ["python", "..."], "display": "python ..."},
  "note": "..."
}
```

`verification` 枚举：

| 值 | 含义 |
|---|---|
| `MATCH` | stored 与 recomputed 字节完全一致 |
| `MISMATCH` | stored 与当前证据/pins 不一致 |
| `MISSING` | 没有 stored receipt |
| `INVALID` | stored 不是合法 JSON |
| `NOT_CHECKED` | 没有可用于复算的 pinned scope |

`stored.document` 是原样解析的声明；它可能是旧版本或非当前 schema 的 JSON。这类情况不会阻止报告生成，而会显示为 `MISMATCH` 或 `INVALID`。

## evidence

```json
{
  "sources": [
    {"id": "approval/scope.json", "kind": "approved_scope", "path": "...",
     "sha256": "<sha256>", "present": true,
     "trust": "LOCAL_WORKSPACE", "note": null}
  ],
  "pins": {"supplied": true, "path": "...", "sha256": "<sha256>",
           "schema": "eda-sentinel.owner-pins/1", "origin": "...",
           "invalid": [], "registry_path": "..."},
  "coverage": {"adapter": "easyeda-pro/eprj3-v1", "fields": ["..."], "boundary": "..."},
  "report_inputs": {"run_explicit": false, "receipt_origin": "AUTO",
                    "pins_source": "FILE", "working_project_included": true},
  "read_only": true
}
```

Trust 级别：

| 值 | 含义 |
|---|---|
| `OWNER_PIN` | 外部 Owner pins / registry；唯一授权锚点 |
| `LOCAL_WORKSPACE` | Task/Run 内证据；用于复算，但授权仍看外部 pins |
| `UNTRUSTED_HINT` | `approval/pins.json`、`trace.head` 等提示 |
| `CALLER_SUPPLIED` | 调用方显式提供的 receipt 等 |

## Gap

```json
{"code": "SCOPE_UNTRUSTED", "severity": "BLOCKING",
 "detail": "...", "source": "core.scope"}
```

| severity | 用法 |
|---|---|
| `BLOCKING` | 不能建立信任或存在明确不一致 |
| `DEGRADED` | 证据不足，结果降级为 UNKNOWN |
| `INFO` | 状态提示 |

## 枚举速查

| 字段 | 值 |
|---|---|
| `status`（Verdict） | `PASS` / `BLOCK` / `UNKNOWN` |
| `task_fulfillment.status` | `NOT_DECLARED` / `FULFILLED` / `UNFULFILLED` / `UNKNOWN` |
| `required[].status` | `SATISFIED` / `UNSATISFIED` / `UNKNOWN` |
| `authorization` | `APPROVED` / `UNAUTHORIZED` / `UNKNOWN` |
| `localization.level` | `OPERATION` / `INTERVAL` / `UNKNOWN` |
| `scope_trust.state` | `TRUSTED` / `UNTRUSTED` / `NOT_SUPPLIED` |
| `trace_trust.state` | `VERIFIED` / `UNVERIFIED` / `NOT_SUPPLIED` |
| `working_project.status` | `MATCH` / `SAVE_NOISE` / `SEMANTIC_DRIFT` / `UNVERIFIABLE` / `NOT_AVAILABLE` |
| `receipt.verification` | `MATCH` / `MISMATCH` / `MISSING` / `INVALID` / `NOT_CHECKED` |
| `evidence_gaps[].severity` | `BLOCKING` / `DEGRADED` / `INFO` |

## 前端规则

1. **只渲染，不计算。** 不比较 before/after 来生成授权结论；直接使用 `authorization`。
2. **缺失即缺失。** `null`、空数组、`evidence_gaps` 必须如实显示；不要补造文件、Hash 或结论。
3. **区分三个判定。** 历史 Receipt、Stored Receipt、Working Project 不合并。
4. **Hash 可查看。** 长 Hash 至少提供短显示 + 完整查看/复制。
5. **特殊字符安全。** 工程字段可能包含 `<script>`、引号、`&`、U+2028；必须用 `textContent`，不能用 `innerHTML`。
6. **离线。** 不引入 `fetch`、XHR、CDN、外部字体或图片。
7. **静态快照。** 保留 `generated_at` 与“不持续监控”的提示。
