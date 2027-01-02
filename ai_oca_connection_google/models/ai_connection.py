# Copyright 2026 ffriedolin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
import json

import requests

from odoo import fields, models
from odoo.exceptions import UserError

from odoo.addons.ai_connection.client import AiConnectionClient

API_URL = "https://generativelanguage.googleapis.com"
TIMEOUT = 600


class GoogleClient(AiConnectionClient):
    """Client for the REST API of Gemini (generateContent).

    The official ``google-genai`` library is not used: it requires a newer version
    of ``cryptography`` than the one Odoo 18 pins for Python before 3.12.
    """

    def __init__(
        self,
        tools,
        model,
        api_key,
        url=None,
        max_tokens=None,
        thinking_level=None,
        env=None,
    ):
        self.env = env
        if not api_key:
            raise UserError(self.env._("Set the API key of the Google AI Connection."))
        self.url = (url or API_URL).rstrip("/")
        self.api_key = api_key
        self.model = (model or "").removeprefix("models/")
        self.max_tokens = max_tokens
        self.thinking_level = thinking_level
        self.tools = []
        if tools:
            self.tools = [
                {
                    "functionDeclarations": [
                        {
                            "name": definition["name"],
                            "description": definition["description"] or "",
                            "parametersJsonSchema": definition["inputSchema"],
                        }
                        for definition in (
                            tool._get_tool_definition() for tool in tools
                        )
                    ]
                }
            ]

    def _get_request(self, messages):
        """Split the system instruction from the conversation and convert the
        messages to contents. The results of the tool calls of one answer are
        sent back together in a single content."""
        system = []
        contents = []
        for message in messages:
            if message["role"] == "system":
                system.append(message["content"])
                continue
            content = self._get_content(message)
            if not content["parts"]:
                # Gemini refuses a content without parts
                continue
            if (
                message["role"] == "tool"
                and contents
                and "functionResponse" in contents[-1]["parts"][0]
            ):
                contents[-1]["parts"].extend(content["parts"])
            else:
                contents.append(content)
        return "\n\n".join(system), contents

    def _get_content(self, message):
        if message.get("google_content"):
            # The content of the model is sent back unchanged, so that its
            # thought signatures are kept
            return message["google_content"]
        if message["role"] == "tool":
            response = json.loads(message["content"])
            if not isinstance(response, dict):
                response = {"result": response}
            function_response = {"name": message["name"], "response": response}
            if message.get("tool_call_id"):
                function_response["id"] = message["tool_call_id"]
            return {"role": "user", "parts": [{"functionResponse": function_response}]}
        parts = [self._get_file_part(file) for file in message.get("files") or []]
        if message.get("content"):
            parts.append({"text": message["content"]})
        role = "model" if message["role"] == "assistant" else "user"
        return {"role": role, "parts": parts}

    def _get_file_part(self, file):
        data = "".join(file["content"].split())
        if file["mimetype"].startswith("text/"):
            return {"text": base64.b64decode(data).decode("utf-8", "replace")}
        return {"inlineData": {"mimeType": file["mimetype"], "data": data}}

    def _get_body(self, system, contents):
        body = {"contents": contents}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if self.tools:
            body["tools"] = self.tools
        config = {}
        if self.max_tokens:
            config["maxOutputTokens"] = self.max_tokens
        if self.thinking_level:
            config["thinkingConfig"] = {"thinkingLevel": self.thinking_level}
        if config:
            body["generationConfig"] = config
        return body

    def _post(self, body):
        try:
            response = requests.post(
                f"{self.url}/v1beta/models/{self.model}:generateContent",
                headers={"x-goog-api-key": self.api_key},
                json=body,
                timeout=TIMEOUT,
                # The API key is in a header: never follow a redirect with it
                allow_redirects=False,
            )
        except ValueError:
            # A malformed URL or API key. This goes first, as most of these errors
            # of requests are also a RequestException. The original message would
            # show the key.
            raise UserError(
                self.env._("Check the URL and the API key of the Google AI Connection.")
            ) from None
        except requests.exceptions.RequestException:
            raise UserError(
                self.env._("Could not connect to the Gemini API.")
            ) from None
        if response.status_code != 200:
            raise UserError(
                self.env._(
                    "The Gemini API returned an error (HTTP %s).", response.status_code
                )
            )
        try:
            return response.json()
        except ValueError:
            raise UserError(
                self.env._("The Gemini API returned an unreadable answer.")
            ) from None

    def handle_message(self, messages=None, **kwargs):
        system, contents = self._get_request(messages or [])
        data = self._post(self._get_body(system, contents))
        candidate = (data.get("candidates") or [{}])[0]
        reason = candidate.get("finishReason") or (
            data.get("promptFeedback") or {}
        ).get("blockReason")
        if reason == "MAX_TOKENS":
            raise UserError(
                self.env._(
                    "The answer was cut off at the token limit. "
                    "Increase the maximum tokens of the connection."
                )
            )
        if reason and reason != "STOP":
            raise UserError(self.env._("The model did not answer: %s", reason))
        parts = (candidate.get("content") or {}).get("parts") or []
        tool_calls = [
            {
                "name": part["functionCall"]["name"],
                "arguments": part["functionCall"].get("args") or {},
                "id": part["functionCall"].get("id"),
            }
            for part in parts
            if "functionCall" in part
        ]
        text = "".join(
            part.get("text", "") for part in parts if not part.get("thought")
        )
        if not text and not tool_calls:
            raise UserError(self.env._("The model did not answer."))
        usage = data.get("usageMetadata") or {}
        return {
            "message": {
                "role": "assistant",
                "content": text,
                "google_content": candidate["content"],
            },
            "tool_calls": tool_calls,
            "usage": {
                "prompt_tokens": usage.get("promptTokenCount", 0)
                + usage.get("toolUsePromptTokenCount", 0),
                # Thinking is billed as output
                "completion_tokens": usage.get("candidatesTokenCount", 0)
                + usage.get("thoughtsTokenCount", 0),
            },
        }


class AiConnection(models.Model):
    _inherit = "ai.connection"

    kind = fields.Selection(
        selection_add=[("google", "Google")], ondelete={"google": "cascade"}
    )
    google_api_key = fields.Char(groups="base.group_system")
    google_max_tokens = fields.Integer(
        string="Google Maximum Tokens",
        help="Maximum number of tokens of each answer, thinking included. "
        "Leave it at 0 to use the default of the model.",
    )
    google_thinking_level = fields.Selection(
        [
            ("minimal", "Minimal"),
            ("low", "Low"),
            ("medium", "Medium"),
            ("high", "High"),
            ("xhigh", "Extra high"),
        ],
        string="Thinking Level",
        help="How much the model thinks before answering (Gemini 3 and later). "
        "Not every model supports every level. "
        "Leave empty to use the default of the model.",
    )

    def _get_client_google(self, tools):
        # Only administrators can read these settings, but other users can run the
        # connection. The tools keep the rights of the user.
        connection = self.sudo()
        return GoogleClient(
            tools,
            model=connection.model,
            api_key=connection.google_api_key,
            url=connection.url,
            max_tokens=self.google_max_tokens,
            thinking_level=self.google_thinking_level,
            env=self.env,
        )
