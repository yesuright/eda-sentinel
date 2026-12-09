# EDA Sentinel

**Development Preview · Experimental**

EDA Sentinel 是面向 EasyEDA Pro 的 Agent 工程编辑飞行记录器。它保存 Design Intent、Owner 批准的 Scope、操作 Trace 和原生 Revision，并从原生工程重新计算 Design Receipt，供工程师复核修改范围和证据完整性。

工具当前覆盖单原理图页和单 PCB 的 EPRJ3 文件夹工程，以及器件属性、封装引用、位置和焊盘网络等指定字段。电气正确性、ERC/DRC、工业级安全隔离及制造放行均在本预览的能力范围之外。

## 快速开始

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

## MCP Server（P2-R1）

仓库包含一个轻量 stdio MCP Server，复用现有 CLI / Core Engine，不另建 Policy Engine：

```sh
python -m eda_sentinel.mcp_server --root . --owner-pins-dir owner-pins
```

ZCode 可直接使用仓库内的 `.zcode/config.json`。首次使用时可能需要在 **Settings → MCP** 中准入/连接 `eda-sentinel`；Codex 配置见 [CODEX_INTEGRATION.md](CODEX_INTEGRATION.md)。

MCP 工具覆盖 Task/Baseline、Run、受控 Native/Editor 操作、Snapshot、Semantic Diff、Current/Historical/Overall Verification、Design Receipt 与 UNKNOWN/INTERVAL/OPERATION 证据定位。12 个工具、参数、错误码与信任边界见 [MCP_TOOL_CONTRACTS.md](MCP_TOOL_CONTRACTS.md) 和 [MCP_ARCHITECTURE.md](MCP_ARCHITECTURE.md)。

关键限制：

- 没有 Approval 工具。Agent 的 Design Intent 只是提案，Owner 仍通过 `scope import` 在 MCP 之外批准。
- Scope 摘要与 Trace Head 只从 `--owner-pins-dir` 读取，不接受 Agent 在工具参数中自带。
- 没有通用 Shell 或任意文件读写工具；所有路径限制在 `--root` 下。
- `editor_step` 的 EasyEDA API 代码受工程、大小、超时和身份约束，并保存代码摘要；它不是 OS Sandbox。
- MCP Action Trace 是哈希链，记录实际工具、参数摘要、结果、错误和代码摘要；`server_status` 可读链头。
- `apply_native_operation` 是面向夹具/CI 的确定性原生格式适配器；真实编辑器修改使用 `editor_step`。

实测：确定性 MCP Client 通过 initialize/tools/list/tools/call、无效参数、中断、重复提交、未批准变更、证据缺失和跨 Task/Run 绑定测试；真实 JLCEDA Pro 4.1.126 通过 MCP `editor_step` 将 R11 从 12k 改为 15k，Receipt 独立复算 PASS。ZCode 新会话的 Workspace MCP 准入被客户端拦截，未完成真实模型调用；最小接入步骤见 [ZCODE_INTEGRATION.md](ZCODE_INTEGRATION.md)。

## 验收命令

- `verify` 检查当前工作工程和最后一份记录的 Snapshot。退出码为 PASS `0`、BLOCK `2`、UNKNOWN `3`，或命令与输入装载错误 `1`。最终工作工程结论见 JSON 的 `overall` 和 `working_project`。
- `receipt check` 使用冻结的 Revision、Trace 和独立 pins 逐字节复验历史回执。历史回执可在工作工程离线或缺失时复验。
- `editor step` 在调用 EasyEDA Pro 前核对工作工程与上一 Revision。真实编辑器操作需要已安装的 EasyEDA Pro CLI。

命令参数、外部 pins 和支持范围见 [CLI Reference](CLI_REFERENCE.md) 与 [Trust Model](TRUST_MODEL.md)。后续开发见 [Roadmap](ROADMAP.md)。

## 许可

项目源码、文档和项目自建演示夹具采用 MIT。EasyEDA Pro 客户端、服务和器件库按其各自条款提供。 [MIT License](LICENSE) · [EasyEDA Terms](https://easyeda.com/page/legal)
