# Copyright 2026 Quartile (https://www.quartile.co)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, new_test_user


class TestAiToolWrite(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        IrModelFields = cls.env["ir.model.fields"]
        IrModelFields.search(
            ["|", ("ai_no_read", "=", True), ("ai_no_write", "=", True)]
        ).write({"ai_no_read": False, "ai_no_write": False})
        cls.env["ir.model"].search([("ai_write_allowed", "=", True)]).write(
            {"ai_write_allowed": False}
        )
        cls.env["ir.model"]._get("res.partner").ai_write_allowed = True
        cls.user = new_test_user(
            cls.env,
            login="ai_writer",
            groups="base.group_user,base.group_partner_manager",
        )
        cls.partner = cls.env["res.partner"].create({"name": "Tanaka"})
        cls.tags = cls.env["res.partner.category"].create(
            [{"name": "A"}, {"name": "B"}, {"name": "C"}]
        )

    def _tool(self, name, user=None):
        return self.env.ref("ai_tool_write.%s_tool" % name).with_user(user or self.user)

    def test_agent_workflow(self):
        # The way an agent uses the module, through the ai.tool records.
        tag_a, tag_b, tag_c = self.tags
        res = self._tool("create_record")._execute_tool(
            model="res.partner",
            values={"name": "Sato", "category_id": [tag_a.id, tag_b.id]},
        )
        record = res["records"][0]
        self.assertEqual(record["name"], "Sato")
        self.assertEqual(sorted(record["category_id"]), sorted([tag_a.id, tag_b.id]))
        partner = self.env["res.partner"].browse(record["id"])
        res = self._tool("write_record")._execute_tool(
            model="res.partner",
            ids=[partner.id],
            values={"category_id": {"add": [tag_c.id], "remove": [tag_a.id]}},
        )
        self.assertEqual(partner.category_id, tag_b | tag_c)
        self.assertTrue(tag_a.exists())  # unlinked, not deleted
        self._tool("unlink_record")._execute_tool(model="res.partner", ids=[partner.id])
        self.assertFalse(partner.exists())

    def test_model_not_open(self):
        with self.assertRaisesRegex(UserError, "not open to AI writes"):
            self._tool("create_record")._execute_tool(
                model="res.partner.category", values={"name": "D"}
            )

    def test_refused_fields(self):
        # Each refused field fails the whole call, so nothing is written.
        self.env["ir.model.fields"]._get("res.partner", "email").ai_no_write = True
        self.env["ir.model.fields"]._get("res.partner", "phone").ai_no_read = True
        for name, value in [
            ("email", "sato@example.com"),  # ai_no_write
            ("phone", "0123"),  # ai_no_read
            ("commercial_partner_id", self.partner.id),  # computed, readonly
            ("child_ids", []),  # one2many
            ("image_1920", False),  # binary
            ("create_uid", self.user.id),  # magic
        ]:
            with self.assertRaisesRegex(UserError, name):
                self._tool("write_record")._execute_tool(
                    model="res.partner",
                    ids=[self.partner.id],
                    values={"name": "Changed", name: value},
                )
        self.assertEqual(self.partner.name, "Tanaka")

    def test_readonly_by_state(self):
        # A field readonly but in draft is writable on create and on draft records.
        self.env["ir.model"]._get("fetchmail.server").ai_write_allowed = True
        admin = new_test_user(
            self.env, login="ai_admin", groups="base.group_user,base.group_system"
        )
        res = self._tool("create_record", admin)._execute_tool(
            model="fetchmail.server", values={"name": "In", "server": "imap.test"}
        )
        server = self.env["fetchmail.server"].browse(res["records"][0]["id"])
        server.state = "done"
        with self.assertRaisesRegex(UserError, "server"):
            self._tool("write_record", admin)._execute_tool(
                model="fetchmail.server", ids=[server.id], values={"server": "x"}
            )

    def test_link_unreadable_record(self):
        # Linking records the user cannot see is refused, though the ORM allows it.
        company = self.env["res.company"].create({"name": "Other"})
        hidden = self.env["res.partner"].create(
            {"name": "Hidden", "company_id": company.id}
        )
        with self.assertRaises(AccessError):
            self._tool("write_record")._execute_tool(
                model="res.partner",
                ids=[self.partner.id],
                values={"parent_id": hidden.id},
            )
        with self.assertRaisesRegex(UserError, "do not exist"):
            self._tool("write_record")._execute_tool(
                model="res.partner",
                ids=[self.partner.id],
                values={"category_id": [self.tags[0].id, 0]},
            )
        with self.assertRaisesRegex(UserError, "list of integers"):
            self._tool("write_record")._execute_tool(
                model="res.partner", ids=[True], values={"name": "X"}
            )

    def test_computed_from_forbidden_field(self):
        # A field merely computed from a forbidden one, without inverse, stays open.
        self.env["ir.model.fields"]._get("res.partner", "parent_id").ai_no_write = True
        self._tool("write_record")._execute_tool(
            model="res.partner", ids=[self.partner.id], values={"user_id": self.user.id}
        )
        self.assertEqual(self.partner.user_id, self.user)

    def test_company_dependent_field(self):
        # Its inverse declares no dependencies, yet writes only its own value.
        self._tool("write_record")._execute_tool(
            model="res.partner", ids=[self.partner.id], values={"barcode": "123"}
        )
        self.assertEqual(self.partner.barcode, "123")

    def test_write_through_closed_model(self):
        # A related or inverse field must not write a model closed to AI writes.
        self.env["ir.model"]._get("res.partner").ai_write_allowed = False
        self.env["ir.model"]._get("res.users").ai_write_allowed = True
        self.env["ir.model"]._get("res.company").ai_write_allowed = True
        admin = new_test_user(
            self.env, login="ai_admin", groups="base.group_user,base.group_system"
        )
        with self.assertRaisesRegex(UserError, "email"):
            self._tool("write_record", admin)._execute_tool(
                model="res.users", ids=[admin.id], values={"email": "x@example.com"}
            )
        self.env["ir.model"]._get("res.partner").ai_write_allowed = True
        self._tool("write_record", admin)._execute_tool(
            model="res.users", ids=[admin.id], values={"email": "x@example.com"}
        )
        self.assertEqual(admin.partner_id.email, "x@example.com")
        # The inverse of street declares no dependencies to tell what it writes.
        with self.assertRaisesRegex(UserError, "street"):
            self._tool("write_record", admin)._execute_tool(
                model="res.company", ids=[admin.company_id.id], values={"street": "X"}
            )

    def test_inverse_on_relational_dependency(self):
        # Following a partner creates mail.followers, a model closed to AI writes.
        follower = self.user.partner_id
        with self.assertRaisesRegex(UserError, "message_partner_ids"):
            self._tool("write_record")._execute_tool(
                model="res.partner",
                ids=[self.partner.id],
                values={"message_partner_ids": [follower.id]},
            )
        self.env["ir.model"]._get("mail.followers").ai_write_allowed = True
        self._tool("write_record")._execute_tool(
            model="res.partner",
            ids=[self.partner.id],
            values={"message_partner_ids": [follower.id]},
        )
        self.assertIn(follower, self.partner.message_partner_ids)
