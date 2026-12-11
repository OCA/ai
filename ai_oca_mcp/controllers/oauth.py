# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

"""OAuth 2.1 for the MCP servers: the authorization server and its discovery.

Clients are public (PKCE, no secret), register themselves (RFC 7591) and wait for
an administrator to approve them. A person approves each connection on a consent
page; the tokens are bound to one server (RFC 8707, RFC 9728).
"""

import json
import logging
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from odoo import http
from odoo.http import request

from ..models.mcp_utils import network_allowed
from .mcp_controller import base_url, read_body

_logger = logging.getLogger(__name__)

MAX_REGISTRATION_SIZE = 8192
NO_STORE = [("Cache-Control", "no-store"), ("Pragma", "no-cache")]


def _json(data, status=200):
    return request.make_json_response(data, headers=NO_STORE, status=status)


def _oauth_error(error, description, status=400):
    return _json({"error": error, "error_description": description}, status=status)


def _add_query(uri, params):
    parts = urlsplit(uri)
    query = parse_qsl(parts.query) + [(k, v) for k, v in params.items() if v]
    return urlunsplit(parts._replace(query=urlencode(query)))


class McpOauthController(http.Controller):
    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------

    @http.route(
        "/.well-known/oauth-protected-resource/mcp/<string:key>",
        type="http",
        auth="none",
        methods=["GET"],
        cors="*",
    )
    def protected_resource(self, key):
        """RFC 9728: which authorization server protects the MCP server."""
        server = self._server(key)
        if not server:
            raise request.not_found()
        return request.make_json_response(
            {
                "resource": f"{base_url()}/mcp/{key}",
                "authorization_servers": [base_url()],
                "bearer_methods_supported": ["header"],
            }
        )

    @http.route(
        "/.well-known/oauth-authorization-server",
        type="http",
        auth="none",
        methods=["GET"],
        cors="*",
    )
    def authorization_server(self):
        """RFC 8414: where to register, authorize and get tokens."""
        base = base_url()
        return request.make_json_response(
            {
                "issuer": base,
                "authorization_endpoint": f"{base}/mcp/oauth/authorize",
                "token_endpoint": f"{base}/mcp/oauth/token",
                "registration_endpoint": f"{base}/mcp/oauth/register",
                "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code", "refresh_token"],
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none"],
                "authorization_response_iss_parameter_supported": True,
            }
        )

    def _server(self, key):
        """The server called ``key``, if people may connect to it with OAuth."""
        return (
            request.env["mcp.server"]
            .sudo()
            .search(
                [("key", "=", key), ("active", "=", True), ("allow_oauth", "=", True)],
                limit=1,
            )
        )

    def _server_of_resource(self, resource):
        prefix = f"{base_url()}/mcp/"
        if not resource or not resource.startswith(prefix):
            return request.env["mcp.server"].sudo().browse()
        key = resource[len(prefix) :]
        if "/" in key or "?" in key or "#" in key:
            return request.env["mcp.server"].sudo().browse()
        return self._server(key)

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    @http.route(
        "/mcp/oauth/register",
        type="http",
        auth="none",
        methods=["POST"],
        csrf=False,
        cors="*",
        readonly=False,
    )
    def register(self, **kwargs):
        """RFC 7591: a client asks to be known. It cannot be used until an
        administrator approves it."""
        if not network_allowed(request.env, request.httprequest.remote_addr):
            return _oauth_error("access_denied", "Network not allowed.", 403)
        if (
            not request.env["mcp.server"]
            .sudo()
            .search_count([("allow_oauth", "=", True), ("active", "=", True)])
        ):
            # Nobody registers where no server is open to OAuth.
            return _oauth_error("access_denied", "OAuth is not enabled.", 404)
        data = read_body(MAX_REGISTRATION_SIZE)
        if data is None:
            return _oauth_error("invalid_client_metadata", "Request too large.")
        try:
            metadata = json.loads(data.decode("utf-8"))
        except ValueError:
            metadata = None
        if not isinstance(metadata, dict):
            return _oauth_error("invalid_client_metadata", "A JSON object is needed.")
        method = metadata.get("token_endpoint_auth_method", "none")
        if method != "none":
            return _oauth_error(
                "invalid_client_metadata",
                "Only public clients (token_endpoint_auth_method none) are supported.",
            )
        try:
            client = request.env["mcp.oauth.client"]._register_client(
                metadata.get("client_name"),
                metadata.get("redirect_uris"),
                request.httprequest.remote_addr,
            )
        except OverflowError as error:
            return _oauth_error("temporarily_unavailable", str(error), 429)
        except ValueError as error:
            code = (
                "invalid_redirect_uri"
                if "redirect" in str(error)
                else "invalid_client_metadata"
            )
            return _oauth_error(code, str(error))
        return _json(
            {
                "client_id": client.client_id,
                "client_name": client.name,
                "redirect_uris": client._redirect_uri_list(),
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            },
            status=201,
        )

    # ------------------------------------------------------------------
    # Authorization
    # ------------------------------------------------------------------

    def _page(self, template, values):
        """A page of the consent flow, that no other site may put in a frame."""
        response = request.render(template, values)
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        response.headers["Cache-Control"] = "no-store"
        return response

    def _consent_error(self, message):
        return self._page("ai_oca_mcp.oauth_error", {"message": message})

    AUTHORIZE_PARAMS = (
        "client_id",
        "redirect_uri",
        "response_type",
        "code_challenge",
        "code_challenge_method",
        "state",
        "resource",
    )

    def _authorize_params(self, params):
        return {key: params[key] for key in self.AUTHORIZE_PARAMS if params.get(key)}

    def _pending_client(self, client, params):
        """A client waiting for approval: an administrator decides on the spot, the
        others can come back to this very request once it is done."""
        user = request.env.user
        decision = params.get("decision")
        hidden = self._authorize_params(params)
        if request.httprequest.method == "POST" and user._is_system():
            if decision == "approve_client":
                client.action_approve()
                # On to the person's own decision, with the same request.
                return request.redirect(
                    "/mcp/oauth/authorize?" + urlencode(hidden), code=303
                )
            if decision == "reject_client":
                client.action_reject()
                return self._consent_error(request.env._("The client was rejected."))
        return self._page(
            "ai_oca_mcp.oauth_pending",
            {
                "client": client,
                "is_admin": user._is_system(),
                "hidden": hidden,
                "retry_url": "/mcp/oauth/authorize?" + urlencode(hidden),
            },
        )

    @http.route(
        "/mcp/oauth/authorize",
        type="http",
        auth="user",
        methods=["GET", "POST"],
        readonly=False,
    )
    def authorize(self, **params):
        """The person decides whether the client may act for them at a server."""
        client = request.env["mcp.oauth.client"]._find(params.get("client_id"))
        redirect_uri = params.get("redirect_uri")
        # Until the client and its redirect URI are known, nothing is redirected.
        if not client:
            return self._consent_error(request.env._("Unknown client."))
        if client.state == "pending":
            return self._pending_client(client, params)
        if client.state == "rejected":
            return self._consent_error(request.env._("This client was rejected."))
        if not client._redirect_uri_allowed(redirect_uri):
            return self._consent_error(request.env._("Wrong redirect URI."))
        state = params.get("state")

        def refuse(error, description):
            return request.redirect(
                _add_query(
                    redirect_uri,
                    {
                        "error": error,
                        "error_description": description,
                        "state": state,
                        "iss": base_url(),
                    },
                ),
                local=False,
            )

        if request.env.user.share:
            return refuse("access_denied", "Only internal users may connect.")
        if params.get("response_type") != "code":
            return refuse("unsupported_response_type", "Only code is supported.")
        challenge = params.get("code_challenge")
        if not challenge or params.get("code_challenge_method") != "S256":
            return refuse("invalid_request", "PKCE with S256 is required.")
        # Clients of the first MCP specification do not send the resource: the
        # person then says which server it is for.
        resource = params.get("resource")
        if resource:
            servers = self._server_of_resource(resource)
        else:
            servers = (
                request.env["mcp.server"]
                .sudo()
                .search([("allow_oauth", "=", True), ("active", "=", True)])
            )
        if not servers:
            return refuse(
                "invalid_target", "There is no server open to OAuth for this request."
            )
        servers = servers.filtered(lambda s: s._oauth_allows(request.env.user))
        if not servers:
            return refuse("access_denied", "You may not connect to this server.")
        if request.httprequest.method == "POST":
            if params.get("decision") == "allow":
                server = servers.filtered(
                    lambda s: len(servers) == 1 or str(s.id) == params.get("server_id")
                )
                if len(server) != 1:
                    return refuse("invalid_request", "Choose a server.")
                code = request.env["mcp.oauth.code"]._issue(
                    client, request.env.user, server, redirect_uri, challenge
                )
                return request.redirect(
                    _add_query(
                        redirect_uri, {"code": code, "state": state, "iss": base_url()}
                    ),
                    local=False,
                )
            if params.get("decision") == "deny":
                return refuse("access_denied", "The person denied the request.")
        return self._page(
            "ai_oca_mcp.oauth_consent",
            {
                "client": client,
                "servers": servers,
                "redirect_host": urlsplit(redirect_uri).netloc
                or urlsplit(redirect_uri).scheme,
                "hidden": self._authorize_params(params),
            },
        )

    # ------------------------------------------------------------------
    # Tokens
    # ------------------------------------------------------------------

    @http.route(
        "/mcp/oauth/token",
        type="http",
        auth="none",
        methods=["POST"],
        csrf=False,
        cors="*",
        readonly=False,
    )
    def token(self, **params):
        """Exchange a code or a refresh token for tokens."""
        if not network_allowed(request.env, request.httprequest.remote_addr):
            return _oauth_error("access_denied", "Network not allowed.", 403)
        client = request.env["mcp.oauth.client"]._find(params.get("client_id"))
        if not client or client.state != "approved":
            return _oauth_error("invalid_client", "Unknown or unapproved client.", 401)
        grant_type = params.get("grant_type")
        if grant_type == "authorization_code":
            return self._token_from_code(client, params)
        if grant_type == "refresh_token":
            tokens = request.env["mcp.oauth.token"]._refresh(
                client, params.get("refresh_token")
            )
            if not tokens:
                return _oauth_error("invalid_grant", "The refresh token is not valid.")
            return _json(tokens)
        return _oauth_error(
            "unsupported_grant_type",
            "Only authorization_code and refresh_token are supported.",
        )

    def _token_from_code(self, client, params):
        code = request.env["mcp.oauth.code"]._redeem(
            client,
            params.get("code"),
            params.get("redirect_uri"),
            params.get("code_verifier"),
        )
        if not code:
            return _oauth_error("invalid_grant", "The code is not valid.")
        server = code.server_id
        if (
            not code.user_id.active
            or not server.active
            or not server.allow_oauth
            or (
                params.get("resource")
                and params["resource"] != f"{base_url()}/mcp/{server.key}"
            )
        ):
            return _oauth_error("invalid_target", "The server is not available.")
        # The list of who may connect may have changed since the consent.
        if not server._oauth_allows(code.user_id):
            return _oauth_error("invalid_grant", "You may not connect to this server.")
        token = request.env["mcp.oauth.token"]._connect(client, code.user_id, server)
        code.token_id = token
        return _json(token._issue_tokens())
