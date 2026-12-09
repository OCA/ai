# Copyright 2026 Quartile (https://www.quartile.co)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import io
import zipfile
from datetime import date
from unittest.mock import patch

import openpyxl
from reportlab.pdfgen import canvas

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, new_test_user

DOCX_BODY = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">
<w:body>
<w:p><w:r><w:t>Specification</w:t></w:r><w:r><mc:AlternateContent>
<mc:Choice Requires="wps"><w:drawing><w:txbxContent>
<w:p><w:r><w:t>Delivery 2027-01-20</w:t></w:r></w:p></w:txbxContent></w:drawing></mc:Choice>
<mc:Fallback><w:pict><w:txbxContent>
<w:p><w:r><w:t>Delivery 2027-01-20</w:t></w:r></w:p></w:txbxContent></w:pict></mc:Fallback>
</mc:AlternateContent></w:r></w:p>
<w:tbl>
<w:tr><w:tc><w:p><w:r><w:t>Item</w:t></w:r></w:p></w:tc>
<w:tc><w:p><w:r><w:t>Qty</w:t></w:r></w:p></w:tc></w:tr>
<w:tr><w:tc><w:p><w:r><w:t>Bolt M8</w:t></w:r></w:p></w:tc>
<w:tc><w:p><w:r><w:t>500</w:t></w:r></w:p></w:tc></w:tr>
<w:sdt><w:sdtContent><w:tr><w:tc><w:p><w:r><w:t>Nut M8</w:t></w:r></w:p></w:tc>
<w:tc><w:p><w:r><w:t>200</w:t></w:r></w:p></w:tc></w:tr></w:sdtContent></w:sdt>
<w:tr><w:tc><w:p><w:r><w:t>Options</w:t></w:r></w:p></w:tc>
<w:tc><w:tbl><w:tr><w:tc><w:p><w:r><w:t>Washer</w:t></w:r></w:p></w:tc>
<w:tc><w:p><w:r><w:t>1000</w:t></w:r></w:p></w:tc></w:tr></w:tbl><w:p/></w:tc></w:tr>
</w:tbl>
</w:body>
</w:document>"""


class TestAiToolReadAttachment(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(cls.env, login="ai_reader", groups="base.group_user")
        cls.partner = cls.env["res.partner"].create({"name": "Supplier"})

    @classmethod
    def _attach(cls, name, raw, mimetype=None, record=None):
        record = record or cls.partner
        vals = {
            "name": name,
            "raw": raw,
            "res_model": record._name,
            "res_id": record.id,
        }
        if mimetype:
            vals["mimetype"] = mimetype
        return cls.env["ir.attachment"].create(vals)

    def _docx(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("word/document.xml", DOCX_BODY)
        return buffer.getvalue()

    def _xlsx(self, rows):
        workbook = openpyxl.Workbook()
        workbook.active.title = "Quote"
        for row in rows:
            workbook.active.append(row)
        buffer = io.BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()

    def _pdf(self):
        buffer = io.BytesIO()
        pdf = canvas.Canvas(buffer)
        pdf.drawString(72, 720, "Quotation Q-001")
        pdf.save()
        return buffer.getvalue()

    def _tool(self, name):
        return self.env.ref(f"ai_tool_read_attachment.{name}_tool").with_user(self.user)

    def _read(self, **kwargs):
        return self._tool("read_attachment")._execute_tool(**kwargs)["files"]

    def test_read_record_files(self):
        docx = self._attach("spec.docx", self._docx())
        # An octet-stream attachment is read by its extension.
        xlsx = self._attach(
            "quote.xlsx",
            self._xlsx(
                [
                    ["Item", "Qty", "Price", "Date"],
                    ["Bolt M8", 500, 12.5, date(2026, 1, 15)],
                ]
            ),
            mimetype="application/octet-stream",
        )
        pdf = self._attach("quote.pdf", self._pdf())
        broken = self._attach("broken.xlsx", b"not a workbook")
        image = self._attach("logo.png", b"\x89PNG\r\n\x1a\n", mimetype="image/png")
        listed = self._tool("list_attachments")._execute_tool(
            model="res.partner", record_id=self.partner.id
        )["attachments"]
        self.assertEqual(
            {a["id"]: a["readable"] for a in listed},
            {
                docx.id: True,
                xlsx.id: True,
                pdf.id: True,
                broken.id: True,
                image.id: False,
            },
        )
        files = {
            f["id"]: f
            for f in self._read(model="res.partner", record_id=self.partner.id)
        }
        self.assertNotIn(image.id, files)  # unsupported files are skipped
        self.assertIn("Bolt M8 | 500", files[docx.id]["content"])
        # A table nested in a cell is read once, inside that cell.
        self.assertIn("Options | Washer | 1000", files[docx.id]["content"])
        self.assertEqual(files[docx.id]["content"].count("Washer"), 1)
        # A text box is read once, after its paragraph; a row in a content control too.
        self.assertIn("Specification\nDelivery 2027-01-20\n", files[docx.id]["content"])
        self.assertEqual(files[docx.id]["content"].count("Delivery"), 1)
        self.assertIn("Nut M8 | 200", files[docx.id]["content"])
        self.assertIn(
            "[Sheet: Quote]\nItem | Qty | Price | Date\nBolt M8 | 500 | 12.5 | 2026-01-15",
            files[xlsx.id]["content"],
        )
        self.assertRegex(files[pdf.id]["content"], r"^\[Page 1\]\n\s*Quotation Q-001")
        # A damaged file reports its error without failing the others.
        self.assertTrue(files[broken.id]["error"])
        self.assertIsNone(files[xlsx.id]["error"])

    def test_shared_budget(self):
        # A short file is read whole and the long one gets the rest of the budget.
        short = self._attach("short.xlsx", self._xlsx([["Total", 1000]]))
        long = self._attach("long.xlsx", self._xlsx([["row", n] for n in range(50)]))
        params = self.env["ir.config_parameter"]
        params.set_param("ai_tool_read_attachment.max_chars", "100")
        files = {
            f["id"]: f
            for f in self._read(model="res.partner", record_id=self.partner.id)
        }
        self.assertIsNone(files[short.id]["next_offset"])
        first = files[long.id]
        self.assertEqual(len(first["content"]), 100 - files[short.id]["total_length"])
        rest = self._read(attachment_id=long.id, offset=first["next_offset"])[0]
        self.assertEqual(len(rest["content"]), 100)
        params.set_param("ai_tool_read_attachment.max_chars", False)
        full = self._read(attachment_id=long.id)[0]["content"]
        self.assertEqual(
            first["content"] + rest["content"], full[: first["next_offset"] + 100]
        )

    def test_pdf_font_artifacts(self):
        # Radicals and ligatures are mapped to the usual characters, numbers kept.
        pdf = self._attach("quote.pdf", self._pdf())
        with patch.object(
            type(self.env["ir.attachment"]),
            "_ai_pdf_page_text",
            return_value="⾒積 ofﬁce 10² ｍ２ ①",
        ):
            content = self._read(attachment_id=pdf.id)[0]["content"]
        self.assertEqual(content, "[Page 1]\n見積 office 10² ｍ２ ①")

    def test_xlsx_stale_dimension(self):
        # A sheet declaring a size smaller than its content is still read whole.
        raw = self._xlsx([["row", n] for n in range(5)])
        source = zipfile.ZipFile(io.BytesIO(raw))
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for item in source.infolist():
                data = source.read(item.filename)
                if item.filename == "xl/worksheets/sheet1.xml":
                    data = data.replace(
                        b'<dimension ref="A1:B5"/>', b'<dimension ref="A1"/>'
                    )
                archive.writestr(item, data)
        xlsx = self._attach("stale.xlsx", buffer.getvalue())
        content = self._read(attachment_id=xlsx.id)[0]["content"]
        self.assertEqual(
            content, "[Sheet: Quote]\n" + "\n".join(f"row | {n}" for n in range(5))
        )

    def test_access(self):
        cron = self.env["ir.cron"].search([], limit=1)
        hidden = self._attach("hidden.pdf", self._pdf(), record=cron)
        with self.assertRaises(AccessError):
            self._read(attachment_id=hidden.id)
        # A field's value stored as an attachment is refused, even to a system user.
        field_value = self._attach("logo.pdf", self._pdf())
        field_value.res_field = "image_1920"
        admin = new_test_user(
            self.env, login="ai_admin", groups="base.group_user,base.group_system"
        )
        with self.assertRaisesRegex(UserError, "holds the value of a field"):
            self._tool("read_attachment").with_user(admin)._execute_tool(
                attachment_id=field_value.id
            )
