# Copyright 2026 ffriedolin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
from unittest.mock import Mock, patch

from freezegun import freeze_time

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase

PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAAAUA\n"
    "AAAAFCAIAAAACDbGyAAAAEklEQVR42mP8z/C/HwAE"
    "/wH+o1kAAAAASUVORK5CYII="
)
URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "gemini-2.5-pro:generateContent"
)


class TestGoogle(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.connection = cls.env["ai.connection"].create(
            {
                "name": "Test Google Connection",
                "kind": "google",
                "model": "gemini-2.5-pro",
                "google_api_key": "test-key",
            }
        )
        cls.tool = cls.env.ref("ai_tool.current_date")

    def _response(self, parts, finish_reason="STOP"):
        return {
            "candidates": [
                {
                    "content": {"role": "model", "parts": parts},
                    "finishReason": finish_reason,
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 10,
                "candidatesTokenCount": 5,
                "thoughtsTokenCount": 2,
            },
        }

    def _text(self, text):
        return self._response([{"text": text}])

    def _http(self, data, status=200):
        return Mock(ok=status < 400, status_code=status, json=Mock(return_value=data))

    def _run(self, responses, **kwargs):
        with patch("requests.post") as post:
            post.side_effect = [self._http(data) for data in responses]
            result = self.connection._run(**kwargs)
        return result, post

    def test_basic_call(self):
        response = self._text("The answer is 3.")
        response["usageMetadata"]["toolUsePromptTokenCount"] = 3
        result, post = self._run(
            [response],
            prompt="How much is 2+1",
            system_prompt="Answer briefly.",
        )
        self.assertEqual(result[0], "The answer is 3.")
        # Thinking counts as output
        self.assertEqual(result[1:], (13, 7, 1))
        self.assertEqual(post.call_args.args, (URL,))
        self.assertIs(post.call_args.kwargs.get("allow_redirects"), False)
        self.assertEqual(
            post.call_args.kwargs["headers"], {"x-goog-api-key": "test-key"}
        )
        body = post.call_args.kwargs["json"]
        self.assertEqual(
            body["contents"], [{"role": "user", "parts": [{"text": "How much is 2+1"}]}]
        )
        self.assertEqual(
            body["systemInstruction"], {"parts": [{"text": "Answer briefly."}]}
        )
        self.assertEqual(body["generationConfig"], {"temperature": 0.8})
        self.assertNotIn("tools", body)

    def test_connection_options(self):
        self.connection.write(
            {
                "url": "https://proxy.example.com/",
                "model": "models/gemini-3-test",
                "temperature": 1.0,
                "google_max_tokens": 4000,
                "google_thinking_level": "low",
            }
        )
        _result, post = self._run([self._text("OK")], prompt="Hi")
        self.assertEqual(
            post.call_args.args,
            ("https://proxy.example.com/v1beta/models/gemini-3-test:generateContent",),
        )
        self.assertEqual(
            post.call_args.kwargs["json"]["generationConfig"],
            {
                "temperature": 1.0,
                "maxOutputTokens": 4000,
                "thinkingConfig": {"thinkingLevel": "low"},
            },
        )

    def test_tool_call(self):
        self.tool.description = False
        call = {"functionCall": {"id": "call_1", "name": "get_date", "args": {}}}
        tool_call = self._response([dict(call, thoughtSignature="c2lnbmF0dXJl"), call])
        with freeze_time("2024-01-01"):
            result, post = self._run(
                [tool_call, self._text("Today is 2024-01-01.")],
                prompt="What day is it?",
                tools=self.tool,
            )
        self.assertEqual(result[0], "Today is 2024-01-01.")
        self.assertEqual(result[3], 2)
        self.assertEqual(post.call_count, 2)
        body = post.call_args.kwargs["json"]
        (declaration,) = body["tools"][0]["functionDeclarations"]
        self.assertEqual(declaration["name"], "get_date")
        self.assertEqual(declaration["description"], "")
        self.assertIn("parametersJsonSchema", declaration)
        user, model, results = body["contents"]
        self.assertEqual(user["role"], "user")
        # The content of the model is sent back unchanged, signature included
        self.assertEqual(model, tool_call["candidates"][0]["content"])
        # Both tool results go back in a single content
        self.assertEqual(
            results,
            {
                "role": "user",
                "parts": [
                    {
                        "functionResponse": {
                            "name": "get_date",
                            "response": {"date": "2024-01-01"},
                            "id": "call_1",
                        }
                    }
                ]
                * 2,
            },
        )

    def test_file_call(self):
        attachments = self.env["ir.attachment"].create(
            [
                {"name": "test.png", "datas": PNG, "mimetype": "image/png"},
                {"name": "test.pdf", "datas": PNG, "mimetype": "application/pdf"},
                {
                    "name": "test.txt",
                    "datas": "VGhpcyBpcyBhIHRlc3QgZmlsZS4=",
                    "mimetype": "text/plain",
                },
            ]
        )
        result, post = self._run(
            [self._text("Three files.")],
            prompt="What is in these files?",
            attachments=attachments,
        )
        self.assertEqual(result[0], "Three files.")
        (content,) = post.call_args.kwargs["json"]["contents"]
        image, pdf, text, prompt = content["parts"]
        self.assertEqual(image["inlineData"]["mimeType"], "image/png")
        self.assertTrue(
            base64.b64decode(image["inlineData"]["data"]).startswith(b"\x89PNG")
        )
        self.assertEqual(pdf["inlineData"]["mimeType"], "application/pdf")
        self.assertEqual(text, {"text": "This is a test file."})
        self.assertEqual(prompt, {"text": "What is in these files?"})

    def test_thoughts_not_in_answer(self):
        result, _post = self._run(
            [self._response([{"text": "Thinking", "thought": True}, {"text": "4"}])],
            prompt="How much is 2+2",
        )
        self.assertEqual(result[0], "4")

    def test_blocked(self):
        with self.assertRaisesRegex(UserError, "SAFETY"):
            self._run([{"promptFeedback": {"blockReason": "SAFETY"}}], prompt="Hi")

    def test_unusable_answer(self):
        for parts, reason, message in (
            ([], "STOP", "did not answer"),
            ([{"text": "Thinking", "thought": True}], "STOP", "did not answer"),
            ([{"text": "Partial"}], "MALFORMED_FUNCTION_CALL", "MALFORMED"),
            ([{"text": "Partial"}], "MAX_TOKENS", "token limit"),
        ):
            with (
                self.subTest(parts=parts, reason=reason),
                self.assertRaisesRegex(UserError, message),
            ):
                self._run([self._response(parts, reason)], prompt="Hi")

    def test_api_error(self):
        for status in (400, 302):
            with self.subTest(status=status), patch("requests.post") as post:
                error = {"error": {"message": "private detail"}}
                post.return_value = self._http(error, status=status)
                with self.assertRaisesRegex(UserError, f"HTTP {status}") as caught:
                    self.connection._run(prompt="Hi")
                self.assertNotIn("private detail", str(caught.exception))

    def test_missing_api_key(self):
        self.connection.google_api_key = False
        with self.assertRaisesRegex(UserError, "API key"):
            self.connection._run(prompt="Hi")
