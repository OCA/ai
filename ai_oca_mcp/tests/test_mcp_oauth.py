# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
import hashlib
import json
import re
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests.common import new_test_user
from odoo.tools import mute_logger

from ..models.mcp_oauth_code import pkce_challenge
from .common import McpHttpCase

REDIRECT = "https://client.example/callback"
VERIFIER = "v" * 64


class TestMcpOauth(McpHttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server.allow_oauth = True
        cls.client_rec = cls.env["mcp.oauth.client"].create(
            {"name": "Claude", "redirect_uris": REDIRECT, "state": "approved"}
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def register(self, body):
        return self.url_open(
            "/mcp/oauth/register",
            data=json.dumps(body),
            headers={"Content-Type": "application/json"},
        )

    def authorize_params(self, **extra):
        params = {
            "client_id": self.client_rec.client_id,
            "redirect_uri": REDIRECT,
            "response_type": "code",
            "code_challenge": pkce_challenge(VERIFIER),
            "code_challenge_method": "S256",
            "state": "xyz",
            "resource": f"{self.base_url()}/mcp/{self.server.key}",
        }
        params.update(extra)
        return {key: value for key, value in params.items() if value is not None}

    def location(self, response):
        self.assertEqual(response.status_code, 303)
        parts = urlsplit(response.headers["Location"])
        return parts, parse_qs(parts.query)

    def get_code(self, **extra):
        self.authenticate("admin", "admin")
        params = self.authorize_params(**extra)
        page = self.url_open("/mcp/oauth/authorize", params=params)
        self.assertEqual(page.status_code, 200)
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        response = self.url_open(
            "/mcp/oauth/authorize",
            data={**params, "csrf_token": csrf, "decision": "allow"},
            allow_redirects=False,
        )
        _parts, query = self.location(response)
        self.assertEqual(query["state"], ["xyz"])
        return query["code"][0]

    def token(self, **data):
        data.setdefault("client_id", self.client_rec.client_id)
        return self.url_open("/mcp/oauth/token", data=data)

    def get_tokens(self, **extra):
        code = self.get_code(**extra)
        response = self.token(
            grant_type="authorization_code",
            code=code,
            redirect_uri=REDIRECT,
            code_verifier=VERIFIER,
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------

    def test_authorization_server_metadata(self):
        data = self.url_open("/.well-known/oauth-authorization-server").json()
        base = self.base_url()
        self.assertEqual(data["issuer"], base)
        self.assertEqual(data["token_endpoint"], f"{base}/mcp/oauth/token")
        self.assertEqual(data["code_challenge_methods_supported"], ["S256"])
        self.assertEqual(data["token_endpoint_auth_methods_supported"], ["none"])

    def test_protected_resource_metadata(self):
        url = f"/.well-known/oauth-protected-resource/mcp/{self.server.key}"
        data = self.url_open(url).json()
        self.assertEqual(data["resource"], f"{self.base_url()}/mcp/{self.server.key}")
        self.assertEqual(data["authorization_servers"], [self.base_url()])
        self.server.allow_oauth = False
        self.assertEqual(self.url_open(url).status_code, 404)
        self.assertEqual(
            self.url_open(
                "/.well-known/oauth-protected-resource/mcp/unknown"
            ).status_code,
            404,
        )

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def test_register(self):
        body = {"client_name": "Other", "redirect_uris": ["https://other.example/cb"]}
        response = self.register(body)
        self.assertEqual(response.status_code, 201)
        data = response.json()
        client = self.env["mcp.oauth.client"]._find(data["client_id"])
        self.assertEqual(client.state, "pending")
        self.assertEqual(data["token_endpoint_auth_method"], "none")
        # Registering again gives the same client back.
        self.assertEqual(self.register(body).json()["client_id"], data["client_id"])

    def test_register_wrong_metadata(self):
        for body in (
            {"client_name": "A", "redirect_uris": ["javascript:alert(1)"]},
            {"client_name": "A", "redirect_uris": ["http://evil.example/cb"]},
            {"client_name": "A", "redirect_uris": ["https://x.example/cb#frag"]},
            {"client_name": "A", "redirect_uris": ["https://x.example\\cb"]},
            {"client_name": "A", "redirect_uris": ["x.example/cb"]},
            {"client_name": "A", "redirect_uris": ["intent://x#Intent;end"]},
            {"client_name": "A", "redirect_uris": ["myapp://callback"]},
            {"client_name": "A", "redirect_uris": []},
            {"client_name": "A", "redirect_uris": "https://x.example/cb"},
            {"client_name": "", "redirect_uris": ["https://x.example/cb"]},
            {
                "client_name": "A",
                "redirect_uris": ["https://x.example/cb"],
                "token_endpoint_auth_method": "client_secret_basic",
            },
            ["not", "an", "object"],
        ):
            with self.subTest(body=body):
                response = self.register(body)
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json())
        self.assertEqual(
            self.url_open("/mcp/oauth/register", data="no json").status_code, 400
        )

    def test_register_allows_loopback_and_custom_schemes(self):
        response = self.register(
            {
                "client_name": "Local",
                "redirect_uris": [
                    "http://127.0.0.1:3000/cb",
                    "cursor://callback",
                    "com.example.app:/cb",
                ],
            }
        )
        self.assertEqual(response.status_code, 201)

    def test_register_limits_pending_clients(self):
        with patch(
            "odoo.addons.ai_oca_mcp.models.mcp_oauth_client.MAX_PENDING_CLIENTS", 1
        ):
            self.assertEqual(
                self.register(
                    {"client_name": "One", "redirect_uris": ["https://a.example/cb"]}
                ).status_code,
                201,
            )
            response = self.register(
                {"client_name": "Two", "redirect_uris": ["https://b.example/cb"]}
            )
            self.assertEqual(response.status_code, 429)

    # ------------------------------------------------------------------
    # Authorization
    # ------------------------------------------------------------------

    def test_authorize_needs_login(self):
        response = self.url_open(
            "/mcp/oauth/authorize",
            params=self.authorize_params(),
            allow_redirects=False,
        )
        self.assertIn("/web/login", response.headers["Location"])

    def test_authorize_client_states(self):
        self.authenticate("admin", "admin")
        for state, text in (("pending", "not approved yet"), ("rejected", "rejected")):
            self.client_rec.sudo().state = state
            page = self.url_open("/mcp/oauth/authorize", params=self.authorize_params())
            self.assertEqual(page.status_code, 200)
            self.assertIn(text, page.text)
        page = self.url_open(
            "/mcp/oauth/authorize", params=self.authorize_params(client_id="nobody")
        )
        self.assertIn("Unknown client", page.text)

    def test_authorize_wrong_redirect_does_not_redirect(self):
        self.authenticate("admin", "admin")
        page = self.url_open(
            "/mcp/oauth/authorize",
            params=self.authorize_params(redirect_uri="https://evil.example/cb"),
            allow_redirects=False,
        )
        self.assertEqual(page.status_code, 200)
        self.assertIn("Wrong redirect URI", page.text)

    def test_authorize_errors_go_to_the_client(self):
        self.authenticate("admin", "admin")
        for extra, error in (
            ({"code_challenge": None}, "invalid_request"),
            ({"code_challenge_method": "plain"}, "invalid_request"),
            ({"response_type": "token"}, "unsupported_response_type"),
            ({"resource": "https://elsewhere.example/mcp/x"}, "invalid_target"),
        ):
            with self.subTest(extra=extra):
                response = self.url_open(
                    "/mcp/oauth/authorize",
                    params=self.authorize_params(**extra),
                    allow_redirects=False,
                )
                parts, query = self.location(response)
                self.assertEqual(
                    f"{parts.scheme}://{parts.netloc}{parts.path}", REDIRECT
                )
                self.assertEqual(query["error"], [error])
                self.assertEqual(query["state"], ["xyz"])

    def test_authorize_needs_oauth_on_the_server(self):
        self.authenticate("admin", "admin")
        self.server.allow_oauth = False
        response = self.url_open(
            "/mcp/oauth/authorize",
            params=self.authorize_params(),
            allow_redirects=False,
        )
        _parts, query = self.location(response)
        self.assertEqual(query["error"], ["invalid_target"])

    def test_consent_page(self):
        self.authenticate("admin", "admin")
        page = self.url_open("/mcp/oauth/authorize", params=self.authorize_params())
        self.assertIn("Claude", page.text)
        self.assertIn("client.example", page.text)
        self.assertIn("Test Server", page.text)

    def test_deny(self):
        self.authenticate("admin", "admin")
        params = self.authorize_params()
        page = self.url_open("/mcp/oauth/authorize", params=params)
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        response = self.url_open(
            "/mcp/oauth/authorize",
            data={**params, "csrf_token": csrf, "decision": "deny"},
            allow_redirects=False,
        )
        _parts, query = self.location(response)
        self.assertEqual(query["error"], ["access_denied"])
        self.assertFalse(self.env["mcp.oauth.code"].search([]))

    def test_authorize_post_needs_csrf(self):
        self.authenticate("admin", "admin")
        with mute_logger("odoo.http"):
            response = self.url_open(
                "/mcp/oauth/authorize",
                data={**self.authorize_params(), "decision": "allow"},
                allow_redirects=False,
            )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.env["mcp.oauth.code"].search([]))

    def test_loopback_port_may_change(self):
        client = self.env["mcp.oauth.client"].create(
            {"name": "Local", "redirect_uris": "http://127.0.0.1:3000/cb"}
        )
        self.assertTrue(client._redirect_uri_allowed("http://127.0.0.1:5555/cb"))
        self.assertFalse(client._redirect_uri_allowed("http://127.0.0.1:5555/other"))
        self.assertFalse(client._redirect_uri_allowed("http://localhost:3000/cb"))
        self.assertFalse(
            client._redirect_uri_allowed("http://127.0.0.1:5555\\@127.0.0.1/cb")
        )
        self.assertFalse(self.client_rec._redirect_uri_allowed("http://127.0.0.1:1/cb"))

    # ------------------------------------------------------------------
    # Tokens
    # ------------------------------------------------------------------

    def test_full_flow(self):
        tokens = self.get_tokens()
        self.assertEqual(tokens["token_type"], "Bearer")
        self.assertTrue(tokens["access_token"].startswith("mcpa_"))
        self.assertTrue(tokens["refresh_token"].startswith("mcpr_"))
        # The secrets are only kept hashed.
        self.env.cr.execute("SELECT access_hash, refresh_hash FROM mcp_oauth_token")
        for hashed in self.env.cr.fetchone():
            self.assertTrue(hashed.startswith("$pbkdf2"))
        listed = self.mcp("tools/list", tokens["access_token"])
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["result"]["tools"][0]["name"], "get_date")
        called = self.call_tool(secret=tokens["access_token"])
        self.assertIn("structuredContent", called["result"])
        token = self.env["mcp.oauth.token"].search([])
        self.assertEqual(token.user_id, self.admin)
        log = self.env["mcp.server.log"].search([("oauth_token_id", "=", token.id)])
        self.assertTrue(log)

    def test_token_only_works_at_its_server(self):
        tokens = self.get_tokens()
        other = self.env["mcp.server"].create({"name": "Other", "allow_oauth": True})
        response = self.mcp("tools/list", tokens["access_token"], server=other)
        self.assertEqual(response.status_code, 401)

    def test_token_needs_oauth_on_the_server(self):
        tokens = self.get_tokens()
        self.server.allow_oauth = False
        self.assertEqual(
            self.mcp("tools/list", tokens["access_token"]).status_code, 401
        )

    def test_access_token_expires(self):
        tokens = self.get_tokens()
        self.env["mcp.oauth.token"].search([]).access_expires = (
            fields.Datetime.now() - timedelta(seconds=1)
        )
        self.assertEqual(
            self.mcp("tools/list", tokens["access_token"]).status_code, 401
        )

    def test_wrong_code_exchange(self):
        code = self.get_code()
        for data in (
            {"code_verifier": "w" * 64, "redirect_uri": REDIRECT, "code": code},
            {
                "code_verifier": VERIFIER,
                "redirect_uri": "https://x.example/cb",
                "code": code,
            },
            {"code_verifier": "short", "redirect_uri": REDIRECT, "code": code},
            {"code_verifier": VERIFIER, "redirect_uri": REDIRECT, "code": "mcpx_nope"},
            {"code_verifier": VERIFIER, "redirect_uri": REDIRECT},
        ):
            with self.subTest(data=data):
                response = self.token(grant_type="authorization_code", **data)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["error"], "invalid_grant")
        # None of them spent the code.
        response = self.token(
            grant_type="authorization_code",
            code=code,
            redirect_uri=REDIRECT,
            code_verifier=VERIFIER,
        )
        self.assertEqual(response.status_code, 200)

    def test_code_of_another_client(self):
        code = self.get_code()
        other = self.env["mcp.oauth.client"].create(
            {"name": "Other", "redirect_uris": REDIRECT, "state": "approved"}
        )
        response = self.token(
            client_id=other.client_id,
            grant_type="authorization_code",
            code=code,
            redirect_uri=REDIRECT,
            code_verifier=VERIFIER,
        )
        self.assertEqual(response.json()["error"], "invalid_grant")

    def test_code_expires(self):
        code = self.get_code()
        self.env["mcp.oauth.code"].search([]).expires_at = (
            fields.Datetime.now() - timedelta(seconds=1)
        )
        response = self.token(
            grant_type="authorization_code",
            code=code,
            redirect_uri=REDIRECT,
            code_verifier=VERIFIER,
        )
        self.assertEqual(response.json()["error"], "invalid_grant")

    def test_code_used_twice_ends_the_connection(self):
        code = self.get_code()
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT,
            "code_verifier": VERIFIER,
        }
        tokens = self.token(**data).json()
        self.assertEqual(
            self.mcp("tools/list", tokens["access_token"]).status_code, 200
        )
        self.assertEqual(self.token(**data).json()["error"], "invalid_grant")
        self.assertEqual(
            self.mcp("tools/list", tokens["access_token"]).status_code, 401
        )

    def test_unapproved_client_gets_nothing(self):
        self.client_rec.sudo().state = "pending"
        response = self.token(grant_type="authorization_code")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"], "invalid_client")
        response = self.token(client_id="nobody", grant_type="refresh_token")
        self.assertEqual(response.status_code, 401)

    def test_unsupported_grant(self):
        response = self.token(grant_type="password")
        self.assertEqual(response.json()["error"], "unsupported_grant_type")

    def test_resource_must_match(self):
        code = self.get_code()
        response = self.token(
            grant_type="authorization_code",
            code=code,
            redirect_uri=REDIRECT,
            code_verifier=VERIFIER,
            resource="https://elsewhere.example/mcp/x",
        )
        self.assertEqual(response.json()["error"], "invalid_target")

    def test_refresh_rotates(self):
        tokens = self.get_tokens()
        response = self.token(
            grant_type="refresh_token", refresh_token=tokens["refresh_token"]
        )
        self.assertEqual(response.status_code, 200)
        new = response.json()
        self.assertNotEqual(new["access_token"], tokens["access_token"])
        self.assertNotEqual(new["refresh_token"], tokens["refresh_token"])
        # The connection is the same, with the new access token.
        self.assertEqual(self.mcp("tools/list", new["access_token"]).status_code, 200)
        self.assertEqual(
            self.mcp("tools/list", tokens["access_token"]).status_code, 401
        )
        self.assertEqual(len(self.env["mcp.oauth.token"].search([])), 1)

    def test_old_refresh_token_ends_the_connection(self):
        tokens = self.get_tokens()
        new = self.token(
            grant_type="refresh_token", refresh_token=tokens["refresh_token"]
        ).json()
        replay = self.token(
            grant_type="refresh_token", refresh_token=tokens["refresh_token"]
        )
        self.assertEqual(replay.json()["error"], "invalid_grant")
        self.assertEqual(self.mcp("tools/list", new["access_token"]).status_code, 401)
        again = self.token(
            grant_type="refresh_token", refresh_token=new["refresh_token"]
        )
        self.assertEqual(again.json()["error"], "invalid_grant")

    def test_refresh_token_expires(self):
        tokens = self.get_tokens()
        self.env["mcp.oauth.token"].search([]).refresh_expires = (
            fields.Datetime.now() - timedelta(seconds=1)
        )
        response = self.token(
            grant_type="refresh_token", refresh_token=tokens["refresh_token"]
        )
        self.assertEqual(response.json()["error"], "invalid_grant")

    def test_access_token_is_not_a_refresh_token(self):
        tokens = self.get_tokens()
        response = self.token(
            grant_type="refresh_token", refresh_token=tokens["access_token"]
        )
        self.assertEqual(response.json()["error"], "invalid_grant")

    # ------------------------------------------------------------------
    # Ending connections
    # ------------------------------------------------------------------

    def test_revoke_connection(self):
        tokens = self.get_tokens()
        token = self.env["mcp.oauth.token"].search([])
        token.action_revoke()
        self.assertEqual(token.state, "revoked")
        self.assertEqual(
            self.mcp("tools/list", tokens["access_token"]).status_code, 401
        )
        response = self.token(
            grant_type="refresh_token", refresh_token=tokens["refresh_token"]
        )
        self.assertEqual(response.json()["error"], "invalid_grant")

    def test_revoke_only_by_owner(self):
        self.get_tokens()
        token = self.env["mcp.oauth.token"].search([])
        other = self.env["res.users"].create(
            {
                "name": "Other",
                "login": "mcp_oauth_other",
                "group_ids": [(6, 0, [self.env.ref("base.group_user").id])],
            }
        )
        self.env.invalidate_all()
        with mute_logger("odoo.models"), self.assertRaises(AccessError):
            token.with_user(other).action_revoke()
        token.with_user(self.admin).action_revoke()
        self.assertEqual(token.state, "revoked")

    def test_reject_client_ends_its_connections(self):
        tokens = self.get_tokens()
        self.client_rec.action_reject()
        self.assertEqual(self.client_rec.state, "rejected")
        self.assertEqual(
            self.mcp("tools/list", tokens["access_token"]).status_code, 401
        )
        # Approving it again does not bring the old connection back.
        self.client_rec.action_approve()
        self.assertEqual(
            self.mcp("tools/list", tokens["access_token"]).status_code, 401
        )

    def test_only_admin_approves(self):
        user = self.env["res.users"].create(
            {
                "name": "Plain",
                "login": "mcp_plain_oauth",
                "group_ids": [(6, 0, [self.env.ref("base.group_user").id])],
            }
        )
        pending = self.env["mcp.oauth.client"].create(
            {"name": "Pending", "redirect_uris": REDIRECT}
        )
        with self.assertRaises(AccessError):
            pending.with_user(user).action_approve()
        pending.with_user(self.admin).action_approve()
        self.assertEqual(pending.state, "approved")

    def test_inactive_person_loses_the_connection(self):
        tokens = self.get_tokens()
        self.admin.sudo().active = False
        try:
            self.assertEqual(
                self.mcp("tools/list", tokens["access_token"]).status_code, 401
            )
        finally:
            self.admin.sudo().active = True

    def test_pkce_challenge(self):
        digest = hashlib.sha256(b"abc").digest()
        expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        self.assertEqual(pkce_challenge("abc"), expected)

    # ------------------------------------------------------------------
    # Registration exposure
    # ------------------------------------------------------------------

    def test_register_needs_a_server_open_to_oauth(self):
        self.server.allow_oauth = False
        response = self.register(
            {"client_name": "Late", "redirect_uris": ["https://late.example/cb"]}
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(self.env["mcp.oauth.client"].search([("name", "=", "Late")]))

    def test_register_limits_pending_clients_by_source(self):
        with patch(
            "odoo.addons.ai_oca_mcp.models.mcp_oauth_client.MAX_PENDING_PER_SOURCE", 1
        ):
            first = self.register(
                {"client_name": "One", "redirect_uris": ["https://a.example/cb"]}
            )
            self.assertEqual(first.status_code, 201)
            second = self.register(
                {"client_name": "Two", "redirect_uris": ["https://b.example/cb"]}
            )
            self.assertEqual(second.status_code, 429)
        client = self.env["mcp.oauth.client"]._find(first.json()["client_id"])
        self.assertTrue(client.source)

    def test_register_body_size(self):
        data = json.dumps(
            {"client_name": "A" * 9000, "redirect_uris": ["https://a.example/cb"]}
        )
        response = self.url_open(
            "/mcp/oauth/register",
            data=data,
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_client_metadata")

    # ------------------------------------------------------------------
    # Consent pages
    # ------------------------------------------------------------------

    def test_consent_pages_cannot_be_framed(self):
        self.authenticate("admin", "admin")
        consent = self.url_open("/mcp/oauth/authorize", params=self.authorize_params())
        error = self.url_open(
            "/mcp/oauth/authorize", params=self.authorize_params(client_id="nobody")
        )
        for page in (consent, error):
            self.assertEqual(page.headers["X-Frame-Options"], "DENY")
            self.assertIn(
                "frame-ancestors 'none'", page.headers["Content-Security-Policy"]
            )
            self.assertEqual(page.headers["Cache-Control"], "no-store")

    # ------------------------------------------------------------------
    # Access of a plain user
    # ------------------------------------------------------------------

    def _plain_user(self, login):
        return self.env["res.users"].create(
            {
                "name": login,
                "login": login,
                "group_ids": [(6, 0, [self.env.ref("base.group_user").id])],
            }
        )

    def test_plain_user_access_to_the_oauth_models(self):
        user = self._plain_user("mcp_plain_acl")
        self.get_tokens()
        own = self.env["mcp.oauth.token"]._connect(self.client_rec, user, self.server)
        pending = self.env["mcp.oauth.client"].create(
            {"name": "Pending", "redirect_uris": REDIRECT}
        )
        self.env["mcp.oauth.code"]._issue(
            self.client_rec, user, self.server, REDIRECT, "c" * 43
        )
        approval = self.env["mcp.server.approval"].create(
            {
                "server_id": self.server.id,
                "tool_id": self.tool.id,
                "expires_at": fields.Datetime.now() + timedelta(minutes=5),
            }
        )
        self.env["mcp.server.log"].create({"server_id": self.server.id})
        self.env.invalidate_all()
        as_user = self.env(user=user)
        # It sees its own connection and no one else's.
        self.assertEqual(as_user["mcp.oauth.token"].search([]), own)
        # It sees the approved clients, not the ones waiting.
        clients = as_user["mcp.oauth.client"].search([])
        self.assertIn(self.client_rec, clients)
        self.assertNotIn(pending, clients)
        # It cannot change or make clients and connections.
        with mute_logger("odoo.models", "odoo.addons.base.models.ir_rule"):
            with self.assertRaises(AccessError):
                as_user["mcp.oauth.client"].create(
                    {"name": "Mine", "redirect_uris": REDIRECT}
                )
            with self.assertRaises(AccessError):
                self.client_rec.with_user(user).write({"name": "Mine"})
            with self.assertRaises(AccessError):
                own.with_user(user).write({"state": "revoked"})
            # And it reads nothing of what only the administrator sees.
            for model in ("mcp.oauth.code", "mcp.server.approval", "mcp.server.log"):
                with self.assertRaises(AccessError):
                    as_user[model].search([])
            with self.assertRaises(AccessError):
                approval.with_user(user).read(["arguments"])
        # It can end its own connection.
        own.with_user(user).action_revoke()
        self.assertEqual(own.state, "revoked")

    # ------------------------------------------------------------------
    # Clients that do not send the resource, and approval on the spot
    # ------------------------------------------------------------------

    def test_flow_without_resource(self):
        # The only server open to OAuth is the one the connection is for.
        tokens = self.get_tokens(resource=None)
        token = self.env["mcp.oauth.token"].search([])
        self.assertEqual(token.server_id, self.server)
        self.assertEqual(
            self.mcp("tools/list", tokens["access_token"]).status_code, 200
        )

    def test_without_resource_the_person_chooses_the_server(self):
        other = self.env["mcp.server"].create({"name": "Second", "allow_oauth": True})
        self.authenticate("admin", "admin")
        params = self.authorize_params(resource=None)
        page = self.url_open("/mcp/oauth/authorize", params=params)
        self.assertIn('name="server_id"', page.text)
        self.assertIn("Second", page.text)
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        data = {**params, "csrf_token": csrf, "decision": "allow"}
        # Without a choice nothing is issued.
        response = self.url_open(
            "/mcp/oauth/authorize", data=data, allow_redirects=False
        )
        _parts, query = self.location(response)
        self.assertEqual(query["error"], ["invalid_request"])
        self.assertFalse(self.env["mcp.oauth.code"].search([]))
        data["server_id"] = str(other.id)
        response = self.url_open(
            "/mcp/oauth/authorize", data=data, allow_redirects=False
        )
        self.location(response)
        self.assertEqual(self.env["mcp.oauth.code"].search([]).server_id, other)

    def test_wrong_server_choice(self):
        self.env["mcp.server"].create({"name": "Second", "allow_oauth": True})
        closed = self.env["mcp.server"].create({"name": "Closed"})
        self.authenticate("admin", "admin")
        params = self.authorize_params(resource=None)
        page = self.url_open("/mcp/oauth/authorize", params=params)
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        response = self.url_open(
            "/mcp/oauth/authorize",
            data={
                **params,
                "csrf_token": csrf,
                "decision": "allow",
                "server_id": str(closed.id),
            },
            allow_redirects=False,
        )
        _parts, query = self.location(response)
        self.assertEqual(query["error"], ["invalid_request"])

    def test_without_resource_and_no_open_server(self):
        self.server.allow_oauth = False
        self.authenticate("admin", "admin")
        response = self.url_open(
            "/mcp/oauth/authorize",
            params=self.authorize_params(resource=None),
            allow_redirects=False,
        )
        _parts, query = self.location(response)
        self.assertEqual(query["error"], ["invalid_target"])

    # ------------------------------------------------------------------
    # Who may connect
    # ------------------------------------------------------------------

    def refused_at_consent(self, login, **extra):
        self.authenticate(login, login)
        response = self.url_open(
            "/mcp/oauth/authorize",
            params=self.authorize_params(**extra),
            allow_redirects=False,
        )
        if response.status_code == 200:
            # The consent page: the person may go on.
            return False
        _parts, query = self.location(response)
        return query.get("error") == ["access_denied"]

    def test_everybody_internal_may_connect_by_default(self):
        new_test_user(self.env, login="mcp_oauth_plain", groups="base.group_user")
        self.assertFalse(self.refused_at_consent("mcp_oauth_plain"))

    def test_only_the_groups_listed_may_connect(self):
        new_test_user(self.env, login="mcp_oauth_plain", groups="base.group_user")
        self.server.oauth_group_ids = self.env.ref("base.group_system")
        self.assertTrue(self.refused_at_consent("mcp_oauth_plain"))
        self.get_tokens()

    def test_taken_off_the_list_loses_the_connection(self):
        tokens = self.get_tokens()
        self.server.oauth_group_ids = self.env["res.groups"].create({"name": "Pilot"})
        self.assertEqual(
            self.mcp("tools/list", tokens["access_token"]).status_code, 401
        )
        response = self.token(
            grant_type="refresh_token", refresh_token=tokens["refresh_token"]
        )
        self.assertEqual(response.json()["error"], "invalid_grant")
        # Back on the list, the connection works again.
        self.server.oauth_group_ids = False
        self.assertEqual(
            self.mcp("tools/list", tokens["access_token"]).status_code, 200
        )

    def test_taken_off_the_list_after_the_consent(self):
        code = self.get_code()
        self.server.oauth_group_ids = self.env.ref("base.group_portal")
        response = self.token(
            grant_type="authorization_code",
            code=code,
            redirect_uri=REDIRECT,
            code_verifier=VERIFIER,
        )
        self.assertEqual(response.json()["error"], "invalid_grant")
        self.assertFalse(self.env["mcp.oauth.token"].search([]))

    def test_without_resource_only_the_servers_that_let_the_person_in(self):
        pilot = self.env["res.groups"].create({"name": "Pilot"})
        self.env["mcp.server"].create(
            {"name": "Second", "allow_oauth": True, "oauth_group_ids": pilot.ids}
        )
        self.authenticate("admin", "admin")
        page = self.url_open(
            "/mcp/oauth/authorize", params=self.authorize_params(resource=None)
        )
        self.assertNotIn("Second", page.text)
        self.assertNotIn('name="server_id"', page.text)
        self.server.oauth_group_ids = pilot
        self.assertTrue(self.refused_at_consent("admin", resource=None))

    def test_only_an_administrator_sees_who_may_connect(self):
        plain = new_test_user(
            self.env, login="mcp_oauth_plain", groups="base.group_user"
        )
        server = self.server.with_user(plain)
        with self.assertRaises(AccessError):
            server.read(["oauth_group_ids"])

    def _pending_page(self, login="admin"):
        self.client_rec.sudo().state = "pending"
        self.authenticate(login, login)
        params = self.authorize_params()
        page = self.url_open("/mcp/oauth/authorize", params=params)
        return params, page

    def test_admin_approves_on_the_spot(self):
        params, page = self._pending_page()
        self.assertIn("Approve and continue", page.text)
        self.assertIn(REDIRECT, page.text)
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        response = self.url_open(
            "/mcp/oauth/authorize",
            data={**params, "csrf_token": csrf, "decision": "approve_client"},
            allow_redirects=False,
        )
        self.assertEqual(response.status_code, 303)
        self.assertEqual(self.client_rec.state, "approved")
        # It goes on with the same request, to the decision of the person.
        followed = self.url_open(response.headers["Location"])
        self.assertEqual(followed.status_code, 200)
        self.assertIn("Allow", followed.text)

    def test_admin_rejects_on_the_spot(self):
        params, page = self._pending_page()
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        response = self.url_open(
            "/mcp/oauth/authorize",
            data={**params, "csrf_token": csrf, "decision": "reject_client"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client_rec.state, "rejected")

    def test_plain_user_cannot_approve_on_the_spot(self):
        user = self.env["res.users"].create(
            {
                "name": "Plain",
                "login": "mcp_spot",
                "password": "mcp_spot",
                "group_ids": [(6, 0, [self.env.ref("base.group_user").id])],
            }
        )
        params, page = self._pending_page("mcp_spot")
        self.assertNotIn("Approve and continue", page.text)
        # It can come back to the same request once it is approved.
        self.assertIn("/mcp/oauth/authorize?client_id=", page.text)
        csrf = re.search(r'odoo\s*=\s*\{\s*csrf_token:\s*"([^"]+)"', page.text).group(1)
        response = self.url_open(
            "/mcp/oauth/authorize",
            data={**params, "csrf_token": csrf, "decision": "approve_client"},
            allow_redirects=False,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client_rec.state, "pending")
        self.assertTrue(user)
