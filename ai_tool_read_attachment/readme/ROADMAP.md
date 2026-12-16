- Scanned PDFs and images are not read: they would need OCR.
- Legacy formats (.doc, .xls) are not supported.
- Each call extracts the whole file again before returning a part of it, so
  paging through a long file parses it once per call.
- The size a PDF's compressed content expands to is not checked before it is
  parsed; Odoo's worker memory and time limits apply.
- Only the body of a Word document is read, with its tables and text boxes:
  headers, footers, footnotes and comments are not.
- Which attachments the AI can read follows the MCP user's access rights;
  individual attachments (for example confidential drawings) cannot be
  excluded.
