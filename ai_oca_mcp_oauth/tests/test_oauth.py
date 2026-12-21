# Copyright 2026 Quartile (https://www.quartile.co)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
import hashlib
import json
import re
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

from freezegun import freeze_time

from odoo import Command, fields
from odoo.tests.common import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.ai_oca_mcp_oauth.controllers import oauth

from .common import GROUP, REDIRECT_URI, McpOAuthCommon

CODE_VERIFIER = "test-code-verifier-0123456789-0123456789-0123456789"


@tagged("post_install", "-at_install")
class TestMcpOAuth(McpOAuthCommon, HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Odoo 16 may keep a routing map built by the at_install tests of a
        # module loaded before this one, without the routes of this module.
        cls.env["ir.http"]._clear_routing_map()
        cls.authorize_path = f"/mcp/{cls.server.key}/oauth/authorize"
        new_test_user(
            cls.env, login="mcp_oauth_portal", groups=f"base.group_portal,{GROUP}"
        )
        digest = hashlib.sha256(CODE_VERIFIER.encode()).digest()
        cls.code_challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        cls.client_id = cls._client_id(cls.server)

    @classmethod
    def _client_id(cls, server, redirect_uri=REDIRECT_URI):
        """Return the client_id /oauth/register gives, without the request."""
        return oauth._sign(
            cls.env,
            oauth.CLIENT_SCOPE,
            {"server_id": server.id, "name": "Claude", "redirect_uris": [redirect_uri]},
        )

    def _post_json(self, path, payload, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return self.url_open(path, data=json.dumps(payload), headers=headers)

    def _register(self, redirect_uris, server=None):
        return self._post_json(
            f"/mcp/{(server or self.server).key}/oauth/register",
            {"client_name": "Claude", "redirect_uris": redirect_uris},
        )

    def _mcp(self, token=None, method="initialize", server=None):
        return self._post_json(
            f"/mcp/{(server or self.server).key}",
            {"jsonrpc": "2.0", "id": "1", "method": method},
            token,
        )

    def _authorize_params(self, **overrides):
        return {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": REDIRECT_URI,
            "state": "test-state",
            "code_challenge": self.code_challenge,
            "code_challenge_method": "S256",
            **overrides,
        }

    def _authorize_url(self, **overrides):
        return f"{self.authorize_path}?{urlencode(self._authorize_params(**overrides))}"

    def _post_consent(self, approve=True, csrf=True, **overrides):
        self.authenticate("mcp_oauth_user", "mcp_oauth_user")
        data = self._authorize_params(**overrides)
        if csrf:
            page = self.url_open(self._authorize_url())
            data["csrf_token"] = re.search(
                r'name="csrf_token" value="([^"]+)"', page.text
            ).group(1)
        if approve:
            data["approve"] = "1"
        return self.url_open(self.authorize_path, data=data, allow_redirects=False)

    def _consent(self, approve=True, **overrides):
        """Allow or deny on the consent page, return the query sent to the client."""
        response = self._post_consent(approve=approve, **overrides)
        redirect_uri = urlsplit(self._authorize_params(**overrides)["redirect_uri"])
        location = urlsplit(response.headers["Location"])
        self.assertEqual(location._replace(query=""), redirect_uri._replace(query=""))
        query = parse_qs(location.query)
        self.assertEqual(query["state"], ["test-state"])
        self.assertEqual(query["iss"], [self.server.url])
        return query

    def _token(self, auth_code, server=None, **overrides):
        data = {
            "grant_type": "authorization_code",
            "code": auth_code,
            "client_id": self.client_id,
            "redirect_uri": REDIRECT_URI,
            "code_verifier": CODE_VERIFIER,
            **overrides,
        }
        return self.url_open(
            f"/mcp/{(server or self.server).key}/oauth/token", data=data
        )

    def _get_token(self):
        response = self._token(self._consent()["code"][0])
        self.assertEqual(response.status_code, 200)
        self.env.invalidate_all()
        return response.json()["access_token"]

    @mute_logger("odoo.http")
    def test_server_without_oauth(self):
        # Without OAuth, ai_oca_mcp answers as before and no OAuth route exists.
        server = self._create_server("No OAuth", oauth_enabled=False)
        response = self._mcp("wrong", server=server)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("WWW-Authenticate", response.headers)
        response = self.url_open(
            f"/.well-known/oauth-protected-resource/mcp/{server.key}"
        )
        self.assertEqual(response.status_code, 404)
        response = self._register([REDIRECT_URI], server=server)
        self.assertEqual(response.status_code, 404)

    def test_discovery(self):
        # Follow the URLs as a client does, from the 401 to the endpoints.
        expired = fields.Datetime.now() - timedelta(days=1)
        self._create_key("expired-key", self.user, expiration_date=expired)
        metadata_url = self.server._get_oauth_metadata_url()
        for token in (None, "wrong", "expired-key"):
            with self.subTest(token=token):
                response = self._mcp(token)
                self.assertEqual(response.status_code, 401)
                self.assertIn(
                    f'resource_metadata="{metadata_url}"',
                    response.headers["WWW-Authenticate"],
                )
        resource = self.url_open(urlsplit(metadata_url).path).json()
        self.assertEqual(resource["resource"], self.server.url)
        self.assertEqual(resource["authorization_servers"], [self.server.url])
        issuer_path = urlsplit(self.server.url).path
        metadata = self.url_open(
            f"/.well-known/oauth-authorization-server{issuer_path}"
        ).json()
        self.assertEqual(metadata["issuer"], self.server.url)
        self.assertEqual(
            metadata["authorization_endpoint"], f"{self.server.url}/oauth/authorize"
        )
        self.assertEqual(metadata["token_endpoint"], f"{self.server.url}/oauth/token")
        self.assertEqual(metadata["code_challenge_methods_supported"], ["S256"])
        self.assertTrue(metadata["authorization_response_iss_parameter_supported"])

    def test_discovery_uses_web_base_url_for_authorization(self):
        web_base_url = "https://odoo-preprod.priv.exemple.com/"
        mcp_url = f"https://odoo-preprod.exemple.com/mcp/{self.server.key}"
        self.env["ir.config_parameter"].sudo().set_param("web.base.url", web_base_url)
        server_model = type(self.env["mcp.server"])

        def fake_compute_url(records):
            for record in records:
                record.url = f"https://odoo-preprod.exemple.com/mcp/{record.key}"

        with patch.object(server_model, "_compute_url", fake_compute_url):
            self.env.invalidate_all()
            metadata = self.url_open(
                f"/.well-known/oauth-authorization-server/mcp/{self.server.key}"
            ).json()
            self.assertEqual(metadata["issuer"], mcp_url)
            self.assertEqual(
                metadata["authorization_endpoint"],
                f"https://odoo-preprod.priv.exemple.com/mcp/{self.server.key}"
                "/oauth/authorize",
            )
            self.assertEqual(metadata["token_endpoint"], f"{mcp_url}/oauth/token")
            self.assertEqual(
                metadata["registration_endpoint"], f"{mcp_url}/oauth/register"
            )
            resource = self.url_open(
                f"/.well-known/oauth-protected-resource/mcp/{self.server.key}"
            ).json()
            self.assertEqual(resource["resource"], mcp_url)
            self.assertEqual(resource["authorization_servers"], [mcp_url])
            metadata_url = (
                "https://odoo-preprod.exemple.com"
                f"/.well-known/oauth-protected-resource/mcp/{self.server.key}"
            )
            response = self._mcp("wrong")
            self.assertEqual(response.status_code, 401)
            self.assertIn(
                f'resource_metadata="{metadata_url}"',
                response.headers["WWW-Authenticate"],
            )
            query = self._consent()
            self.assertEqual(query["iss"], [mcp_url])
        self.env.invalidate_all()

    def test_register(self):
        # The parameter adds to the Claude URIs; a fragment is never allowed.
        self.env["ir.config_parameter"].set_param(
            "ai_oca_mcp_oauth.redirect_uris", "https://client.example.com/cb"
        )
        response = self._register([REDIRECT_URI])
        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            oauth._unsign(self.env, oauth.CLIENT_SCOPE, response.json()["client_id"]),
            {
                "server_id": self.server.id,
                "name": "Claude",
                "redirect_uris": [REDIRECT_URI],
            },
        )
        for redirect_uris, status in (
            (["http://localhost:4567/callback"], 201),
            (["https://client.example.com/cb"], 201),
            ([REDIRECT_URI, "https://evil.example.com/callback"], 400),
            ([f"{REDIRECT_URI}#fragment"], 400),
            ([], 400),
            (REDIRECT_URI, 400),
        ):
            with self.subTest(redirect_uris=redirect_uris):
                response = self._register(redirect_uris)
                self.assertEqual(response.status_code, status)
        response = self.url_open(
            f"/mcp/{self.server.key}/oauth/register",
            data="not json",
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(response.json()["error"], "invalid_redirect_uri")

    def test_consent_page(self):
        response = self.url_open(self._authorize_url(), allow_redirects=False)
        self.assertIn("/web/login?redirect=", response.headers["Location"])
        self.authenticate("mcp_oauth_user", "mcp_oauth_user")
        page = self.url_open(self._authorize_url(foo="bar"))
        self.assertIn('name="csrf_token"', page.text)
        self.assertIn("<dd>Claude</dd>", page.text)
        self.assertNotIn('name="foo"', page.text)
        # The approval must not be clickjacked from another site.
        self.assertEqual(page.headers["X-Frame-Options"], "DENY")
        self.assertIn("frame-ancestors 'none'", page.headers["Content-Security-Policy"])

    def test_consent_page_errors(self):
        # Errors are shown on the page, never sent to the redirect URI.
        other_client_id = self._client_id(self._create_server("Other Server"))
        self.authenticate("mcp_oauth_user", "mcp_oauth_user")
        for overrides in (
            {"redirect_uri": "https://evil.example.com/callback"},
            # Allowed, but not among the URIs this client registered.
            {"redirect_uri": "http://localhost:4567/callback"},
            {"client_id": "forged-client"},
            {"client_id": other_client_id},
            {"code_challenge_method": "plain"},
            {"code_challenge": ""},
            {"response_type": "token"},
        ):
            with self.subTest(**overrides):
                page = self.url_open(
                    self._authorize_url(**overrides), allow_redirects=False
                )
                self.assertEqual(page.status_code, 200)
                self.assertIn("alert-danger", page.text)
                self.assertNotIn('name="csrf_token"', page.text)
        for login in ("mcp_oauth_no_group", "mcp_oauth_portal"):
            with self.subTest(login=login):
                self.authenticate(login, login)
                page = self.url_open(self._authorize_url())
                self.assertIn("You are not allowed", page.text)

    @mute_logger("odoo.http")
    def test_consent_post_never_redirects_an_invalid_request(self):
        # The POST checks the request again: a forged form must not get a code.
        response = self._post_consent(redirect_uri="https://evil.example.com/callback")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Location", response.headers)
        self.assertIn("alert-danger", response.text)
        response = self._post_consent(csrf=False)
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("Location", response.headers)

    def test_consent_denied(self):
        query = self._consent(approve=False)
        self.assertEqual(query["error"], ["access_denied"])
        self.assertNotIn("code", query)

    def test_consent_keeps_query_of_redirect_uri(self):
        redirect_uri = "https://client.example.com/cb?tenant=1"
        self.env["ir.config_parameter"].set_param(
            "ai_oca_mcp_oauth.redirect_uris", redirect_uri
        )
        query = self._consent(
            redirect_uri=redirect_uri,
            client_id=self._client_id(self.server, redirect_uri),
        )
        self.assertEqual(query["tenant"], ["1"])
        self.assertIn("code", query)

    def test_codes_differ_within_a_second(self):
        # The same code twice would be taken for a replay.
        with freeze_time(fields.Datetime.now()):
            self.assertNotEqual(self._consent()["code"], self._consent()["code"])

    def test_full_flow(self):
        response = self._token(self._consent()["code"][0])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.json()["expires_in"], 30 * 86400)
        self.env.invalidate_all()
        server_key = self.server.key_ids
        self.assertEqual(server_key.name, "Claude (claude.ai)")
        self.assertEqual(server_key.user_id, self.user)
        self.assertTrue(server_key.is_oauth)
        self.assertTrue(server_key.expiration_date)
        response = self._mcp(response.json()["access_token"], method="tools/list")
        self.assertEqual(
            response.json()["result"]["tools"][0]["name"],
            self.env.ref("ai_tool.current_date").name,
        )

    def test_token_rejects_invalid_requests(self):
        code = self._consent()["code"][0]
        for overrides in (
            {"code_verifier": "wrong-verifier"},
            {"code_verifier": ""},
            {"redirect_uri": "http://localhost/callback"},
            {"client_id": "other-client"},
            {"code": code[:-1]},
            {"code": self.client_id},
            {"server": self._create_server("Other Server")},
        ):
            with self.subTest(**overrides):
                response = self._token(code, **overrides)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["error"], "invalid_grant")
        response = self._token(code, grant_type="refresh_token")
        self.assertEqual(response.json()["error"], "unsupported_grant_type")
        self.env.invalidate_all()
        self.assertFalse(self.server.key_ids)
        # None of the rejected requests used the code up.
        self.assertEqual(self._token(code).status_code, 200)

    def test_token_expired_code(self):
        with patch.object(oauth, "CODE_LIFETIME", -1):
            code = self._consent()["code"][0]
        self.assertEqual(self._token(code).json()["error"], "invalid_grant")

    def test_token_user_no_longer_allowed(self):
        # Access lost between consent and token exchange must not give a key.
        for revoke, restore in (
            ({"active": False}, {"active": True}),
            (
                {"groups_id": [Command.unlink(self.group.id)]},
                {"groups_id": [Command.link(self.group.id)]},
            ),
        ):
            with self.subTest(revoke=revoke):
                code = self._consent()["code"][0]
                self.user.write(revoke)
                self.assertEqual(self._token(code).json()["error"], "invalid_grant")
                self.user.write(restore)
        self.env.invalidate_all()
        self.assertFalse(self.server.key_ids)

    def test_token_code_replay_expires_key(self):
        # A code used twice may have been stolen: the key it gave is expired.
        code = self._consent()["code"][0]
        self.assertEqual(self._token(code).status_code, 200)
        self.assertEqual(self._token(code).json()["error"], "invalid_grant")
        self.env.invalidate_all()
        self.assertEqual(self.server.key_ids.state, "expired")

    def test_mcp_manual_key_ignores_oauth_group(self):
        self._create_key("manual-key", self.user_no_group)
        self.assertEqual(self._mcp("manual-key").status_code, 200)

    def test_mcp_oauth_key_follows_user_access(self):
        # A key from OAuth stops working when its user may no longer connect.
        token = self._get_token()
        self.assertEqual(self._mcp(token).status_code, 200)
        for revoke, restore in (
            ({"active": False}, {"active": True}),
            (
                {"groups_id": [Command.unlink(self.group.id)]},
                {"groups_id": [Command.link(self.group.id)]},
            ),
        ):
            with self.subTest(revoke=revoke):
                self.user.write(revoke)
                self.assertEqual(self._mcp(token).status_code, 401)
                self.user.write(restore)
                self.assertEqual(self._mcp(token).status_code, 200)

    def test_mcp_oauth_key_expires(self):
        # Only a key used before (so its lookup is cached) gets marked expired.
        token = self._get_token()
        self.assertEqual(self._mcp(token).status_code, 200)
        with freeze_time(fields.Datetime.now() + timedelta(days=31)):
            self.assertEqual(self._mcp(token).status_code, 401)
        self.env.invalidate_all()
        self.assertEqual(self.server.key_ids.state, "expired")
