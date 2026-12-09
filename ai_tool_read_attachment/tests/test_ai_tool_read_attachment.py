# Copyright 2026 Quartile (https://www.quartile.co)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import io
import tracemalloc
import zipfile
from datetime import date
from unittest.mock import Mock, patch

import openpyxl
from openpyxl.utils import get_column_letter
from reportlab.pdfgen import canvas

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, new_test_user

CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
SHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
SHEET_CT = "application/vnd.openxmlformats-officedocument.spreadsheetml"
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

    def _docx(self, main_part="word/document.xml"):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(main_part, DOCX_BODY)
            if main_part != "word/document.xml":
                archive.writestr(
                    "_rels/.rels",
                    f'<Relationships xmlns="{PKG_REL_NS}"><Relationship Id="rId1" '
                    f'Type="{REL_NS}/officeDocument" Target="{main_part}"/>'
                    "</Relationships>",
                )
        return buffer.getvalue()

    def _xlsx(self, rows):
        workbook = openpyxl.Workbook()
        workbook.active.title = "Quote"
        for row in rows:
            workbook.active.append(row)
        buffer = io.BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()

    def _xlsx_repeated(self, text, count, columns=1):
        """Build an .xlsx of ``count`` rows of ``columns`` cells that all show one
        shared ``text``."""
        letters = [get_column_letter(n) for n in range(1, columns + 1)]
        rows = "".join(
            f'<row r="{n}">'
            + "".join(f'<c r="{c}{n}" t="s"><v>0</v></c>' for c in letters)
            + "</row>"
            for n in range(1, count + 1)
        )
        parts = {
            "[Content_Types].xml": f'<Types xmlns="{CT_NS}">'
            '<Default Extension="rels" ContentType="application/'
            'vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{SHEET_CT}'
            '.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" '
            f'ContentType="{SHEET_CT}.worksheet+xml"/>'
            '<Override PartName="/xl/sharedStrings.xml" '
            f'ContentType="{SHEET_CT}.sharedStrings+xml"/></Types>',
            "_rels/.rels": f'<Relationships xmlns="{PKG_REL_NS}"><Relationship '
            f'Id="rId1" Type="{REL_NS}/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
            "xl/workbook.xml": f'<workbook xmlns="{SHEET_NS}" xmlns:r="{REL_NS}">'
            '<sheets><sheet name="Quote" sheetId="1" r:id="rId1"/></sheets>'
            "</workbook>",
            "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{PKG_REL_NS}">'
            f'<Relationship Id="rId1" Type="{REL_NS}/worksheet" '
            'Target="worksheets/sheet1.xml"/><Relationship Id="rId2" '
            f'Type="{REL_NS}/sharedStrings" Target="sharedStrings.xml"/>'
            "</Relationships>",
            "xl/sharedStrings.xml": f'<sst xmlns="{SHEET_NS}" count="{count}" '
            f'uniqueCount="1"><si><t>{text}</t></si></sst>',
            "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{SHEET_NS}">'
            f"<sheetData>{rows}</sheetData></worksheet>",
        }
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in parts.items():
                archive.writestr(name, data)
        return buffer.getvalue()

    def _pdf(self, image_page=False, rotated=False):
        buffer = io.BytesIO()
        pdf = canvas.Canvas(buffer)
        pdf.drawString(72, 720, "Quotation Q-001")
        if rotated:
            pdf.saveState()
            pdf.translate(500, 300)
            pdf.rotate(90)
            pdf.drawString(0, 0, "Side label")
            pdf.restoreState()
            pdf.showPage()
            pdf.saveState()
            pdf.translate(300, 100)
            pdf.rotate(90)
            pdf.drawString(0, 0, "Landscape drawing")
            pdf.restoreState()
        if image_page:
            pdf.showPage()
            pdf.rect(72, 600, 200, 100, fill=1)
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
        # Read by its id, an unsupported file says why.
        error = self._read(attachment_id=image.id)[0]["error"]
        self.assertIn("Only PDF, Word (.docx) and Excel (.xlsx)", error)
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

    def test_pdf_layout(self):
        # Column padding shrinks to two spaces, a line's indent is kept, rotated
        # text is read, and a page without text says so.
        page = Mock()
        page.extract_text.return_value = "\n 1     Test       2   \n      serial\n"
        self.assertEqual(
            self.env["ir.attachment"]._ai_pdf_page_text(page),
            " 1  Test  2\n      serial",
        )
        pdf = self._attach("scan.pdf", self._pdf(image_page=True, rotated=True))
        content = self._read(attachment_id=pdf.id)[0]["content"]
        self.assertTrue(
            content.endswith("[Page 3]\n(no text found; it may be a scanned image)")
        )
        self.assertIn("Quotation Q-001", content)
        self.assertIn("Side label", content)
        self.assertRegex(content, r"\[Page 2\]\n\s*Landscape drawing")

    def test_file_size_limit(self):
        # An oversized file is refused before it is parsed.
        self.env["ir.config_parameter"].set_param(
            "ai_tool_read_attachment.max_file_size_mb", "1"
        )
        big = self._attach("big.xlsx", b"x" * (1024 * 1024 + 1))
        error = self._read(attachment_id=big.id)[0]["error"]
        self.assertIn("too large", error)
        # A small .docx that unpacks past the limit is refused too.
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", DOCX_BODY + " " * 1024 * 1024)
        bomb = self._attach("bomb.docx", buffer.getvalue())
        self.assertLess(bomb.file_size, 1024 * 1024)
        error = self._read(attachment_id=bomb.id)[0]["error"]
        self.assertIn("unpacks to", error)
        # So is an .xlsx whose cells all repeat one shared string past the limit.
        repeated = self._attach("repeated.xlsx", self._xlsx_repeated("x" * 2000, 1000))
        error = self._read(attachment_id=repeated.id)[0]["error"]
        self.assertIn("runs past the limit", error)
        # One row repeating a 100 KB string 300 times stops near the limit, without
        # first building the 30 MB row.
        wide = self._attach("wide.xlsx", self._xlsx_repeated("x" * 100000, 1, 300))
        tracemalloc.start()
        try:
            error = self._read(attachment_id=wide.id)[0]["error"]
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertIn("runs past the limit", error)
        self.assertLess(peak, 10 * 1024 * 1024)

    def test_docx_main_part(self):
        # The main part is found through _rels/.rels, whatever its name.
        docx = self._attach("web.docx", self._docx("word/document2.xml"))
        self.assertIn("Bolt M8 | 500", self._read(attachment_id=docx.id)[0]["content"])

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
        # A file on a record the user cannot read (crons are admin-only) is refused.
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
