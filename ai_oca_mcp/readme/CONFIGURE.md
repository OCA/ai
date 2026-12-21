Go to `Settings > MCP Server` (in Developer mode) to set:

- **Allowed networks**: addresses or networks (CIDR) that may reach the MCP
  endpoints, separated by commas or spaces. Empty means everybody. A list with
  no valid entry lets nobody in. Behind a reverse proxy, enable Odoo's
  `proxy_mode` so the client address is the real one.
- **Calls per minute**: of each key or connection (60 by default, 0 for no
  limit).
- **Largest answer**: characters a tool may answer (20000 by default, 0 for no
  limit). A larger answer is refused and nothing the tool did is kept.

- **Log retention**: days the log of the calls is kept (90 by default, 0 to keep
  it forever).

To use OAuth, the system parameter `web.base.url` must be the public `https`
address of Odoo: it is the issuer and the base of every endpoint.
