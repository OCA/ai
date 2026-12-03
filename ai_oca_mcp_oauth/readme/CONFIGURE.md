- Open the MCP server in `AI > MCP Server` and check **OAuth**.
- In **OAuth Users**, list the users who may connect AI clients to this
  server. Keys they connected stop working when they are removed. Users of
  the group **Connect AI Clients with OAuth** may connect to any server
  without being listed, for a global grant.
- Make sure the `web.base.url` system parameter is the URL clients use to reach
  Odoo (set `web.base.url.freeze` to `True` behind a reverse proxy). The
  server's **URL** must match the URL entered in the client exactly.

Optional system parameters:

- `ai_oca_mcp_oauth.redirect_uris`: the redirect URIs of other MCP clients to
  allow, separated by spaces or new lines, for example
  `https://client.example.com/callback`. Claude, Claude Code and ChatGPT are
  always allowed. For `localhost` and `127.0.0.1`, any port is
  accepted, but the path must match.
- `ai_oca_mcp_oauth.token_lifetime_days`: how many days an issued key is valid
  (default `30`). When it expires, the client asks the user to connect again.
