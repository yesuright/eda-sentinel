# Architecture

```
原生工程目录
  -> ProjectSnapshot       语义字段 + 原始文件摘要 + 完整度
  -> SemanticDelta         相邻 Revision 的精确差异
  -> PolicyVerdict         current / history 的授权判定
  -> TaskFulfillment       独立 Required Changes 的满足情况
  -> OverallVerdict        独立总体门禁与退出码
  -> DesignReceipt         可离线字节复算的完整声明
```

## 模块

| 模块 | 职责 |
|---|---|
| `eda_sentinel/model.py` | 数据契约、字段身份、确定性 JSON、Snapshot/Revision/Receipt、退出码映射 |
| `eda_sentinel/easyeda.py` | EPRJ3 原生目录的保守投影；解析记录、文档 inventory、Pad-to-Net、UNKNOWN 边界 |
| `eda_sentinel/engine.py` | 授权、历史、总体门禁、Task Fulfillment、Trace 链校验、归因、Replay |
| `eda_sentinel/storage.py` | Task/Run 目录、Native 复制、Revision 捕获、Trace 持久化、等待落盘 |
| `eda_sentinel/editor.py` | EasyEDA Pro CLI 适配器；一次 open/invoke/close，目标身份校验 |
| `eda_sentinel/cli.py` | 统一命令行入口、pin 装载、Receipt 复算与离线验收、Demo 复验、Review 报告生成 |
| `eda_sentinel/review/` | `eda-sentinel.review/1` 数据契约、只读 Review builder、JSON Schema 校验、自包含 HTML renderer 与三个前端资产 |
| `tools/run_regressions.py` | 29 + 13 + 8 + Demo + 单元测试的统一回归运行器 |
| `tools/build_review_demos.py` | 生成 A/B/C/C2 与额外 Review 状态的 DEMO_DATA / PREVIEW |

## 数据流

1. `task create` 复制原生文件到 `task/baseline`，计算 Snapshot。
2. `intent create` 写 Agent 提案。
3. `scope import` 校验外部摘要、Approver 分离和基线的精确 delta。
4. `run start` 复制 baseline 到 `runs/<id>/native`，捕获 R00。
5. `editor step` 或 `run snapshot` 产生不可变 `revisions/Rxx`。
6. `run record` 写链式 Operation；`observations/NN.json` 保存原始结果。
7. `verify` 重新读取每个 Revision 的原生文件，重建 Snapshot，复算 Verdict、Fulfillment、Overall 和 Receipt。
8. `receipt check` 用同一路径重算并与保存的 Receipt 做字节比较。
9. `report build` 复用上述复算，生成版本化 Review 数据；可选地内联为单文件离线 HTML。生成只读，不写入 Task/Run 证据目录。

## Review UI

- UI 只读取 `eda-sentinel.review/1`，不自行比较 before/after，也不重新实现 Policy Engine。
- `overview.overall`、`working_project.overall` 与 `receipt.stored` 是三个独立对象，UI 不合并成单一“总判定”。
- 缺失证据以 `null`、空数组和 `evidence_gaps` 显式表示；不填推测值。
- 前端资产位于 `eda_sentinel/review/assets/`，通过 `report build` 内联；无网络、无 CDN、无构建链。

## 不可变性与复算

- Revision 目录一旦写入不再修改；每个 Snapshot 的 `snapshot_hash` 同时绑定语义、完整度、文件摘要和工程身份。
- Receipt 不保存“结论文件摘要”，而是保存足以重算的输入引用：Revision ID、Snapshot/Semantic Hash、scope/requirements 摘要、trace head。
- 验证器总是从 `revisions/Rxx` 的原生字节重建 Snapshot；`revisions.json`、`trace.head` 只是提示，不作为可信输入。
- 保存噪声（换行、时间戳、ticket）不进入 Semantic Hash，但会改变 Snapshot Hash，因此仍保留原始证据身份。

## 确定性

- JSON：UTF-8、无 BOM、排序键、紧凑分隔符、无非有限数字、精确单 LF 结尾。
- 所有哈希为 SHA-256。
- 回归 fixture 由固定记录生成，语义与预期在 `tests/GROUND_TRUTH.json` 中预登记。
- Operation ID 采用 `uuid5(task, run, sequence)`，跨 Task 不冲突。

## 覆盖边界

支持：单原理图页、单 PCB 的 EPRJ3 文件夹工程；Value、Supplier Part、Device、Footprint Reference、X/Y、Angle、Layer、Locked、Pad-to-Net、文档 inventory。

不覆盖：多页/多板、Panel 几何、库内部定义、电气连通性验证、ERC/DRC、制造数据、变体、真实权限隔离、操作系统级访问控制。

## 失败即证据

- 无法解析的原生文件、重复文档、未解出的器件身份 → 对应 Snapshot 不可比较并记录 UNKNOWN。
- Trace 链断裂、head 不匹配、UUID 重复、观察哈希不符 → 精确归因失效，但原生 Revision 中的已确认违规仍保留为 BLOCK。
- 缺失证据不会把结果升级为 PASS；只会降级为 UNKNOWN 或保留 BLOCK。
