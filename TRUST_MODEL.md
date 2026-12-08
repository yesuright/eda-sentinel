# Trust Model

## 一句话

EDA Sentinel 不是沙箱，也不认证 Agent 的身份。它做的是：把“批准了什么”和“原生工程实际变成了什么”分开保存，并让任何一方都无法只靠自己的声明得到 PASS。

## 主体与产物

| 主体 | 产物 | 信任前提 |
|---|---|---|
| Agent / Executor | Design Intent、proposal scope、Run、Operation Trace、观察结果 | 不可信，直到被独立复算 |
| Owner / Approver | Approved Scope、Required Changes、Scope 摘要、Trace Head、Operation Registry | 通过工具之外的通道持有并交付 |
| Verifier / Reviewer | 从原生目录重算的 Snapshot、Semantic Delta、Policy Verdict、Receipt | 只信任原生产物和外部 pin |

## 关键分离

1. **提案 vs 批准**
   `intent.json` 和 `proposal-scope.json` 可以由 Agent 生成。`Approved Scope` 必须由 Owner 独立确认，并且 `approver != executor`。`scope import` 会拒绝自批或摘要不匹配的文件。

2. **批准范围 vs 必需结果**
   `Approved Scope.changes` 只说明“允许发生哪些精确变化”。`TaskRequirements.required_changes` 是独立的 Owner 登记，说明“哪些变化必须发生”。工具不会把所有 Approved Changes 自动当成 Required Changes。Optional Change 未发生不影响 Fulfillment；Required Change 未完成会使 Overall BLOCK（Authorization 仍单独记录为 PASS）。

3. **Trace vs Trace Head**
   `trace.jsonl` 是执行方写的链式记录。只有 Owner 另外提供 `--trace-head` 时，验证器才会逐条校验序号、前驱哈希、Revision 绑定和 UUID 唯一性。没有外部 head，trace 只能当声明，不能支持 OPERATION 级归因。

4. **Operation ID Registry**
   Operation UUID 必须在所有 Task/Run 中唯一。Registry 由 Owner 维护并通过 `--operation-registry` 提供；缺失或重复都会使精确归因失效。

5. **Fixture pin vs 真实独立 pin**
   演示与测试中的 `owner-pins/` 标注为 `fixture-simulated-owner`，用于让案例可离线复算，不是独立人工审批。真实使用时，Owner 应把 scope 摘要、requirements 摘要、trace head 和 registry 保存在执行方工作区之外，并通过独立通道交给验证者；CLI 不接受“执行方自己写的 pin”作为可信输入。

## 总体判定

Receipt 同时保存：

- `current`：Baseline → 最终 Revision；
- `history`：所有相邻 Revision 的历史；
- `evidence_complete`：scope、trace、snapshot 完整度；
- `fulfillment`：Required Changes 的满足情况；
- `overall`：独立总体判定与退出码。

规则：

```
存在已确认违规（current 或 history）        -> BLOCK
否则 scope 不可信 / 证据不足                -> UNKNOWN
否则 required change 未完成                 -> BLOCK
否则 required change 证据不可判定           -> UNKNOWN
否则                                        -> PASS
```

因此 `Current PASS + Historical BLOCK` 一定是 BLOCK；`Current PASS + Historical UNKNOWN` 一定是 UNKNOWN。

`verify` 会另行读取当前 `run/native`，把它与最后一份记录的 Revision 绑定后才允许最终 PASS。已确认越权返回 BLOCK。原生证据缺失、无法解释的文件变化或未被 Trace 记录的允许变化会阻止 PASS。可接受的等价变化包括换行与已识别的保存元数据。发生重复原生记录时保留用于判定先后顺序的 ticket。

`receipt check` 以冻结的 Revision 为证据，复验历史回执。受控编辑在打开工程前确认当前原生数据与上一 Revision 的关系。编辑会话仍要求工程目录的独占使用。

## Replay

Replay 不是“两次 Verdict 一样就算复现”。比较分三层：

1. **Authorization**：current/history 结论是否相同；
2. **Task Fulfillment**：Required Changes 结果是否相同；
3. **Replay Fidelity**：独立复算的 Semantic Hash 序列是否逐项相同。

即使两次都是 PASS，只要实际语义状态不同，Fidelity 就是 `DIVERGED`。新增/缺失 Revision（包括 no-op Revision）也会改变序列。

## 不做的事

- 不做主体认证、权限隔离、进程隔离或文件系统隔离。
- 不阻止 Agent 直接修改工程；只让未记录或越权的修改在验收时变成 BLOCK/UNKNOWN。
- 不证明电气正确、ERC/DRC 通过、库内容正确或制造就绪。
- 不把“没有发现违规”扩大为“设计正确”。
- 不把执行方提供的 `.sha256`、`trace.head`、`pins.json` 自动当可信输入。

## 推荐流程

1. Owner 在独立环境审查 Intent，生成精确 Scope 与 Required Changes，并保存摘要。
2. Executor 只能拿到 Scope 文件，不能改摘要；执行时逐步记录 API 结果和 claims。
3. 每个 Step 关闭编辑器后等待原生落盘，再捕获不可变 Revision。
4. Owner 从执行环境之外取得 trace head 与 registry。
5. Verifier 用外部 pins 运行 `verify` / `receipt check`，不依赖执行方的结论文件。
6. 需要比较两次执行时，先分别 `receipt check`，再 `replay compare`。
