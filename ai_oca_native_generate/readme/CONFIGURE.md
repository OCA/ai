To configure this module, you need to:

1. Install the connection module of your AI provider, like *ai_connection_openai*.
2. Create an AI connection with the URL, the model and the credentials.
3. Go to *Settings > General Settings > Integrations* and select the connection in
   *AI Text Generation*.

While this module is installed, the HTML editor never uses the Odoo IAP service. If no
connection is selected, or if it is archived or deleted, an error is shown and no data
is sent.
