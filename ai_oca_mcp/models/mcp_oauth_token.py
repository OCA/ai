# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.tools import SQL

from .mcp_utils import ACCESS_TOKEN_PREFIX, REFRESH_TOKEN_PREFIX, generate_secret

ACCESS_TOKEN_TTL = 3600  # 1 hour
REFRESH_TOKEN_TTL = 30 * 24 * 3600  # 30 days
LAST_USED_EVERY = timedelta(minutes=1)
KEEP_DAYS = 30


class McpOauthToken(models.Model):
    """One person's connection of one client to one server.

    It holds the current access token and refresh token, kept as hashes. Using
    the refresh token gives new ones; using an old one again ends the connection.
    """

    _name = "mcp.oauth.token"
    _description = "Mcp OAuth Connection"
    _inherit = ["mcp.secret.mixin", "mcp.server.access"]
    _order = "id desc"

    _secret_names = ("access", "refresh", "previous_refresh")
    _access_field = "oauth_token_id"

    client_id = fields.Many2one(
        "mcp.oauth.client", required=True, readonly=True, ondelete="cascade", index=True
    )
    user_id = fields.Many2one(
        "res.users",
        string="Person",
        required=True,
        readonly=True,
        ondelete="cascade",
        index=True,
    )
    server_id = fields.Many2one(
        "mcp.server", required=True, readonly=True, ondelete="cascade", index=True
    )
    state = fields.Selection(
        [("active", "Active"), ("revoked", "Revoked")],
        required=True,
        default="active",
        readonly=True,
    )
    access_expires = fields.Datetime(readonly=True)
    refresh_expires = fields.Datetime(readonly=True)
    last_used = fields.Datetime(readonly=True)
    revoked_on = fields.Datetime(readonly=True)

    def action_revoke(self):
        """End the connections: the program may no longer act for the person."""
        for token in self:
            if token.user_id != self.env.user and not self.env.is_system():
                raise AccessError(
                    self.env._(
                        "Only the person of a connection or an administrator can "
                        "end it."
                    )
                )
        self.sudo().filtered(lambda token: token.state == "active").write(
            {"state": "revoked", "revoked_on": fields.Datetime.now()}
        )
        return True

    @api.model
    def _connect(self, client, user, server):
        return self.sudo().create(
            {"client_id": client.id, "user_id": user.id, "server_id": server.id}
        )

    def _issue_tokens(self):
        """New access and refresh tokens, shown once; the refresh token in use
        becomes the previous one, to notice it being used again."""
        self.ensure_one()
        token = self.sudo()
        access = generate_secret(ACCESS_TOKEN_PREFIX)
        refresh = generate_secret(REFRESH_TOKEN_PREFIX)
        token._rotate_secret("refresh", "previous_refresh")
        token._store_secret("access", access)
        token._store_secret("refresh", refresh)
        now = fields.Datetime.now()
        token.write(
            {
                "access_expires": now + timedelta(seconds=ACCESS_TOKEN_TTL),
                "refresh_expires": now + timedelta(seconds=REFRESH_TOKEN_TTL),
            }
        )
        return {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": ACCESS_TOKEN_TTL,
            "refresh_token": refresh,
        }

    @api.model
    def _authenticate(self, server_key, presented):
        """The connection behind the access token ``presented`` at the server
        ``server_key``, if it works now, else an empty recordset."""
        if not presented or not presented.startswith(ACCESS_TOKEN_PREFIX):
            return self.sudo().browse()
        now = fields.Datetime.now()
        token = self._find_by_secret(
            "access",
            presented,
            [
                ("state", "=", "active"),
                ("access_expires", ">", now),
                ("client_id.state", "=", "approved"),
                ("server_id.key", "=", server_key),
                ("server_id.active", "=", True),
                ("server_id.allow_oauth", "=", True),
                ("user_id.active", "=", True),
            ],
        )
        if token and not token.server_id._oauth_allows(token.user_id):
            return self.sudo().browse()
        if token and (not token.last_used or token.last_used < now - LAST_USED_EVERY):
            # In SQL so concurrent requests cannot conflict on the row.
            self.env.cr.execute(
                SQL(
                    "UPDATE %s SET last_used = %s WHERE id = %s",
                    SQL.identifier(self._table),
                    now,
                    token.id,
                )
            )
        return token

    @api.model
    def _refresh(self, client, presented):
        """New tokens for the refresh token ``presented``, or None.

        An old refresh token used again means it leaked: the connection ends.
        """
        if not presented or not presented.startswith(REFRESH_TOKEN_PREFIX):
            return None
        token = self._find_by_secret(
            "refresh",
            presented,
            [
                ("client_id", "=", client.id),
                ("state", "=", "active"),
                ("refresh_expires", ">", fields.Datetime.now()),
                ("server_id.active", "=", True),
                ("server_id.allow_oauth", "=", True),
                ("user_id.active", "=", True),
            ],
        )
        if token:
            if not token.server_id._oauth_allows(token.user_id):
                return None
            return token._issue_tokens()
        replayed = self._find_by_secret(
            "previous_refresh", presented, [("client_id", "=", client.id)]
        )
        if replayed:
            replayed.action_revoke()
        return None

    @api.autovacuum
    def _gc(self):
        """Drop the connections that ended or lapsed more than a month ago."""
        limit = fields.Datetime.now() - timedelta(days=KEEP_DAYS)
        self.sudo().search(
            [
                "|",
                ("refresh_expires", "<", limit),
                "&",
                ("state", "=", "revoked"),
                ("revoked_on", "<", limit),
            ]
        ).unlink()
