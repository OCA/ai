# Copyright 2026 ffriedolin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

{
    "name": "AI Connection Anthropic",
    "summary": """Use the Anthropic Claude API as AI Connection""",
    "version": "18.0.1.0.0",
    "license": "AGPL-3",
    "author": "ffriedolin,Odoo Community Association (OCA)",
    "website": "https://github.com/OCA/ai",
    "depends": [
        "ai_connection",
    ],
    "data": [
        "views/ai_connection.xml",
    ],
    "external_dependencies": {
        "python": [
            "anthropic>=2.17.0",
        ],
    },
}
