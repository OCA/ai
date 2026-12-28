import json
import re

from odoo import http
from odoo.http import request

from ..models.mcp_utils import MAX_BODY_SIZE, network_allowed


def base_url():
    """The address people reach this Odoo at, as the system parameter says."""
    return (
        request.env["ir.config_parameter"].sudo().get_param("web.base.url") or ""
    ).rstrip("/")


def read_body(limit=None):
    """The body of the request, or None when it weighs more than ``limit``."""
    limit = limit or MAX_BODY_SIZE
    length = request.httprequest.content_length
    if length is not None and length > limit:
        return None
    if length is None:
        data = request.httprequest.stream.read(limit + 1)
    else:
        data = request.httprequest.get_data()
    return None if len(data) > limit else data


class McpController(http.Controller):
    def _unauthorized(self, key):
        """What a client without a valid credential gets: where to find out how to
        connect (RFC 9728)."""
        metadata = f"{base_url()}/.well-known/oauth-protected-resource/mcp/{key}"
        return request.make_json_response(
            {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32000, "message": "Connection failed"},
            },
            status=401,
            headers=[("WWW-Authenticate", f'Bearer resource_metadata="{metadata}"')],
        )

    @http.route(
        "/mcp/<string:key>",
        type="http",
        auth="none",
        methods=["POST"],
        csrf=False,
        readonly=False,
    )
    def mcp_endpoint(self, key, **kwargs):
        if not network_allowed(request.env, request.httprequest.remote_addr):
            return request.make_json_response(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32000, "message": "Network not allowed"},
                },
                status=403,
            )
        # Nobody is read before they have shown a credential.
        match = re.match(
            r"Bearer (.+)", request.httprequest.headers.get("Authorization", "")
        )
        if not match:
            return self._unauthorized(key)
        presented = match.group(1).strip()
        access = request.env["mcp.server.key"]._authenticate(key, presented)
        if not access:
            access = request.env["mcp.oauth.token"]._authenticate(key, presented)
        if not access:
            return self._unauthorized(key)
        data = read_body()
        if data is None:
            return request.make_json_response(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Request too large"},
                },
                status=413,
            )
        try:
            payload = json.loads(data.decode("utf-8"))
        except ValueError:
            return request.make_json_response(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "Invalid JSON"},
                },
                status=400,
            )
        if not isinstance(payload, dict):
            payload = {}
        access = access.with_user(access.user_id.id)
        method = payload.get("method")
        if method == "initialize":
            return request.make_json_response(
                {
                    "jsonrpc": "2.0",
                    "id": payload.get("id"),
                    "result": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {"tools": {"listChanged": False}},
                        "serverInfo": {"name": "odoo-mcp", "version": "0.1.0"},
                        "instructions": access._instructions(),
                    },
                }
            )

        if method == "tools/list":
            return request.make_json_response(access._tools_list(payload))

        if method == "tools/call":
            request.update_env(user=access.user_id.id)
            return request.make_json_response(access._tools_call(payload))

        return request.make_json_response(
            {
                "jsonrpc": "2.0",
                "id": payload.get("id"),
                "error": {"code": -32601, "message": "Method not found"},
            }
        )
