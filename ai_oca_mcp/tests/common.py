# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import json
from urllib.parse import urlencode

from odoo.tests.common import HttpCase


class McpHttpCase(HttpCase):
    def url_open(self, url, data=None, params=None, **kwargs):
        # 19.0 url_open() takes params; on 18.0 encode them in the URL.
        if params:
            url += ("&" if "?" in url else "?") + urlencode(params)
        return super().url_open(url, data=data, **kwargs)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.admin = cls.env.ref("base.user_admin")
        cls.tool = cls.env.ref("ai_tool.current_date")
        cls.server = cls.env["mcp.server"].create(
            {"name": "Test Server", "tool_ids": [(4, cls.tool.id)]}
        )
        cls.key, cls.secret = cls._make_key(cls.server, cls.admin)

    @classmethod
    def _make_key(cls, server, user, **vals):
        key = cls.env["mcp.server.key"].create(
            {"name": "Key", "server_id": server.id, "user_id": user.id, **vals}
        )
        return key, key._generate_secret()

    def mcp(self, method, secret=None, params=None, server=None):
        """Call the MCP endpoint; returns the HTTP response."""
        server = server or self.server
        return self.url_open(
            f"/mcp/{server.key}",
            data=json.dumps(
                {"jsonrpc": "2.0", "id": "1", "method": method, "params": params or {}}
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {secret or self.secret}",
            },
        )

    def call_tool(self, name="get_date", arguments=None, secret=None):
        response = self.mcp(
            "tools/call",
            secret,
            {"name": name, "arguments": arguments or {}},
        )
        self.assertEqual(response.status_code, 200)
        return response.json()

    def tool_ok(self, answer):
        """The result of a tool call that worked."""
        self.assertNotIn("error", answer)
        self.assertFalse(answer["result"].get("isError"), answer)
        return answer["result"]

    def tool_error(self, answer):
        """The text of a tool call that failed, as the model reads it."""
        result = answer.get("result") or {}
        self.assertTrue(result.get("isError"), answer)
        return result["content"][0]["text"]

    def set_param(self, name, value):
        self.env["ir.config_parameter"].sudo().set_param(name, value)
