# Connect ACS to your agent

Two ways to run it. **One shared server** (`acs serve`, then point clients at `http://127.0.0.1:8900/mcp`) is best when
you use more than one client: they share the cache and the browsers. **Stdio** (`acs mcp`) needs no running server.

| Client | Where | What |
|---|---|---|
| Claude Code | terminal | `claude mcp add --transport http -s user acs http://127.0.0.1:8900/mcp` |
| Claude Desktop | `claude_desktop_config.json` (Settings, Developer, Edit Config) | [claude-desktop.json](claude-desktop.json) |
| Cursor | `~/.cursor/mcp.json` or `.cursor/mcp.json` | [cursor.json](cursor.json) |
| VS Code | `.vscode/mcp.json` | [vscode.json](vscode.json) |
| Any other MCP client | its MCP settings | HTTP `http://127.0.0.1:8900/mcp`, or stdio command `acs mcp` |

The `uvx all-crawl-system` form works once the package is on PyPI. From a checkout, use the command `acs` inside its
virtual environment (give the full path, for example `C:\\path\\to\\All-Crawl-System\\.venv\\Scripts\\acs.exe`).
