This module exposes Odoo AI tools as an MCP (Model Context Protocol) server,
allowing external AI clients such as Claude, ChatGPT, n8n, or custom agents to
call Odoo functions through the standardized MCP protocol.

The server implements the streamable HTTP endpoint operations needed by
tools-only MCP clients: `initialize`, `ping`, `tools/list`, and `tools/call`.
It is stateless and does not use server-sent events. Authentication is handled
with per-client bearer keys; every call is executed as the Odoo user owning the
key, so normal Odoo access rights and record rules apply.

MCP servers expose exactly the tools the administrator selects. For read-only
data access, install `ai_tool_read` and expose only its generic `list_models`,
`get_fields`, and `search_read` tools; every call is limited by the key owner's
access rights. Install `ai_oca_mcp_oauth` when clients such as Claude or
ChatGPT should obtain access through an Odoo OAuth sign-in instead of a
manually copied key.
