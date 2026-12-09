# UI Architecture

## 定位

EDA Sentinel 是 Agent-Centric EDA Flight Recorder：记录 AI 被要求做什么、实际执行了什么、是否发生越权修改，以及问题在哪一步引入。

目标用户：

- PCB Engineer：复核 Agent 对设计文件的实际改动。
- Hardware Design Reviewer：独立检查批准范围、证据完整性和回执。
- AI Agent Toolchain Developer：验证 Agent、MCP 客户端与编辑器之间的行为一致性。

UI 是离线 Review UI，不是 PCB Editor、3D Viewer 或通用 AI Chatbot。它不重新实现 Policy Engine，也不把静态报告伪装成实时监控。

## 四个核心问题

| 问题 | 主要数据 | 页面 |
|---|---|---|
| AI 被要求做什么？ | `intent`、`intent_scope.design_intent`、`intent_scope.approved_scope` | Intent & Scope |
| AI 实际执行了什么？ | `timeline.revisions`、`timeline.edges[].operations`、`changes` | Flight Timeline |
| 是否存在越权修改？ | `overview.unauthorized_changes`、`authorization`、`overview.overall` | Overview / Semantic Changes |
| 问题在哪一步引入？ | `localization`（OPERATION / INTERVAL / UNKNOWN）、`timeline.edges` | Flight Timeline / Semantic Changes |

## 数据流

```
Task / Run / Revision / Trace / Receipt
        │
        ▼
Core Engine: audit / verify_trace / fulfillment / working project
        │
        ▼
eda_sentinel/review/builder.py        read-only, no second policy engine
        │
        ▼
Review Data Contract  eda-sentinel.review/1
  eda_sentinel/review/review.schema.json
        │
        ▼
eda_sentinel/review/render.py
  template.html + app.css + app.js + embedded JSON
        │
        ▼
one self-contained offline HTML file
```

## 模块职责

| 模块 | 职责 |
|---|---|
| `eda_sentinel/review/builder.py` | 读取 Task/Run/Revision/Trace/Receipt，复用 Core Engine，组装版本化 Review 文档；不写任何证据文件 |
| `eda_sentinel/review/contract.py` | 加载 JSON Schema，执行结构校验与语义一致性校验 |
| `eda_sentinel/review/render.py` | 将 Review 文档、CSS、JavaScript 内联到单一 HTML；转义 `</script>` 边界 |
| `eda_sentinel/review/assets/template.html` | 页面骨架与固定区块；只包含四个占位符 |
| `eda_sentinel/review/assets/app.css` | 参考样式；MiniMax 可在 P3-R2 重做 |
| `eda_sentinel/review/assets/app.js` | 数据绑定、筛选、展开、Hash 查看；只读渲染，不计算判定 |
| `eda_sentinel/cli.py` | `report build` 入口；输出路径安全检查；原子创建 |
| `tools/build_review_demos.py` | 生成 A/B/C/C2 与额外状态的 DEMO_DATA / PREVIEW |

## 数据契约

- 版本：`eda-sentinel.review/1`。
- 机器可读定义：`eda_sentinel/review/review.schema.json`。
- 字段说明：`REVIEW_DATA_CONTRACT.md`。
- 生成时始终经过 `validate_review()`；结构或语义不一致会拒绝生成。
- UI 只读取以下判定字段，不自行推导：
  - `overview.overall`、`overview.current`、`overview.history`
  - `overview.task_fulfillment`
  - `overview.scope_trust`、`overview.trace_trust`
  - `overview.evidence_gaps`
  - `changes[].authorization`、`changes[].authorization_basis`
  - `receipt.verification`
  - `overview.working_project.overall`

## 历史回执与当前工作工程

报告同时表达三个不同对象：

1. **Historical receipt**：`overview.overall` / `current` / `history`，来自冻结 Revision 的 `audit()` 复算。
2. **Stored receipt**：`receipt.stored` 与 `receipt.verification`，是外部保存的声明，可能是 `MATCH`、`MISMATCH`、`MISSING`、`INVALID` 或 `NOT_CHECKED`。
3. **Working project**：`overview.working_project`，是生成报告时对 `run/native` 的一次只读观察，可能是 `MATCH`、`SAVE_NOISE`、`SEMANTIC_DRIFT`、`UNVERIFIABLE` 或 `NOT_AVAILABLE`。

三者不得合并成一个“总判定”。历史 PASS 不会被工作工程 drift 覆盖；stored receipt 不匹配也不会重写历史复算结果。UI 用独立卡片、独立 badge 和显式 notice 表达差异。

## 信任边界

- 没有可信 Owner pins 时，Scope Trust 为 `UNTRUSTED` 或 `NOT_SUPPLIED`，Authorization 只能是 `UNKNOWN`。
- 没有外部 trace head 时，操作证据只能支持 `INTERVAL`，不能升级为 `OPERATION`。
- 缺失 observation、不可比 Snapshot、缺失 receipt 均显式表示为 gap；不会填入推测值。
- `task/approval/pins.json` 与 `run/trace.head` 只是工作区提示，标记为 `UNTRUSTED_HINT`；外部 pins 标记为 `OWNER_PIN`。
- 报告生成时明确标记：静态快照，不持续监控生成后的工程。

## 离线与安全

- 仅使用 Python 标准库与原生 HTML/CSS/JavaScript。
- 不依赖网络、CDN、字体服务、Electron 或构建链。
- CSP：`default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:`。
- UI 不使用 `innerHTML` 写入工程数据；所有用户字段经 `textContent` 渲染。
- 嵌入 JSON 将 `<`、`>`、`&`、U+2028、U+2029 转义为 `\uXXXX`，防止提前闭合 `<script>`。
- `report build` 只读任务与运行证据；输出路径必须显式给出、不得已存在、不得位于 task 或 run 证据目录内；使用原子创建。

## 非目标

- 不重新实现 Policy Engine、Scope 校验或 Receipt 复算。
- 不提供 PCB 编辑、3D 查看、通用聊天或在线协作。
- 不自动批准 Agent 提案。
- 不覆盖历史 Receipt。
- 不在 P3-R1 决定最终视觉风格、品牌、字体、动画或精细 Responsive Layout。

## 测试

- `tests/test_review.py` 覆盖：
  - A/B/C/C2 的 UI 数据与 Core Engine Receipt 完全一致；
  - JSON 与 HTML 嵌入数据一致；
  - 无 pins、receipt 不匹配、working drift、缺失 observation、缺失 receipt；
  - 特殊字符转义；
  - 输出路径安全；
  - 生成过程只读；
  - Contract 结构/语义拒绝。
- 浏览器验证覆盖五个页签、筛选、详情展开、Hash 显示与四个主 Demo。

## P3-R2 交接

MiniMax 只需修改三个前端资产文件：

- `eda_sentinel/review/assets/template.html`
- `eda_sentinel/review/assets/app.css`
- `eda_sentinel/review/assets/app.js`

数据契约、Core Engine、builder、renderer、schema、tests 与 demos 不允许修改。详见 `design-handoff/FRONTEND_MAP.md`。
