# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from odoo.exceptions import AccessError
from odoo.tests.common import new_test_user
from odoo.tools import mute_logger

from odoo.addons.ai_tool.tools import aitool

from .common import McpHttpCase


class TestMcpScope(McpHttpCase):
    """A scope on the server limits what the AI does through it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.read = cls.env["ai.scope"].create({"name": "Read", "max_access": "read"})
        cls.write = cls.env["ai.scope"].create({"name": "Write", "max_access": "write"})

    def writing(self):
        """The date tool, as one that changes data."""
        function = aitool(
            output_schema={"date": {"type": "string"}},
            need="write",
        )(lambda self: {"date": "2024-01-01"})
        return patch.object(type(self.env["ai.tool"]), "_ai_get_date", function)

    def names(self):
        response = self.mcp("tools/list")
        self.assertEqual(response.status_code, 200)
        return [tool["name"] for tool in response.json()["result"]["tools"]]

    def test_no_scope_offers_the_tool(self):
        with self.writing():
            self.assertEqual(self.names(), ["get_date"])
            self.tool_ok(self.call_tool())

    def test_a_scope_that_reads_does_not_offer_a_tool_that_writes(self):
        self.server.scope_id = self.read
        with self.writing():
            self.assertEqual(self.names(), [])
            answer = self.call_tool()
        self.assertEqual(answer["error"]["message"], "Unknown tool")
        log = self.env["mcp.server.log"].search([], order="id desc", limit=1)
        self.assertEqual(log.error, "Tool not allowed by the AI scope")

    def test_a_scope_that_writes_offers_it(self):
        self.server.scope_id = self.write
        with self.writing():
            self.assertEqual(self.names(), ["get_date"])
            self.tool_ok(self.call_tool())

    def test_a_tool_that_does_not_say_is_not_limited(self):
        self.server.scope_id = self.read
        self.assertEqual(self.names(), ["get_date"])
        self.tool_ok(self.call_tool())

    def test_a_tool_waiting_for_approval_is_not_asked_when_the_scope_forbids_it(self):
        self.server.write(
            {"scope_id": self.read.id, "confirm_tool_ids": [(4, self.tool.id)]}
        )
        with self.writing():
            answer = self.call_tool()
        self.assertEqual(answer["error"]["message"], "Unknown tool")
        self.assertFalse(self.env["mcp.server.approval"].search([]))

    def test_a_scope_narrowed_after_asking_stops_the_confirmation(self):
        self.server.confirm_tool_ids = self.tool
        with self.writing():
            text = self.tool_ok(self.call_tool())["content"][0]["text"]
            token = text.split('"token": "')[1].split('"')[0]
            self.server.scope_id = self.read
            answer = self.call_tool("confirm_action", {"token": token})
        self.assertIn("no longer available", self.tool_error(answer))
        log = self.env["mcp.server.log"].search([], order="id desc", limit=1)
        self.assertEqual(log.error, "Tool not allowed by the AI scope")

    def test_only_an_administrator_sees_the_scope(self):
        plain = new_test_user(
            self.env, login="mcp_scope_plain", groups="base.group_user"
        )
        self._make_key(self.server, plain)
        self.server.scope_id = self.read
        self.env.invalidate_all()
        with self.assertRaises(AccessError):
            self.server.with_user(plain).scope_id  # noqa: B018
        with self.assertRaises(AccessError):
            self.server.with_user(plain).write({"scope_id": False})

    def test_a_scope_in_use_cannot_be_deleted(self):
        self.server.scope_id = self.read
        # The database refuses it (ondelete restrict), in a savepoint.
        with (
            mute_logger("odoo.sql_db"),
            self.assertRaises(Exception),  # noqa: B017
            self.env.cr.savepoint(),
        ):
            self.read.unlink()
