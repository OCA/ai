## Configure a read-only server

- Open `AI > MCP Server` in developer mode and create a server.
- Add the generic tools to expose. With `ai_tool_read`, these are
  `list_models`, `get_fields`, and `search_read` -- exposing only those keeps
  the server read-only.
- Click **Add Key** to generate a client key. The key is shown only once.
- Preferably create the key for a dedicated Odoo user with only the read access
  the AI client needs. Tool calls run with that user's permissions.

The **URL** field is the MCP endpoint. It is derived from `web.base.url`; make
sure that parameter is the public HTTPS URL clients use to reach Odoo.

## Bearer-token clients

For clients that accept a static bearer token, use:

- **URL**: the value shown in the `URL` field
- **Authentication**: Bearer Token
- **Token**: the generated API key

This includes n8n and many custom MCP clients. Claude and ChatGPT normally use
OAuth instead; install `ai_oca_mcp_oauth` and enable **OAuth** on the server.

## AnythingMCP

AnythingMCP can bridge this server: create an MCP connector whose base URL is
the complete Odoo MCP URL, including `/mcp/<server-key>`, and configure bearer
token authentication with the generated key. AI clients then connect to the
MCP endpoint exposed by AnythingMCP.

AnythingMCP is useful when you already use it as a gateway or want its tool
curation, response mapping, and audit features. Prefer a self-hosted instance
for sensitive Odoo credentials; storing the bearer key in a cloud gateway lets
that service use the key owner's Odoo read access.

## Tool limitations

Only tools of kind `generic` are supported. Tools requiring a record context
(`generic_model`, `record`) cannot be used through MCP.

Read-only access comes from the tools you expose and the key owner's
permissions, not from a server setting. For a hard permission boundary, use a
dedicated key owner whose Odoo access rights do not allow writes.

## Security and audit

Each client should have its own API key. Keys can be expired individually from
the server form. Use `AI > MCP Server Log` to audit calls.

Always expose the endpoint over HTTPS in production. The key in the URL
identifies the MCP server and the bearer token authorizes the client; either
one is useless without the other, but both must still be treated as secrets.
