# Design Brief

## 产品

EDA Sentinel 是 Agent-Centric EDA Flight Recorder。它记录 AI Agent 对 EasyEDA Pro 工程的设计意图、获批范围、实际操作、原生 Revision 和可复算 Design Receipt。Review UI 让工程师在离线环境中复核一次 Agent 工作是否可信。

当前 UI 是 P3-R1 的 Minimal Reference UI：功能完整、数据真实、交互可运行，但不代表最终视觉风格。P3-R2 负责 Visual Design、组件体系和前端交互重设计。

## 用户

- **PCB Engineer**：想知道 Agent 到底改了哪些器件字段，是否在批准范围内。
- **Hardware Design Reviewer**：想独立核对 Scope、Trace、Receipt 和证据缺口，不依赖 Agent 的叙述。
- **AI Agent Toolchain Developer**：想比较不同 Agent / MCP 客户端在同一任务上的行为与证据。

## 四个核心问题（必须一眼可答）

1. **AI 被要求做什么？**
   - Design Intent、Owner Approved Scope、Required Changes。
2. **AI 实际执行了什么？**
   - Revision 序列、Operation Evidence、MCP Action Trace（存在时）、实际 Semantic Delta。
3. **是否存在越权修改？**
   - Unauthorized Changes、Current / Historical Verdict、Overall Gate。
4. **问题在哪一步引入？**
   - OPERATION / INTERVAL / UNKNOWN 归因、Before/After Revision、证据引用。

## 必须展示的内容

| 区块 | 必须表达 |
|---|---|
| Review Overview | Task/Run、Overall / Current / Historical、Task Fulfillment、Scope Trust、Trace Trust、Unauthorized Changes、Evidence Gaps、Working Project 状态 |
| Intent & Scope | Design Intent、Approved Changes、Required Changes、实际 Semantic Delta、未完成要求、未授权修改 |
| Flight Timeline | Revision 序列、逐边变化、Operation Evidence、Before/After Revision、变化引入区间、OPERATION / INTERVAL / UNKNOWN |
| Semantic Change Inspector | Designator、Field、Before/After、Authorization、Evidence Localization、证据引用 |
| Design Receipt | Receipt SHA-256、Scope/Requirements Hash、Trace Head、Receipt Verification、证据来源与可信状态、独立复验命令 |

## 必须保留的 Trust 信息

这些信息不是装饰，不能为了视觉简化而删除或合并：

- **三个独立判定**：历史 Receipt、当前 Revision、Working Project。历史 PASS 不能被工作工程 drift 覆盖。
- **Stored Receipt 是声明，不是事实**：`MATCH` / `MISMATCH` / `MISSING` / `INVALID` / `NOT_CHECKED` 必须可见。
- **Scope Trust / Trace Trust**：`TRUSTED` / `UNTRUSTED` / `NOT_SUPPLIED`，`VERIFIED` / `UNVERIFIED` / `NOT_SUPPLIED`。
- **Evidence Gaps**：`BLOCKING` / `DEGRADED` / `INFO`，含 code 与 bounded detail。
- **Authorization 来源**：`APPROVED` / `UNAUTHORIZED` / `UNKNOWN` 必须来自数据，不得由 UI 自行比较 before/after。
- **静态快照声明**：报告生成时刻与“不持续监控生成后工程”的提示必须保留。
- **Owner pins 来源**：模拟夹具 / 外部 pins / 无 pins 必须可辨。
- **Working Project 是生成时观察**：不是实时状态，也不属于历史 Receipt。

## 视觉与交互方向（P3-R2 决定）

- 目标是“工程复核工具”，不是营销页、Dashboard 模板或聊天界面。
- 优先信息密度、可扫描性、可信度和层级；不追求装饰性动画。
- 允许重新设计布局、配色、字体（仅系统字体）、组件、空状态、badge、表格、时间线和详情展开。
- 保持离线、自包含、无网络依赖。
- 必须保留基础交互：五个区块切换、筛选、搜索、详情展开、Hash 查看/复制、Evidence 引用展开。
- 响应式只需在常见桌面宽度与窄窗口下可读，不做精细移动端适配。

## 技术边界

- 只修改 `eda_sentinel/review/assets/template.html`、`app.css`、`app.js`。
- 不修改 `eda_sentinel/review/builder.py`、`contract.py`、`render.py`、`review.schema.json`。
- 不修改 Core Engine、CLI、MCP、storage、model、easyeda、tests、demos。
- 不新增构建链、框架、CDN、外部字体或网络请求。
- 不使用 `innerHTML` 写入工程数据；所有用户字段用 `textContent` 或等价安全 API。
- 不新增“总判定”或把三个判定合并成一个 badge。
- 不自动批准 Agent 提案，不覆盖历史 Receipt。

## P3-R2 交付建议

1. 新的页面骨架、视觉层级与组件样式。
2. 保持 `eda-sentinel.review/1` 数据绑定；必要时更新 `app.js` 以匹配新 DOM。
3. 在 A/B/C/C2 与 D–I 预览上自测所有状态。
4. 提供一份简短的设计说明：布局决策、组件、颜色/字体 token、响应式策略。
5. 不修改 Backend / Schema / Tests；如确需新增数据字段，先与 P3-R3 协调。
