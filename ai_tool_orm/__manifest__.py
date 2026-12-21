# Copyright 2026 Dixmit
# Copyright 2026 ForgeFlow
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

{
    "name": "Ai Tool Orm",
    "summary": """AI tools to find, read and change Odoo records""",
    "version": "18.0.1.1.0",
    "license": "AGPL-3",
    "author": "Dixmit,ForgeFlow,Odoo Community Association (OCA)",
    "website": "https://github.com/OCA/ai",
    "depends": [
        "ai_tool",
    ],
    "data": [
        "security/ir.model.access.csv",
        "data/ai_tool_data.xml",
        "data/ai_tool_orm_restriction_data.xml",
        "views/ai_tool_orm_restriction_views.xml",
        "views/ir_model_views.xml",
        "views/ai_tool_views.xml",
    ],
}
