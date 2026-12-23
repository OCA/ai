# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from openai.types.chat import ChatCompletion

from odoo.tests.common import TransactionCase

# A one page PDF reading "2+1"
PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
    b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
    b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 60 40] "
    b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n"
    b"4 0 obj\n<< /Length 33 >>\nstream\n"
    b"BT /F1 12 Tf 10 20 Td (2+1) Tj ET\nendstream\nendobj\n"
    b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n"
    b"xref\n0 6\n"
    b"0000000000 65535 f \n"
    b"0000000009 00000 n \n"
    b"0000000058 00000 n \n"
    b"0000000115 00000 n \n"
    b"0000000239 00000 n \n"
    b"0000000322 00000 n \n"
    b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n392\n%%EOF\n"
)


class TestOpenai(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.connection = cls.env["ai.connection"].create(
            {
                "name": "Test OpenAI Connection",
                "kind": "openai",
                "url": "https://myfake.openai.url/v1",
                "model": "gpt-4o",
                "temperature": 0.7,
            }
        )
        cls.result = {
            "id": "chatcmpl-123",
            "object": "chat.completion",
            "created": 1234567890,
            "model": "gpt-4o",
            "usage": {
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "total_tokens": 15,
            },
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": "The answer is 3.",
                    },
                    "finish_reason": "stop",
                }
            ],
        }

    def test_basic_call(self):
        with patch("openai.OpenAI") as mock_client:
            mock_client.return_value.chat.completions.create.return_value = (
                ChatCompletion.model_validate(self.result)
            )
            result = self.connection._run(prompt="How much is 2+1")
            self.assertEqual(result[0], "The answer is 3.")
            mock_client.assert_called_once()

    def test_text_file_call(self):
        attachment = self.env["ir.attachment"].create(
            {
                "name": "test.txt",
                "datas": "VGhpcyBpcyBhIHRlc3QgZmlsZS4=",
                "mimetype": "text/plain",
            }
        )
        with patch("openai.OpenAI") as mock_client:
            mock_client.return_value.chat.completions.create.return_value = (
                ChatCompletion.model_validate(self.result)
            )
            result = self.connection._run(
                prompt="How much is 2+1", attachments=attachment
            )
            self.assertEqual(result[0], "The answer is 3.")
            mock_client.assert_called_once()

    def test_image_file_call(self):
        attachment = self.env["ir.attachment"].create(
            {
                "name": "test.png",
                "datas": "iVBORw0KGgoAAAANSUhEUgAAAAUA\n"
                "AAAAFCAIAAAACDbGyAAAAEklEQVR42mP8z/C/HwAE"
                "/wH+o1kAAAAASUVORK5CYII=",
                "mimetype": "image/png",
            }
        )
        with patch("openai.OpenAI") as mock_client:
            mock_client.return_value.chat.completions.create.return_value = (
                ChatCompletion.model_validate(self.result)
            )
            result = self.connection._run(
                prompt="How much is 2+1", attachments=attachment
            )
            self.assertEqual(result[0], "The answer is 3.")
            mock_client.assert_called_once()

    def test_pdf_file_call(self):
        attachment = self.env["ir.attachment"].create(
            {
                "name": "test.pdf",
                "raw": PDF,
                "mimetype": "application/pdf",
            }
        )
        with patch("openai.OpenAI") as mock_client:
            mock_client.return_value.chat.completions.create.return_value = (
                ChatCompletion.model_validate(self.result)
            )
            result = self.connection._run(
                prompt="How much is 2+1", attachments=attachment
            )
            self.assertEqual(result[0], "The answer is 3.")
            mock_client.assert_called_once()
            create = mock_client.return_value.chat.completions.create
            content = create.call_args.kwargs["messages"][-1]["content"]
            self.assertEqual(
                content[-1]["file"]["file_data"],
                f"data:application/pdf;base64,{attachment.datas.decode()}",
            )
