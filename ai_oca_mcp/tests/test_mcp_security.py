# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form
from odoo.tools import mute_logger

from ..models.mcp_utils import (
    ALLOWED_NETWORKS_PARAM,
    CALLS_PER_MINUTE_PARAM,
    KEY_PREFIX,
    LOG_RETENTION_DAYS_PARAM,
    MAX_RESULT_CHARS_PARAM,
)
from .common import McpHttpCase


class TestMcpKeys(McpHttpCase):
    def test_secret_is_kept_hashed(self):
        self.assertTrue(self.secret.startswith(KEY_PREFIX))
        self.assertNotIn("hashed_key", self.env["mcp.server.key"]._fields)
        self.env.cr.execute(
            "SELECT key_index, key_hash FROM mcp_server_key WHERE id = %s",
            (self.key.id,),
        )
        index, hashed = self.env.cr.fetchone()
        self.assertEqual(len(index), 8)
        self.assertTrue(hashed.startswith("$pbkdf2"))
        self.assertNotIn(self.secret, hashed)
        self.assertNotIn(self.secret, index)

    def test_each_secret_is_different(self):
        _key, other = self._make_key(self.server, self.admin)
        self.assertNotEqual(self.secret, other)
        self.assertEqual(self.mcp("tools/list", other).status_code, 200)
        self.assertEqual(self.mcp("tools/list").status_code, 200)

    def test_key_without_secret_does_not_work(self):
        key = self.env["mcp.server.key"].create(
            {"name": "Empty", "server_id": self.server.id, "user_id": self.admin.id}
        )
        self.assertFalse(
            self.env["mcp.server.key"]._authenticate(self.server.key, KEY_PREFIX)
        )
        self.assertTrue(key)

    def test_expiration_is_required(self):
        key = self.env["mcp.server.key"].create(
            {"name": "Default", "server_id": self.server.id}
        )
        self.assertTrue(key.expiration_date)
        self.assertGreater(
            key.expiration_date, fields.Datetime.now() + timedelta(days=30)
        )

    def test_revoke_by_owner_only(self):
        user = self.env["res.users"].create(
            {
                "name": "Owner",
                "login": "mcp_owner",
                "group_ids": [(6, 0, [self.env.ref("base.group_user").id])],
            }
        )
        other = self.env["res.users"].create(
            {
                "name": "Other",
                "login": "mcp_other",
                "group_ids": [(6, 0, [self.env.ref("base.group_user").id])],
            }
        )
        key, secret = self._make_key(self.server, user)
        self.assertEqual(self.mcp("tools/list", secret).status_code, 200)
        with self.assertRaises(AccessError):
            key.with_user(other).expire_key()
        key.with_user(user).expire_key()
        self.assertEqual(key.state, "expired")
        self.assertEqual(self.mcp("tools/list", secret).status_code, 401)

    def test_inactive_owner_does_not_work(self):
        user = self.env["res.users"].create(
            {
                "name": "Leaver",
                "login": "mcp_leaver",
                "group_ids": [(6, 0, [self.env.ref("base.group_user").id])],
            }
        )
        _key, secret = self._make_key(self.server, user)
        self.assertEqual(self.mcp("tools/list", secret).status_code, 200)
        user.active = False
        self.assertEqual(self.mcp("tools/list", secret).status_code, 401)

    def test_gc_drops_old_keys(self):
        key, _secret = self._make_key(
            self.server,
            self.admin,
            expiration_date=fields.Datetime.now() - timedelta(days=40),
        )
        self.env["mcp.server.key"]._gc_expired()
        self.assertFalse(key.exists())
        self.assertTrue(self.key.exists())


class TestMcpLimits(McpHttpCase):
    def test_calls_per_minute(self):
        self.set_param(CALLS_PER_MINUTE_PARAM, "2")
        self.tool_ok(self.call_tool())
        self.tool_ok(self.call_tool())
        self.assertIn("Too many calls", self.tool_error(self.call_tool()))
        # Another key has its own allowance.
        _key, other = self._make_key(self.server, self.admin)
        self.tool_ok(self.call_tool(secret=other))

    def test_no_calls_limit(self):
        self.set_param(CALLS_PER_MINUTE_PARAM, "0")
        for _i in range(3):
            self.tool_ok(self.call_tool())

    def test_largest_answer(self):
        self.set_param(MAX_RESULT_CHARS_PARAM, "5")
        self.assertIn("limit is 5", self.tool_error(self.call_tool()))
        log = self.env["mcp.server.log"].search(
            [("server_key_id", "=", self.key.id)], limit=1
        )
        self.assertIn("limit is 5", log.error)
        self.set_param(MAX_RESULT_CHARS_PARAM, "0")
        self.tool_ok(self.call_tool())

    def test_allowed_networks(self):
        self.set_param(ALLOWED_NETWORKS_PARAM, "127.0.0.0/8 10.0.0.0/8")
        self.assertEqual(self.mcp("tools/list").status_code, 200)
        self.set_param(ALLOWED_NETWORKS_PARAM, "10.0.0.0/8, 192.168.0.0/16")
        self.assertEqual(self.mcp("tools/list").status_code, 403)
        # A list with nothing valid in it lets nobody in.
        self.set_param(ALLOWED_NETWORKS_PARAM, "nonsense")
        with mute_logger("odoo.addons.ai_oca_mcp.models.mcp_utils"):
            self.assertEqual(self.mcp("tools/list").status_code, 403)
        self.set_param(ALLOWED_NETWORKS_PARAM, "")
        self.assertEqual(self.mcp("tools/list").status_code, 200)

    def test_settings_refuse_wrong_networks(self):
        with self.assertRaises(ValidationError):
            self.env["res.config.settings"].create({"mcp_allowed_networks": "a.b"})
        settings = self.env["res.config.settings"].create(
            {"mcp_allowed_networks": "10.0.0.0/8 192.0.2.1"}
        )
        settings.execute()
        self.assertEqual(
            self.env["ir.config_parameter"].get_param(ALLOWED_NETWORKS_PARAM),
            "10.0.0.0/8 192.0.2.1",
        )


class TestMcpApproval(McpHttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server.confirm_tool_ids = cls.tool

    def _ask(self, secret=None):
        response = self.call_tool(secret=secret)
        self.assertIn("result", response)
        self.assertNotIn("structuredContent", response["result"])
        self.assertFalse(response["result"]["isError"])
        text = response["result"]["content"][0]["text"]
        self.assertIn("needs the person's approval", text)
        return text.split('"token": "')[1].split('"')[0]

    def test_confirm_tool_is_listed(self):
        names = [
            tool["name"] for tool in self.mcp("tools/list").json()["result"]["tools"]
        ]
        self.assertEqual(names, ["get_date", "confirm_action"])
        self.server.confirm_tool_ids = False
        names = [
            tool["name"] for tool in self.mcp("tools/list").json()["result"]["tools"]
        ]
        self.assertEqual(names, ["get_date"])

    def test_call_waits_until_confirmed(self):
        token = self._ask()
        approval = self.env["mcp.server.approval"].search([])
        self.assertEqual(approval.state, "pending")
        self.assertNotIn(token, str(approval.read()))
        response = self.call_tool("confirm_action", {"token": token})
        self.assertIn("result", response, response)
        self.assertIn("structuredContent", response["result"])
        self.assertEqual(approval.state, "confirmed")
        # It runs once.
        again = self.call_tool("confirm_action", {"token": token})
        self.assertIn("confirms nothing", self.tool_error(again))

    def test_unknown_token(self):
        self.tool_error(self.call_tool("confirm_action", {"token": "nope"}))
        self.tool_error(self.call_tool("confirm_action", {}))

    def test_token_of_another_key(self):
        token = self._ask()
        _key, other = self._make_key(self.server, self.admin)
        response = self.call_tool("confirm_action", {"token": token}, secret=other)
        self.tool_error(response)
        # It still works for its own key.
        self.assertIn(
            "structuredContent",
            self.call_tool("confirm_action", {"token": token})["result"],
        )

    def test_token_lapses(self):
        token = self._ask()
        self.env["mcp.server.approval"].search([]).expires_at = (
            fields.Datetime.now() - timedelta(minutes=1)
        )
        self.tool_error(self.call_tool("confirm_action", {"token": token}))

    def test_tool_taken_off_the_server_after_asking(self):
        token = self._ask()
        # Another tool keeps confirm_action offered.
        other = self.env.ref("ai_tool.post_message")
        self.server.write(
            {"tool_ids": [(4, other.id)], "confirm_tool_ids": [(6, 0, other.ids)]}
        )
        answer = self.call_tool("confirm_action", {"token": token})
        self.assertIn("no longer available", self.tool_error(answer))

    def test_only_server_tools_need_approval(self):
        other = self.env.ref("ai_tool.post_message")
        with self.assertRaises(ValidationError):
            self.server.confirm_tool_ids = other


class TestMcpHardening(McpHttpCase):
    def test_wizard_does_not_keep_the_key(self):
        wizard = (
            self.env["mcp.server.key.add"]
            .with_user(self.admin)
            .with_context(default_server_id=self.server.id)
            .create({"name": "Once"})
        )
        action = wizard.generate_key()
        secret = action["params"]["message"]
        self.assertTrue(secret.startswith(KEY_PREFIX))
        self.assertEqual(
            action["params"]["next"], {"type": "ir.actions.act_window_close"}
        )
        self.assertNotIn("key", wizard._fields)
        # Nowhere in the table of the wizard, and the key works.
        self.env.cr.execute("SELECT row_to_json(w)::text FROM mcp_server_key_add w")
        self.assertFalse([row for row in self.env.cr.fetchall() if secret in row[0]])
        self.assertEqual(self.mcp("tools/list", secret).status_code, 200)

    def test_wizard_uses_the_chosen_server(self):
        other = self.env["mcp.server"].create({"name": "Other Server"})
        wizard = self.env["mcp.server.key.add"].with_context(
            default_server_id=self.server.id
        )
        with Form(wizard, "ai_oca_mcp.mcp_server_key_add_view_form") as form:
            form.name = "Other"
            form.server_id = other
        self.assertEqual(form.record.key_id.server_id, other)

    def test_tool_error_for_the_person_is_shown(self):
        with patch.object(
            type(self.tool), "_execute_tool", side_effect=UserError("Not allowed here")
        ):
            response = self.call_tool()
        self.assertEqual(self.tool_error(response), "Not allowed here")

    def test_failed_tool_changes_nothing(self):
        partner = self.admin.partner_id
        partner.ref = "Before"
        refusal = UserError("Not allowed here")

        def write_and_fail(tool):
            tool.env["res.partner"].browse(partner.id).ref = "After"
            raise refusal

        def write_and_answer(tool):
            tool.env["res.partner"].browse(partner.id).ref = "After"
            return {"answer": "x" * 100}

        self.set_param(MAX_RESULT_CHARS_PARAM, "50")
        for execute, error in (
            (write_and_fail, "Not allowed here"),
            (write_and_answer, "limit is 50"),
        ):
            with patch.object(type(self.tool), "_execute_tool", execute):
                self.assertIn(error, self.tool_error(self.call_tool()))
            self.env.invalidate_all()
            self.assertEqual(partner.ref, "Before")

    def test_unexpected_error_is_not_shown(self):
        with (
            patch.object(
                type(self.tool),
                "_execute_tool",
                side_effect=RuntimeError("relation secret_table does not exist"),
            ),
            mute_logger("odoo.addons.ai_oca_mcp.models.mcp_server_access"),
        ):
            response = self.call_tool()
        self.assertNotIn("secret_table", self.tool_error(response))
        log = self.env["mcp.server.log"].search(
            [("server_key_id", "=", self.key.id)], limit=1
        )
        self.assertNotIn("secret_table", log.error)

    def test_unknown_tool_is_a_protocol_error(self):
        answer = self.call_tool("no_such_tool")
        self.assertEqual(answer["error"]["code"], -32602)

    def test_arguments_may_be_left_out(self):
        for params in ({"name": "get_date"}, {"name": "get_date", "arguments": None}):
            response = self.mcp("tools/call", params=params)
            self.assertIn("structuredContent", self.tool_ok(response.json()))

    def test_malformed_params(self):
        for params in (
            ["get_date"],
            {"name": "get_date", "arguments": [1]},
            {"name": "get_date", "arguments": []},
        ):
            response = self.mcp("tools/call", params=params)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["error"]["code"], -32602)

    def test_body_is_read_after_the_credential(self):
        with patch(
            "odoo.addons.ai_oca_mcp.controllers.mcp_controller.MAX_BODY_SIZE", 10
        ):
            # Without a credential the body is not even read.
            anonymous = self.url_open(
                f"/mcp/{self.server.key}",
                data="x" * 100,
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(anonymous.status_code, 401)
            response = self.mcp("tools/list")
            self.assertEqual(response.status_code, 413)

    def test_body_without_length(self):
        body = b'{"jsonrpc": "2.0", "id": "1", "method": "tools/list"}'
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.secret}",
        }
        # An iterator is sent in chunks, without Content-Length.
        url = f"/mcp/{self.server.key}"
        response = self.url_open(url, data=iter([body]), headers=headers)
        self.assertIn("tools", response.json()["result"])

    def test_invalid_json(self):
        response = self.url_open(
            f"/mcp/{self.server.key}",
            data="not json",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.secret}",
            },
        )
        self.assertEqual(response.status_code, 400)

    def test_old_logs_are_dropped(self):
        old = self.env["mcp.server.log"].create(
            {
                "server_id": self.server.id,
                "date": fields.Datetime.now() - timedelta(days=100),
            }
        )
        recent = self.env["mcp.server.log"].create({"server_id": self.server.id})
        self.env["mcp.server.log"]._gc_old_logs()
        self.assertFalse(old.exists())
        self.assertTrue(recent.exists())
        # Zero keeps everything.
        self.set_param(LOG_RETENTION_DAYS_PARAM, "0")
        older = self.env["mcp.server.log"].create(
            {
                "server_id": self.server.id,
                "date": fields.Datetime.now() - timedelta(days=1000),
            }
        )
        self.env["mcp.server.log"]._gc_old_logs()
        self.assertTrue(older.exists())


JSON_TYPES = {"string", "number", "integer", "boolean", "object", "array", "null"}


def _schema_types(schema):
    """Every ``type`` a schema declares, at any depth."""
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


class TestMcpToolSchemas(McpHttpCase):
    def test_published_schemas_use_json_types(self):
        """Clients refuse a tool whose schema has a type JSON Schema lacks."""
        self.server.tool_ids = self.env["ai.tool"].search([("kind", "=", "generic")])
        self.server.confirm_tool_ids = self.tool
        tools = self.mcp("tools/list").json()["result"]["tools"]
        self.assertGreater(len(tools), 1)
        for tool in tools:
            for key in ("inputSchema", "outputSchema"):
                with self.subTest(tool=tool["name"], schema=key):
                    self.assertLessEqual(
                        set(_schema_types(tool.get(key, {}))), JSON_TYPES
                    )

    def test_date_is_a_formatted_string(self):
        tool = self.mcp("tools/list").json()["result"]["tools"][0]
        self.assertEqual(
            tool["outputSchema"]["properties"]["date"],
            {"type": "string", "format": "date"},
        )
