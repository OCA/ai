# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
import hashlib
import hmac
import re
from datetime import timedelta

from odoo import api, fields, models
from odoo.tools import SQL

from .mcp_utils import generate_secret

CODE_PREFIX = "mcpx_"
CODE_TTL = 600  # 10 minutes
VERIFIER_RE = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")


def pkce_challenge(verifier):
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


class McpOauthCode(models.Model):
    """An authorization code: single use, ten minutes, bound to its PKCE challenge."""

    _name = "mcp.oauth.code"
    _description = "Mcp OAuth Authorization Code"
    _inherit = ["mcp.secret.mixin"]

    _secret_names = ("code",)

    client_id = fields.Many2one(
        "mcp.oauth.client", required=True, ondelete="cascade", index=True
    )
    user_id = fields.Many2one("res.users", required=True, ondelete="cascade")
    server_id = fields.Many2one("mcp.server", required=True, ondelete="cascade")
    redirect_uri = fields.Char(required=True)
    code_challenge = fields.Char(required=True)
    expires_at = fields.Datetime(required=True)
    used = fields.Boolean(default=False)
    token_id = fields.Many2one(
        "mcp.oauth.token",
        ondelete="set null",
        help="The connection this code gave, to end it if the code is used again.",
    )

    @api.model
    def _issue(self, client, user, server, redirect_uri, code_challenge):
        """A new code for the person's approval of ``client`` at ``server``."""
        secret = generate_secret(CODE_PREFIX)
        code = self.sudo().create(
            {
                "client_id": client.id,
                "user_id": user.id,
                "server_id": server.id,
                "redirect_uri": redirect_uri,
                "code_challenge": code_challenge,
                "expires_at": fields.Datetime.now() + timedelta(seconds=CODE_TTL),
            }
        )
        code._store_secret("code", secret)
        return secret

    @api.model
    def _redeem(self, client, secret, redirect_uri, verifier):
        """The code, spent, if ``secret`` is a good one for this ``client``.

        Empty when it is unknown, expired, for another client or redirect URI, or
        when the verifier does not match. A code used a second time ends the
        connection it gave.
        """
        empty = self.sudo().browse()
        code = self._find_by_secret("code", secret, [("client_id", "=", client.id)])
        if not code:
            return empty
        if code.used:
            code.token_id.action_revoke()
            return empty
        if (
            code.expires_at < fields.Datetime.now()
            or code.redirect_uri != redirect_uri
            or not isinstance(verifier, str)
            or not VERIFIER_RE.match(verifier)
            or not hmac.compare_digest(pkce_challenge(verifier), code.code_challenge)
        ):
            return empty
        # In SQL, so two concurrent requests cannot both spend the code.
        self.env.cr.execute(
            SQL(
                "UPDATE %s SET used = TRUE WHERE id = %s AND NOT used RETURNING id",
                SQL.identifier(self._table),
                code.id,
            )
        )
        if not self.env.cr.fetchone():
            return empty
        code.invalidate_recordset(["used"])
        return code

    @api.autovacuum
    def _gc(self):
        limit = fields.Datetime.now() - timedelta(days=1)
        self.sudo().search([("expires_at", "<", limit)]).unlink()
