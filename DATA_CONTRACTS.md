# Data Contracts

## ProjectSnapshot

```json
{
  "schema": "eda-sentinel.snapshot/1",
  "project_id": "...",
  "coverage": {"adapter": "easyeda-pro/eprj3-v1", "fields": ["..."], "boundary": "..."},
  "files": {"relative/path": "<sha256>"},
  "observed": {"[\"sch/<uuid>\",\"R11\",\"value\"]": "10k"},
  "unknown": ["..."],
  "uncertain_keys": ["..."],
  "comparable": true,
  "semantic_hash": "<sha256>"
}
```

- `semantic_hash = sha256({coverage, observed})`。
- `snapshot_hash = sha256(record)`，额外绑定文件摘要、unknown、uncertain 和 comparable。
- 解码时拒绝缺字段、重复键、非有限数字、语义哈希不符。

## SemanticDelta

```json
{"key": "[\"sch/<uuid>\",\"R11\",\"value\"]", "before": "10k", "after": "12k"}
```

字段身份由 `[document, object, field]` 唯一确定；Pad 的 object 是 `["pad", designator, number]`。缺失值用 JSON null。

## ApprovedScope

```json
{
  "intent_hash": "<sha256>",
  "baseline_hash": "<snapshot sha256>",
  "approver": "owner",
  "changes": [SemanticDelta]
}
```

约束：外部摘要匹配、approver ≠ executor、intent/baseline 绑定、change 是基线的精确 delta、同一字段只允许一个 delta。

## TaskRequirements

```json
{
  "intent_hash": "<sha256>",
  "baseline_hash": "<snapshot sha256>",
  "scope_hash": "<approved scope sha256>",
  "approver": "owner",
  "required_changes": [SemanticDelta]
}
```

约束：required changes 必须是 approved changes 的子集；不会自动继承全部 approved changes。

## AgentActionTrace

```json
{
  "operation_id": "<uuid>",
  "task_id": "...", "run_id": "...", "executor": "...",
  "sequence": 0,
  "previous": null,
  "before_revision": "<revision id>",
  "after_revision": "<revision id>",
  "before_snapshot": "<snapshot hash>",
  "after_snapshot": "<snapshot hash>",
  "action": "SCH_SourcePrimitiveComponent.update",
  "observed_result_hash": "<sha256 of observation JSON>",
  "claims": [SemanticDelta]
}
```

`entry_hash = sha256(asdict(operation))`；下一条的 `previous` 必须等于上一条的 entry_hash。`trace.head` 文件只是 recorder 提示，可信 head 必须外部提供。

## PolicyVerdict

```json
{"status": "PASS | BLOCK | UNKNOWN", "violations": [SemanticDelta], "unknown": ["..."]}
```

## TaskFulfillment

```json
{
  "status": "NOT_DECLARED | FULFILLED | UNFULFILLED | UNKNOWN",
  "required": [
    {"change": SemanticDelta, "status": "SATISFIED | UNSATISFIED | UNKNOWN", "observed": "..."}
  ],
  "unknown": ["..."]
}
```

## OverallVerdict

```json
{
  "status": "PASS | BLOCK | UNKNOWN",
  "exit_code": 0,
  "reasons": ["UNAUTHORIZED_CHANGE"],
  "current_status": "PASS",
  "history_status": "BLOCK",
  "evidence_complete": false,
  "scope_verified": true,
  "trace_verified": true
}
```

`PASS/BLOCK/UNKNOWN` 分别固定对应 exit 0/2/3。

## DesignReceipt

```json
{
  "schema": "eda-sentinel.receipt/2",
  "task_id": "...",
  "intent_hash": "...",
  "run_id": "...",
  "run_hash": "...",
  "scope_hash": "...",
  "requirements_hash": "...",
  "revision_ids": ["..."],
  "snapshot_hashes": ["..."],
  "semantic_hashes": ["..."],
  "trace_head": "...",
  "trace_anchor": "...",
  "trace_verified": true,
  "current": PolicyVerdict,
  "history": PolicyVerdict,
  "attribution": [RegressionAttribution],
  "localization": [RegressionAttribution],
  "fulfillment": TaskFulfillment,
  "overall": OverallVerdict
}
```

- `attribution` 只描述违规变化的归因级别（OPERATION / INTERVAL / UNKNOWN）。
- `localization` 描述所有观察到的变化，包括已批准项，用于缺失 trace 时输出 INTERVAL。
- `receipt check` 重算 `sha256(canonical(asdict(receipt)))` 并与保存字节比较。

## ReplayAssessment

```json
{
  "fidelity": "MATCH | DIVERGED | UNKNOWN",
  "authorization_equal": true,
  "fulfillment_equal": true,
  "reference_authorization": ["PASS", "PASS"],
  "candidate_authorization": ["PASS", "PASS"],
  "reference_fulfillment": "FULFILLED",
  "candidate_fulfillment": "UNFULFILLED",
  "reasons": ["SEMANTIC_STATE_DIVERGED"],
  "first_divergent_revision": 1
}
```

`MATCH` 要求 task/scope/requirements 可比、两侧证据完整、Authorization 与 Fulfillment 相同、Semantic Hash 序列逐项相同。

## ReviewData

UI 使用独立的版本化契约 `eda-sentinel.review/1`，由 `report build` 从上述对象生成。它不是新的判定来源，也不改变 Receipt 的字节定义。字段、枚举、缺失证据规则与样例见 [REVIEW_DATA_CONTRACT.md](REVIEW_DATA_CONTRACT.md)，机器可读定义为 [`eda_sentinel/review/review.schema.json`](eda_sentinel/review/review.schema.json)。
