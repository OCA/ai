# Copyright 2026 Quartile (https://www.quartile.co)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

{
    "name": "AI Tool - Read Attachment",
    "summary": "ai_tool tools to list a record's attachments and read their text",
    "version": "16.0.1.0.0",
    "website": "https://github.com/OCA/ai",
    "license": "AGPL-3",
    "author": "Quartile,Odoo Community Association (OCA)",
    "maintainers": ["AungKoKoLin1997"],
    "depends": [
        "ai_tool_read",
    ],
    "external_dependencies": {
        "python": ["openpyxl", "pypdf>=4.0"],
    },
    "data": [
        "data/ai_tools.xml",
        "data/ir_config_parameter.xml",
    ],
}
