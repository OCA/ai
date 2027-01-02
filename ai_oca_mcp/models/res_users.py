# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class ResUsers(models.Model):
    _inherit = "res.users"

    mcp_oauth_token_ids = fields.One2many(
        "mcp.oauth.token",
        "user_id",
        string="MCP OAuth Connections",
        readonly=True,
    )
    mcp_server_key_ids = fields.One2many(
        "mcp.server.key",
        "user_id",
        string="MCP Keys",
        readonly=True,
    )

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + [
            "mcp_oauth_token_ids",
            "mcp_server_key_ids",
        ]
