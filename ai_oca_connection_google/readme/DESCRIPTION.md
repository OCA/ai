This module allows to use the [Gemini API](https://ai.google.dev/gemini-api/docs)
of Google directly as AI Connection, through its REST API.

Compared with an OpenAI compatible proxy, the native API reads PDF documents and
other files directly and keeps the thought signatures of the model between tool
calls.

The official `google-genai` library is not used: it requires a newer version of
`cryptography` than the one Odoo 18 pins for Python before 3.12. The module only
needs `requests`, which Odoo already depends on.
