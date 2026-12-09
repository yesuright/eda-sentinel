# ZCode Integration (P2-R2)

## Workspace setup on Windows

Use a local ZCode project containing a disposable copy of the project-owned
fixture. The project-level configuration lives at `.zcode/config.json`.
The tracked example assumes that ZCode starts Python from the checkout root.
An absolute Python path and an absolute launcher remove that assumption.

```json
{
  "mcp": {
    "servers": {
      "eda-sentinel": {
        "type": "stdio",
        "command": "C:/path/to/python.exe",
        "args": [
          "C:/path/to/eda-sentinel/mcp_server.py",
          "--root", "C:/path/to/fixture-workspace",
          "--owner-pins-dir", "C:/path/to/owner-pins",
          "--trace-dir", "C:/path/to/mcp-trace"
        ],
        "cwd": "C:/path/to/fixture-workspace",
        "enabled": true,
        "timeoutMs": 90000
      }
    }
  }
}
```

1. Create or open the isolated project and review ZCode's folder trust dialog.
2. Go to **Settings → MCP Servers → Workspace**. Select the matching project.
   Review the current `eda-sentinel` declaration and click **Trust** if pending.
   Check that the server is enabled.
3. If an existing runtime has a stale catalog after admission, enter
   `/reload` in that session. Confirm the connection and 13 tools before
   sending the fixture task described in [CODEX_INTEGRATION.md](CODEX_INTEGRATION.md).
   The Owner freezes Scope and Requirements after task creation and before any
   operation. In the final phase, call `verify`, `receipt_save`, `receipt_get`
   and `evidence_locate` using the owner pin set.

[Official ZCode workspace MCP and trust documentation](https://zcode.z.ai/cn/docs/mcp-services)

## Observations

| Stage | Evidence |
|---|---|
| Workspace admission | P2-R1 sessions saw the new server in discovery counts but registered zero Sentinel tools. The Owner trusted the isolated P2-R2 project and server declaration. The restored runtime initially exposed 69 tools with Sentinel absent. `/reload` connected Sentinel and raised the runtime catalog to 82 tools. |
| Python and cwd | P2-R1 tried an absolute Python/module launch and an absolute launcher. P2-R2's declared absolute Python, launcher and workspace cwd were verified in a deterministic launch. |
| Server process startup | The direct launch probe passed on Windows. The post-reload desktop runtime then launched Sentinel using the workspace declaration and communicated with its stdio transport. |
| Protocol negotiation | The real client identified itself as `zcode` and negotiated legacy `2025-11-25`, independently of the direct protocol probe. |
| Tools registration | Raw `tools/list` and the OpenCode Go model request both contained all 13 Sentinel tools. |

**P2-R2 real-model status: PASS.** Runtime telemetry and the model request and
response identified Provider `opencode-go-messages` and Model ID
`deepseek-v4.1-flash`. The same OpenCode Go session took all nine tool steps
with the same fixture, scoped R11 change and acceptance logic used for Codex.
A separate simulated Owner froze approval before editing and pinned each
run's evidence afterwards. Both sessions returned PASS/PASS/PASS, FULFILLED,
a matching receipt and OPERATION localization to R00/R01 and the recorded
observation. The receipt digests bind their respective run evidence.

The P2-R1 client-side failure stage remains unresolved. P2-R2 evidence for
the direct launch, the recovered ZCode connection and the OpenCode Go model
turns is identified separately in the independent review package.

[OpenCode Go model catalog](https://dev.opencode.ai/docs/go/)
