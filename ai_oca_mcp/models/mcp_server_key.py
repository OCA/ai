# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError

from .mcp_utils import KEY_PREFIX, generate_secret

KEY_DAYS = 90
KEEP_DAYS = 30


class McpServerKey(models.Model):
    """A personal key for a program that cannot use OAuth.

    The secret is kept only as a hash, in columns outside the ORM.
    """

    _name = "mcp.server.key"
    _description = "Mcp Server Key"
    _inherit = ["mcp.secret.mixin", "mcp.server.access"]

    _secret_names = ("key",)
    _access_field = "server_key_id"

    name = fields.Char(required=True)
    server_id = fields.Many2one("mcp.server", required=True, ondelete="cascade")
    state = fields.Selection(
        [("active", "Active"), ("expired", "Expired")], default="active"
    )
    user_id = fields.Many2one("res.users", default=lambda self: self.env.user)
    expiration_date = fields.Datetime(
        required=True, default=lambda self: self._default_expiration()
    )
    expired_on = fields.Datetime(readonly=True)

    def _default_expiration(self):
        return fields.Datetime.now() + timedelta(days=KEY_DAYS)

    def expire_key(self):
        """Revoke the keys: the programs using them stop at once."""
        for key in self:
            if key.user_id != self.env.user and not self.env.is_system():
                raise AccessError(
                    self.env._("Only its owner or an administrator can expire a key.")
                )
        self.sudo().filtered(lambda key: key.state == "active").write(
            {
                "state": "expired",
                "expired_on": fields.Datetime.now(),
            }
        )

    def _generate_secret(self):
        """Make a new secret for the key. It is shown once and kept as a hash."""
        self.ensure_one()
        secret = generate_secret(KEY_PREFIX)
        self._store_secret("key", secret)
        return secret

    @api.model
    def _authenticate(self, server_key, presented):
        """The key behind ``presented`` at the server ``server_key``, if it works
        now, else an empty recordset."""
        if not presented or not presented.startswith(KEY_PREFIX):
            return self.sudo().browse()
        key = self._find_by_secret(
            "key",
            presented,
            [
                ("server_id.key", "=", server_key),
                ("server_id.active", "=", True),
                ("state", "=", "active"),
                ("user_id.active", "=", True),
            ],
        )
        if key and key.expiration_date and key.expiration_date < fields.Datetime.now():
            key.expire_key()
            return self.sudo().browse()
        return key

    @api.autovacuum
    def _gc_expired(self):
        """Drop the keys that expired more than a month ago."""
        limit = fields.Datetime.now() - timedelta(days=KEEP_DAYS)
        self.sudo().search(
            [
                "|",
                ("expiration_date", "<", limit),
                "&",
                ("state", "=", "expired"),
                ("expired_on", "<", limit),
            ]
        ).unlink()
