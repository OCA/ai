# Copyright 2026 Quartile (https://www.quartile.co)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.http import request

from odoo.addons.ai_oca_mcp.controllers import mcp_controller


class McpController(mcp_controller.McpController):
    """The MCP endpoint as an OAuth protected resource (RFC 9728).

    Its metadata and the authorization server it points to are in ``oauth.py``.
    """

    def _authenticate(self, key, request_id):
        # A key from OAuth also stops working when its user may no longer
        # connect: archived, or out of the group.
        server_key, error = super()._authenticate(key, request_id)
        if server_key:
            sudo_key = server_key.sudo()
            if sudo_key.is_oauth and not sudo_key.server_id._is_oauth_user_allowed(
                sudo_key.user_id
            ):
                return None, self._auth_error(key, request_id)
        return server_key, error

    def _auth_error(self, key, request_id):
        # Without a valid token, tell the client where to get one.
        response = super()._auth_error(key, request_id)
        server = request.env["mcp.server"]._get_oauth_server(key)
        if server:
            response.headers["WWW-Authenticate"] = (
                'Bearer error="invalid_token", '
                f'resource_metadata="{server._get_oauth_metadata_url()}"'
            )
        return response
