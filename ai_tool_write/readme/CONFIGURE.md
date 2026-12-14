As the administrator:

1. Open the model in *Settings > Technical > Database Structure > Models* and tick
   **AI Write Allowed**. The filter of the same name lists the models already open.
2. Tick **AI Write Forbidden** on the fields of that model the agent must not set,
   in the *Fields* tab or in *Settings > Technical > Database Structure > Fields*.
   A field that writes through to a forbidden one, such as a related field, is
   refused too, and so is one that writes through to a model not open to AI
   writes: open that model as well to let the agent set it.
3. Add the tools the agent needs to the MCP server (`ai_oca_mcp`). Leave out
   **unlink_record** when the agent must not delete records.

Connect the agent as a user holding only the rights it needs: the tools can do
anything that user can do on the open models.
