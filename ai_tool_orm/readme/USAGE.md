## Tools set up for a need

Go to `AI > AI Tools on Records` and create one:

- **Name**: what the AI calls it by (letters, numbers, `-` and `_`).
- **Description**: what it is for. The AI reads it to choose, so say it.
- **Operation** and **Model**.
- **Fields**: the only fields it can filter by, return or write. A tool that
  creates records must list the fields they need.
- **Base Domain**: every record the tool reaches must match it, whatever the AI
  asks. It also limits what can be read, changed or deleted by id. For example
  `[('is_company', '=', True)]` for a tool that finds companies.
- **Limit**: the most records a call returns.

### Adding up

The operation **Add up** gives numbers, never records: how many there are and the
totals of what they hold, for each group.

- **Fields to Group and Filter by**: what the AI can group by (dates by day, week,
  month, quarter or year) and filter on.
- **Fields to Add Up**: the numbers it can calculate. They must be stored numeric
  fields.
- **Functions**: `sum`, `avg`, `min` and `max`, all by default.
- **Smallest Group**: a group of fewer records is not shown, so that a total cannot
  give away a single record. The answer says how many groups were left out.

Amounts in different currencies are added up as plain numbers: group by currency
too, or do not offer fields in more than one.

Then add the tool to an MCP server (`ai_oca_mcp`) or to any consumer of `ai_tool`.
The base domain is not applied to what is created. Mark the tools that create,
change or delete as tools that need approval in `ai_oca_mcp`.

## Generic tools

They work on any model: the AI says which one. Offer them only to an AI that you
trust, and mark `create_records`, `update_records`, `archive_records` and
`delete_records` as tools that need approval in `ai_oca_mcp`.

## Restrictions

Go to `AI > AI Tool Restrictions` (Developer mode). Each line hides a model or a
field (**Hidden**) or lets it be read only (**Read only**), for all the tools. The
ones that come with the module can be removed.

## Describing models for the AI

In `Settings > Technical > Models` (Developer mode), the **AI** tab of a model has
its aliases, which `list_models` searches, and instructions that `describe_model`
gives. The form of a field has an **AI Description**.
