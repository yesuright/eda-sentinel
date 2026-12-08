# EDA Sentinel · Operational MVP

EDA Sentinel 是一个面向 Agent 编辑 EDA 工程的**证据与验收工具**。它把一次设计修改拆成可独立复核的五段：Design Intent、Owner 批准的 Scope、受控操作 Trace、原生 Revision、Design Receipt。验证器从 EasyEDA Pro 的原生工程目录重新计算语义状态，而不是读取执行方写下的“通过”结论。

本项目只覆盖“允许改什么、实际改了什么、证据是否足以支撑结论”。它不验证电路是否正确，不做 ERC/DRC 签核，不证明制造就绪，也不是操作系统沙箱。

## 快速开始

要求 Python 3.11+，核心只使用标准库。`lceda-pro` CLI 只在真实编辑器采集时需要。

```bash
cd product
python -m eda_sentinel --help
```

一次完整任务：

```bash
# 1. 创建 Task 与 Baseline Snapshot
python -m eda_sentinel task create \
  --project /path/to/MyBoard --task-id T-001 \
  --objective "把 R11 从 10k 改为 12k" --executor agent \
  --out work/T-001 --project-id my-board

# 2. Agent 生成供 Owner 审查的 Design Intent
python -m eda_sentinel intent create --task work/T-001 \
  --file work/T-001/intent.json --review-md work/T-001/INTENT.md

# 3. Owner 独立批准 Scope，并通过可信通道提供 scope 摘要
python -m eda_sentinel scope import --task work/T-001 \
  --file owner/approved-scope.json \
  --expect-sha256 <owner-held-scope-sha256> \
  --requirements owner/required-changes.json \
  --requirements-sha256 <owner-held-requirements-sha256>

# 4. 开始 Run
python -m eda_sentinel run start --task work/T-001 --run-id run-01

# 5. 受控 Editor API 操作（打开、执行、关闭、等待落盘、快照、记录）
python -m eda_sentinel editor step --run work/T-001/runs/run-01 \
  --code-file steps/change_value.js --action SCH_SourcePrimitiveComponent.update \
  --claims work/T-001/runs/run-01/claims.json \
  --wait value:R11=12k --wait-timeout 40

# 6. 独立复算 Receipt（scope、trace head、registry 由 Owner 提供）
python -m eda_sentinel verify --task work/T-001 --run work/T-001/runs/run-01 \
  --scope-sha256 <owner-held-scope-sha256> \
  --trace-head <owner-held-trace-head> \
  --operation-registry owner/registry.json \
  --requirements-sha256 <owner-held-requirements-sha256>

# 7. 无 EasyEDA 客户端时重新验收
python -m eda_sentinel receipt check \
  --receipt work/T-001/runs/run-01/receipts/run-01.receipt.json \
  --task work/T-001 --run work/T-001/runs/run-01 \
  --scope-sha256 <owner-held-scope-sha256> \
  --trace-head <owner-held-trace-head> \
  --operation-registry owner/registry.json \
  --requirements-sha256 <owner-held-requirements-sha256>
```

退出码：`0 = PASS`，`2 = BLOCK`，`3 = UNKNOWN`，`1 = 命令或证据装载错误`。总体判定与退出码一一对应；默认审计不会用 Current PASS 覆盖 Historical BLOCK。

## 三个端到端演示

演示已经固化在 `demos/`，不需要 EasyEDA 客户端即可一键复验：

```bash
python -m eda_sentinel demo verify --demo demos/A-approved-modification
python -m eda_sentinel demo verify --demo demos/B-unauthorized-side-effect
python -m eda_sentinel demo verify --demo demos/C-incomplete-evidence
python -m eda_sentinel demo verify --demo demos/C2-unauthorized-despite-gap
```

| 演示 | 场景 | 结果 |
|---|---|---|
| A | 真实 Editor API 修改 Value，Scope 同时批准可选的 Supplier Part 变化，Required Change 只要求 Value | Overall PASS，关闭重开读到 12k |
| B | 同一真实操作中额外移动了未批准的 PCB X | Overall BLOCK，精确报告 `x_mil 250 → 280` |
| C | 原生工程确有批准的 Value 变化，但 trace 缺失 | Overall UNKNOWN，定位级别 INTERVAL |
| C2 | C 的对照：缺失 trace 的同时仍能确认一个未批准 Footprint 变化 | Overall BLOCK，越权证据保留 |

`demo verify` 退出 0 表示“复算结果与登记的预期一致”，不表示所有演示都是 PASS。B、C2 的预期结果就是 BLOCK。

## 信任边界

- Agent 提出的 `proposal-scope.json` 与 Owner 批准的 `Approved Scope` 是不同对象。
- 执行 Agent 不能成为批准者；`scope import` 会拒绝同一主体自批。
- Scope 摘要、Trace Head、Operation Registry 必须由外部提供。工具内部的 `.sha256`、`trace.head` 只是便于复验的 fixture 提示，`verify` 不会自动信任它们。
- 演示中的 Owner pin 全部标注为 `fixture-simulated-owner`，不是真实独立审批。
- 工具不是 OS 沙箱，不阻止 Agent 直接写文件。它只让未记录的修改在验收时暴露为 BLOCK 或 UNKNOWN。

详见 [TRUST_MODEL.md](TRUST_MODEL.md)。

## 回归与独立验证

```bash
python tools/run_regressions.py
```

该命令默认读取审查包相邻的 `evidence/`。只克隆产品源码、没有原始证据时，可运行 `python -m unittest discover -s tests` 的合成回归；跨工程与演示复验需要审查包中的原生证据。

覆盖：

- P1-R1 原有 29/29 预登记用例（场景与预期不变，增加 Overall Gate 与退出码检查）。
- 新增 13 个 X 系列用例：Current PASS + Historical BLOCK/UNKNOWN、Trace Head 不可确认、实际修改 vs No-op 重放、同 Verdict 不同语义序列、Required/Optional Change、Scope 移除/替换、未记录额外修改、Registry 缺失、Fulfillment 证据不足。
- 8/8 跨工程对照（555 与独立无源 RC）。
- 4/4 端到端演示离线复验。
- 单元与 CLI 集成测试。
- F04/F05 Owner Findings 的修复前后对照。

## 覆盖范围

支持单原理图页、单 PCB 的 EasyEDA Pro EPRJ3 文件夹工程。语义字段：Value、Supplier Part、Device、Footprint Reference、X/Y、Angle、Layer、Locked、Pad-to-Net、文档 inventory。保存噪声（时间戳、ticket、换行）不进入语义哈希。

不覆盖：电气正确性、ERC/DRC 结论、库内部几何、制造就绪、变体、跨页/多板工程、真实权限隔离。见 `ARCHITECTURE.md` 与 `DATA_CONTRACTS.md`。

## 目录

```
eda_sentinel/      核心库与 CLI
tests/             回归、扩展、跨工程、CLI、演示测试
demos/             A/B/C/C2 原生工程、Intent、Approval、Trace、Receipt
tools/             回归运行器
```

## 许可

MIT，见 [LICENSE](LICENSE)。
