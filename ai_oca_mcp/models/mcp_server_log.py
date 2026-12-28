# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import timedelta

from odoo import api, fields, models

from .mcp_utils import LOG_RETENTION_DAYS, LOG_RETENTION_DAYS_PARAM, get_param_int


class McpServerLog(models.Model):
    _name = "mcp.server.log"
    _description = "Mcp Server Log"

    server_id = fields.Many2one("mcp.server", required=True, ondelete="cascade")
    server_key_id = fields.Many2one("mcp.server.key", ondelete="cascade", index=True)
    oauth_token_id = fields.Many2one(
        "mcp.oauth.token", string="Connection", ondelete="cascade", index=True
    )
    request = fields.Text()
    response = fields.Text()
    error = fields.Text()
    traceback = fields.Text(groups="base.group_no_one")
    date = fields.Datetime(default=fields.Datetime.now, index=True)

    @api.autovacuum
    def _gc_old_logs(self):
        """Drop the calls older than the retention of the settings."""
        days = get_param_int(self.env, LOG_RETENTION_DAYS_PARAM, LOG_RETENTION_DAYS)
        if days > 0:
            limit = fields.Datetime.now() - timedelta(days=days)
            self.sudo().search([("date", "<", limit)]).unlink()
