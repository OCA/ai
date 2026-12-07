# Copyright 2026 ffriedolin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import json
from unittest.mock import Mock, patch

import anthropic
from anthropic.types import Message
from freezegun import freeze_time

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase

PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAAAUA\n"
    "AAAAFCAIAAAACDbGyAAAAEklEQVR42mP8z/C/HwAE"
    "/wH+o1kAAAAASUVORK5CYII="
)
GZIP = {"Accept-Encoding": "gzip, deflate"}


class TestAnthropic(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.connection = cls.env["ai.connection"].create(
            {
                "name": "Test Anthropic Connection",
                "kind": "anthropic",
                "model": "claude-opus-5-5",
                "anthropic_api_key": "test-key",
            }
        )
        cls.tool = cls.env.ref("ai_tool.current_date")

    def _message(self, content, stop_reason="end_turn"):
        return Message.model_validate(
            {
                "id": "msg_123",
                "type": "message",
                "role": "assistant",
                "model": "claude-opus-5-5",
                "content": content,
                "stop_reason": stop_reason,
                "stop_sequence": None,
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 5,
                    "cache_creation_input_tokens": 2,
                    "cache_read_input_tokens": 3,
                },
            }
        )

    def _text(self, text):
        return self._message([{"type": "text", "text": text}])

    def _run(self, responses, **kwargs):
        with patch("anthropic.Anthropic") as mock_client:
            create = mock_client.return_value.messages.create
            create.side_effect = responses
            result = self.connection._run(**kwargs)
        return result, mock_client, create

    def test_basic_call(self):
        result, mock_client, create = self._run(
            [self._text("The answer is 3.")],
            prompt="How much is 2+1",
            system_prompt="Answer briefly.",
        )
        self.assertEqual(result[0], "The answer is 3.")
        # Input tokens include the cached ones
        self.assertEqual(result[1:], (15, 5, 1))
        mock_client.assert_called_once_with(api_key="test-key", default_headers=GZIP)
        params = create.call_args.kwargs
        self.assertEqual(params["model"], "claude-opus-5-5")
        self.assertEqual(params["max_tokens"], 16000)
        self.assertEqual(params["system"], "Answer briefly.")
        self.assertEqual(
            params["messages"], [{"role": "user", "content": "How much is 2+1"}]
        )
        self.assertNotIn("temperature", params)
        self.assertNotIn("tools", params)
        self.assertNotIn("output_config", params)

    def test_connection_options(self):
        self.connection.write(
            {
                "url": "https://proxy.example.com",
                "anthropic_max_tokens": 4000,
                "anthropic_effort": "low",
            }
        )
        _result, mock_client, create = self._run([self._text("OK")], prompt="Hi")
        mock_client.assert_called_once_with(
            api_key="test-key",
            base_url="https://proxy.example.com",
            default_headers=GZIP,
        )
        params = create.call_args.kwargs
        self.assertEqual(params["max_tokens"], 4000)
        self.assertEqual(params["output_config"], {"effort": "low"})

    def test_tool_call(self):
        tool_use = {"type": "tool_use", "name": "get_date", "input": {}}
        answer = self._message(
            [
                {"type": "thinking", "thinking": "", "signature": "sig"},
                dict(tool_use, id="toolu_1"),
                dict(tool_use, id="toolu_2"),
            ],
            stop_reason="tool_use",
        )
        self.tool.description = False
        with freeze_time("2024-01-01"):
            result, _mock_client, create = self._run(
                [answer, self._text("Today is 2024-01-01.")],
                prompt="What day is it?",
                tools=self.tool,
            )
        self.assertEqual(result[0], "Today is 2024-01-01.")
        self.assertEqual(result[3], 2)
        params = create.call_args.kwargs
        self.assertEqual(params["tools"][0]["name"], "get_date")
        self.assertEqual(params["tools"][0]["description"], "")
        user, assistant, results = params["messages"]
        self.assertEqual(user["role"], "user")
        # The answer of the model is sent back unchanged, thinking included
        self.assertEqual(
            [block["type"] for block in assistant["content"]],
            ["thinking", "tool_use", "tool_use"],
        )
        self.assertEqual(assistant["content"][0]["signature"], "sig")
        # Both tool results go back in a single user message
        self.assertEqual(results["role"], "user")
        self.assertEqual(
            [
                (block["tool_use_id"], json.loads(block["content"]))
                for block in results["content"]
            ],
            [
                ("toolu_1", {"date": "2024-01-01"}),
                ("toolu_2", {"date": "2024-01-01"}),
            ],
        )

    def test_tool_error_result(self):
        result = self.connection._process_tool_call_result_anthropic(
            self.tool, {"error": "boom", "type": "ValueError"}, {"id": "toolu_1"}
        )
        self.assertTrue(result["content"][0]["is_error"])

    def _attachment(self, name, datas, mimetype):
        return self.env["ir.attachment"].create(
            {"name": name, "datas": datas, "mimetype": mimetype}
        )

    def test_file_call(self):
        attachments = (
            self._attachment("test.png", PNG, "image/png")
            | self._attachment("test.pdf", PNG, "application/pdf")
            | self._attachment("test.txt", "VGhpcyBpcyBhIHRlc3QgZmlsZS4=", "text/plain")
        )
        result, _mock_client, create = self._run(
            [self._text("Three files.")],
            prompt="What is in these files?",
            attachments=attachments,
        )
        self.assertEqual(result[0], "Three files.")
        (message,) = create.call_args.kwargs["messages"]
        image, pdf, text, prompt = message["content"]
        self.assertEqual(image["type"], "image")
        self.assertNotIn("\n", image["source"]["data"])
        self.assertEqual(pdf["type"], "document")
        self.assertEqual(pdf["source"]["media_type"], "application/pdf")
        self.assertEqual(text["source"]["data"], "This is a test file.")
        self.assertEqual(prompt, {"type": "text", "text": "What is in these files?"})

    def test_unsupported_file(self):
        for name, mimetype in (("a.zip", "application/zip"), ("a.tif", "image/tiff")):
            with self.subTest(mimetype=mimetype), self.assertRaises(UserError):
                self._run(
                    [self._text("-")],
                    prompt="Read it",
                    attachments=self._attachment(name, PNG, mimetype),
                )

    def test_unusable_answer(self):
        """Refusals, paused or cut off answers raise an error, not a partial text"""
        text = [{"type": "text", "text": "The beginning"}]
        for stop_reason, content in (
            ("refusal", []),
            ("pause_turn", text),
            ("model_context_window_exceeded", text),
            ("max_tokens", text),
            ("end_turn", []),
        ):
            with self.subTest(stop_reason=stop_reason):
                with self.assertRaises(UserError):
                    self._run([self._message(content, stop_reason)], prompt="Hi")

    def test_api_error(self):
        response = Mock(status_code=400, headers={}, request=Mock())
        error = anthropic.BadRequestError(
            "secret details", response=response, body=None
        )
        with self.assertRaisesRegex(UserError, "HTTP 400") as raised:
            self._run([error], prompt="Hi")
        self.assertNotIn("secret details", str(raised.exception))
