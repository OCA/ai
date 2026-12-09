The tools are registered as `ai.tool` records. Add them to an MCP server
(`ai_oca_mcp`) to expose them to MCP clients.

A typical agent workflow on a purchase order:

1. Find the order with `search_read` (from `ai_tool_read`) on `purchase.order`.
2. Call `read_attachment` with `model` `purchase.order` and the order's
   `record_id` to read all its readable files at once, or call
   `list_attachments` first and `read_attachment` with an `attachment_id` to
   read only the files needed.

The characters returned per call are limited (see *Configuration*) and shared
among the files. When a file's `next_offset` is not null, call
`read_attachment` again with its `attachment_id` and that `offset` to read the
rest. A file that cannot be read (damaged or password-protected) has the
reason in `error`.
