## Create a server and a key

- Access in Developer mode
- Go to `AI > MCP Server`
- Create a new MCP Server and add the `generic` tools you want to expose
- Click **Add Key**, set when it expires and press **Generate Key**. The key is
  shown once, in a notification: copy it then. It is not kept anywhere, so it
  cannot be recovered: if it is lost, expire it and make another
- Use the provided URL and the generated key to configure your AI client
- Optionally fill `Instructions`: the `initialize` handshake always returns an
  auto-generated summary (the purpose of the server and the tools the key can
  use); this field appends extra guidance to it, such as domain context,
  conventions or which tools to prefer. The description and the input schema of
  each tool remain the main channel the agents rely on

To limit what the AI can do through a server, create an `AI > AI Scope` and choose it in
the **AI Scope** field of the server: the tools that go beyond its ceiling are not offered,
and the groups of the person are reduced to those of the scope. Only administrators see
and change it.

Each client should have its own key. A key can be expired from the **MCP** tab of the
preferences of its owner, or from the server form by an administrator, and stops working at once.

## Connecting from n8n
Use the MCP node with:
- **URL**: the value shown in the `URL` field
- **Authentication**: Bearer Token
- **Token**: the generated key

## Connecting with OAuth (claude.ai and similar)

- Mark **Allow OAuth** on the MCP Server. To let only some people connect, list
  their groups in its **OAuth Access** tab; when it is empty, every internal
  user may. Taking someone off the list stops their connection at
  once
- Add the server URL as a custom connector in the client
- The client registers itself (clients can only register while a server allows
  OAuth, and a few at a time per address) and sends the person to Odoo to log in
- A client that is not approved yet shows a page: an administrator approves it
  there and goes on, and anybody else asks one and presses **Try again**. It can
  also be done in `AI > MCP OAuth Clients`. A client can be rejected later, which
  ends all its connections
- The person presses **Allow**. If the client does not say which server it is
  for (n8n does not), the person chooses it, from the servers that allow OAuth
  and let them connect
- Each person can see and end their connections in the **MCP** tab of their
  preferences (`My Profile`); administrators see all of them in
  `AI > Configuration > MCP > MCP OAuth Connections`

Clients are public (PKCE with S256, no secret). Access tokens last one hour and
refresh tokens thirty days; every refresh gives new ones. If an old refresh token
is used again, the connection ends and the client must be authorized again.

## Tools that need approval

On the server, set **Tools Needing Approval** (among its tools). A call to one of
them answers with what it would do and a token instead of running. The client
must show that to the person and, only if they say yes, call `confirm_action`
with the token. The token works once, for the same key or connection, for 15
minutes.

The approval is given in the conversation of the AI client: it relies on the
client showing the call to the person, not on an Odoo screen.

## Tool limitations
Only tools of kind `generic` are supported. Tools requiring a record context
(`generic_model`, `record`) cannot be used via MCP.

## Audit
`AI > MCP Server Log` lists the calls with the key or connection they came
through.
