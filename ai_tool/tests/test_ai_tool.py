# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from freezegun import freeze_time

from odoo.tests.common import TransactionCase

from ..tools import aitool


class TestAiTool(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "Test Partner"})

    def test_tool(self):
        definition = self.env.ref("ai_tool.current_date")._get_tool_definition()
        self.assertEqual(definition["inputSchema"]["type"], "object")
        self.assertEqual(definition["outputSchema"]["type"], "object")

    def test_get_date_tool(self):
        with freeze_time("2024-01-01"):
            tool = self.env.ref("ai_tool.current_date")
            result = tool._execute_tool(record=tool)
            self.assertEqual(result["date"], "2024-01-01")

    def test_post_message_tool(self):
        partner = self.partner
        messages = partner.message_ids
        tool = self.env.ref("ai_tool.post_message")
        tool._execute_tool(message="Hello World", record=partner)
        self.assertEqual(len(partner.message_ids), len(messages) + 1)
        self.assertRegex((partner.message_ids - messages).body, "Hello World")

    def test_tool_no_record(self):
        tool = self.env.ref("ai_tool.post_message")
        with self.assertRaises(ValueError):
            tool._execute_tool(message="Hello World")

    def test_post_message_tool_no_record(self):
        tool = self.env.ref("ai_tool.post_message")
        tool.kind = "generic"
        with self.assertRaises(ValueError):
            tool._execute_tool(message="Hello World", record=self.partner)

    def test_post_message_tool_record_different_model(self):
        tool = self.env.ref("ai_tool.post_message")
        tool.kind = "record"
        with self.assertRaises(ValueError):
            tool._execute_tool(message="Hello World", record=self.partner)

    def test_tools_work_for_regular_users(self):
        user = self.env["res.users"].create(
            {
                "name": "Regular User",
                "login": "regular_tool_user",
                "email": "regular_tool_user@example.com",
            }
        )
        tool = self.env.ref("ai_tool.current_date").with_user(user)
        with freeze_time("2024-01-01"):
            self.assertEqual(tool._execute_tool()["date"], "2024-01-01")
        self.assertEqual(tool._get_tool_definition()["inputSchema"]["type"], "object")


class TestAiToolSchemas(TransactionCase):
    def test_static_schema_is_kept(self):
        tool = self.env.ref("ai_tool.current_date")
        func = aitool({"a": {"type": "string"}}, {}, ["a"])(lambda self: {})
        self.assertEqual(
            func._ai_tool(tool),
            {"input": {"a": {"type": "string"}}, "required": ["a"], "output": {}},
        )

    def test_schema_can_depend_on_the_tool(self):
        tool = self.env.ref("ai_tool.current_date")
        func = aitool(
            lambda tool: {"name": {"type": "string", "description": tool.name}},
            lambda tool: {"seen": {"type": "string"}},
            lambda tool: ["name"],
        )(lambda self: {"seen": self.name})
        with patch.object(type(tool), "_ai_get_date", func):
            definition = tool._get_tool_definition()
            self.assertEqual(
                definition["inputSchema"],
                {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "get_date"}
                    },
                    "required": ["name"],
                },
            )
            self.assertEqual(
                definition["outputSchema"]["properties"], {"seen": {"type": "string"}}
            )
            # The function of a tool of this model runs on the record of the tool.
            self.assertEqual(tool._execute_tool(), {"seen": "get_date"})

    def test_schema_from_a_function(self):
        tool = self.env.ref("ai_tool.current_date")

        def schema(self):
            return {
                "input": {"name": {"type": "string", "description": self.name}},
                "required": ["name"],
                "output": {"seen": {"type": "string"}},
            }

        func = aitool(function="_ai_get_date_schema")(lambda self: {})
        with (
            patch.object(type(tool), "_ai_get_date", func),
            patch.object(type(tool), "_ai_get_date_schema", schema, create=True),
        ):
            definition = tool._get_tool_definition()
        self.assertEqual(
            definition["inputSchema"],
            {
                "type": "object",
                "properties": {"name": {"type": "string", "description": "get_date"}},
                "required": ["name"],
            },
        )
        self.assertEqual(
            definition["outputSchema"],
            {"type": "object", "properties": {"seen": {"type": "string"}}},
        )

    def test_tools_of_other_models_run_on_the_model(self):
        tool = self.env.ref("ai_tool.current_date")
        self.assertEqual(tool._get_target(), tool)
        tool.sudo().model_id = self.env["ir.model"]._get("res.partner")
        self.assertEqual(tool._get_target(), self.env["res.partner"])
