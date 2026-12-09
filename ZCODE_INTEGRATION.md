# ZCode Integration (P2-R1)

## Configuration contract observed in this client

ZCode reads MCP servers from:

| Scope | File | Field |
|---|---|---|
| User | `~/.zcode/cli/config.json` | `mcp.servers` |
| User fallback | `~/.agents/mcp.json` | top-level `mcpServers` |
| Workspace | `<repo>/.zcode/config.json` or `<repo>/zcode.json` | `mcp.servers` |

The server schema is strict: an unknown key drops the server. Stdio requires a
string `command`; optional `args` (string array), `cwd`, `env`, `enabled`,
`timeoutMs`. `${...}` templates are **not** expanded for configuration-file
servers — use concrete absolute paths outside the repo.

ZCode 0.18.4 negotiated **legacy MCP 2025-11-25** with a built-in stdio server
in the observed session, which is the revision this server implements.

## Portable repository configuration

`.zcode/config.json` in this repository defines:

```json
{
  "mcp": {
    "servers": {
      "eda-sentinel": {
        "type": "stdio",
        "command": "python",
        "args": ["-m", "eda_sentinel.mcp_server",
                 "--root", ".", "--owner-pins-dir", "owner-pins",
                 "--trace-dir", ".mcp-trace"],
        "enabled": true,
        "timeoutMs": 60000
      }
    }
  }
}
```

This assumes the client launches the server with the repository as its working
directory. If the client does not honor `cwd`, use the checkout launcher with an
absolute path (configuration-file servers require absolute paths):

```json
{
  "mcp": {
    "servers": {
      "eda-sentinel": {
        "type": "stdio",
        "command": "<absolute python.exe>",
        "args": ["<absolute repo>/mcp_server.py",
                 "--root", "<absolute workspace>",
                 "--owner-pins-dir", "<absolute owner-pins>",
                 "--trace-dir", "<absolute trace dir>"],
        "enabled": true,
        "timeoutMs": 90000
      }
    }
  }
}
```

`mcp_server.py` inserts its own directory into `sys.path`, so it does not depend
on `-m` or on the process working directory.

## Owner pins

Owner approval and trace pins are never passed as tool arguments. Create a
directory outside the task workspace and launch the server with
`--owner-pins-dir <dir>`. Each `<name>.json` is:

```json
{
  "schema": "eda-sentinel.owner-pins/1",
  "pin_origin": "owner",
  "scope_sha256": "...",
  "requirements_sha256": "...",
  "trace_head": "...",
  "operation_registry": "registry.json"
}
```

The Owner creates the scope with `eda-sentinel scope import` (outside MCP), then
writes the pin file after the run exists. The agent calls `verify` with
`{"pin_set":"<name>"}` only.

## Verified manual launch

The exact server command and arguments were run directly:

- `initialize` → protocol `2025-11-25`, server `eda-sentinel-mcp` 2.1.0
- `tools/list` → 12 production tools
- `task_get` → `ok:true`, one run
- stdout contained no non-protocol lines
- process exit 0 after stdin close

## Fresh ZCode session attempt (BLOCKED at admission)

Two fresh sessions were created in the competition workspace with a temporary
workspace-scope config. The server was recognized but not connected:

- session 1: `serverCount 8`, `toolCount 69`, `mcp__eda-sentinel__*` absent,
  `WaitForMcpServers(["eda-sentinel"])` → `ready:false`,
  “Failed to connect: eda-sentinel”.
- session 2 (launcher-shim form): `serverCount 9`, `toolCount 69`,
  `mcp__eda-sentinel__*` still absent, same `ready:false` result.
- The ZCode log records `workspace_mcp_admission_updated` for the workspace and
  no `mcp.server.connected` event for `eda-sentinel`.
- The second session then requested approval for a read-only diagnostic and was
  left in `needs_attention`; no mutating tool was called and no file was changed.

This is a **client-side workspace MCP admission gate**, not a server protocol
failure. The temporary workspace-scope file was removed afterwards. The user
scope `~/.zcode/cli/config.json` was not modified.

## Minimal next-session procedure

1. Open this repository as the ZCode workspace, or declare the server at user
   scope with absolute paths.
2. Open **Settings → MCP**. If `eda-sentinel` is listed as unadmitted/failed,
   admit it. If it fails, run the exact `command` + `args` in a terminal; stderr
   shows the startup error.
3. Confirm the server shows connected and 12 tools are registered.
4. Start a new session and use the read-only prompt in
   `P2-R1/evidence/zcode-agent/read_only_prompt.txt` on a prepared E2E task.
5. Expected values for the A case: overall `PASS`, exit 0, fulfillment
   `FULFILLED`, trace verified, receipt matches, receipt SHA-256
   `e6a3b3fe2fc0b6b1d296e7883666544a7b2b772bc2c51879e39d1698d8b2b5b4` for the
   packaged A evidence (the copy used in the session has its own hash).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `spawn python ENOENT` | Use an absolute Python executable path. |
| `No module named eda_sentinel` | The client did not honor `cwd`; use `mcp_server.py` with an absolute path. |
| Server listed but no tools | Check Settings → MCP status and the client log; workspace admission may be pending. |
| `PIN_SET_UNAVAILABLE` | Launch the server with `--owner-pins-dir`; the directory must exist. |
| `PIN_SET_NOT_FOUND` | The pin file `<name>.json` must exist in that directory. |
| `CLI_TIMEOUT` | Increase the MCP `timeoutMs` and the tool timeout; real editor steps can take tens of seconds. |
