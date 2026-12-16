Adds `ai_tool` tools to let an AI agent read the text of the PDF, Word and
Excel files attached to records, such as the quotations and specifications on
a purchase order, including files received by email in the chatter.

Two tools are provided:

- **list_attachments**: lists the files attached to a record, and whether
  their text can be read.
- **read_attachment**: returns the text of one attachment, or of every
  readable attachment of a record at once.

The text is extracted when the tool is called, so files attached before the
module was installed are read as well:

- PDF: the text of each page. A page without text, as in a scanned PDF, is
  marked as such: reading it would need OCR.
- Word (.docx): the paragraphs, and the tables one row per line.
- Excel (.xlsx): each sheet one row per line, numbers and dates included.

The tools run with the calling user's own access rights (no `sudo`): an
attachment can only be read by a user who can read the record it is attached
to. Attachments that hold the value of a binary field (an image or a file
stored on a field) are never read, as `ai_tool_read` never returns binary
fields.
