# Copyright 2026 ffriedolin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
from unittest.mock import Mock, patch

import requests
from freezegun import freeze_time

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, new_test_user

PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAAAUA\n"
    "AAAAFCAIAAAACDbGyAAAAEklEQVR42mP8z/C/HwAE"
    "/wH+o1kAAAAASUVORK5CYII="
)
URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "gemini-helium:generateContent"
)


class TestGoogle(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.connection = cls.env["ai.connection"].create(
            {
                "name": "Test Google Connection",
                "kind": "google",
                "model": "gemini-helium",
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
        self.assertNotIn("generationConfig", body)
        self.assertNotIn("tools", body)

    def test_connection_options(self):
        self.connection.write(
            {
                "url": "https://proxy.example.com/",
                "model": "models/gemini-3-test",
                "google_max_tokens": 4000,
                "google_thinking_level": "xhigh",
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
                "maxOutputTokens": 4000,
                "thinkingConfig": {"thinkingLevel": "xhigh"},
            },
        )

    def test_internal_user(self):
        user = new_test_user(self.env, "test-ai-google")
        self.connection = self.connection.with_user(user)
        # The values read by the administrator would hide an access error
        self.env.invalidate_all()
        result, post = self._run([self._text("OK")], prompt="Hi")
        self.assertEqual(result[0], "OK")
        self.assertEqual(post.call_args.args, (URL,))
        self.assertEqual(
            post.call_args.kwargs["headers"], {"x-goog-api-key": "test-key"}
        )

    def test_tool_arguments(self):
        call = {"name": "post_message", "args": {"message": "Hello from the model"}}
        partner = self.env["res.partner"].create({"name": "Test"})
        self._run(
            [self._response([{"functionCall": call}]), self._text("Done.")],
            prompt="Say hello",
            tools=self.env.ref("ai_tool.post_message"),
            record=partner,
        )
        self.assertIn("Hello from the model", partner.message_ids[0].body)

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

    def test_connection_error(self):
        error = requests.exceptions.ConnectionError()
        with patch("requests.post", side_effect=error):
            with self.assertRaisesRegex(UserError, "Could not connect"):
                self.connection._run(prompt="Hi")

    def test_malformed_settings(self):
        # Not mocked: requests refuses these values before it connects
        for values in (
            {"url": "https://"},
            {"google_api_key": "test\nkey"},
        ):
            with self.subTest(values=values):
                connection = self.connection.copy(values)
                with self.assertRaisesRegex(UserError, "Check the URL") as caught:
                    connection._run(prompt="Hi")
                self.assertNotIn("test", str(caught.exception))

    def test_foreign_history(self):
        messages = [
            {"role": "user", "content": "How much is 1+1"},
            {"role": "assistant", "content": "2"},
            {"role": "user", "content": ""},
            {"role": "assistant", "content": None},
            {"role": "tool", "name": "get_date", "content": "{}"},
        ]
        _result, post = self._run([self._text("OK")], messages=messages)
        self.assertEqual(
            post.call_args.kwargs["json"]["contents"],
            [
                {"role": "user", "parts": [{"text": "How much is 1+1"}]},
                {"role": "model", "parts": [{"text": "2"}]},
                {
                    "role": "user",
                    "parts": [
                        {"functionResponse": {"name": "get_date", "response": {}}}
                    ],
                },
            ],
        )

    def test_empty_message_before_tool_result(self):
        messages = [
            {"role": "user", "content": ""},
            {"role": "tool", "name": "get_date", "content": "{}"},
        ]
        _result, post = self._run([self._text("OK")], messages=messages)
        self.assertEqual(len(post.call_args.kwargs["json"]["contents"]), 1)

    def test_unreadable_answer(self):
        with patch("requests.post") as post:
            post.return_value = Mock(status_code=200, json=Mock(side_effect=ValueError))
            with self.assertRaisesRegex(UserError, "unreadable"):
                self.connection._run(prompt="Hi")

    def test_missing_api_key(self):
        self.connection.google_api_key = False
        with self.assertRaisesRegex(UserError, "API key"):
            self.connection._run(prompt="Hi")
