# Copyright 2026 Nitrokey GmbH
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging

import psycopg2

from odoo import http
from odoo.exceptions import AccessError, UserError
from odoo.http import request

from odoo.addons.html_editor.controllers.main import HTML_Editor

_logger = logging.getLogger(__name__)


class HTMLEditorConnection(HTML_Editor):
    @http.route()
    def generate_text(self, prompt, conversation_history):
        # Never call super(): it would send the data to Odoo IAP
        if not request.env.user._is_internal():
            raise AccessError(
                request.env._("Only internal users can use AI text generation.")
            )
        connection_id = (
            request.env["ir.config_parameter"]
            .sudo()
            .get_param("ai_oca_native_generate.connection_id")
        )
        # The settings of the connection are restricted to administrators
        connection = (
            request.env["ai.connection"].sudo().browse(int(connection_id or 0)).exists()
        )
        if not connection.active:
            raise UserError(
                request.env._(
                    "No AI connection is available to generate text. "
                    "Please contact your administrator."
                )
            )
        messages = list(conversation_history or [])
        if messages and messages[-1] == {"role": "user", "content": prompt}:
            # The prompt dialog has already added the prompt to the history
            messages.pop()
        try:
            content, *_ = connection._run(prompt=prompt, messages=messages)
        except (UserError, psycopg2.Error):
            # Messages for the user, and errors on which Odoo may retry
            raise
        except Exception as e:
            _logger.exception("Error while generating text")
            raise UserError(
                request.env._(
                    "Sorry, we could not generate a response. Please try again later."
                )
            ) from e
        return content
