# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .mcp_utils import (
    ALLOWED_NETWORKS_PARAM,
    CALLS_PER_MINUTE,
    CALLS_PER_MINUTE_PARAM,
    LOG_RETENTION_DAYS,
    LOG_RETENTION_DAYS_PARAM,
    MAX_RESULT_CHARS,
    MAX_RESULT_CHARS_PARAM,
    parse_networks,
)


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    mcp_allowed_networks = fields.Char(
        string="MCP Allowed Networks",
        config_parameter=ALLOWED_NETWORKS_PARAM,
        help="Networks (CIDR) that may reach the MCP endpoints, separated by "
        "commas or spaces. Leave empty to allow everybody.",
    )
    mcp_calls_per_minute = fields.Integer(
        string="MCP Calls per Minute",
        config_parameter=CALLS_PER_MINUTE_PARAM,
        default=CALLS_PER_MINUTE,
        help="Tool calls a key or a connection may make in a minute. 0 means no limit.",
    )
    mcp_max_result_chars = fields.Integer(
        string="MCP Largest Answer",
        config_parameter=MAX_RESULT_CHARS_PARAM,
        default=MAX_RESULT_CHARS,
        help="Characters of the largest answer a tool may give. A larger one is "
        "refused, and nothing the tool did is kept. 0 means no limit.",
    )

    mcp_log_retention_days = fields.Integer(
        string="MCP Log Retention",
        config_parameter=LOG_RETENTION_DAYS_PARAM,
        default=LOG_RETENTION_DAYS,
        help="Days the log of the tool calls is kept. 0 keeps it forever.",
    )

    @api.constrains("mcp_allowed_networks")
    def _check_mcp_allowed_networks(self):
        for settings in self:
            _networks, invalid = parse_networks(settings.mcp_allowed_networks)
            if invalid:
                raise ValidationError(
                    self.env._("Not a network: %s", ", ".join(invalid))
                )
