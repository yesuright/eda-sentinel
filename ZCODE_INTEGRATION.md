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
3. Create one fresh DeepSeek session. Confirm the connection and 13 tools before
   sending the fixture task described in [CODEX_INTEGRATION.md](CODEX_INTEGRATION.md).
   The Owner freezes Scope and Requirements after task creation and before any
   operation. In the final phase, call `verify`, `receipt_save`, `receipt_get`
   and `evidence_locate` using the owner pin set.

[Official ZCode workspace MCP and trust documentation](https://zcode.z.ai/cn/docs/mcp-services)

## Observations

| Stage | Evidence |
|---|---|
| Workspace admission | P2-R1 sessions saw the new server in discovery counts but registered zero Sentinel tools. `WaitForMcpServers` returned `ready:false` twice. An admission update was logged. P2-R2 reached the **Trust this folder?** dialog for the isolated project. A separate MCP declaration trust step is documented by ZCode. |
| Python and cwd | P2-R1 tried an absolute Python/module launch and an absolute launcher. P2-R2's declared absolute Python, launcher and workspace cwd were verified in a deterministic launch. |
| Server process startup | P2-R2 direct stdio startup returned protocol data and exited successfully on stdin close. Neither P2-R1 session proved that ZCode successfully started the Sentinel process. |
| Protocol negotiation | The direct probe negotiated legacy `2025-11-25`. P2-R1 observed that revision with a different built-in ZCode server. The Sentinel handshake from ZCode is pending. |
| Tools registration | The direct probe enumerated 13 tools. Registration in a new DeepSeek session is pending workspace admission. |

**P2-R2 real-model status: BLOCKED at the folder trust dialog.** A successful
terminal probe establishes server startup for the tested invocation. The
historical connection failures leave the exact P2-R1 client-side failure
stage unresolved. After trust, use one diagnostic session and distinguish
a launcher start from a negotiated connection and a registered tool catalog.
