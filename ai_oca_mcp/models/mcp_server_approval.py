# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import hashlib
import json
from datetime import timedelta

from odoo import api, fields, models
from odoo.tools import SQL

from .mcp_utils import generate_secret

APPROVAL_TTL = 15 * 60
KEEP_DAYS = 7
SUMMARY_SIZE = 500


class McpServerApproval(models.Model):
    """A call stored while it waits for the person's yes.

    ``confirm_action`` with its token runs exactly those arguments, once, for the
    same key or connection.
    """

    _name = "mcp.server.approval"
    _description = "Mcp Call Waiting for Approval"
    _order = "id desc"

    server_id = fields.Many2one(
        "mcp.server", required=True, readonly=True, ondelete="cascade"
    )
    server_key_id = fields.Many2one(
        "mcp.server.key", string="Key", readonly=True, ondelete="cascade"
    )
    oauth_token_id = fields.Many2one(
        "mcp.oauth.token", string="Connection", readonly=True, ondelete="cascade"
    )
    tool_id = fields.Many2one(
        "ai.tool", required=True, readonly=True, ondelete="cascade"
    )
    call_name = fields.Char(
        readonly=True, help="What the AI called: a tool can have several functions."
    )
    arguments = fields.Json(readonly=True)
    summary = fields.Text(readonly=True)
    state = fields.Selection(
        [("pending", "Waiting"), ("confirmed", "Confirmed")],
        required=True,
        default="pending",
        readonly=True,
    )
    expires_at = fields.Datetime(required=True, readonly=True)
    token_hash = fields.Char(readonly=True, index=True, copy=False)

    @api.model
    def _hash(self, token):
        return hashlib.sha256(token.encode()).hexdigest()

    @api.model
    def _ask(self, access, tool, arguments):
        """Store the call; returns ``(approval, token)``."""
        token = generate_secret()
        summary = (
            f"{tool._ai_call_name()} with {json.dumps(arguments, ensure_ascii=False)}"
        )
        approval = self.sudo().create(
            {
                "server_id": access.server_id.id,
                "tool_id": tool.id,
                "call_name": tool._ai_call_name(),
                "arguments": arguments,
                "summary": summary[:SUMMARY_SIZE],
                "expires_at": fields.Datetime.now() + timedelta(seconds=APPROVAL_TTL),
                "token_hash": self._hash(token),
                **access._access_vals(),
            }
        )
        return approval, token

    @api.model
    def _take(self, access, token):
        """The pending approval of ``token`` for this credential, now confirmed.

        Empty when the token is unknown, used, expired or from another credential.
        """
        approvals = self.sudo().browse()
        if not token or not isinstance(token, str):
            return approvals
        approval = self.sudo().search(
            [
                ("token_hash", "=", self._hash(token)),
                ("state", "=", "pending"),
                ("expires_at", ">", fields.Datetime.now()),
                (access._access_field, "=", access.id),
            ],
            limit=1,
        )
        if not approval:
            return approvals
        # In SQL, so two concurrent confirmations cannot both win.
        self.env.cr.execute(
            SQL(
                "UPDATE %s SET state = 'confirmed' "
                "WHERE id = %s AND state = 'pending' RETURNING id",
                SQL.identifier(self._table),
                approval.id,
            )
        )
        if not self.env.cr.fetchone():
            return approvals
        approval.invalidate_recordset(["state"])
        return approval

    @api.autovacuum
    def _gc(self):
        limit = fields.Datetime.now() - timedelta(days=KEEP_DAYS)
        self.sudo().search([("expires_at", "<", limit)]).unlink()
