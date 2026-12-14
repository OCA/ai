# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

{
    "name": "Ai Oca Mcp",
    "summary": """MCP Interface for Odoo""",
    "version": "19.0.1.1.0",
    "license": "AGPL-3",
    "author": "Dixmit,Odoo Community Association (OCA)",
    "website": "https://github.com/OCA/ai",
    "depends": [
        "ai_tool",
        "web",
    ],
    "data": [
        "views/menu.xml",
        "security/ir.model.access.csv",
        "security/mcp_server_security.xml",
        "security/mcp_server_key_security.xml",
        "security/mcp_oauth_client_security.xml",
        "security/mcp_oauth_token_security.xml",
        "views/mcp_server_key_views.xml",
        "views/mcp_oauth_client_views.xml",
        "views/mcp_oauth_token_views.xml",
        "templates/mcp_oauth_template.xml",
        "views/res_config_settings_views.xml",
        "wizards/mcp_server_key_add_views.xml",
        "views/mcp_server_log_views.xml",
        "views/mcp_server_views.xml",
        "views/res_users_views.xml",
    ],
}
