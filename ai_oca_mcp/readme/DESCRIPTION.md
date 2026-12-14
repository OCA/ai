This module exposes Odoo AI tools as an MCP (Model Context Protocol) server,
allowing external AI clients such as n8n, Claude or custom agents to call Odoo
functions via the standardized MCP protocol.

Two ways to connect:

- **Personal keys**, for programs that send a Bearer token: n8n, scripts, Claude
  Desktop through a proxy. A key expires (90 days by default), can be revoked at
  once, and is kept only as a hash.
- **OAuth 2.1**, for clients that only support it, such as claude.ai. Clients
  register themselves, an administrator approves them, and each person approves
  their own connection. It is enabled server by server.

Safeguards:

- Limits on the calls per minute of each key or connection, on the size of an
  answer, and on the networks that may reach the endpoints.
- Tools that need approval: the call is stored and only runs once the person has
  confirmed what it would do.
- Every call is logged, with the key or the connection it came through.
