## Known limitations

- **No refresh tokens.** Issued keys expire after
  `ai_oca_mcp_oauth.token_lifetime_days` (default 30), and the user must then
  approve the access again in their browser. MCP clients handle this by
  restarting the sign-in flow, but it is a recurring manual step.
- **No token revocation endpoint** (RFC 7009). A key stops working when it is
  expired in Odoo, is itself expired, or its user loses access; clients cannot
  revoke their own token when signing out.
- **No scopes.** Approving the access grants all tools of the MCP server,
  with the approving user's full access rights.
- The consent page does not warn that the name of a dynamically registered
  application is self-declared and unverified.

## Future direction: converge with OCA/server-auth

The OAuth implementation here is MCP-specific. A generic OAuth 2.1
authorization server for Odoo is being developed in OCA/server-auth:
`auth_oauth_server` (`[16.0][ADD]` PR #1032, forward-ported as `[18.0][MIG]`
PR #1069). It is explicitly designed for the MCP authorization specification
and is a superset of this module:

- refresh tokens, rotated on each use, so users do not re-consent every 30
  days;
- token revocation (RFC 7009) with immediate effect;
- administrator-registered clients and OAuth Client ID Metadata Documents,
  in addition to dynamic client registration;
- scopes and per-resource group permissions, generic beyond MCP;
- short-lived JWT access tokens validated through `auth_jwt` (already merged
  in 18.0).

It is young, single-author and unreviewed, so this module keeps its own
implementation for now. The migration path once `auth_oauth_server` matures:

1. Review and test OCA/server-auth PRs #1032 and #1069; this MCP integration
   is a concrete test case to contribute feedback with.
2. When it is merged, reduce `ai_oca_mcp_oauth` to a thin glue layer: declare
   the MCP endpoint as a protected resource of `auth_oauth_server` and accept
   its JWTs, instead of running a private authorization server. The contract
   MCP clients see (discovery endpoints, bearer authentication) is the same,
   so clients do not notice the switch.
3. Decide how to present the two revocation surfaces: static keys remain
   `mcp.server.key` records while OAuth authorizations would live in
   `auth_oauth_server`'s own views.

Until then, if re-consent every 30 days becomes a practical annoyance,
backporting refresh-token support here is the alternative trigger point.

The other server-auth modules do not apply: `auth_oidc`, `auth_saml` and
`auth_oauth` cover logging into Odoo through an external identity provider,
and `oauth_provider` never targeted MCP and its migration PRs stalled.
