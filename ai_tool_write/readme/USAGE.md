An agent typically reads first with the `ai_tool_read` tools, then writes:

1. Call `get_fields` on the model to learn its fields and their types.
2. Call `create_record` with `model` and `values`, or `write_record` with
   `model`, `ids` and `values`:

   ```json
   {
     "model": "project.task",
     "ids": [42],
     "values": {
       "stage_id": 5,
       "date_deadline": "2026-12-24",
       "tag_ids": {"add": [3], "remove": [7]}
     }
   }
   ```

   Both return the records with the fields written, as stored. A refused field is
   named in the error, and nothing is written.
3. Call `unlink_record` with `model` and `ids` to delete records.

Datetimes are given in UTC, as `"YYYY-MM-DD HH:MM:SS"`.
