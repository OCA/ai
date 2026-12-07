# Copyright 2026 ffriedolin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
import json

import anthropic

from odoo import fields, models
from odoo.exceptions import UserError

from odoo.addons.ai_connection.client import AiConnectionClient

IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}


class AnthropicClient(AiConnectionClient):
    def __init__(
        self, tools, model, api_key, url=None, max_tokens=None, effort=None, env=None
    ):
        self.env = env
        # Odoo 18 runs on Ubuntu 24.04, whose brotli package is too old for the
        # decoder of the client library: ask for gzip instead
        params = {"default_headers": {"Accept-Encoding": "gzip, deflate"}}
        if url:
            params["base_url"] = url
        if api_key:
            params["api_key"] = api_key
        self._client = anthropic.Anthropic(**params)
        self.model = model
        self.max_tokens = max_tokens or 16000
        self.effort = effort
        self.tool_definition = []
        for tool in tools or []:
            definition = tool._get_tool_definition()
            self.tool_definition.append(
                {
                    "name": definition["name"],
                    "description": definition["description"] or "",
                    "input_schema": definition["inputSchema"],
                }
            )

    def _get_request(self, messages):
        """Split the system prompt from the conversation, as the Messages API
        expects it as a separate parameter, and join consecutive messages of the
        same role: the results of the tool calls of one answer are sent back in
        a single user message."""
        system = []
        conversation = []
        for message in messages:
            if message["role"] == "system":
                system.append(message["content"])
                continue
            content = message.get("anthropic_content") or self._get_content(message)
            if conversation and conversation[-1]["role"] == message["role"]:
                conversation[-1]["content"] = self._as_blocks(
                    conversation[-1]["content"]
                ) + self._as_blocks(content)
            else:
                conversation.append({"role": message["role"], "content": content})
        return "\n\n".join(system), conversation

    def _as_blocks(self, content):
        if isinstance(content, str):
            return [{"type": "text", "text": content}] if content else []
        return list(content)

    def _get_content(self, message):
        if not message.get("files"):
            return message["content"]
        blocks = [self._get_file_block(file) for file in message["files"]]
        if message.get("content"):
            blocks.append({"type": "text", "text": message["content"]})
        return blocks

    def _get_file_block(self, file):
        data = "".join(file["content"].split())
        mimetype = file["mimetype"]
        if mimetype in IMAGE_TYPES:
            return {
                "type": "image",
                "source": {"type": "base64", "media_type": mimetype, "data": data},
            }
        if mimetype == "application/pdf":
            return {
                "type": "document",
                "title": file["name"],
                "source": {"type": "base64", "media_type": mimetype, "data": data},
            }
        if mimetype.startswith("text/"):
            return {
                "type": "document",
                "title": file["name"],
                "source": {
                    "type": "text",
                    "media_type": "text/plain",
                    "data": base64.b64decode(data).decode("utf-8", "replace"),
                },
            }
        raise UserError(
            self.env._(
                "Anthropic cannot read the file %(name)s (%(mimetype)s).",
                name=file["name"],
                mimetype=mimetype,
            )
        )

    def handle_message(self, messages=None, **kwargs):
        system, conversation = self._get_request(messages or [])
        params = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": conversation,
        }
        if system:
            params["system"] = system
        if self.tool_definition:
            params["tools"] = self.tool_definition
        if self.effort:
            params["output_config"] = {"effort": self.effort}
        try:
            response = self._client.messages.create(**params)
        except anthropic.APIStatusError as error:
            raise UserError(
                self.env._("Anthropic returned an error (HTTP %s).", error.status_code)
            ) from None
        except anthropic.APIError:
            raise UserError(self.env._("Could not connect to Anthropic.")) from None
        if response.stop_reason == "max_tokens":
            raise UserError(
                self.env._(
                    "The answer was cut off at %s tokens. "
                    "Increase the maximum tokens of the connection.",
                    self.max_tokens,
                )
            )
        if response.stop_reason not in ("end_turn", "tool_use", "stop_sequence"):
            # refusal, pause_turn, model_context_window_exceeded...
            raise UserError(
                self.env._(
                    "The model did not finish its answer (%s).", response.stop_reason
                )
            )
        tool_calls = [
            {"name": block.name, "arguments": block.input, "id": block.id}
            for block in response.content
            if block.type == "tool_use"
        ]
        text = "".join(block.text for block in response.content if block.type == "text")
        if not text and not tool_calls:
            raise UserError(self.env._("The model did not answer."))
        usage = response.usage
        return {
            "message": {
                "role": "assistant",
                "content": text,
                # Sent back unchanged when the conversation goes on (thinking
                # blocks included)
                "anthropic_content": [block.to_dict() for block in response.content],
            },
            "tool_calls": tool_calls,
            "usage": {
                "prompt_tokens": usage.input_tokens
                + (usage.cache_creation_input_tokens or 0)
                + (usage.cache_read_input_tokens or 0),
                "completion_tokens": usage.output_tokens,
            },
        }


class AiConnection(models.Model):
    _inherit = "ai.connection"

    kind = fields.Selection(
        selection_add=[("anthropic", "Anthropic")],
        ondelete={"anthropic": "cascade"},
    )
    anthropic_api_key = fields.Char(groups="base.group_system")
    anthropic_max_tokens = fields.Integer(
        string="Anthropic Maximum Tokens",
        default=16000,
        help="Maximum number of tokens of each answer, thinking included.",
    )
    anthropic_effort = fields.Selection(
        [
            ("low", "Low"),
            ("medium", "Medium"),
            ("high", "High"),
            ("xhigh", "Extra high"),
            ("max", "Maximum"),
        ],
        string="Effort",
        help="How much the model thinks before answering. "
        "Leave empty to use the default of the model.",
    )

    def _get_client_anthropic(self, tools):
        return AnthropicClient(
            tools,
            model=self.model,
            api_key=self.anthropic_api_key,
            url=self.url,
            max_tokens=self.anthropic_max_tokens,
            effort=self.anthropic_effort,
            env=self.env,
        )

    def _process_tool_call_result_anthropic(self, tool, tool_response, tool_call):
        block = {
            "type": "tool_result",
            "tool_use_id": tool_call["id"],
            "content": json.dumps(tool_response),
        }
        if isinstance(tool_response, dict) and "error" in tool_response:
            block["is_error"] = True
        return {"role": "user", "content": [block]}
