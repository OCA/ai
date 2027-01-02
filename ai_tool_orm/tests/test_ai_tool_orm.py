# Copyright 2026 Dixmit
# Copyright 2026 ForgeFlow
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import json

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, new_test_user
from odoo.tools import mute_logger

from ..models.ai_tool_orm_restriction import SENSITIVE_FIELD_RE

JSON_TYPES = {"string", "number", "integer", "boolean", "object", "array", "null"}


def _schema_types(schema):
    if isinstance(schema, dict):
        for key, value in schema.items():
            # A property can be called "type": then its value is a schema.
            if key == "type" and not isinstance(value, dict):
                yield from value if isinstance(value, list) else [value]
            else:
                yield from _schema_types(value)
    elif isinstance(schema, list):
        for item in schema:
            yield from _schema_types(item)


class TestAiToolOrm(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.admin = cls.env.ref("base.user_admin")
        cls.plain = new_test_user(cls.env, login="orm_plain", groups="base.group_user")
        cls.country = cls.env.ref("base.es")
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "Orm Alpha",
                "email": "alpha@example.com",
                "country_id": cls.country.id,
            }
        )
        cls.partner2 = cls.env["res.partner"].create({"name": "Orm Beta"})

    def call(self, name, user=None, **arguments):
        tool = self.env.ref(f"ai_tool_orm.ai_tool_{name}")
        result = tool.with_user(user or self.admin)._execute_tool(**arguments)
        # What the tools answer must go through JSON.
        json.dumps(result)
        return result

    def restrict(self, model, level, field=None):
        values = {"model_id": self.env["ir.model"]._get(model).id, "level": level}
        if field:
            values["field_id"] = self.env["ir.model.fields"]._get(model, field).id
        return self.env["ai.tool.orm.restriction"].create(values)

    # ------------------------------------------------------------------
    # Definitions and restrictions
    # ------------------------------------------------------------------

    def test_definitions_use_json_types(self):
        tools = self.env["ai.tool"].search([("function_name", "like", "_ai_orm_%")])
        self.assertEqual(len(tools), 8)
        for tool in tools:
            definition = tool._get_tool_definition()
            for key in ("inputSchema", "outputSchema"):
                with self.subTest(tool=tool.name, schema=key):
                    self.assertLessEqual(
                        set(_schema_types(definition[key])), JSON_TYPES
                    )

    def test_default_restrictions(self):
        restrictions = self.env["ai.tool.orm.restriction"]
        self.assertEqual(restrictions._model_level("ir.config_parameter"), "none")
        self.assertEqual(restrictions._model_level("ir.rule"), "read")
        self.assertEqual(restrictions._model_level("res.partner"), "full")
        self.assertEqual(restrictions._field_level("res.users", "groups_id"), "read")
        self.assertEqual(restrictions._field_level("res.users", "login"), "full")

    def test_sensitive_names(self):
        for name in ("password", "api_key", "access_token", "secret_key", "x_passwd"):
            self.assertTrue(SENSITIVE_FIELD_RE.search(name), name)
        for name in ("name", "partner_id", "tokenizer_count", "keyboard"):
            self.assertFalse(SENSITIVE_FIELD_RE.search(name), name)
        restrictions = self.env["ai.tool.orm.restriction"]
        self.assertEqual(restrictions._field_level("res.partner", "api_key"), "none")

    def test_restriction_field_of_the_model(self):
        with self.assertRaises(Exception):  # noqa: B017
            self.env["ai.tool.orm.restriction"].create(
                {
                    "model_id": self.env["ir.model"]._get("res.partner").id,
                    "field_id": self.env["ir.model.fields"]
                    ._get("res.users", "login")
                    .id,
                    "level": "none",
                }
            )

    # ------------------------------------------------------------------
    # list_models and describe_model
    # ------------------------------------------------------------------

    def test_list_models(self):
        result = self.call("list_models", pattern="partner")
        models = {entry["model"]: entry for entry in result["models"]}
        self.assertIn("res.partner", models)
        self.assertEqual(models["res.partner"]["name"], "Contact")
        self.assertFalse(result["truncated"])
        limited = self.call("list_models", pattern="res", limit=1)
        self.assertEqual(len(limited["models"]), 1)
        self.assertTrue(limited["truncated"])

    def test_list_models_hides_restricted_ones(self):
        result = self.call("list_models", pattern="config_parameter")
        self.assertEqual(result["models"], [])

    def test_list_models_finds_by_alias(self):
        self.env["ir.model"]._get("res.partner").sudo().ai_alias = "zorglub"
        result = self.call("list_models", pattern="zorglub")
        self.assertEqual([m["model"] for m in result["models"]], ["res.partner"])
        self.assertEqual(result["models"][0]["aliases"], "zorglub")

    def test_list_models_only_those_the_person_may_read(self):
        result = self.call("list_models", user=self.plain, pattern="ir.cron")
        self.assertEqual(result["models"], [])

    def test_describe_model(self):
        model = self.env["ir.model"]._get("res.partner").sudo()
        model.ai_instruction = "Customers have customer_rank above zero."
        self.env["ir.model.fields"]._get(
            "res.partner", "email"
        ).sudo().ai_description = "Where invoices go."
        result = self.call("describe_model", model="res.partner")
        fields = {field["name"]: field for field in result["fields"]}
        self.assertEqual(result["instructions"], model.ai_instruction)
        self.assertEqual(fields["email"]["description"], "Where invoices go.")
        self.assertEqual(fields["name"]["type"], "char")
        self.assertIn("country_id", fields)
        self.assertEqual(fields["country_id"]["relation"], "res.country")
        self.assertEqual(
            result["operations"],
            {"read": True, "create": True, "write": True, "unlink": True},
        )
        # What is too heavy, or a secret, is not offered.
        self.assertNotIn("image_1920", fields)
        self.assertFalse([name for name in fields if SENSITIVE_FIELD_RE.search(name)])

    def test_describe_selection_values(self):
        result = self.call("describe_model", model="res.partner", fields=["type"])
        self.assertEqual(len(result["fields"]), 1)
        self.assertIn("contact", result["fields"][0]["values"])

    def test_describe_model_operations_of_a_restricted_model(self):
        result = self.call("describe_model", model="ir.rule")
        self.assertEqual(
            result["operations"],
            {"read": True, "create": False, "write": False, "unlink": False},
        )

    def test_unknown_and_hidden_models_look_the_same(self):
        with self.assertRaises(UserError) as unknown:
            self.call("describe_model", model="no.such.model")
        with self.assertRaises(UserError) as hidden:
            self.call("describe_model", model="ir.config_parameter")
        self.assertEqual(
            str(unknown.exception).replace("no.such.model", "X"),
            str(hidden.exception).replace("ir.config_parameter", "X"),
        )

    def test_describe_model_needs_access(self):
        with self.assertRaises(AccessError):
            self.call("describe_model", user=self.plain, model="ir.cron")

    def test_restricted_field_is_hidden_everywhere(self):
        self.restrict("res.partner", "none", "email")
        result = self.call("describe_model", model="res.partner")
        self.assertNotIn("email", [field["name"] for field in result["fields"]])
        with self.assertRaises(UserError):
            self.call(
                "search_records",
                model="res.partner",
                domain=[["email", "ilike", "alpha"]],
            )
        with self.assertRaises(UserError):
            self.call(
                "read_records",
                model="res.partner",
                ids=[self.partner.id],
                fields=["email"],
            )
        with self.assertRaises(UserError):
            self.call(
                "update_records",
                model="res.partner",
                ids=[self.partner.id],
                values={"email": "x@example.com"},
            )

    # ------------------------------------------------------------------
    # search_records
    # ------------------------------------------------------------------

    def search(self, **arguments):
        arguments.setdefault("model", "res.partner")
        arguments.setdefault("domain", [["name", "ilike", "Orm "]])
        return self.call("search_records", **arguments)

    def test_search(self):
        result = self.search(fields=["name", "country_id", "create_date", "active"])
        self.assertEqual(result["count"], 2)
        by_name = {record["name"]: record for record in result["records"]}
        self.assertEqual(
            by_name["Orm Alpha"]["country_id"],
            {"id": self.country.id, "name": self.country.display_name},
        )
        self.assertIsNone(by_name["Orm Beta"]["country_id"])
        self.assertTrue(by_name["Orm Alpha"]["create_date"])
        self.assertIs(by_name["Orm Alpha"]["active"], True)

    def test_search_default_fields(self):
        record = self.search(domain=[["id", "=", self.partner.id]])["records"][0]
        self.assertEqual(record, {"id": self.partner.id, "display_name": "Orm Alpha"})

    def test_search_order_limit_offset(self):
        names = [r["display_name"] for r in self.search(order="name desc")["records"]]
        self.assertEqual(names, ["Orm Beta", "Orm Alpha"])
        page = self.search(order="name asc", limit=1, offset=1)
        self.assertEqual([r["display_name"] for r in page["records"]], ["Orm Beta"])
        self.assertEqual(page["count"], 2)

    def test_search_limit_is_capped(self):
        self.assertEqual(self.search(limit=10000)["count"], 2)

    def test_search_count_only(self):
        self.assertEqual(self.search(count_only=True), {"count": 2})

    def test_search_group_by(self):
        result = self.search(group_by="country_id")
        groups = {
            (group["group"]["country_id"] or {}).get("name"): group["count"]
            for group in result["groups"]
        }
        self.assertEqual(groups, {self.country.display_name: 1, None: 1})
        self.assertEqual(result["groups"][0]["measures"], {})
        with self.assertRaises(UserError):
            self.search(group_by="no_such_field")

    # ------------------------------------------------------------------
    # Adding up
    # ------------------------------------------------------------------

    def test_aggregates(self):
        self.partner.color = 3
        self.partner2.color = 5
        result = self.search(
            group_by="is_company", aggregates=["color:sum", "color:avg", "color:max"]
        )
        self.assertEqual(
            result["groups"],
            [
                {
                    "group": {"is_company": False},
                    "count": 2,
                    "measures": {"color:sum": 8, "color:avg": 4.0, "color:max": 5},
                }
            ],
        )

    def test_aggregates_without_groups_are_a_total(self):
        self.partner.color = 3
        self.partner2.color = 5
        result = self.search(aggregates=["color:sum", "color:min"])
        self.assertEqual(
            result["groups"],
            [{"group": {}, "count": 2, "measures": {"color:sum": 8, "color:min": 3}}],
        )

    def test_group_by_a_date_needs_a_period(self):
        result = self.search(group_by="create_date:month")
        self.assertEqual(len(result["groups"]), 1)
        self.assertEqual(result["groups"][0]["count"], 2)
        for group_by in ("create_date", "create_date:fortnight", "name:month"):
            with self.subTest(group_by=group_by), self.assertRaises(UserError):
                self.search(group_by=group_by)

    def test_aggregates_refuse_what_cannot_be_added_up(self):
        for aggregates in (
            ["name:sum"],
            ["color:median"],
            ["color"],
            ["color:sum:avg"],
            ["no_such_field:sum"],
            "color:sum",
            ["color:sum"] * 100,
        ):
            with self.subTest(aggregates=aggregates), self.assertRaises(UserError):
                self.search(aggregates=aggregates)
        self.restrict("res.partner", "none", "color")
        with self.assertRaises(UserError):
            self.search(aggregates=["color:sum"])

    def test_search_through_relations(self):
        result = self.search(
            domain=[["country_id.code", "=", "ES"], ["name", "ilike", "Orm "]]
        )
        self.assertEqual([r["display_name"] for r in result["records"]], ["Orm Alpha"])

    def test_search_logic_operators(self):
        result = self.search(
            domain=["|", ["name", "=", "Orm Alpha"], ["name", "=", "Orm Beta"]]
        )
        self.assertEqual(result["count"], 2)

    def test_search_archived(self):
        self.partner2.active = False
        self.assertEqual(self.search()["count"], 1)
        self.assertEqual(self.search(include_archived=True)["count"], 2)

    def test_search_refuses_what_is_not_valid(self):
        wrong = [
            {"domain": "name = x"},
            {"domain": [["name", "ilike"]]},
            {"domain": [["name", "; drop", "x"]]},
            {"domain": [["no_such_field", "=", 1]]},
            {"domain": [["name", "=", {"a": 1}]]},
            {"domain": [["name", "=", [[1]]]]},
            {"domain": [["country_id.no_such", "=", 1]]},
            {"domain": [["name.x", "=", 1]]},
            {"domain": ["^", ["name", "=", "x"]]},
            {"domain": [["", "=", 1]]},
            {"order": "name; drop table"},
            {"order": "no_such_field"},
            {"order": "name sideways"},
            {"limit": -1},
            {"limit": "many"},
            {"offset": -1},
            {"fields": "name"},
            {"fields": ["no_such_field"]},
            {"fields": ["name"] * 100},
            {"model": "ir.config_parameter"},
            {"bogus": 1},
        ]
        for arguments in wrong:
            with self.subTest(arguments=arguments), self.assertRaises(UserError):
                self.search(**arguments)

    def test_search_does_not_go_through_hidden_models(self):
        self.restrict("res.country", "none")
        with self.assertRaises(UserError):
            self.search(domain=[["country_id.code", "=", "ES"]])

    def test_search_as_a_person_without_access(self):
        with self.assertRaises(AccessError):
            self.call("search_records", user=self.plain, model="ir.cron")

    # ------------------------------------------------------------------
    # read_records
    # ------------------------------------------------------------------

    def test_read(self):
        result = self.call(
            "read_records",
            model="res.partner",
            ids=[self.partner.id, self.partner2.id],
            fields=["name", "email", "write_date"],
        )
        by_id = {record["id"]: record for record in result["records"]}
        self.assertEqual(by_id[self.partner.id]["email"], "alpha@example.com")
        self.assertIsNone(by_id[self.partner2.id]["email"])

    def test_read_wrong_ids(self):
        for ids in ([], "1", [self.partner.id, 999999], [True], list(range(1, 200))):
            with self.subTest(ids=ids), self.assertRaises(UserError):
                self.call("read_records", model="res.partner", ids=ids)

    def test_read_long_text_is_cut(self):
        self.partner.comment = "x" * 5000
        result = self.call(
            "read_records",
            model="res.partner",
            ids=[self.partner.id],
            fields=["comment"],
        )
        self.assertLess(len(result["records"][0]["comment"]), 2100)

    # ------------------------------------------------------------------
    # create, update, archive, delete
    # ------------------------------------------------------------------

    def test_create(self):
        categories = self.env["res.partner.category"].create(
            [{"name": "Orm one"}, {"name": "Orm two"}]
        )
        result = self.call(
            "create_records",
            model="res.partner",
            records=[
                {
                    "name": "Orm Created",
                    "country_id": self.country.id,
                    "category_id": categories.ids,
                    "is_company": True,
                    "comment": None,
                }
            ],
        )
        created = self.env["res.partner"].browse(result["created"][0]["id"])
        self.assertEqual(created.name, "Orm Created")
        self.assertEqual(created.country_id, self.country)
        self.assertEqual(created.category_id, categories)
        self.assertTrue(created.is_company)

    def test_create_refuses_what_is_not_valid(self):
        wrong = [
            {"records": []},
            {"records": "x"},
            {"records": [{}]},
            {"records": [{"name": "x"}] * 100},
            {"records": [{"email": "no name"}]},  # name is required
            {"records": [{"name": "x", "create_date": "2020-01-01"}]},
            {"records": [{"name": "x", "no_such_field": 1}]},
            {"records": [{"name": "x", "type": "nonsense"}]},
            {"records": [{"name": "x", "country_id": "Spain"}]},
            {"records": [{"name": "x", "country_id": True}]},
            {"records": [{"name": "x", "category_id": 3}]},
            {"records": [{"name": "x", "category_id": ["a"]}]},
            {"records": [{"name": "x", "is_company": "yes"}]},
            {"records": [{"name": "x", "color": "red"}]},
            {"records": [{"name": 5}]},
            {"records": [{"name": None}]},
            {"records": [{"name": "x", "child_ids": [1]}]},
            {"records": [{"name": "x"}], "bogus": 1},
        ]
        before = self.env["res.partner"].search_count([])
        for arguments in wrong:
            with (
                self.subTest(arguments=arguments),
                mute_logger("odoo.sql_db"),
                self.assertRaises(UserError),
            ):
                self.call("create_records", model="res.partner", **arguments)
        self.assertEqual(self.env["res.partner"].search_count([]), before)

    def test_create_on_a_read_only_model(self):
        self.restrict("res.partner.category", "read")
        with self.assertRaises(UserError):
            self.call(
                "create_records", model="res.partner.category", records=[{"name": "x"}]
            )

    def test_create_needs_access(self):
        with self.assertRaises(AccessError):
            self.call(
                "create_records",
                user=self.plain,
                model="res.partner.category",
                records=[{"name": "x"}],
            )

    def test_update(self):
        result = self.call(
            "update_records",
            model="res.partner",
            ids=[self.partner.id, self.partner2.id],
            values={"city": "Girona", "country_id": None},
        )
        self.assertEqual(len(result["updated"]), 2)
        self.assertEqual(self.partner.city, "Girona")
        self.assertFalse(self.partner.country_id)

    def test_update_refuses_what_is_not_valid(self):
        for arguments in (
            {"ids": [self.partner.id], "values": {}},
            {"ids": [self.partner.id], "values": {"create_date": "2020-01-01"}},
            {"ids": [self.partner.id], "values": {"display_name": "x"}},
            {"ids": [self.partner.id], "values": {"no_such": 1}},
            {"ids": [self.partner.id, 999999], "values": {"city": "x"}},
            {"ids": [], "values": {"city": "x"}},
            {"ids": list(range(1, 100)), "values": {"city": "x"}},
        ):
            with self.subTest(arguments=arguments), self.assertRaises(UserError):
                self.call("update_records", model="res.partner", **arguments)
        self.assertNotEqual(self.partner.city, "x")

    def test_update_read_only_field(self):
        self.restrict("res.partner", "read", "city")
        with self.assertRaises(UserError):
            self.call(
                "update_records",
                model="res.partner",
                ids=[self.partner.id],
                values={"city": "Girona"},
            )
        # It can still be read.
        result = self.call(
            "read_records", model="res.partner", ids=[self.partner.id], fields=["city"]
        )
        self.assertIn("city", result["records"][0])

    def test_update_cannot_give_rights(self):
        user = new_test_user(self.env, login="orm_target", groups="base.group_user")
        with self.assertRaises(UserError):
            self.call(
                "update_records",
                model="res.users",
                ids=[user.id],
                values={"groups_id": [self.env.ref("base.group_system").id]},
            )
        self.assertFalse(user.has_group("base.group_system"))

    def test_update_needs_access(self):
        with self.assertRaises(AccessError):
            self.call(
                "update_records",
                user=self.plain,
                model="res.partner.category",
                ids=[self.env["res.partner.category"].create({"name": "x"}).id],
                values={"name": "y"},
            )

    def test_archive(self):
        result = self.call(
            "archive_records", model="res.partner", ids=[self.partner.id]
        )
        self.assertEqual(result["archived"][0]["id"], self.partner.id)
        self.assertFalse(self.partner.active)

    def test_archive_needs_an_active_field(self):
        with self.assertRaises(UserError):
            self.call("archive_records", model="res.country", ids=[self.country.id])

    def test_delete(self):
        category = self.env["res.partner.category"].create({"name": "Orm delete"})
        result = self.call(
            "delete_records", model="res.partner.category", ids=[category.id]
        )
        self.assertEqual(result["deleted"], [{"id": category.id, "name": "Orm delete"}])
        self.assertFalse(category.exists())
        with self.assertRaises(UserError):
            self.call("delete_records", model="res.partner.category", ids=[category.id])

    def test_delete_a_read_only_model(self):
        category = self.env["res.partner.category"].create({"name": "Orm keep"})
        self.restrict("res.partner.category", "read")
        with self.assertRaises(UserError):
            self.call("delete_records", model="res.partner.category", ids=[category.id])
        self.assertTrue(category.exists())

    def test_delete_needs_access(self):
        category = self.env["res.partner.category"].create({"name": "Orm keep"})
        with self.assertRaises(AccessError):
            self.call(
                "delete_records",
                user=self.plain,
                model="res.partner.category",
                ids=[category.id],
            )
        self.assertTrue(category.exists())

    def test_cannot_write_system_models(self):
        for model, values in (
            ("ir.rule", {"name": "x"}),
            ("ir.config_parameter", {"key": "x", "value": "y"}),
            ("ir.actions.server", {"name": "x"}),
        ):
            with self.subTest(model=model), self.assertRaises(UserError):
                self.call("create_records", model=model, records=[values])
