The number of characters `read_attachment` returns per call, shared among the
files it reads, is set by the system parameter
`ai_tool_read_attachment.max_chars` (*Settings > Technical > System
Parameters*), 20000 by default. The text is returned into the AI's context:
keep the limit within what your MCP client accepts for one tool result, and
lower it for Japanese text, which takes about three times as many tokens per
character as English.
