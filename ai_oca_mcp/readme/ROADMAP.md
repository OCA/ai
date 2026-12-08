- Keys created before 19.0 were hashed with a plain sha256 and cannot be
  recognized any more: make new ones.
- The `/mcp/<key>` endpoint now answers 401 (with the discovery header) to a
  wrong or expired key, where it used to answer 200 with a JSON-RPC error.
- There are no OAuth scopes: a
  connection acts with all the rights of the person, at the server it was made for.
- Notifications that tell a client the list of tools changed are not sent.
