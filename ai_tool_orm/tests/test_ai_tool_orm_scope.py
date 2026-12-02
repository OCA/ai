# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase

# What each tool does to the data, and so what it asks of the ceiling of a scope.
NEEDS = {
    "_ai_orm_list_models": "read",
    "_ai_orm_describe_model": "read",
    "_ai_orm_search_records": "read",
    "_ai_orm_read_records": "read",
    "_ai_orm_create_records": "write",
    "_ai_orm_update_records": "write",
    "_ai_orm_archive_records": "write",
    "_ai_orm_delete_records": "delete",
    "_ai_orm_cfg_aggregate": "read",
    "_ai_orm_cfg_search": "read",
    "_ai_orm_cfg_read": "read",
    "_ai_orm_cfg_create": "write",
    "_ai_orm_cfg_update": "write",
    "_ai_orm_cfg_archive": "write",
    "_ai_orm_cfg_delete": "delete",
}


class TestAiToolOrmScope(TransactionCase):
    """A scope limits the ORM tools by what they do to the data."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.admin = cls.env.ref("base.user_admin")
        scopes = cls.env["ai.scope"]
        cls.read = scopes.create({"name": "Read", "max_access": "read"})
        cls.write = scopes.create({"name": "Write", "max_access": "write"})
        cls.delete = scopes.create({"name": "Delete", "max_access": "delete"})
        cls.tools = cls.env["ai.tool"].search([("function_name", "like", "_ai_orm_%")])

    def bound(self, scope=None):
        """The tools as a call within ``scope`` sees them."""
        tools = self.tools.with_user(self.admin)
        if scope:
            tools = tools.with_context(ai_scope_ids=scope.ids)
        return tools

    def allowed(self, scope=None):
        return self.bound(scope).filtered(lambda tool: tool._ai_allowed())

    def test_every_tool_says_what_it_needs(self):
        ai_tool = self.env["ai.tool"]
        for function_name, need in NEEDS.items():
            with self.subTest(function=function_name):
                function = getattr(ai_tool, function_name)
                self.assertEqual(function._ai_need, need)

    def test_no_scope_offers_every_tool(self):
        self.assertEqual(self.allowed(), self.tools)

    def test_a_scope_that_reads_offers_only_the_tools_that_read(self):
        allowed = self.allowed(self.read)
        self.assertTrue(allowed)
        self.assertEqual({tool._ai_need() for tool in allowed}, {"read"})
        self.assertEqual(
            set(allowed.mapped("function_name")),
            {
                "_ai_orm_list_models",
                "_ai_orm_describe_model",
                "_ai_orm_search_records",
                "_ai_orm_read_records",
            },
        )

    def test_a_scope_that_writes_leaves_out_only_the_tools_that_delete(self):
        left_out = self.tools - self.allowed(self.write)
        self.assertEqual(left_out.mapped("function_name"), ["_ai_orm_delete_records"])

    def test_a_scope_that_deletes_offers_every_tool(self):
        self.assertEqual(self.allowed(self.delete), self.tools)

    def test_the_lowest_scope_wins(self):
        tools = self.tools.with_user(self.admin).with_context(
            ai_scope_ids=[self.delete.id, self.read.id]
        )
        allowed = tools.filtered(lambda tool: tool._ai_allowed())
        self.assertEqual({tool._ai_need() for tool in allowed}, {"read"})

    def test_a_scope_that_reads_does_not_let_it_write(self):
        before = self.env["res.partner"].search_count([])
        tool = self.env.ref("ai_tool_orm.ai_tool_create_records")
        tool = tool.with_user(self.admin).with_context(ai_scope_ids=self.read.ids)
        with self.assertRaises(AccessError):
            tool._execute_tool(model="res.partner", records=[{"name": "Scoped"}])
        self.assertEqual(self.env["res.partner"].search_count([]), before)

    def test_a_scope_that_writes_does_not_let_it_delete(self):
        partner = self.env["res.partner"].create({"name": "Scoped Delete"})
        tool = self.env.ref("ai_tool_orm.ai_tool_delete_records")
        tool = tool.with_user(self.admin).with_context(ai_scope_ids=self.write.ids)
        with self.assertRaises(AccessError):
            tool._execute_tool(model="res.partner", ids=partner.ids)
        self.assertTrue(partner.exists())

    def test_a_scope_that_reads_still_lets_it_read(self):
        partner = self.env["res.partner"].create({"name": "Scoped Read"})
        tool = self.env.ref("ai_tool_orm.ai_tool_read_records")
        tool = tool.with_user(self.admin).with_context(ai_scope_ids=self.read.ids)
        result = tool._execute_tool(
            model="res.partner", ids=partner.ids, fields=["name"]
        )
        self.assertEqual(result["records"][0]["name"], "Scoped Read")
