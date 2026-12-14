# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class McpServerKeyAdd(models.TransientModel):
    _name = "mcp.server.key.add"
    _description = "Wizard used to add a new key to an MCP Server"
    _inherits = {
        "mcp.server.key": "key_id",
    }
    key_id = fields.Many2one("mcp.server.key", ondelete="cascade", required=True)
    server_id = fields.Many2one("mcp.server", required=True, ondelete="cascade")

    def generate_key(self):
        """Make the secret and show it once, in a notification: it is not kept
        anywhere, not even in this wizard."""
        self.ensure_one()
        secret = self.key_id._generate_secret()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("Copy the key now: it is shown only once"),
                "message": secret,
                "type": "success",
                "sticky": True,
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    def expire_key(self):
        # Dummy function necessary to use the same form view as mcp.server.key
        return {}
