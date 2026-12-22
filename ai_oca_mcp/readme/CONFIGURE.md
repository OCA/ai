## Dedicated MCP base URL

By default, the MCP server URL is built from the `web.base.url` system
parameter.

To expose the MCP endpoint on a dedicated domain while keeping the main Odoo
domain for users, set the optional `ai_oca_mcp.base_url` system parameter
(for example in *Settings > Technical > Parameters > System Parameters*):

- `web.base.url`: `https://odoo-preprod.priv.exemple.com`
- `ai_oca_mcp.base_url`: `https://odoo-preprod.exemple.com`

The server URL is then `https://odoo-preprod.exemple.com/mcp/<key>`. Trailing
slashes are ignored. When `ai_oca_mcp.base_url` is absent or empty, the
`web.base.url` fallback is unchanged.
