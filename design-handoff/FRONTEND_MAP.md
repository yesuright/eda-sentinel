# Frontend Map

## 允许直接修改

只有这三个文件：

```
eda_sentinel/review/assets/template.html
eda_sentinel/review/assets/app.css
eda_sentinel/review/assets/app.js
```

可以在 `app.js` 内新增渲染函数、组件和交互；可以在 `template.html` 内重组页面骨架；可以在 `app.css` 内重做全部视觉。

## 不允许修改

Backend / Core：

```
eda_sentinel/model.py
eda_sentinel/easyeda.py
eda_sentinel/engine.py
eda_sentinel/storage.py
eda_sentinel/editor.py
eda_sentinel/cli.py
eda_sentinel/mcp_common.py
eda_sentinel/mcp_server.py
eda_sentinel/mcp_tools.py
```

Review 生成与契约：

```
eda_sentinel/review/builder.py
eda_sentinel/review/contract.py
eda_sentinel/review/render.py
eda_sentinel/review/review.schema.json
eda_sentinel/review/__init__.py
```

测试、夹具、生成器：

```
tests/*
demos/*
tools/*
```

数据样例：

```
design-handoff/DEMO_DATA/*
design-handoff/PREVIEW/*
```

`DEMO_DATA` 与 `PREVIEW` 是生成产物，不要手改。需要新状态时使用 `tools/build_review_demos.py` 或 `report build` 重新生成。

## HTML / CSS / JavaScript 关系

`render.py` 把三个资产内联进一个 HTML：

```
template.html
  {{TITLE}}  -> 页面标题
  {{CSS}}    -> app.css
  {{DATA}}   -> Review JSON（转义 < > & U+2028 U+2029）
  {{JS}}     -> app.js
```

- 最终文件是单文件、自包含、可离线打开。
- CSP 禁止网络：`default-src 'none'`，只允许内联 style/script 与 `data:` 图片。
- 不新增外部 `<link>`、`<script src>`、字体、图片或 `fetch`。
- `app.js` 从 `#review-data` 读取 JSON：

```js
const data = JSON.parse(document.getElementById("review-data").textContent);
```

- 所有工程字段必须用 `textContent` / `createTextNode` 渲染；不得用 `innerHTML` 写入数据。
- 如果重写 `app.js`，保留 `data-copy` 与 `data-reveal` 的 Hash 交互约定（或同步更新事件处理）。
- 如果重写 `template.html`，保留 `id="review-data"`，否则数据无法加载。

## 当前页面骨架（可重排，但需保留数据入口）

```
header
  brand / static snapshot notice
main
  hero
    title / meta / verdict row
  global-notices
  four core questions
  tabs
  panels:
    overview
    intent
    timeline
    changes
    receipt
footer
  static report statement / schema
```

### 当前 ID 与绑定

如果保留现有 `app.js`，这些 ID 必须存在；如果重写 `app.js`，可改名但必须保留同等数据绑定。

| 区域 | ID / 选择器 |
|---|---|
| 标题 | `#generated-at`, `#review-title`, `#review-meta` |
| 判定 | `#verdict-row` |
| 四问 | `#q-requested`, `#q-executed`, `#q-unauthorized`, `#q-located` |
| 通知 | `#global-notices` |
| 页签 | `[data-tab]`（`id=tab-overview` 等），`[data-panel]` |
| Overview | `#overview-verdicts`, `#overview-trust`, `#overview-fulfillment`, `#overview-working`, `#overview-unauthorized`, `#overview-gaps`, `#overview-run` |
| Intent | `#intent-objective`, `#intent-scope-trust`, `#intent-approved`, `#intent-required`, `#intent-final`, `#intent-unfulfilled`, `#intent-unauthorized` |
| Timeline | `#timeline-level`, `#timeline-search`, `#timeline-revisions`, `#timeline-edges` |
| Changes | `#change-authorization`, `#change-field`, `#change-search`, `#change-count`, `#change-list` |
| Receipt | `#receipt-verification`, `#receipt-hashes`, `#receipt-anchors`, `#receipt-recheck`, `#receipt-sources`, `#receipt-limitations`, `#receipt-raw`, `#receipt-stored-raw`, `#receipt-recomputed-raw` |
| Footer | `#footer-schema` |

## 本地渲染与预览

### 直接打开

双击 `design-handoff/PREVIEW/index.html`，或打开任意样例 HTML。无需服务器、MCP、EasyEDA 或 Python。

### 从真实 Demo 生成

```sh
python -m eda_sentinel report build \
  --task demos/A-approved-modification/task \
  --owner-pins demos/A-approved-modification/owner-pins/pins.json \
  --out build/A.html --json-out build/A.json
```

输出路径不得已存在，也不得位于 task/run 证据目录内。

### 可选本地服务器

如果浏览器对本地文件有限制：

```sh
python -m http.server 8000
```

然后访问 `http://127.0.0.1:8000/design-handoff/PREVIEW/A.html`。

### 重新生成全部样例

```sh
python -m tools.build_review_demos --work <scratch-dir> --out <output-dir>
```

会生成 `DEMO_DATA/`、`PREVIEW/`、`REVIEW_SCHEMA.json`。不要直接用该命令覆盖仓库中的 `design-handoff/`，除非你确实要更新样例数据。

### 测试

```sh
python -m unittest tests.test_review -v
python -m unittest discover -s tests -v
```

## 必须保留的功能

- 五个区块：Overview、Intent & Scope、Flight Timeline、Semantic Changes、Design Receipt。
- 四个核心问题。
- 三个独立判定：Historical、Current、Working Project。
- Stored Receipt 状态：`MATCH` / `MISMATCH` / `MISSING` / `INVALID` / `NOT_CHECKED`。
- Scope Trust、Trace Trust、Evidence Gaps、Authorization。
- 静态快照声明与生成时间。
- 基础交互：
  - 页签切换；
  - Change Authorization / Field 筛选与搜索；
  - Timeline Attribution 筛选与搜索；
  - Evidence / Operation 详情展开；
  - Hash 短显示、完整查看与复制。

## 必须保留的数据绑定

- `changes[].authorization` 直接决定授权显示，不得由 before/after 重新推导。
- `overview.evidence_gaps` 直接决定缺口显示，不得隐藏或合并。
- `receipt.verification` 直接决定 Receipt 状态。
- `overview.working_project.overall` 与 `overview.overall` 分开显示。
- `localization.level` 直接决定 OPERATION / INTERVAL / UNKNOWN。
- 缺失字段（`null`）显示为“不可用 / 缺失”，不要填默认值。

## 自测清单

1. A：Overall/Current/Historical = PASS，Fulfilled，Receipt MATCH。
2. B：BLOCK，存在 1 条 UNAUTHORIZED，归因 INTERVAL。
3. C：UNKNOWN，Trace NOT_SUPPLIED，Evidence Gaps 可见。
4. C2：BLOCK，同时显示缺失 trace 与未授权 footprint。
5. D：Scope UNTRUSTED，Receipt NOT_CHECKED，无 APPROVED 误标。
6. E：Receipt MISMATCH 的 BLOCKING notice，历史判定仍按复算显示。
7. F：历史 PASS，Working Project BLOCK / SEMANTIC_DRIFT，两者分开。
8. G：Observation 缺失，Operation unusable/unverified，Trace UNVERIFIED。
9. H：`<script>`、`<img>`、引号、U+2028 只作为文本显示，不执行、不改布局。
10. I：Receipt MISSING，历史判定仍可复算。
11. 五个页签、筛选、展开、Hash 查看/复制均可用。
12. 页面无网络请求、无外部资源、无 `innerHTML` 数据写入。

## 交付时说明

请在 P3-R2 交付中附一份简短说明：

- 新的布局与信息层级；
- 颜色、字体、间距 token；
- 组件清单；
- 响应式策略；
- 对 `app.js` 的改动范围；
- 是否保留现有 ID 与 `data-copy` / `data-reveal` 约定。
