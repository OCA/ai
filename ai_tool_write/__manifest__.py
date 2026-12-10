# Copyright 2026 Quartile (https://www.quartile.co)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

{
    "name": "AI Tool - Write",
    "summary": "Generic ai_tool to create, update and delete records of opted-in models",
    "version": "16.0.1.0.0",
    "website": "https://github.com/OCA/ai",
    "license": "AGPL-3",
    "author": "Quartile,Odoo Community Association (OCA)",
    "maintainers": ["AungKoKoLin1997"],
    "depends": [
        "ai_tool_read",
    ],
    "data": [
        "views/ir_model_views.xml",
        "data/ai_tools.xml",
    ],
}
