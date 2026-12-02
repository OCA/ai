# Copyright 2026 Quartile (https://www.quartile.co)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import Command
from odoo.tests.common import new_test_user

REDIRECT_URI = "https://claude.ai/api/mcp/auth_callback"
GROUP = "ai_oca_mcp_oauth.group_mcp_oauth"


class McpOAuthCommon:
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server = cls._create_server("Test Server")
        cls.group = cls.env.ref(GROUP)
        cls.user = new_test_user(
            cls.env, login="mcp_oauth_user", groups=f"base.group_user,{GROUP}"
        )
        cls.user_no_group = new_test_user(cls.env, login="mcp_oauth_no_group")

    @classmethod
    def _create_server(cls, name, oauth_enabled=True):
        tool = cls.env.ref("ai_tool.current_date")
        return cls.env["mcp.server"].create(
            {
                "name": name,
                "tool_ids": [Command.link(tool.id)],
                "oauth_enabled": oauth_enabled,
            }
        )

    def _create_key(self, token, user, **vals):
        server_key_model = self.env["mcp.server.key"]
        return server_key_model.create(
            {
                "name": "Manual",
                "server_id": self.server.id,
                "user_id": user.id,
                "hashed_key": server_key_model._hash_key(token),
                **vals,
            }
        )
