# EDA Sentinel · MiniMax Design Handoff

本目录是 P3-R2（MiniMax M4 / Qoder）的独立设计输入。无需启动 MCP、EasyEDA、真实 Agent 或历史测试。

## 先看什么

1. `DESIGN_BRIEF.md` — 产品定位、四个核心问题、必须保留的 Trust 信息。
2. `DATA_CONTRACT.md` — 前端只需要的字段、枚举与使用规则。
3. `FRONTEND_MAP.md` — 允许修改的文件、数据绑定、渲染与预览命令。
4. `PREVIEW/index.html` — 直接打开所有状态的本地预览。
5. `DEMO_DATA/index.json` — 样例清单与预期判定。

## 直接预览

双击 `PREVIEW/index.html`，或直接打开任意样例：

- `PREVIEW/A.html` — 完整批准，PASS
- `PREVIEW/B.html` — 未批准副作用，BLOCK
- `PREVIEW/C.html` — 缺失操作证据，UNKNOWN
- `PREVIEW/C2.html` — 缺失证据仍有越权，BLOCK
- `PREVIEW/D-no-trusted-pins.html` — 无可信 Owner pins，UNKNOWN
- `PREVIEW/E-receipt-mismatch.html` — Receipt 不匹配，历史复算 PASS
- `PREVIEW/F-working-project-drift.html` — 工作工程 drift，历史 PASS / 工作工程 BLOCK
- `PREVIEW/G-partial-observation.html` — 缺失 observation，UNKNOWN
- `PREVIEW/H-special-characters.html` — 特殊字符，PASS
- `PREVIEW/I-receipt-missing.html` — 缺失 stored receipt，PASS

每个 HTML 都是自包含文件：CSS、JavaScript 和 Review JSON 全部内联，不依赖网络、CDN、字体服务或构建链。

## 样例说明

- `DEMO_DATA/*.review.json` 是完整的前端数据；`PREVIEW/*.html` 是同一数据加当前参考 UI。
- A/B/C/C2 来自仓库内 `demos/`。额外状态在生成时使用 scratch 目录，因此 JSON 里的 `source.*_path` 只是显示标签，不要求 MiniMax 解析或访问。
- Owner pins 是模拟夹具，不是真实审批权威。
- `REVIEW_SCHEMA.json` 是 `eda-sentinel.review/1` 的 JSON Schema 副本；权威文件是 `eda_sentinel/review/review.schema.json`。

## 不要做什么

- 不修改 Core Engine、builder、renderer、schema、tests 或 demos。
- 不在前端重新计算 Authorization、Fulfillment、Overall 或 Receipt Verification。
- 不引入网络请求、CDN、外部字体、Electron 或大型框架。
- 不删除静态快照声明、Trust badges、Evidence Gaps 或历史/工作工程分离。

详细边界见 `FRONTEND_MAP.md`。
