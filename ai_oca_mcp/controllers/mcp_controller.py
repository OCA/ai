import json
import re

from odoo import fields, http
from odoo.http import request

PROTOCOL_VERSION = "2025-11-25"


class McpController(http.Controller):
    @http.route(
        "/mcp/<string:key>",
        type="http",
        auth="none",
        methods=["GET", "POST", "DELETE"],
        csrf=False,
        # Routes declared with auth="none" are served with a read-only cursor
        # unless stated otherwise. This one writes: it logs every call and may
        # expire a key, so it has to be read/write from the start -- otherwise
        # every request runs once, fails on the first write and is replayed by
        # the framework with a read/write cursor.
        readonly=False,
    )
    def mcp_endpoint(self, key, **kwargs):
        if request.httprequest.method in ("GET", "DELETE"):
            _server_key, error_response = self._authenticate(key, None)
            if error_response:
                return error_response
            # A tools-only server has no server-initiated messages, so it does
            # not offer an SSE stream or explicit session termination.
            return self._json_error(None, -32601, "Method not allowed", status=405)

        try:
            payload = json.loads(request.httprequest.data.decode("utf-8"))
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            return self._json_error(None, -32700, "Parse error", status=400)

        server_key, error_response = self._authenticate(key, payload.get("id"))
        if error_response:
            return error_response

        protocol_version = request.httprequest.headers.get("MCP-Protocol-Version")
        if protocol_version and protocol_version != PROTOCOL_VERSION:
            return self._json_error(
                payload.get("id"),
                -32600,
                "Unsupported MCP protocol version",
                status=400,
            )

        method = payload.get("method")
        if not method:
            if "result" in payload or "error" in payload:
                return request.make_response("", status=202)
            return self._json_error(
                payload.get("id"), -32600, "Invalid Request", status=400
            )
        if "id" not in payload:
            # JSON-RPC notifications, including notifications/initialized, have
            # no response. Accept and ignore them: this server is stateless.
            return request.make_response("", status=202)

        if method == "initialize":
            # Clients asking for another version get the one this server
            # speaks and decide whether to continue, as the spec provides.
            return request.make_json_response(
                {
                    "jsonrpc": "2.0",
                    "id": payload.get("id"),
                    "result": {
                        "protocolVersion": PROTOCOL_VERSION,
                        # No listChanged capability: the server never sends
                        # tool list change notifications.
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "odoo-mcp", "version": "0.1.0"},
                    },
                }
            )

        if method == "ping":
            return request.make_json_response(
                {"jsonrpc": "2.0", "id": payload.get("id"), "result": {}}
            )

        if method == "tools/list":
            return request.make_json_response(server_key._tools_list(payload))

        if method == "tools/call":
            return request.make_json_response(server_key._tools_call(payload))

        return self._json_error(payload.get("id"), -32601, "Method not found")

    def _authenticate(self, key, request_id):
        match = re.match(
            r"Bearer (.+)", request.httprequest.headers.get("Authorization", "")
        )
        if not match:
            return None, self._auth_error(key, request_id)
        security_key = match.group(1).strip()
        server_id, expiration_date = (
            request.env["mcp.server.key"]
            .sudo()
            ._get_mcp_server_by_key(key, security_key)
        )
        if expiration_date and expiration_date < fields.Datetime.now():
            request.env["mcp.server.key"].sudo().browse(server_id).expire_key()
            server_id = False
        if not server_id:
            return None, self._auth_error(key, request_id)
        server_key = request.env["mcp.server.key"].sudo().browse(server_id)
        return server_key.with_user(server_key.user_id.id), None

    def _auth_error(self, key, request_id):
        return self._json_error(request_id, -32000, "Connection failed", status=401)

    def _json_error(self, request_id, code, message, status=200):
        return request.make_json_response(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": code, "message": message},
            },
            status=status,
        )
