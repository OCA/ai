# Copyright 2026 Quartile (https://www.quartile.co)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
import hashlib
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase
from odoo.tools import mute_logger

from odoo.addons.ai_oca_mcp_oauth.controllers import oauth
from odoo.addons.ai_oca_mcp_oauth.hooks import uninstall_hook

from .common import McpOAuthCommon


class TestMcpOAuthHelpers(McpOAuthCommon, TransactionCase):
    def _create_oauth_key(self, token, days=30):
        return self._create_key(
            token,
            self.user,
            oauth_code_hash=f"code-of-{token}",
            expiration_date=fields.Datetime.now() + timedelta(days=days),
        )

    def test_match_redirect_uri(self):
        # Only the port of a loopback URI may differ from an allowed URI.
        for uri, allowed in (
            ("https://claude.ai/api/mcp/auth_callback", True),
            ("http://localhost:4567/callback", True),
            ("http://127.0.0.1:4567/callback", True),
            ("https://claude.ai:443/api/mcp/auth_callback", False),
            ("https://localhost:4567/callback", False),
            ("http://localhost:4567/other", False),
            ("http://localhost:4567/callback?next=evil", False),
            ("http://user@localhost:4567/callback", False),
            ("http://localhost:4567@evil.example.com/callback", False),
        ):
            with self.subTest(uri=uri):
                self.assertEqual(
                    any(
                        oauth._match_redirect_uri(uri, allowed_uri)
                        for allowed_uri in oauth.DEFAULT_REDIRECT_URIS
                    ),
                    allowed,
                )

    def test_check_pkce(self):
        # The challenge is unpadded base64url, as RFC 7636 sends it.
        verifier = "test-code-verifier"
        digest = hashlib.sha256(verifier.encode()).digest()
        challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        self.assertTrue(oauth._check_pkce(challenge, verifier))
        for wrong_verifier in ("other-verifier", "", None):
            with self.subTest(verifier=wrong_verifier):
                self.assertFalse(oauth._check_pkce(challenge, wrong_verifier))

    def test_unsign_rejects_other_scope_and_tampering(self):
        # A client_id posted as a code must not be accepted.
        client_id = oauth._sign(self.env, oauth.CLIENT_SCOPE, {"server_id": 1})
        self.assertEqual(
            oauth._unsign(self.env, oauth.CLIENT_SCOPE, client_id), {"server_id": 1}
        )
        payload, _sep, signature = client_id.rpartition(".")
        forged = oauth._b64url_encode(b'{"server_id": 2}')
        for scope, value in (
            (oauth.CODE_SCOPE, client_id),
            (oauth.CLIENT_SCOPE, f"{forged}.{signature}"),
            (oauth.CLIENT_SCOPE, payload),
            (oauth.CLIENT_SCOPE, ""),
            (oauth.CLIENT_SCOPE, None),
        ):
            with self.subTest(scope=scope, value=value):
                self.assertIsNone(oauth._unsign(self.env, scope, value))

    @mute_logger("odoo.addons.ai_oca_mcp_oauth.models.mcp_server")
    def test_token_lifetime_days(self):
        # A mistyped parameter must not break every token exchange.
        for value, days in (("7", 7), ("30d", 30), ("0", 30), ("-5", 30)):
            with self.subTest(value=value):
                self.env["ir.config_parameter"].set_param(
                    "ai_oca_mcp_oauth.token_lifetime_days", value
                )
                self.assertEqual(self.server._get_oauth_token_lifetime_days(), days)

    def test_code_redeemed_concurrently(self):
        # A redeem the search cannot see yet is stopped by the unique constraint.
        code_hash = self.env["mcp.server.key"]._hash_key("code")
        self._create_key("other-token", self.user, oauth_code_hash=code_hash)
        empty = self.env["mcp.server.key"]
        with patch.object(
            self.registry["mcp.server.key"], "search", return_value=empty
        ):
            token = self.server._oauth_issue_key(
                self.user, "code", "Claude", "claude.ai"
            )
        self.assertIsNone(token)
        self.assertEqual(len(self.server.key_ids), 1)

    def test_preferences_list_usable_oauth_keys(self):
        # A key past its date stays "active" until used; it must not be listed.
        listed_key = self._create_oauth_key("listed")
        self._create_oauth_key("past", days=-1)
        self._create_key("manual-key", self.user)
        user_data = self.user.with_user(self.user).read(["mcp_oauth_key_ids"])[0]
        self.assertEqual(user_data["mcp_oauth_key_ids"], listed_key.ids)

    def test_disconnect_expires_own_oauth_keys_only(self):
        oauth_key = self._create_oauth_key("oauth-key")
        manual_key = self._create_key("manual-key", self.user)
        with self.assertRaises(AccessError):
            oauth_key.with_user(self.user_no_group).action_disconnect()
        (oauth_key | manual_key).with_user(self.user).action_disconnect()
        self.assertEqual(oauth_key.state, "expired")
        self.assertEqual(manual_key.state, "active")

    def test_turning_oauth_off_expires_oauth_keys(self):
        # Their users are no longer checked once OAuth is off.
        oauth_key = self._create_oauth_key("oauth-key")
        manual_key = self._create_key("manual-key", self.user)
        self.server.oauth_enabled = False
        self.assertEqual(oauth_key.state, "expired")
        self.assertEqual(manual_key.state, "active")

    def test_uninstall_expires_oauth_keys(self):
        oauth_key = self._create_oauth_key("oauth-key")
        manual_key = self._create_key("manual-key", self.user)
        uninstall_hook(self.env.cr, self.registry)
        self.assertEqual(oauth_key.state, "expired")
        self.assertEqual(manual_key.state, "active")
