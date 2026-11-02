# Copyright 2026 Nitrokey GmbH
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import json
from unittest.mock import Mock, patch

from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import HttpCase, new_test_user
from odoo.tools import mute_logger

PARAM = "ai_oca_native_generate.connection_id"
HISTORY = [
    {"role": "user", "content": "Hi!"},
    {"role": "assistant", "content": "Hello!"},
]
PROMPT = "How are you?"
IAP = "odoo.addons.iap.tools.iap_tools.iap_jsonrpc"


@tagged("post_install", "-at_install")
class TestGenerateText(HttpCase):
    def setUp(self):
        super().setUp()
        # Fake provider, as ai_connection has none on its own
        model = self.env["ai.connection"]
        self.startPatcher(patch.dict(model._fields["kind"]._selection, fake="Fake"))
        self.messages = []
        self.client = Mock()
        self.client.handle_message.side_effect = self._handle_message
        self.startPatcher(
            patch.object(
                self.registry["ai.connection"],
                "_get_client_fake",
                lambda connection, tools: self.client,
                create=True,
            )
        )
        self.connection = model.create(
            {"name": "Fake", "kind": "fake", "url": "http://localhost", "model": "m"}
        )
        self.ICP = self.env["ir.config_parameter"].sudo()
        self.ICP.set_param(PARAM, self.connection.id)
        # An internal user without administration rights
        self._login("base.group_user")

    def _handle_message(self, messages=None, **kwargs):
        # Copy, as the list is extended with the response afterwards
        self.messages = list(messages)
        return {"message": {"role": "assistant", "content": "I'm fine, thank you!"}}

    def _login(self, group):
        login = f"generate_text_{group}"
        new_test_user(self.env, login=login, password=login, groups=group)
        self.authenticate(login, login)

    def _generate(self, history=None):
        """Return the whole JSON-RPC response, to check the error messages too"""
        return self.url_open(
            "/html_editor/generate_text",
            data=json.dumps(
                {"params": {"prompt": PROMPT, "conversation_history": history}}
            ),
            headers={"Content-Type": "application/json"},
        ).json()

    def test_generate(self):
        response = self._generate(HISTORY)
        self.assertEqual(response.get("result"), "I'm fine, thank you!")
        self.assertEqual(self.messages, HISTORY + [{"role": "user", "content": PROMPT}])

    def test_prompt_in_history(self):
        """The prompt dialog adds the prompt to the history: send it only once"""
        history = HISTORY + [{"role": "user", "content": PROMPT}]
        response = self._generate(history)
        self.assertEqual(response.get("result"), "I'm fine, thank you!")
        self.assertEqual(self.messages, history)

    def test_no_history(self):
        self.assertEqual(self._generate().get("result"), "I'm fine, thank you!")

    @mute_logger("odoo.http")
    def test_portal_user(self):
        self._login("base.group_portal")
        response = self._generate()
        self.client.handle_message.assert_not_called()
        self.assertEqual(
            response["error"]["data"]["name"], "odoo.exceptions.AccessError"
        )

    @mute_logger("odoo.http", "odoo.addons.ai_oca_native_generate.controllers.main")
    def test_provider_error(self):
        """The details of an unexpected error are not shown to the user"""
        self.client.handle_message.side_effect = ValueError("secret")
        data = self._generate()["error"]["data"]
        self.assertEqual(data["name"], "odoo.exceptions.UserError")
        self.assertNotIn("secret", data["message"])

    @mute_logger("odoo.http")
    def test_user_error(self):
        """The message of a user error is kept, like a reached spending cap"""
        self.client.handle_message.side_effect = UserError("Cap reached")
        data = self._generate()["error"]["data"]
        self.assertEqual(data["name"], "odoo.exceptions.UserError")
        self.assertEqual(data["message"], "Cap reached")

    @mute_logger("odoo.http")
    def test_connection_not_available(self):
        """Never send the data to IAP if there is no usable connection"""
        missing_id = self.connection.copy().id
        self.env["ai.connection"].browse(missing_id).unlink()
        self.connection.active = False
        for connection_id in (self.connection.id, missing_id, False):
            self.ICP.set_param(PARAM, connection_id)
            with self.subTest(connection_id=connection_id), patch(IAP) as mock_iap:
                data = self._generate()["error"]["data"]
                mock_iap.assert_not_called()
                self.assertEqual(data["name"], "odoo.exceptions.UserError")

    @mute_logger("odoo.http")
    def test_connection_deleted_and_settings_saved(self):
        """Saving any setting clears a deleted connection: still do not use IAP"""
        self.connection.unlink()
        self.env["res.config.settings"].create({}).set_values()
        self.assertFalse(self.ICP.get_param(PARAM))
        with patch(IAP) as mock_iap:
            data = self._generate()["error"]["data"]
        mock_iap.assert_not_called()
        self.assertEqual(data["name"], "odoo.exceptions.UserError")

    def test_settings(self):
        self.ICP.set_param(PARAM, False)
        settings = self.env["res.config.settings"].create(
            {"ai_generate_text_connection_id": self.connection.id}
        )
        settings.set_values()
        self.assertEqual(self.ICP.get_param(PARAM), str(self.connection.id))
