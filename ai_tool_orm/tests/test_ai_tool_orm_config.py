# Copyright 2026 Dixmit
# Copyright 2026 ForgeFlow
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import json

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user
from odoo.tools import mute_logger

from .test_ai_tool_orm import JSON_TYPES, _schema_types


class TestAiToolOrmConfig(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.admin = cls.env.ref("base.user_admin")
        cls.plain = new_test_user(
            cls.env, login="orm_cfg_plain", groups="base.group_user"
        )
        cls.company = cls.env["res.partner"].create(
            {"name": "Cfg Company", "is_company": True, "city": "Girona", "vat": "ESA1"}
        )
        cls.person = cls.env["res.partner"].create(
            {"name": "Cfg Person", "is_company": False, "city": "Vic", "vat": "ESB2"}
        )
        cls.names = ["name", "email", "city", "is_company", "country_id", "type"]

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def fields_of(self, model, names):
        return self.env["ir.model.fields"].search(
            [("model", "=", model), ("name", "in", names)]
        )

    def make(
        self,
        operation="search",
        model="res.partner",
        names=None,
        measures=None,
        **values,
    ):
        values.setdefault("name", f"cfg_{operation}")
        values.setdefault("description", f"{operation} for the tests")
        if measures is not None:
            values["orm_measure_field_ids"] = [
                (6, 0, self.fields_of(model, measures).ids)
            ]
        return self.env["ai.tool"].create(
            {
                "orm_operation": operation,
                "orm_model_id": self.env["ir.model"]._get(model).id,
                "orm_field_ids": [
                    (
                        6,
                        0,
                        self.fields_of(
                            model, self.names if names is None else names
                        ).ids,
                    )
                ],
                **values,
            }
        )

    def call_tool(self, tool, user=None, **arguments):
        result = tool.with_user(user or self.admin)._execute_tool(**arguments)
        json.dumps(result)
        return result

    def schema(self, tool, user=None):
        return tool.with_user(user or self.admin)._get_tool_definition()["inputSchema"]

    # ------------------------------------------------------------------
    # Setting up a tool
    # ------------------------------------------------------------------

    def test_creating_a_tool_sets_how_it_runs(self):
        tool = self.make("read", name="cfg_a")
        self.assertEqual(tool.kind, "generic")
        self.assertEqual(tool.function_name, "_ai_orm_cfg_read")
        self.assertEqual(tool.model_id, self.env["ir.model"]._get("ai.tool"))
        tool.orm_operation = "delete"
        self.assertEqual(tool.function_name, "_ai_orm_cfg_delete")

    def test_definitions_use_json_types(self):
        for operation in (
            "search",
            "read",
            "create",
            "update",
            "archive",
            "delete",
            "aggregate",
        ):
            tool = self.make(operation, name=f"cfg_{operation}")
            definition = tool._get_tool_definition()
            self.assertEqual(definition["name"], f"cfg_{operation}")
            for key in ("inputSchema", "outputSchema"):
                with self.subTest(operation=operation, schema=key):
                    self.assertLessEqual(
                        set(_schema_types(definition[key])), JSON_TYPES
                    )
            self.assertNotIn("model", definition["inputSchema"]["properties"])

    def test_constraints(self):
        wrong = [
            {"name": "has space"},
            {"name": "x" * 65},
            {"name": ""},
            {"description": False},
            {"orm_limit": 0},
            {"orm_limit": 100000},
            {"orm_domain": "not a domain"},
            {"orm_domain": "{'a': 1}"},
            {"orm_domain": "[('no_such_field', '=', 1)]"},
            {"orm_domain": "__import__('os')"},
        ]
        for values in wrong:
            with (
                self.subTest(values=values),
                mute_logger("odoo.sql_db"),
                self.assertRaises(ValidationError),
            ):
                self.make(**values)

    def test_name_is_unique(self):
        self.make(name="cfg_same")
        with self.assertRaises(ValidationError):
            self.make("read", name="cfg_same")

    def test_fields_of_another_model(self):
        with self.assertRaises(ValidationError):
            self.make(names=["name"]).write(
                {"orm_field_ids": [(6, 0, self.fields_of("res.users", ["login"]).ids)]}
            )

    def test_writing_tools_need_fields(self):
        for operation in ("create", "update"):
            with self.subTest(operation=operation), self.assertRaises(ValidationError):
                self.make(operation, names=[], name=f"cfg_{operation}")

    def test_creating_tool_lists_the_required_fields(self):
        with self.assertRaises(ValidationError) as error:
            self.make(
                "create", model="res.partner.category", names=["color"], name="cfg_tag"
            )
        self.assertIn("name", str(error.exception))
        self.make(
            "create", model="res.partner.category", names=["name"], name="cfg_tag"
        )

    # ------------------------------------------------------------------
    # What the AI is told
    # ------------------------------------------------------------------

    def test_search_schema(self):
        tool = self.make(orm_limit=20)
        properties = self.schema(tool)["properties"]
        self.assertEqual(
            set(properties["fields"]["items"]["enum"]),
            {"id", "display_name", *self.names},
        )
        self.assertEqual(properties["limit"]["maximum"], 20)
        self.assertIn("city", properties["domain"]["description"])
        self.assertNotIn("vat", properties["domain"]["description"])
        # Adding up is another tool.
        self.assertNotIn("group_by", properties)
        self.assertNotIn("aggregates", properties)

    def test_create_schema_describes_each_field(self):
        tool = self.make("create", names=["name", "type", "is_company", "country_id"])
        item = self.schema(tool)["properties"]["records"]["items"]
        self.assertFalse(item["additionalProperties"])
        properties = item["properties"]
        self.assertIn("contact", properties["type"]["enum"])
        # A value that can be empty says so in its list too.
        self.assertIn(None, properties["type"]["enum"])
        self.assertEqual(properties["type"]["type"], ["string", "null"])
        self.assertEqual(properties["is_company"]["type"], "boolean")
        self.assertEqual(properties["country_id"]["type"], ["integer", "null"])
        self.assertIn("res.country", properties["country_id"]["description"])

    def test_update_schema(self):
        tool = self.make("update", names=["city"])
        properties = self.schema(tool)["properties"]
        self.assertEqual(list(properties["values"]["properties"]), ["city"])
        self.assertEqual(properties["values"]["minProperties"], 1)
        self.assertEqual(self.schema(tool)["required"], ["ids", "values"])

    def test_schema_follows_the_restrictions(self):
        self.env["ai.tool.orm.restriction"].create(
            {
                "model_id": self.env["ir.model"]._get("res.partner").id,
                "field_id": self.env["ir.model.fields"]._get("res.partner", "email").id,
                "level": "none",
            }
        )
        tool = self.make()
        enum = self.schema(tool)["properties"]["fields"]["items"]["enum"]
        self.assertNotIn("email", enum)

    def test_a_person_without_the_model_still_gets_the_definition(self):
        tool = self.make(model="ir.cron", names=["name"], name="cfg_cron")
        self.assertIn("properties", self.schema(tool, self.plain))

    # ------------------------------------------------------------------
    # Search and read
    # ------------------------------------------------------------------

    def test_search_returns_only_the_fields_of_the_tool(self):
        tool = self.make(orm_domain="[('name', 'ilike', 'Cfg ')]")
        records = self.call_tool(tool)["records"]
        self.assertEqual(len(records), 2)
        for record in records:
            self.assertLessEqual(set(record), {"id", "display_name", *self.names})
            self.assertNotIn("vat", record)

    def test_base_domain_is_always_applied(self):
        tool = self.make(
            orm_domain="[('is_company', '=', True), ('name', 'ilike', 'Cfg ')]"
        )
        self.assertEqual(self.call_tool(tool)["count"], 1)
        # What the AI asks cannot widen it.
        result = self.call_tool(
            tool, domain=["|", ["is_company", "=", False], ["name", "ilike", "Cfg "]]
        )
        self.assertEqual(
            {r["display_name"] for r in result["records"]}, {"Cfg Company"}
        )
        self.assertEqual(self.call_tool(tool, count_only=True), {"count": 1})
        with self.assertRaises(UserError):
            self.call_tool(tool, group_by="is_company")

    def test_search_refuses_fields_out_of_the_tool(self):
        tool = self.make(orm_domain="[('name', 'ilike', 'Cfg ')]")
        for arguments in (
            {"domain": [["vat", "=", "ESA1"]]},
            {"domain": [["country_id.code", "=", "ES"]]},
            {"domain": [["country_id.name", "ilike", "x"]]},
            {"fields": ["vat"]},
            {"order": "vat"},
            {"group_by": "vat"},
            {"aggregates": ["color:sum"]},
            {"model": "res.users"},
        ):
            with self.subTest(arguments=arguments), self.assertRaises(UserError):
                self.call_tool(tool, **arguments)

    def test_search_limit_is_the_one_of_the_tool(self):
        tool = self.make(orm_limit=1, orm_domain="[('name', 'ilike', 'Cfg ')]")
        result = self.call_tool(tool, limit=100)
        self.assertEqual(len(result["records"]), 1)
        self.assertEqual(result["count"], 2)

    def test_read(self):
        tool = self.make("read", orm_domain="[('is_company', '=', True)]")
        records = self.call_tool(tool, ids=[self.company.id], fields=["name", "city"])[
            "records"
        ]
        self.assertEqual(records[0]["city"], "Girona")
        with self.assertRaises(UserError):
            self.call_tool(tool, ids=[self.person.id])
        with self.assertRaises(UserError):
            self.call_tool(tool, ids=[self.company.id], fields=["vat"])

    # ------------------------------------------------------------------
    # Changing records
    # ------------------------------------------------------------------

    def test_create(self):
        tool = self.make("create", names=["name", "city"])
        created = self.call_tool(tool, records=[{"name": "Cfg New", "city": "Roses"}])
        partner = self.env["res.partner"].browse(created["created"][0]["id"])
        self.assertEqual((partner.name, partner.city), ("Cfg New", "Roses"))
        for records in (
            [{"name": "x", "vat": "ES1"}],
            [{"name": "x", "is_company": True}],
            [{"city": "no name"}],
        ):
            with (
                self.subTest(records=records),
                mute_logger("odoo.sql_db"),
                self.assertRaises(UserError),
            ):
                self.call_tool(tool, records=records)

    def test_update_only_what_the_tool_lists_and_reaches(self):
        tool = self.make(
            "update", names=["city"], orm_domain="[('is_company', '=', True)]"
        )
        self.call_tool(tool, ids=[self.company.id], values={"city": "Figueres"})
        self.assertEqual(self.company.city, "Figueres")
        with self.assertRaises(UserError):
            self.call_tool(tool, ids=[self.person.id], values={"city": "Figueres"})
        with self.assertRaises(UserError):
            self.call_tool(tool, ids=[self.company.id], values={"name": "Renamed"})
        self.assertEqual(self.company.name, "Cfg Company")

    def test_archive_and_delete_only_reach_the_base_domain(self):
        archive = self.make(
            "archive", names=[], orm_domain="[('is_company', '=', True)]", name="cfg_a"
        )
        with self.assertRaises(UserError):
            self.call_tool(archive, ids=[self.person.id])
        self.assertTrue(self.person.active)
        self.call_tool(archive, ids=[self.company.id])
        self.assertFalse(self.company.active)
        category = self.env["res.partner.category"].create({"name": "Cfg tag"})
        other = self.env["res.partner.category"].create({"name": "Other tag"})
        delete = self.make(
            "delete",
            model="res.partner.category",
            names=[],
            orm_domain="[('name', '=', 'Cfg tag')]",
            name="cfg_d",
        )
        with self.assertRaises(UserError):
            self.call_tool(delete, ids=[other.id])
        self.assertTrue(other.exists())
        self.call_tool(delete, ids=[category.id])
        self.assertFalse(category.exists())

    # ------------------------------------------------------------------
    # On top of everything else
    # ------------------------------------------------------------------

    def test_the_rights_of_the_person_still_apply(self):
        tool = self.make("update", names=["name"], orm_domain="[]")
        with self.assertRaises(AccessError):
            self.call_tool(
                tool, user=self.plain, ids=[self.person.id], values={"name": "x"}
            )
        self.assertEqual(self.person.name, "Cfg Person")

    def test_global_restrictions_still_apply(self):
        self.env["ai.tool.orm.restriction"].create(
            {
                "model_id": self.env["ir.model"]._get("res.partner").id,
                "level": "read",
            }
        )
        tool = self.make("update", names=["name"], orm_domain="[]")
        with self.assertRaises(UserError):
            self.call_tool(tool, ids=[self.person.id], values={"name": "x"})
        self.env["ai.tool.orm.restriction"].search(
            [("model_name", "=", "res.partner")]
        ).unlink()
        self.env["ai.tool.orm.restriction"].create(
            {
                "model_id": self.env["ir.model"]._get("res.partner").id,
                "field_id": self.env["ir.model.fields"]._get("res.partner", "city").id,
                "level": "none",
            }
        )
        read = self.make("read", name="cfg_r")
        with self.assertRaises(UserError):
            self.call_tool(read, ids=[self.person.id], fields=["city"])

    # ------------------------------------------------------------------
    # Adding up
    # ------------------------------------------------------------------

    def aggregate_tool(self, **values):
        values.setdefault("names", ["is_company", "country_id", "create_date", "city"])
        values.setdefault("measures", ["color"])
        values.setdefault("orm_domain", "[('name', 'ilike', 'Cfg ')]")
        return self.make("aggregate", **values)

    def test_aggregate_schema(self):
        properties = self.schema(self.aggregate_tool())["properties"]
        groups = properties["group_by"]["items"]["enum"]
        self.assertIn("is_company", groups)
        self.assertIn("create_date:month", groups)
        self.assertNotIn("create_date", groups)
        self.assertNotIn("vat", groups)
        self.assertEqual(properties["group_by"]["maxItems"], 3)
        self.assertEqual(
            set(properties["measures"]["items"]["enum"]),
            {"color:sum", "color:avg", "color:min", "color:max"},
        )
        self.assertIn("city", properties["domain"]["description"])
        self.assertNotIn("color", properties["domain"]["description"])

    def test_aggregate_schema_follows_the_functions(self):
        tool = self.aggregate_tool(orm_functions="sum")
        enum = self.schema(tool)["properties"]["measures"]["items"]["enum"]
        self.assertEqual(enum, ["color:sum"])

    def test_aggregate(self):
        self.company.color = 4
        self.person.color = 2
        tool = self.aggregate_tool()
        result = self.call_tool(
            tool, group_by=["is_company"], measures=["color:sum", "color:avg"]
        )
        by_group = {
            group["group"]["is_company"]: (group["count"], group["measures"])
            for group in result["groups"]
        }
        self.assertEqual(
            by_group,
            {
                True: (1, {"color:sum": 4, "color:avg": 4.0}),
                False: (1, {"color:sum": 2, "color:avg": 2.0}),
            },
        )
        # The records themselves are not in the answer.
        self.assertNotIn("records", result)

    def test_aggregate_total_and_periods(self):
        self.company.color = 4
        self.person.color = 2
        tool = self.aggregate_tool()
        total = self.call_tool(tool, measures=["color:sum"])
        self.assertEqual(
            total["groups"],
            [{"group": {}, "count": 2, "measures": {"color:sum": 6}}],
        )
        by_month = self.call_tool(tool, group_by=["create_date:month"])
        self.assertEqual(by_month["groups"][0]["count"], 2)

    def test_aggregate_base_domain(self):
        tool = self.aggregate_tool(
            orm_domain="[('is_company', '=', True), ('name', 'ilike', 'Cfg ')]"
        )
        result = self.call_tool(
            tool,
            domain=["|", ["is_company", "=", False], ["city", "=", "Girona"]],
            group_by=["is_company"],
        )
        self.assertEqual([g["group"] for g in result["groups"]], [{"is_company": True}])

    def test_aggregate_smallest_group(self):
        tool = self.aggregate_tool(orm_min_group_size=2)
        result = self.call_tool(tool, group_by=["is_company"])
        self.assertEqual(result["groups"], [])
        self.assertEqual(result["hidden_groups"], 2)
        total = self.call_tool(tool)
        self.assertEqual(total["groups"][0]["count"], 2)
        self.assertEqual(total["hidden_groups"], 0)

    def test_aggregate_only_what_the_tool_lists(self):
        tool = self.aggregate_tool(orm_functions="sum")
        for arguments in (
            {"group_by": ["vat"]},
            {"group_by": ["create_date"]},
            {"group_by": ["is_company"] * 5},
            {"group_by": ["country_id.code"]},
            {"measures": ["color:avg"]},
            {"measures": ["message_bounce:sum"]},
            {"measures": ["name:sum"]},
            {"domain": [["color", "=", 1]]},
            {"domain": [["vat", "=", "ESA1"]]},
            {"fields": ["name"]},
            {"model": "res.users"},
        ):
            with self.subTest(arguments=arguments), self.assertRaises(UserError):
                self.call_tool(tool, **arguments)

    def test_aggregate_constraints(self):
        for values in (
            {"measures": ["name"]},
            {"orm_functions": "median"},
            {"orm_functions": ""},
            {"orm_functions": "sum,wrong"},
            {"orm_min_group_size": -1},
            {"names": [], "measures": []},
        ):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                self.aggregate_tool(**values)

    def test_aggregate_measures_of_another_model(self):
        tool = self.aggregate_tool()
        with self.assertRaises(ValidationError):
            tool.write(
                {
                    "orm_measure_field_ids": [
                        (6, 0, self.fields_of("res.users", ["id"]).ids)
                    ]
                }
            )

    def test_aggregate_follows_the_restrictions(self):
        self.env["ai.tool.orm.restriction"].create(
            {
                "model_id": self.env["ir.model"]._get("res.partner").id,
                "field_id": self.env["ir.model.fields"]._get("res.partner", "color").id,
                "level": "none",
            }
        )
        tool = self.aggregate_tool()
        self.assertNotIn("measures", self.schema(tool)["properties"])
        with self.assertRaises(UserError):
            self.call_tool(tool, measures=["color:sum"])
