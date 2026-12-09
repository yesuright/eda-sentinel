# EDA Sentinel

**Development Preview · Experimental**

EDA Sentinel 是面向 EasyEDA Pro Agent 编辑的工程证据档案（Engineering Evidence Dossier）。它保存 Design Intent、Owner 批准的 Scope、操作 Trace 和原生 Revision，并从冻结的原生证据重新计算 Design Receipt。工程师可以用 Flight Timeline 追踪修改，确认是否越权，以及证据能把问题定位到哪一步。

工具当前覆盖单原理图页和单 PCB 的 EPRJ3 文件夹工程，以及器件属性、封装引用、位置和焊盘网络等指定字段。电气正确性、ERC/DRC、工业级安全隔离及制造放行均在本预览的能力范围之外。

## P3-R4 双语离线 Demo

克隆仓库后，直接双击 `review-demo/index.html`，即可打开 10 个已生成的自包含 HTML。索引和报告根据浏览器偏好选择简体中文或 English，可在页面内手动切换。报告的语言选择器在主题按钮旁边。示例中的审批使用模拟 Owner pins。 [最终 Demo 文件](review-demo/) · [中文入口](review-demo/index.html?lang=zh-CN) · [English entry](review-demo/index.html?lang=en)

从原生夹具重新生成 10 个场景并打开索引需要 Python 3.11+。在仓库根目录运行：

```sh
python -m tools.build_review_demos --work build/review-work --out build/review-demos --open
```

![P3-R4 场景 B 的简体中文总览实拍，显示历史复算 BLOCK、已存回执 MATCH 和工作工程 BLOCK](review-demo/screenshots/B-overview-zh-CN-viewport.png)

![P3-R4 English Overview for Scenario B, showing separate Core, stored receipt and working-project results](review-demo/screenshots/B-overview-en-viewport.png)

界面翻译显示文案和解释。位号、原生字段、哈希、命令、原始 JSON 和核心判定码沿用原始值。报告和演示均可在断网状态下浏览。 [双语操作与复验说明 / Bilingual review guide](REVIEW_LOCALIZATION.md)

## CLI 快速开始

需要 Git 和 Python 3.11+。以下命令可在 Windows PowerShell 和 Linux shell 运行。离线演示和测试使用 Python 标准库。

```sh
git clone https://github.com/yesuright/eda-sentinel.git
cd eda-sentinel
python -m eda_sentinel --help
python -m eda_sentinel demo verify --demo demos/A-approved-modification
python -m eda_sentinel demo verify --demo demos/B-unauthorized-side-effect
python -m eda_sentinel demo verify --demo demos/C-incomplete-evidence
python -m eda_sentinel demo verify --demo demos/C2-unauthorized-despite-gap
python -m unittest discover -s tests -v
```

| 演示 | 场景 | 复算结果 |
|---|---|---|
| A | R11 从 10k 改为 12k，范围审批和操作证据齐全 | PASS |
| B | 同时发生未批准的 PCB 位移 | BLOCK |
| C | 存在批准的修改，操作证据缺失 | UNKNOWN |
| C2 | 操作证据缺失，仍可确认未批准的封装变化 | BLOCK |

`demo verify` 退出 0 表示复算符合演示的预期判定。四个演示使用项目自建的原生格式夹具与模拟 Owner pins。A 的 readback 来自离线原生文件读取。公开测试会跳过需要独立审查包的真实跨工程对照。

## 工程审查界面

`report build` 从实际 Task、Run、Revision、Trace 和 Receipt 生成版本化 Review 数据和单文件离线 HTML。Gateboard 分别显示历史 Overall 复算、Stored Receipt 校验和工作工程判定。Flight Timeline 按 Revision Edge 展示授权状态、证据缺口和 Core 给出的 OPERATION / INTERVAL / UNKNOWN 归因。Semantic Change Inspector 支持按授权、字段及搜索词筛选，并可展开原生证据引用。

```sh
python -m eda_sentinel report build \
  --task demos/A-approved-modification/task \
  --owner-pins demos/A-approved-modification/owner-pins/pins.json \
  --out review-A.html --json-out review-A.json
```

生成的 HTML 可直接用浏览器打开，无网络、无 CDN、无构建链。报告在生成时标记为静态快照；它不会持续监控生成后的工程。

| Core Overall | 含义 | 示例 |
|---|---|---|
| PASS | 已核实范围、所需结果和判定所需证据 | A |
| BLOCK | 已确认越权变更，或任务要求未满足 | B、C2 |
| UNKNOWN | 当前证据不足以作出通过或阻止判定 | C、D |

E/G 展示 Stored Receipt MISMATCH，F 同时展示历史 PASS 与工作工程 BLOCK。D–I 的额外输入由生成命令放在 `--work` 下，复验这些场景时以该目录为路径基准。 [Review Data Contract](REVIEW_DATA_CONTRACT.md) · [UI Architecture](UI_ARCHITECTURE.md)

P3-R1 Reference UI、Review Data 和供 MiniMax 使用的原始设计交接保存在历史目录。 [P3-R1 / P3-R2 Design Handoff](design-handoff/)

## MCP Server（P2-R2）

仓库包含一个轻量 stdio MCP Server，复用现有 CLI / Core Engine，不另建 Policy Engine：

```sh
python -m eda_sentinel.mcp_server --root . --owner-pins-dir owner-pins
```

Codex 支持受信任项目配置或单次调用配置。ZCode 工作区需要完成文件夹信任和 MCP 声明准入。 [Codex 接入](CODEX_INTEGRATION.md) · [ZCode 接入](ZCODE_INTEGRATION.md)

13 个 MCP 工具覆盖 Task/Baseline、Run、受控 Native/Editor 操作、Snapshot、Semantic Diff、核验、Design Receipt 与 UNKNOWN/INTERVAL/OPERATION 证据定位。 [工具合约](MCP_TOOL_CONTRACTS.md) · [MCP 架构](MCP_ARCHITECTURE.md)

关键限制：

- 没有 Approval 工具。Agent 的 Design Intent 只是提案，Owner 仍通过 `scope import` 在 MCP 之外批准。
- Scope 摘要与 Trace Head 只从 `--owner-pins-dir` 读取，不接受 Agent 在工具参数中自带。
- 没有通用 Shell 或任意文件读写工具；所有路径限制在 `--root` 下。
- `editor_step` 的 EasyEDA API 代码受工程、大小、超时和身份约束，并保存代码摘要；它不是 OS Sandbox。
- MCP Action Trace 用操作系统文件锁协调多会话追加。重连时校验链头，缺失或损坏的已建立记录会报错。
- `verify` 只读复算任务与运行证据。`receipt_save` 显式保存新的历史回执并保留任何不同的现有回执。`receipt_get` 逐字节复验。
- `apply_native_operation` 是面向夹具/CI 的确定性原生格式适配器；真实编辑器修改使用 `editor_step`。

| 运行证据 | 状态 |
|---|---|
| Codex + GPT-6.2 Sol | P2-R2 真实模型 MCP 流程 PASS。模拟 Owner 预先冻结批准范围，自有原生夹具只发生获批的 R11 Value 变化，回执和操作级定位通过。 |
| ZCode + OpenCode Go | P2-R2 实测 `opencode-go-messages / deepseek-v4.1-flash`。工作区信任后重载恢复 MCP 注册，同一夹具任务、回执复验和操作级定位均通过，与 Codex 语义一致。 |
| 确定性协议与策略 | Windows 和 Linux CI 均复跑，A/B/C/C2 为 PASS / BLOCK / UNKNOWN / BLOCK。 |
| 真实 JLCEDA Pro 编辑器 | P2-R1 记录了 MCP `editor_step` 和回读，P2-R2 使用离线原生格式夹具。 |

## 验收命令

- `verify` 检查当前工作工程和最后一份记录的 Snapshot。退出码为 PASS `0`、BLOCK `2`、UNKNOWN `3`，或命令与输入装载错误 `1`。最终工作工程结论见 JSON 的 `overall` 和 `working_project`。
- `receipt check` 使用冻结的 Revision、Trace 和独立 pins 逐字节复验历史回执。历史回执可在工作工程离线或缺失时复验。
- `editor step` 在调用 EasyEDA Pro 前核对工作工程与上一 Revision。真实编辑器操作需要已安装的 EasyEDA Pro CLI。

## Trust Model 与技术边界

真实审批由 Owner 独立保管并交付 Scope、Requirements、Trace Head 和 Registry 的 pins。Stored Receipt 是需要复验的声明。历史判定基于冻结的 Revision，工作工程判定基于报告生成时的观察。产品覆盖范围以已声明的单页原理图和单 PCB 原生字段为准，ERC/DRC 与制造放行由独立流程负责。 [Trust Model](TRUST_MODEL.md) · [CLI Reference](CLI_REFERENCE.md) · [Roadmap](ROADMAP.md)

## 许可

项目源码、文档和项目自建演示夹具采用 MIT。EasyEDA Pro 客户端、服务和器件库按其各自条款提供。 [MIT License](LICENSE) · [EasyEDA Terms](https://easyeda.com/page/legal)
