# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from uuid import uuid4

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class McpServer(models.Model):
    _name = "mcp.server"
    _description = "Mcp Server"

    name = fields.Char()
    description = fields.Text()
    instructions = fields.Text(
        help="Extra guidance appended to the capability summary returned to"
        " MCP clients in the initialize handshake."
    )
    active = fields.Boolean(default=True)
    key = fields.Char(
        required=True,
        copy=False,
        default=lambda self: uuid4(),
        groups="base.group_system",
    )
    tool_ids = fields.Many2many(
        "ai.tool", string="Tools", domain=[("kind", "=", "generic")]
    )
    scope_id = fields.Many2one(
        "ai.scope",
        string="AI Scope",
        ondelete="restrict",
        groups="base.group_system",
        help="What the AI may do through this server, whoever connects: the tools "
        "above the ceiling of the scope are not offered, and the groups of the "
        "person are reduced to those of the scope.",
    )
    url = fields.Char(
        compute="_compute_url",
        groups="base.group_system",
    )
    key_ids = fields.One2many("mcp.server.key", "server_id", string="Access Keys")
    confirm_tool_ids = fields.Many2many(
        "ai.tool",
        relation="mcp_server_confirm_tool_rel",
        string="Tools Needing Approval",
        help="The calls to these tools are not run at once: the client must "
        "show the person what they would do and confirm them afterwards.",
    )
    allow_oauth = fields.Boolean(
        string="Allow OAuth",
        help="Let people connect to this server with OAuth, as claude.ai and "
        "other clients that do not use keys do. To let only some of them "
        "connect, list their groups in the OAuth Access tab.",
    )
    oauth_group_ids = fields.Many2many(
        "res.groups",
        relation="mcp_server_oauth_group_rel",
        string="Groups That May Connect",
        groups="base.group_system",
        help="Only the members of these groups may connect to this server with "
        "OAuth. Leave it empty to let every internal user connect.",
    )
    oauth_token_ids = fields.One2many(
        "mcp.oauth.token", "server_id", string="OAuth Connections"
    )

    _key_uniq = models.Constraint("unique(key)", "The key must be unique")

    @api.constrains("tool_ids", "confirm_tool_ids")
    def _check_confirm_tool_ids(self):
        for server in self:
            if server.confirm_tool_ids - server.tool_ids:
                raise ValidationError(
                    self.env._(
                        "Only the tools of the server can be set to need approval."
                    )
                )

    def _oauth_allows(self, user):
        """Whether ``user`` may connect to this server with OAuth."""
        self.ensure_one()
        server = self.sudo()
        if not server.oauth_group_ids:
            return True
        return bool(user.sudo().all_group_ids & server.oauth_group_ids)

    @api.depends("key")
    def _compute_url(self):
        base_url = self.env["ir.config_parameter"].sudo().get_param("web.base.url")
        for record in self:
            record.url = f"{base_url}/mcp/{record.key}"

    def _get_instructions(self, tools=None):
        """The text for the ``initialize`` handshake.

        ``tools`` are the tools to list: the ones the credential may use. By
        default, all the tools of the server."""
        self.ensure_one()
        if tools is None:
            tools = self.tool_ids
        lines = [
            "This MCP server exposes Odoo AI tools. Calls execute with the"
            " permissions of the user bound to the credential.",
        ]
        if tools:
            lines.append("")
            lines.append("Available tools:")
            for tool in tools:
                for pick in tool._ai_picks():
                    description = pick._ai_description()
                    suffix = f": {description}" if description else ""
                    lines.append(f"- {pick._ai_call_name()}{suffix}")
        if self.instructions:
            lines += ["", self.instructions]
        return "\n".join(lines)
