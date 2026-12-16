# Copyright 2026 Quartile (https://www.quartile.co)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import io
import os
import re
import unicodedata
import zipfile
from datetime import date, datetime, time

import openpyxl
import pypdf
from lxml import etree

from odoo import _, models
from odoo.exceptions import UserError

from odoo.addons.ai_tool.tools import aitool

DEFAULT_MAX_CHARS = 20000
DEFAULT_MAX_FILE_SIZE_MB = 20
# Keyed by mimetype and by file extension: mail clients often send attachments
# as application/octet-stream.
FILE_FORMATS = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.ms-excel.sheet.macroenabled.12": "xlsx",
    ".pdf": "pdf",
    ".docx": "docx",
    ".xlsx": "xlsx",
    ".xlsm": "xlsx",
}
# PDF fonts often encode a kanji as its Kangxi radical (⾒ for 見) and "fi" as a
# ligature (ﬁ), which a search for the usual characters does not find. Full NFKC
# would also turn 10² into 102.
PDF_ARTIFACTS = re.compile("[\u2f00-\u2fdf\ufb00-\ufb06]")
# Layout mode pads columns with spaces; two keep them apart at a fraction of the
# cost. A line's indent is kept: it places a wrapped cell under its column.
PDF_COLUMN_GAP = re.compile(r"(?<=\S) {3,}(?=\S)")
W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
PACKAGE_REL = (
    "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
)
# Word writes text boxes twice, the second copy under mc:Fallback for older readers.
MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
FILE_SCHEMA = {
    "type": "object",
    "properties": {
        "id": {"type": "integer"},
        "name": {"type": "string"},
        "mimetype": {"type": "string"},
        "content": {"type": "string"},
        "total_length": {"type": "integer"},
        "next_offset": {"type": ["integer", "null"]},
        "error": {"type": ["string", "null"]},
    },
}


class IrAttachment(models.Model):
    _inherit = "ir.attachment"

    def _ai_file_format(self):
        """Return the format key of FILE_FORMATS for the attachment, or None."""
        self.ensure_one()
        if self.type != "binary":
            return None
        return FILE_FORMATS.get((self.mimetype or "").lower()) or FILE_FORMATS.get(
            os.path.splitext(self.name or "")[1].lower()
        )

    def _ai_int_param(self, key, default):
        """Return the positive integer system parameter ``key``, else ``default``."""
        # The MCP user is rarely allowed to read system parameters.
        value = self.env["ir.config_parameter"].sudo().get_param(key)
        try:
            value = int(value)
        except (TypeError, ValueError):
            return default
        return value if value > 0 else default

    def _ai_max_size_mb(self):
        return self._ai_int_param(
            "ai_tool_read_attachment.max_file_size_mb", DEFAULT_MAX_FILE_SIZE_MB
        )

    def _ai_pdf_page_text(self, page):
        # The layout mode keeps a table row on one line, where the plain mode
        # puts each cell, and even each word of Japanese text, on its own line.
        # Rotated text, as on a landscape drawing, would be dropped otherwise.
        text = page.extract_text(
            extraction_mode="layout", layout_mode_strip_rotated=False
        )
        lines = (PDF_COLUMN_GAP.sub("  ", line.rstrip()) for line in text.splitlines())
        return "\n".join(lines).strip("\n")

    def _ai_pdf_text(self, raw):
        # pypdf, not Odoo's PyPDF2: PyPDF2 1.x extracts no Japanese text at all.
        reader = pypdf.PdfReader(io.BytesIO(raw))
        if reader.is_encrypted:
            # Most encrypted PDFs only restrict printing or editing.
            reader.decrypt("")
        pages = []
        for number, page in enumerate(reader.pages, 1):
            text = self._ai_pdf_page_text(page)
            if not text.strip():
                text = "(no text found; it may be a scanned image)"
            pages.append(f"[Page {number}]\n{text}")
        return PDF_ARTIFACTS.sub(
            lambda match: unicodedata.normalize("NFKC", match.group()),
            "\n\n".join(pages),
        )

    def _ai_docx_inline(self, element, parts, text_boxes):
        """Collect the text of a paragraph into ``parts``, and its text boxes
        into ``text_boxes``."""
        for node in element:
            if node.tag == MC_FALLBACK:
                continue
            if node.tag == W_NS + "txbxContent":
                text_boxes.append(node)
            elif node.tag == W_NS + "t":
                parts.append(node.text or "")
            elif node.tag == W_NS + "tab":
                parts.append("\t")
            elif node.tag in (W_NS + "br", W_NS + "cr"):
                parts.append("\n")
            else:
                self._ai_docx_inline(node, parts, text_boxes)

    def _ai_docx_find(self, parent, tag):
        """Yield the ``tag`` elements under ``parent``, through content controls
        and custom XML, without looking inside a match."""
        for child in parent:
            if child.tag == tag:
                yield child
            else:
                yield from self._ai_docx_find(child, tag)

    def _ai_docx_block_lines(self, parent):
        lines = []
        for block in parent:
            if block.tag == W_NS + "p":
                parts, text_boxes = [], []
                self._ai_docx_inline(block, parts, text_boxes)
                lines.append("".join(parts))
                for text_box in text_boxes:
                    lines += self._ai_docx_block_lines(text_box)
            elif block.tag == W_NS + "tbl":
                for row in self._ai_docx_find(block, W_NS + "tr"):
                    cells = [
                        " ".join(self._ai_docx_block_lines(cell)).strip()
                        for cell in self._ai_docx_find(row, W_NS + "tc")
                    ]
                    lines.append(" | ".join(cells))
            elif block.tag != MC_FALLBACK:
                # Content controls and similar wrappers hold paragraphs too.
                lines += self._ai_docx_block_lines(block)
        return lines

    def _ai_docx_main_part(self, archive):
        """Return the path of the document's main part, as _rels/.rels names it."""
        if "_rels/.rels" in archive.namelist():
            rels = etree.fromstring(archive.read("_rels/.rels"))
            for rel in rels.iter(PACKAGE_REL):
                if rel.get("Type", "").endswith("/officeDocument") and rel.get(
                    "Target"
                ):
                    return rel.get("Target").lstrip("/")
        return "word/document.xml"

    def _ai_docx_text(self, raw):
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            main_part = self._ai_docx_main_part(archive)
            root = etree.fromstring(archive.read(main_part))
        return "\n".join(self._ai_docx_block_lines(root.find(W_NS + "body")))

    def _ai_cell_text(self, value):
        if value is None:
            return ""
        if isinstance(value, datetime) and value.time() == time(0):
            return value.date().isoformat()
        if isinstance(value, (date, time)):
            return value.isoformat()
        if isinstance(value, float):
            # Excel shows 15 significant digits: 0.1 + 0.2 reads 0.3, not 0.30000000000000004.
            return f"{value:.15g}"
        return str(value).replace("\n", " ")

    def _ai_sheet_lines(self, title, rows, charge):
        """Yield one sheet as a header and one line per non-empty row, calling
        ``charge`` with the length of each piece of text before keeping it."""
        header = f"[Sheet: {title}]"
        charge(len(header))
        yield header
        for row in rows:
            cells = []
            for value in row:
                text = self._ai_cell_text(value)
                charge(len(text) + 3)
                cells.append(text)
            while cells and not cells[-1]:
                cells.pop()
            if cells:
                yield " | ".join(cells)

    def _ai_xlsx_text(self, raw):
        # data_only reads the values cached at the last save, not the formulas.
        workbook = openpyxl.load_workbook(
            io.BytesIO(raw), read_only=True, data_only=True
        )
        # Every cell can point to one shared string, so the text can grow far past
        # the unpacked size of the file: stop at the same limit, cell by cell, as
        # one row can repeat the string thousands of times.
        max_size_mb = self._ai_max_size_mb()
        size = 0

        def charge(length):
            nonlocal size
            size += length
            if size > max_size_mb * 1024 * 1024:
                raise UserError(
                    _("The file's text runs past the limit of %s MB.", max_size_mb)
                )

        lines = []
        try:
            for sheet in workbook.worksheets:
                # read_only stops at the size the sheet declares, which some
                # writers (Apache POI streaming) leave at A1.
                sheet.reset_dimensions()
                if lines:
                    lines.append("")
                rows = sheet.iter_rows(values_only=True)
                lines += self._ai_sheet_lines(sheet.title, rows, charge)
            return "\n".join(lines)
        finally:
            workbook.close()

    def _ai_check_unpacked_size(self, raw, max_size_mb):
        """Refuse a zip-based file (.docx, .xlsx) that unpacks past the limit."""
        # zipfile never returns more than an entry's declared size, so the
        # declared total bounds what the parsers will read.
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            size = sum(info.file_size for info in archive.infolist())
        if size > max_size_mb * 1024 * 1024:
            raise UserError(
                _(
                    "The file unpacks to %(size).1f MB, over the limit of "
                    "%(limit)s MB.",
                    size=size / 1024 / 1024,
                    limit=max_size_mb,
                )
            )

    def _ai_text(self):
        """Return the attachment's text; raise UserError when it cannot be read."""
        self.ensure_one()
        file_format = self._ai_file_format()
        if not file_format:
            raise UserError(
                _(
                    "Only PDF, Word (.docx) and Excel (.xlsx) files can be read, "
                    "not %s.",
                    self.mimetype,
                )
            )
        max_size_mb = self._ai_max_size_mb()
        if self.file_size > max_size_mb * 1024 * 1024:
            raise UserError(
                _(
                    "The file is too large to read (%(size).1f MB; the limit is "
                    "%(limit)s MB).",
                    size=self.file_size / 1024 / 1024,
                    limit=max_size_mb,
                )
            )
        raw = self.raw
        try:
            if file_format in ("docx", "xlsx"):
                self._ai_check_unpacked_size(raw, max_size_mb)
            return getattr(self, f"_ai_{file_format}_text")(raw)
        except UserError:
            raise
        except Exception as error:
            # Damaged, mislabelled or password-protected files fail inside the
            # parsing libraries with errors of their own.
            raise UserError(_("The file cannot be read: %s", error)) from error

    def _ai_record_attachments(self, model, record_id):
        self.env["ir.model"]._ai_target(model)
        return self.search(
            [("res_model", "=", model), ("res_id", "=", record_id)], order="id"
        )

    def _ai_file_result(self, text, error, offset, size):
        self.ensure_one()
        end = offset + size
        return {
            "id": self.id,
            "name": self.name,
            "mimetype": self.mimetype or "",
            "content": text[offset:end],
            "total_length": len(text),
            "next_offset": end if end < len(text) else None,
            "error": error,
        }

    def _ai_read_files(self, offset):
        """Read the attachments in ``self``, sharing the character limit among
        them so that a long file does not crowd out the others."""
        texts = {}
        errors = {}
        for attachment in self:
            try:
                texts[attachment] = attachment._ai_text()
            except UserError as error:
                texts[attachment], errors[attachment] = "", str(error)
        sizes = {}
        remaining = self._ai_int_param(
            "ai_tool_read_attachment.max_chars", DEFAULT_MAX_CHARS
        )
        # Shortest first: a file under its share leaves the rest to the longer ones.
        by_length = sorted(self, key=lambda a: len(texts[a]))
        for count, attachment in enumerate(by_length):
            share = remaining // (len(by_length) - count)
            sizes[attachment] = min(max(len(texts[attachment]) - offset, 0), share)
            remaining -= sizes[attachment]
        return [
            attachment._ai_file_result(
                texts[attachment], errors.get(attachment), offset, sizes[attachment]
            )
            for attachment in self
        ]

    @aitool(
        input_schema={
            "model": {"type": "string"},
            "record_id": {"type": "integer"},
        },
        required_inputs=["model", "record_id"],
        output_schema={
            "attachments": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "name": {"type": "string"},
                        "mimetype": {"type": "string"},
                        "file_size": {"type": "integer"},
                        "create_date": {"type": "string"},
                        "readable": {"type": "boolean"},
                    },
                },
            },
        },
    )
    def _ai_list_attachments(self, model, record_id):
        """List the files attached to a record, with whether read_attachment
        supports their file type."""
        return {
            "attachments": [
                {
                    "id": attachment.id,
                    "name": attachment.name,
                    "mimetype": attachment.mimetype or "",
                    "file_size": attachment.file_size,
                    "create_date": attachment.create_date.isoformat(),
                    "readable": bool(attachment._ai_file_format()),
                }
                for attachment in self._ai_record_attachments(model, record_id)
            ]
        }

    @aitool(
        input_schema={
            "attachment_id": {"type": "integer"},
            "model": {"type": "string"},
            "record_id": {"type": "integer"},
            "offset": {"type": "integer", "minimum": 0},
        },
        output_schema={"files": {"type": "array", "items": FILE_SCHEMA}},
    )
    def _ai_read_attachment(
        self, attachment_id=None, model=None, record_id=None, offset=0
    ):
        """Return the text of one attachment (``attachment_id``, read from
        ``offset``) or of every readable attachment of a record (``model`` and
        ``record_id``)."""
        if attachment_id:
            attachments = self.browse(attachment_id).exists()
            if not attachments:
                raise UserError(_("Attachment %s does not exist.", attachment_id))
            attachments.check("read")
            if attachments.res_field:
                raise UserError(
                    _(
                        "Attachment %s holds the value of a field, not a file "
                        "attached to a record, and cannot be read.",
                        attachment_id,
                    )
                )
            offset = max(offset or 0, 0)
        elif model and record_id:
            attachments = self._ai_record_attachments(model, record_id).filtered(
                lambda a: a._ai_file_format()
            )
            offset = 0
        else:
            raise UserError(_("Give either attachment_id, or model and record_id."))
        return {"files": attachments._ai_read_files(offset)}
