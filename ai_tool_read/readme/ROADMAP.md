The tools reject domains and ordering that use hidden fields, including
relational paths and nested `any` domains. They also reject text searches on a
relational field itself (`[("partner_id", "ilike", "...")]`), because Odoo
delegates them to the related model's name search, whose searched fields cannot
be audited. Use an explicit readable path such as `partner_id.name` instead.
Ordering by a relational field is rejected for the same reason, except by its
technical id (`parent_id.id`). Search-only fields with no computation are
rejected because their search methods cannot be audited.

Remaining limits:

- **Copied values.** A value copied into another record is not linked to its
  source: the author's address in a chatter message (`mail.message.email_from`)
  is returned unless that field is flagged too.
- **Custom searchable computed fields.** A computed field with a custom search
  method must declare the fields it exposes in its compute dependencies. If it
  does not, the dependency analysis cannot know that it leaks them; flag the
  field itself as **AI Read Forbidden**.

One more limit, which leaks nothing: a requested field that is forbidden,
binary or restricted is simply missing from the records, with no reason given;
`get_fields` tells them apart.
