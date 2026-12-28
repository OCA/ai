# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import json
import logging
import traceback
from datetime import timedelta
from io import StringIO

from psycopg2 import OperationalError

from odoo import fields, models
from odoo.exceptions import UserError

from .mcp_utils import (
    CALLS_PER_MINUTE,
    CALLS_PER_MINUTE_PARAM,
    MAX_RESULT_CHARS,
    MAX_RESULT_CHARS_PARAM,
    get_param_int,
)

_logger = logging.getLogger(__name__)

# Protocol tool, not an ai.tool: runs a call that was stored waiting for approval.
CONFIRM_TOOL = "confirm_action"
INVALID_PARAMS = -32602
NO_LONGER_AVAILABLE = "That action is no longer available: nothing was done."


class McpServerAccess(models.AbstractModel):
    """What a credential (a key or an OAuth connection) does at an MCP server.

    The models that inherit it define ``server_id`` and ``user_id`` and say which
    field of the logs and approvals points to them with ``_access_field``.
    """

    _name = "mcp.server.access"
    _description = "Mcp Server Access"

    _access_field = None

    def _access_vals(self):
        return {self._access_field: self.id}

    def _bound(self, tools):
        """The tools as this credential uses them: as its user, and within the AI
        scope of the server, if it has one."""
        # The user may not see all of ir.model, nor read the scope: sudo for it.
        tools = tools.with_user(self.env.user)
        scope = self.sudo().server_id.scope_id
        if scope:
            tools = tools.with_context(ai_scope_ids=scope.ids)
        return tools

    def _allowed_tools(self):
        """The tools of the server that this credential may use."""
        # Only the tools the scope lets the AI use.
        tools = self._bound(self.sudo().server_id.tool_ids)
        return tools.filtered(lambda t: t._ai_allowed())

    def _instructions(self):
        """What the ``initialize`` handshake tells the client."""
        return self.sudo().server_id._get_instructions(self._allowed_tools())

    def _tools_list(self, payload):
        server = self.sudo().server_id
        tools = self._allowed_tools()
        result = [tool._get_tool_definition() for tool in tools]
        if server.confirm_tool_ids:
            result.append(self._confirm_definition())
        return {"jsonrpc": "2.0", "id": payload.get("id"), "result": {"tools": result}}

    def _confirm_definition(self):
        return {
            "name": CONFIRM_TOOL,
            "description": (
                "Runs a call that was waiting for the person's approval. Use it "
                "only after the person has said yes to what the call would do, "
                "with the token you were given."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {"token": {"type": "string"}},
                "required": ["token"],
            },
        }

    def _error(self, payload, message, code):
        """A protocol error: the call itself is wrong (unknown tool, bad params)."""
        return {
            "jsonrpc": "2.0",
            "id": payload.get("id"),
            "error": {"code": code, "message": message},
        }

    def _tool_error(self, payload, message):
        """A tool that ran and failed: a result, so the model sees why."""
        return {
            "jsonrpc": "2.0",
            "id": payload.get("id"),
            "result": {"content": [{"type": "text", "text": message}], "isError": True},
        }

    def _rate_refusal(self):
        """The reason the call must be refused for being too frequent, if any."""
        limit = get_param_int(self.env, CALLS_PER_MINUTE_PARAM, CALLS_PER_MINUTE)
        if limit <= 0:
            return None
        since = fields.Datetime.now() - timedelta(minutes=1)
        calls = (
            self.env["mcp.server.log"]
            .sudo()
            .search_count([(self._access_field, "=", self.id), ("date", ">=", since)])
        )
        if calls >= limit:
            return f"Too many calls: at most {limit} per minute. Try again later."
        return None

    def _tools_call(self, payload):
        params = payload.get("params")
        if not isinstance(params, dict):
            return self._error(payload, "Invalid params", INVALID_PARAMS)
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return self._error(payload, "Invalid params", INVALID_PARAMS)
        tool_name = params.get("name")
        log_vals = {
            "request": json.dumps(params),
            "server_id": self.server_id.id,
            **self._access_vals(),
        }
        refusal = self._rate_refusal()
        if refusal:
            return self._tool_error(payload, refusal)
        server = self.sudo().server_id
        if tool_name == CONFIRM_TOOL and server.confirm_tool_ids:
            return self._confirm(payload, arguments, log_vals)
        tool = server.tool_ids.filtered(lambda t: t.name == tool_name)
        if not tool:
            self._add_log(**log_vals, error="Tool not found")
            return self._error(payload, "Unknown tool", INVALID_PARAMS)
        tool = self._bound(tool)
        if not tool._ai_allowed():
            # Not offered by tools/list either: it looks like any unknown tool.
            self._add_log(**log_vals, error="Tool not allowed by the AI scope")
            return self._error(payload, "Unknown tool", INVALID_PARAMS)
        if tool in server.confirm_tool_ids:
            return self._ask_approval(payload, tool, arguments, log_vals)
        return self._run_tool(payload, tool, arguments, log_vals)

    def _run_tool(self, payload, tool, arguments, log_vals):
        try:
            with self.env.cr.savepoint(flush=False):
                result = tool._execute_tool(**arguments) or {}
                text = json.dumps(result)
                max_chars = get_param_int(
                    self.env, MAX_RESULT_CHARS_PARAM, MAX_RESULT_CHARS
                )
                if max_chars > 0 and len(text) > max_chars:
                    # Raised in the savepoint: nothing the tool did is kept.
                    raise ValueError(
                        f"The answer has {len(text)} characters and the limit is "
                        f"{max_chars}. Nothing was done: ask for less."
                    )
                self._add_log(**log_vals, response=text)
            return {
                "jsonrpc": "2.0",
                "id": payload.get("id"),
                "result": {
                    "structuredContent": result,
                    "content": [{"type": "text", "text": text}],
                },
            }
        except OperationalError:
            # A concurrency failure: the framework retries the whole request.
            raise
        except (UserError, ValueError) as e:
            # What the tool says to the person: it was written to be shown.

            buff = StringIO()
            traceback.print_exc(file=buff)
            error = buff.getvalue()
            buff.close()
            self._add_log(**log_vals, error=str(e), traceback=error)
            return self._tool_error(payload, str(e))
        except Exception:
            # Anything else may hold internals (SQL, paths): only the log has them.
            _logger.exception("MCP tool %s failed", tool.name)
            message = "The tool failed. The administrator can see why in the log."
            buff = StringIO()
            traceback.print_exc(file=buff)
            error = buff.getvalue()
            buff.close()
            self._add_log(**log_vals, error=message, traceback=error)
            return self._tool_error(payload, message)

    def _ask_approval(self, payload, tool, arguments, log_vals):
        approval, token = self.env["mcp.server.approval"]._ask(self, tool, arguments)
        self._add_log(**log_vals, error="Waiting for the person's approval.")
        text = (
            "Not done yet: this needs the person's approval.\n\n"
            f"What it will do: {approval.summary}\n\n"
            "Show them exactly that. Only once they say yes, call "
            f'{CONFIRM_TOOL} with {{"token": "{token}"}}: it runs this very call, '
            "once, and lapses in 15 minutes. If they say no, do nothing."
        )
        return {
            "jsonrpc": "2.0",
            "id": payload.get("id"),
            "result": {"content": [{"type": "text", "text": text}], "isError": False},
        }

    def _confirm(self, payload, arguments, log_vals):
        approval = self.env["mcp.server.approval"]._take(self, arguments.get("token"))
        if not approval:
            # The token is not logged: it may still be valid.
            self._add_log(**log_vals, error="Unknown or used approval token")
            return self._tool_error(
                payload,
                "That token confirms nothing: it is unknown, already used, "
                "expired or from another connection. Make the call again.",
            )
        server = self.sudo().server_id
        tool = approval.tool_id
        if tool not in server.tool_ids or tool not in server.confirm_tool_ids:
            self._add_log(**log_vals, error="Tool no longer available")
            return self._tool_error(payload, NO_LONGER_AVAILABLE)
        # The scope may have changed since the person was asked.
        tool = self._bound(tool)
        if not tool._ai_allowed():
            self._add_log(**log_vals, error="Tool not allowed by the AI scope")
            return self._tool_error(payload, NO_LONGER_AVAILABLE)
        # An empty Json field reads back as False.
        arguments = approval.arguments or {}
        log_vals = {
            **log_vals,
            "request": json.dumps(
                {"name": tool.name, "arguments": arguments, "approved": True}
            ),
        }
        return self._run_tool(payload, tool, arguments, log_vals)

    def _add_log(self, **log_vals):
        return self.env["mcp.server.log"].sudo().create(log_vals)
