- Onchange methods do not run: the agent must give every value the form would
  have filled in.
- The readonly conditions of form views (`attrs`) are not evaluated, so a field
  locked only in the form can be written.
- A tool listing the writable fields of a model would spare the agent a refused
  call.
- Business actions (confirming an order, posting an invoice) need their own tools,
  limited to an allowlist of methods.
