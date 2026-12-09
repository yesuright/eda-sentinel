# Review Data Contract

版本：`eda-sentinel.review/1`

机器可读定义：[`eda_sentinel/review/review.schema.json`](eda_sentinel/review/review.schema.json)

Python 校验器：`eda_sentinel.review.validate_review(document)`

真实样例：`design-handoff/DEMO_DATA/*.review.json`（A/B/C/C2 与额外状态）

## 设计原则

1. **UI 不计算判定。** Authorization、Fulfillment、Overall、Receipt Verification 均由 Core Engine 或其只读投影生成；前端只渲染。
2. **缺失即缺失。** 缺失文件、不可比 Snapshot、未提供的 pins、未验证的 trace 用 `null`、空数组或 `evidence_gaps` 显式表示，不填推测值。
3. **历史与当前分离。** `overview.overall` 是冻结 Revision 的复算结果；`overview.working_project.overall` 是生成时工作工程的一次性观察；`receipt.stored` 是外部声明。
4. **版本化。** 顶层 `schema` 固定为 `eda-sentinel.review/1`；不兼容变更必须升级版本。

## 顶层结构

```json
{
  "schema": "eda-sentinel.review/1",
  "generated_at": "2026-12-09T05:48:32Z",
  "generator": {"name": "eda-sentinel", "version": "2.2.0"},
  "source": {},
  "task": {},
  "run": {},
  "intent": {},
  "overview": {},
  "intent_scope": {},
  "timeline": {},
  "changes": [],
  "receipt": {},
  "evidence": {},
  "limitations": []
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `source` | object | 生成时的输入路径、pins 来源、receipt 来源；仅用于显示与复验，不构成判定 |
| `task` | object | Task manifest 摘要与 baseline 复算摘要 |
| `run` | object | Run manifest 摘要、Revision 与 Operation 数量 |
| `intent` | object | Design Intent（Agent 提案） |
| `overview` | object | 判定、信任、缺口、工作工程 |
| `intent_scope` | object | Intent、Approved Scope、Required Changes、最终 Semantic Delta |
| `timeline` | object | Revision 序列与逐边变化、操作证据、区间缺口 |
| `changes` | array | 逐条 Semantic Change（含授权与证据定位） |
| `receipt` | object | stored receipt、recomputed receipt、逐字节复验 |
| `evidence` | object | 证据来源、哈希、信任级别、覆盖边界 |
| `limitations` | array | 静态快照与能力边界声明 |

## 枚举

| 枚举 | 值 | 含义 |
|---|---|---|
| Verdict | `PASS` / `BLOCK` / `UNKNOWN` | 对应退出码 0 / 2 / 3 |
| Fulfillment | `NOT_DECLARED` / `FULFILLED` / `UNFULFILLED` / `UNKNOWN` | Required Changes 状态 |
| Required outcome | `SATISFIED` / `UNSATISFIED` / `UNKNOWN` | 单条 Required Change |
| Authorization | `APPROVED` / `UNAUTHORIZED` / `UNKNOWN` | 仅由 Core Engine 结果映射 |
| Authorization basis | `APPROVED_SCOPE` / `POLICY_VIOLATION` / `SCOPE_NOT_TRUSTED` / `NO_MATCHING_POLICY_RECORD` | 授权标签依据 |
| Localization level | `OPERATION` / `INTERVAL` / `UNKNOWN` | 操作级 / 区间级 / 无法定位 |
| Scope trust | `TRUSTED` / `UNTRUSTED` / `NOT_SUPPLIED` | Approved Scope 是否可作为授权依据 |
| Trace trust | `VERIFIED` / `UNVERIFIED` / `NOT_SUPPLIED` | Trace 链是否由外部 head 验证 |
| Working project | `MATCH` / `SAVE_NOISE` / `SEMANTIC_DRIFT` / `UNVERIFIABLE` / `NOT_AVAILABLE` | 工作工程与最后 Revision 的关系 |
| Receipt verification | `MATCH` / `MISMATCH` / `MISSING` / `INVALID` / `NOT_CHECKED` | stored 与 recomputed 的逐字节关系 |
| Gap severity | `BLOCKING` / `DEGRADED` / `INFO` | 阻断信任 / 降级为 UNKNOWN / 仅提示 |
| Evidence trust | `OWNER_PIN` / `LOCAL_WORKSPACE` / `UNTRUSTED_HINT` / `CALLER_SUPPLIED` | 证据来源信任级别 |
| Receipt origin | `AUTO` / `EXPLICIT` / `NONE` | 自动发现 / 显式指定 / 无 |
| Pins source | `FILE` / `ARGS` / `NONE` | Owner pins 来源 |

## overview

```json
{
  "overall": OverallVerdict,
  "current": PolicyVerdict,
  "history": PolicyVerdict,
  "task_fulfillment": TaskFulfillment,
  "scope_trust": ScopeTrust,
  "trace_trust": TraceTrust,
  "unauthorized_changes": [Change],
  "evidence_gaps": [Gap],
  "working_project": WorkingProject
}
```

- `overall`：历史 Receipt 的 Overall Gate；`current` 是 baseline→final 的当前判定，`history` 是逐边历史判定。
- `overall.exit_code` 与 `overall.status` 固定对应：PASS 0、BLOCK 2、UNKNOWN 3。
- `unauthorized_changes` 是 `current.violations` 与 `history.violations` 的并集，已附加设计器/字段/授权/证据。
- `evidence_gaps` 是报告级缺口；不等同于 `current.unknown`/`history.unknown`，但会覆盖它们。
- `working_project.overall` 是生成时工作工程的 Overall Gate；与 `overall` 独立。

### ScopeTrust

| 字段 | 类型 | 说明 |
|---|---|---|
| `state` | enum | `TRUSTED` / `UNTRUSTED` / `NOT_SUPPLIED` |
| `scope_supplied` | boolean | 工作区是否存在 `approval/scope.json` |
| `scope_hash` | hash/null | 本地 Scope 的复算摘要 |
| `pinned_scope_hash` | hash/null | 外部 Owner pin |
| `pin_matches` | boolean | 本地摘要是否等于外部 pin |
| `approver` | string/null | Scope approver |
| `approver_separated` | boolean | approver 是否不同于 executor |
| `intent_bound` / `baseline_bound` | boolean | Scope 是否绑定当前 intent/baseline |
| `requirements` | object | Requirements 的 state、摘要、pin、approver、problem |
| `problem` | string/null | Core Engine 给出的 bounded reason |

### TraceTrust

| 字段 | 类型 | 说明 |
|---|---|---|
| `state` | enum | `VERIFIED` / `UNVERIFIED` / `NOT_SUPPLIED` |
| `head_supplied` | boolean | 是否提供外部 trace head |
| `expected_head` | hash/null | 外部 pin 的 head |
| `recorded_head_hint` | hash/null | `trace.head` 提示；不可信 |
| `recorded_head_record` | object/null | `trace.head` 原始提示 |
| `registry_supplied` / `registry_entries` | boolean/integer | 外部 Operation Registry |
| `operations` / `usable_operations` | integer | 记录数 / 可用于验证的数量 |
| `verified_edges` / `required_edges` | integer | 已验证边数 / 需要的边数 |
| `observation_problems` | array | 缺失或哈希不符的 observation |
| `problem` | string/null | bounded reason |

### WorkingProject

```json
{
  "status": "SEMANTIC_DRIFT",
  "reference_revision_id": "<sha256>",
  "reference_snapshot": "<sha256>",
  "working_snapshot": "<sha256>",
  "working_semantic_hash": "<sha256>",
  "semantic_drift": true,
  "verdict": PolicyVerdict,
  "overall": OverallVerdict,
  "unknown": [],
  "note": "working project differs semantically from the last recorded revision"
}
```

`working_project` 不是历史 Receipt 的一部分。历史 Receipt 不因生成后的工作工程变化而改变。

## intent_scope

```json
{
  "design_intent": {"task_id": "...", "project_id": "...", "objective": "...",
                    "acceptance_fields": ["..."], "intent_hash": "<sha256>"},
  "approved_scope": {
    "available": true, "trusted": true, "state": "TRUSTED",
    "scope_hash": "<sha256>", "pinned_scope_hash": "<sha256>", "pin_matches": true,
    "approver": "owner", "problem": null, "changes": [Change]
  },
  "required_changes": {
    "declared": true, "state": "TRUSTED",
    "requirements_hash": "<sha256>", "pinned_requirements_hash": "<sha256>",
    "pin_matches": true, "approver": "owner", "problem": null, "changes": [Change]
  },
  "final_semantic_delta": [Change],
  "unfulfilled_requirements": [
    {"change": Delta, "status": "UNSATISFIED", "observed": "..."}
  ],
  "unauthorized_changes": [Change],
  "summary": {
    "approved_changes": 1, "required_changes": 1, "final_changes": 1,
    "unauthorized_changes": 0, "satisfied_requirements": 1
  }
}
```

## Change

```json
{
  "id": "<sha256>",
  "key": "[\"sch/FIXTURE-SCH_PAGE\",\"R11\",\"value\"]",
  "document": "sch/FIXTURE-SCH_PAGE",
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

- `designator`/`pad` 是给 UI 的便捷字段；`key` 是权威身份。
- `authorization` 只取 Core Engine 的 `violations`、Approved Scope 与 Scope Trust 的组合。UI 不得重新比较 before/after。
- `localization` 为 `null` 表示该变化没有可用的归因记录；不要补造。
- Required Changes 的 Change 额外带 `fulfillment`：`{"status": "...", "observed": ...}`。

## timeline

```json
{
  "revisions": [
    {"ordinal": 0, "label": "R00", "revision_id": "<sha256>",
     "snapshot_hash": "<sha256>", "semantic_hash": "<sha256>",
     "comparable": true, "unknown": [], "files": {"Board.epcb2": "<sha256>"}}
  ],
  "edges": [
    {"index": 1, "from": RevisionRef, "to": RevisionRef,
     "changes": [Change], "operations": [Operation], "gaps": [Gap]}
  ]
}
```

### Operation

```json
{
  "operation_id": "<uuid>",
  "sequence": 0,
  "action": "fixture-edit",
  "executor": "fixture-executor",
  "previous": null,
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
  "verification_note": "operation chain and observation verified against the supplied trace head",
  "source": "trace.jsonl"
}
```

- `verified` 只有在外部 head 与 registry 使该边通过 `verify_trace` 时才为 true。
- `usable` 为 false 表示该 Operation 不进入审计（例如任一 observation 不可用）。
- MCP 记录的操作与 CLI 记录的操作共用同一 Trace 结构；不存在单独的第二套 trace。

## receipt

```json
{
  "stored": {
    "available": true,
    "path": "task/runs/run-01/receipts/run-01.receipt.json",
    "sha256": "<sha256>",
    "size": 1936,
    "document": Receipt,
    "parse_error": null
  },
  "recomputed": {"sha256": "<sha256>", "size": 1936, "document": Receipt},
  "verification": "MATCH",
  "verification_detail": "the stored receipt is byte-identical ...",
  "verification_note": null,
  "anchors": {
    "scope_hash": "<sha256>", "pinned_scope_hash": "<sha256>",
    "requirements_hash": "<sha256>", "pinned_requirements_hash": "<sha256>",
    "trace_head": "<sha256>", "pinned_trace_head": "<sha256>",
    "trace_anchor": "<sha256>", "trace_verified": true
  },
  "independent_recheck": {"argv": ["python", "..."], "display": "python ..."},
  "note": "Receipt verification compares stored bytes ..."
}
```

- `verification = MATCH` 要求 stored 字节与 recomputed 字节完全一致。
- `MISMATCH` 是 stored 声明与当前证据/pins 不一致；不要修改 recomputed 结果来“修复”它。
- `MISSING` 表示没有 stored receipt；报告仍可给出 recomputed receipt。
- `NOT_CHECKED` 表示没有可用的 pinned scope，无法把 stored 当作可信声明。
- `INVALID` 表示 stored 文件不是合法 JSON。
- `stored.document` 是原样解析的声明；旧版本或非当前 schema 的 JSON 不会阻止报告生成，而会通过 `verification` 与 gap 表示。
- 独立复验命令只使用显式 pins 与冻结证据；它不是实时监控。

## evidence_gaps

```json
{"code": "SCOPE_UNTRUSTED", "severity": "BLOCKING",
 "detail": "approved scope digest unavailable", "source": "core.scope"}
```

常见 code：

| code | 典型含义 |
|---|---|
| `SCOPE_NOT_SUPPLIED` / `SCOPE_UNTRUSTED` | 没有可信 Approved Scope |
| `REQUIREMENTS_NOT_DECLARED` / `REQUIREMENTS_UNTRUSTED` | Required Changes 未声明或不可信 |
| `TRACE_MISSING` / `TRACE_UNPINNED` / `TRACE_UNVERIFIED` / `TRACE_EDGE_COVERAGE` | 操作证据缺失或链不完整 |
| `OPERATION_EVIDENCE_MISSING` / `OPERATION_EVIDENCE_UNVERIFIED` | 某条 Revision 边没有可用操作证据 |
| `OPERATION_CLAIMS_INCOMPLETE` | 已验证 claims 未覆盖全部观察变化 |
| `OBSERVATION_MISSING` / `OBSERVATION_HASH_MISMATCH` / `OBSERVATION_UNUSABLE` | Observation 证据问题 |
| `SNAPSHOT_INCOMPARABLE` / `SNAPSHOT_UNKNOWN` | Snapshot 不可比或存在 Unknown 字段 |
| `RECEIPT_MISSING` / `RECEIPT_NOT_CHECKED` / `RECEIPT_MISMATCH` / `RECEIPT_INVALID` | 回执状态 |
| `WORKING_PROJECT_DRIFT` / `WORKING_PROJECT_UNVERIFIABLE` / `WORKING_PROJECT_MISSING` | 工作工程状态 |
| `CORE_UNKNOWN` | Core Engine 的 Other UNKNOWN 文本 |
| `PIN_INVALID` | 提供的 pin 不是合法 SHA-256 |

严重度：

- `BLOCKING`：不能建立信任或存在明确不一致（例如 Scope 不可信、Receipt 不匹配）。
- `DEGRADED`：证据不足，结果降级为 UNKNOWN（例如 Trace 未验证、Observation 缺失）。
- `INFO`：状态提示（例如没有 stored receipt、未声明 Required Changes）。

## evidence

```json
{
  "sources": [
    {"id": "approval/scope.json", "kind": "approved_scope",
     "path": "demos/A-approved-modification/task/approval/scope.json",
     "sha256": "<sha256>", "present": true,
     "trust": "LOCAL_WORKSPACE", "note": null}
  ],
  "pins": {"supplied": true, "path": "demos/A-approved-modification/owner-pins/pins.json",
           "sha256": "<sha256>", "schema": "eda-sentinel.owner-pins/1",
           "origin": "fixture-simulated-owner", "invalid": [],
           "registry_path": "demos/A-approved-modification/owner-pins/registry.json"},
  "coverage": {"adapter": "easyeda-pro/eprj3-v1", "fields": ["..."],
               "boundary": "single SCH_PAGE and PCB; declared native fields and document inventory"},
  "report_inputs": {"run_explicit": false, "receipt_origin": "AUTO",
                    "pins_source": "FILE", "working_project_included": true},
  "read_only": true
}
```

- `trust = OWNER_PIN` 的外部 pins 与 registry 才是授权锚点。
- `LOCAL_WORKSPACE` 是任务/运行目录内证据；其摘要用于复算，但授权仍取决于外部 pins。
- `UNTRUSTED_HINT` 包括 `approval/pins.json` 与 `trace.head`。

## 校验

```python
from eda_sentinel.review import validate_review

validate_review(document)  # raises ReviewContractError
```

校验包括：

- JSON Schema 结构、枚举、必填字段、哈希格式；
- Overall status 与 exit code 一致；
- `overall.current_status` / `history_status` 与对应 Verdict 一致；
- Overall PASS 不能掩盖非 PASS 的 current/history；
- Timeline edges 数量与 Revision 边数一致，`from`/`to` 与 Revision 序列绑定；
- Change ID 唯一；
- `APPROVED` 变化要求 Scope Trust 为 `TRUSTED`；
- Receipt `MATCH` 要求 stored 与 recomputed 摘要一致；
- `read_only` 必须为 true。

完整测试：`python -m unittest tests.test_review -v`
