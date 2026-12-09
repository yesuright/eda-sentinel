# CLI Reference

统一入口：

```
python -m eda_sentinel <command> [options]
eda-sentinel <command> [options]        # 安装后
```

所有命令成功时向 stdout 输出一行规范 JSON（UTF-8、排序键、单 LF）。失败时退出 1，并在 stderr 输出 `{"ok":false,"error":...}`。`verify`、`receipt check`、`replay compare` 的退出码表示证据结论，见下表。

| 退出码 | 含义 |
|---|---|
| 0 | PASS / MATCH |
| 2 | BLOCK / DIVERGED |
| 3 | UNKNOWN |
| 1 | 参数、路径、格式或装载错误 |

## task create

创建 Task 与 Baseline Snapshot。只复制原生设计文件，不复制 `.md`、`.json` 等附属文件。

```bash
python -m eda_sentinel task create \
  --project <原生工程目录或 .eprj3> \
  --task-id <id> --objective <文本> --executor <执行者> \
  --out <任务目录> [--project-id <逻辑工程 id>]
```

输出 `baseline_hash`（Snapshot hash）与 `semantic_hash`。目标目录必须不存在或为空。

## task show

只读查看 Task、Design Intent 提案、Approval 摘要与 Run 列表。不会修改任何文件，也不会把 `approval/pins.json` 当作可信锚点。

```bash
python -m eda_sentinel task show --task <任务目录>
```

输出包含 baseline 重算结果、intent hash、scope/requirements 摘要与本地 pin 是否匹配、每个 Run 的 revision/operation 数量与回执列表。

## intent create / show

```bash
python -m eda_sentinel intent create --task <任务> --file <intent.json> \
  [--objective <覆盖文本>] [--review-md <INTENT.md>] [--acceptance-fields ...]
python -m eda_sentinel intent show --file <intent.json>
```

Design Intent 是 Agent 的提案，不构成批准。

## scope import

导入 Owner 批准的 Scope，并用外部摘要验证其字节内容。

```bash
python -m eda_sentinel scope import --task <任务> --file <approved-scope.json> \
  --expect-sha256 <外部持有的 64 位十六进制摘要> \
  [--requirements <required-changes.json> --requirements-sha256 <摘要>] \
  [--pin-origin <来源说明>] [--replace]
```

Scope 结构：

```json
{
  "intent_hash": "<sha256>",
  "baseline_hash": "<sha256>",
  "approver": "owner",
  "changes": [
    {"key": "[\"sch/<uuid>\",\"R11\",\"value\"]", "before": "10k", "after": "12k"}
  ]
}
```

Required Changes 是独立对象，**不会**从 Approved Changes 自动推导：

```json
{
  "intent_hash": "<sha256>",
  "baseline_hash": "<sha256>",
  "scope_hash": "<approved scope sha256>",
  "approver": "owner",
  "required_changes": [
    {"key": "[\"sch/<uuid>\",\"R11\",\"value\"]", "before": "10k", "after": "12k"}
  ]
}
```

校验：摘要匹配、approver 非空且不等于 executor、intent/baseline 绑定、change 是基线的精确 delta、required changes 是 approved changes 的子集。

## run start / snapshot / record / status

```bash
python -m eda_sentinel run start --task <任务> --run-id <id> [--executor <执行者>]
python -m eda_sentinel run snapshot --run <run 目录> [--wait field:des:value ...] [--wait-timeout 30]
python -m eda_sentinel run record --run <run 目录> --action <API/动作名> \
  --observation <JSON 文件> [--claims <claims.json>] [--before N] [--after N]
python -m eda_sentinel run status --run <run 目录>
```

`run start` 把 baseline 复制成 `runs/<id>/native` 并捕获 R00。`run snapshot` 把当前 `native` 复制成新的不可变 `revisions/Rxx`。`run record` 追加一条链式 Operation：绑定相邻 Revision、前后 Snapshot、观察结果哈希和语义 claims。

`--wait` 语法：`field:designator=value`，Pad 用 `field:designator:pad=value`；支持 value、supplier_part、device、footprint_ref、x_mil、y_mil、angle、layer、locked、pad_net。落盘条件需连续两次一致。

## editor step

执行一次受控 EasyEDA Editor API 操作。每次调用独立打开会话、执行、关闭；然后等待原生落盘、捕获 Revision、记录 Operation。

调用编辑器前会核对 `native` 与上一份 Revision。可确认的未记录语义变化返回 `2`，证据缺失或无法确认等价时返回 `3`。被拦截时不会调用编辑器或新增 Revision / Operation。

```bash
python -m eda_sentinel editor step --run <run 目录> \
  --code-file <step.js> --action <API 名> \
  [--claims <claims.json>] [--wait field:des=value ...] [--wait-timeout 40] \
  [--timeout 60000] [--observation-out <JSON>] [--no-record]
```

`step.js` 作为 async 函数体运行，可读取注入的 `__project`（当前工程）。CLI 会先校验工程名；脚本必须自行校验 before 值、API 返回和 readback。任何业务失败都应 `throw`，CLI 不会把 `ok:true` 当作设计操作成功。

`editor-log.json` 记录代码 SHA-256 与字节数。加 `--derive-claims` 时，Operation 的 claims 从前后 Revision 的实际语义差异自动生成，而不是由调用方填写。

## diff

只读语义差异与证据定位。`OPERATION` 需要外部 trace head 与 registry 使 trace 验证通过；否则只能定位到 `INTERVAL`，不可比 Snapshot 区间标为 `UNKNOWN`。

```bash
python -m eda_sentinel diff --task <任务> [--run <run 目录>] \
  [--before N] [--after N] [--identity <规范身份>] \
  [--designator <位号>] [--field <字段>] \
  [--trace-head <外部链头>] [--operation-registry <JSON 数组>]
```

输出选定 Revision 区间的 `deltas`、逐边 `localization`、`trace_verified`、`evidence_status`（`PINNED_VERIFIED` / `UNPINNED` / `PIN_INVALID`）以及未知证据说明。`evidence_locate` MCP 工具在此之上补充 observation 与 revision 路径。

## verify

从原生 Revision 独立复算历史 Receipt，并对当前 `run/native` 执行最终验收。

```bash
python -m eda_sentinel verify --task <任务> [--run <run 目录>] \
  --scope-sha256 <外部摘要> \
  [--trace-head <外部链头>] \
  [--operation-registry <JSON 数组>] \
  [--requirements-sha256 <外部摘要>] [--include-receipt]
```

规则：

- 默认判定使用 Overall Gate。Current 或 Historical 存在已确认违规 → BLOCK；必需证据不足 → UNKNOWN；只有两者都 PASS 且 Required Changes 满足 → PASS。
- Current PASS 不能覆盖 Historical BLOCK。
- 未提供 scope 摘要、trace head 或 registry 时，相应证据不可信，结果为 UNKNOWN（已有确认违规仍为 BLOCK）。
- Required Change 未完成 → BLOCK（`REQUIRED_CHANGE_UNFULFILLED`），Authorization 仍单独记录。
- `working_project.relationship` 给出 `MATCH`、`SAVE_NOISE`、`SEMANTIC_DRIFT` 或 `UNVERIFIABLE`。确认越权返回 BLOCK。未记录但符合批准范围的变化、缺失工程及无法识别的原生数据变化返回 UNKNOWN。
- 默认只读。stdout 给出当前判定和历史 Receipt 摘要。需要保存历史回执时，使用 `receipt save`。已有脚本可显式传 `verify --receipt-out <路径>`，采用相同的 Scope 校验和防覆盖规则。

## receipt save

从冻结的 Revision 复算历史 Receipt。命令要求独立 Scope 摘要与当前已批准 Scope 对应。相同字节可重复请求，已有不同回执时保留原文件并报错。

```bash
python -m eda_sentinel receipt save --task <任务> --run <run 目录> \
  --scope-sha256 <外部摘要> --trace-head <外部链头> \
  --operation-registry <JSON 数组> --requirements-sha256 <外部摘要> \
  --receipt-out <回执路径>
```

## receipt check

离线复验已保存的历史 Receipt。重算字节必须与文件完全一致，然后按历史 Overall Gate 返回退出码。命令仅依赖冻结证据与外部 pins，默认只读。

```bash
python -m eda_sentinel receipt check --receipt <receipt.json> \
  --task <任务> [--run <run 目录>] --scope-sha256 ... [--trace-head ...] ...
```

## replay compare

比较两份已复算的 Receipt，分别报告 Authorization、Task Fulfillment 与 Replay Fidelity。

```bash
python -m eda_sentinel replay compare --reference <receipt-a> --candidate <receipt-b>
```

- `MATCH`：task/scope/requirements 相同，Authorization 与 Fulfillment 相同，Semantic Hash 序列逐项相同。
- `DIVERGED`：任一 Authorization/Fulfillment 不同，或 Semantic Hash 序列不同（即使 Verdict 相同）。
- `UNKNOWN`：scope/task/requirements 不可比，或任一侧证据不完整。

## registry build

从其他 Run 收集 Operation ID，生成 Owner 维护的注册表：

```bash
python -m eda_sentinel registry build --runs <包含 run 目录的父目录> \
  [--exclude-run <当前 run id>] --out <registry.json>
```

Registry 用于全局唯一性检查；缺失时精确归因不可成立。

## report build

从冻结的 Task/Run/Revision/Trace/Receipt 生成版本化 Review 数据和自包含离线 HTML。复用 `audit`、`verify_trace`、`evaluate_fulfillment` 和 working-project 评估，不重新实现 Policy Engine。

```bash
python -m eda_sentinel report build --task <任务> [--run <run 目录>] \
  [--owner-pins <pins.json> | \
   --scope-sha256 <摘要> [--requirements-sha256 <摘要>] \
   [--trace-head <链头>] [--operation-registry <JSON 数组>]] \
  [--receipt <receipt.json>] \
  --out <review.html> [--json-out <review.json>]
```

- 至少需要一个输出：`--out`（HTML）或 `--json-out`（Review JSON）。
- `--owner-pins` 与单项 pin 参数互斥。`--owner-pins` 使用 `eda-sentinel.owner-pins/1`，其中的 `operation_registry` 相对 pin 文件目录或 demo 根目录解析。
- 未显式提供 `--receipt` 时，使用 `runs/<id>/receipts/` 中按名称排序的最后一份，并在数据中标记 `receipt_origin: AUTO`。
- 报告始终包含冻结 Revision 的历史判定，并对 `run/native` 做一次只读工作工程观察；两者在数据与 UI 中分开。
- 输出路径必须显式、不得已存在、不得位于 task 或 run 证据目录内；文件采用原子创建，不覆盖历史 Receipt。
- 生成成功时退出 0，即使复算结论为 BLOCK 或 UNKNOWN；结论在输出 JSON 与 `verdict_exit_code` 中。生成失败（参数、路径、格式）退出 1。
- 报告离线、自包含；不发起网络请求，不在生成后持续监控工程。

Review 数据契约见 [REVIEW_DATA_CONTRACT.md](REVIEW_DATA_CONTRACT.md)，UI 架构见 [UI_ARCHITECTURE.md](UI_ARCHITECTURE.md)。

## demo verify

离线复验打包演示。退出 0 表示“与登记的预期一致”，不代表 Overall 一定 PASS。

```bash
python -m eda_sentinel demo verify --demo demos/A-approved-modification
```

输出包含逐项检查、完整 Receipt、pin 来源和观察问题。结果同时写到 demo 目录的 `VERIFY_RESULT.json`。
