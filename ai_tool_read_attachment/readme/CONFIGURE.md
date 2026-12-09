The number of characters `read_attachment` returns per call, shared among the
files it reads, is set by the system parameter
`ai_tool_read_attachment.max_chars` (*Settings > Technical > System
Parameters*), 20000 by default. The text is returned into the AI's context:
keep the limit within what your MCP client accepts for one tool result, and
lower it for Japanese text, which takes about three times as many tokens per
character as English.

Files larger than the system parameter
`ai_tool_read_attachment.max_file_size_mb`, 20 by default, are not read:
`read_attachment` reports them in `error` instead of tying up the server. For
Word and Excel files, which are zip archives, the limit also applies to the
size they unpack to, and for Excel files to the text read from them, as many
cells can repeat one stored text.
