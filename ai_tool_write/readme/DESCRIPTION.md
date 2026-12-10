Adds `ai_tool` tools to let an AI agent create, update and delete records of the
models an administrator opens to it, with the calling user's own access rights.

Three tools are provided:

- **create_record**: creates a record of a model from field values.
- **write_record**: updates records of a model, given their ids.
- **unlink_record**: deletes records of a model, given their ids.

A model is closed to the tools until **AI Write Allowed** is ticked on it. Within
an open model, a field can be closed with **AI Write Forbidden** (`ai_no_write`).
The tools also refuse to set:

- fields the agent may not read (see `ai_tool_read`), including **AI Read
  Forbidden** ones;
- fields declared readonly (`readonly`, or `states` for the record's state), and
  so computed fields without an inverse. A field made readonly only in a view
  (`attrs`), such as the product of a delivered sale order line, stays writable:
  close it with **AI Write Forbidden** if the agent must not change it;
- `state`, whose changes belong to the model's actions, such as confirming an
  order;
- fields that write, through a related path or an inverse, a field closed with
  **AI Write Forbidden** or a model not open to AI writes. An inverse is taken to
  write the fields it depends on and the records a relational one points to.
  One declaring no dependencies is refused, except on a company-dependent field,
  which writes only its own value;
- one2many fields, whose lines are created with **create_record** on their own
  model instead;
- the fields Odoo sets itself (`id`, `create_uid`, `write_date`...).

Many2one and many2many values may only link records that exist and that the user
can read. A many2many takes a list of ids to set, or `{"add": [...], "remove":
[...]}`, and never creates, updates or deletes the linked records.

The tools run with the calling user's own access rights (no `sudo`), so Odoo
ACLs, record rules and constraints still apply.
