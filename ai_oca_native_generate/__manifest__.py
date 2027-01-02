# Copyright 2026 Nitrokey GmbH
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

{
    "name": "AI - Generate text using an AI connection",
    "summary": """This module replaces AI from html_editor to use an AI
connection instead of OpenAI through Odoo IAP.""",
    "version": "18.0.1.0.0",
    "license": "AGPL-3",
    "author": "Nitrokey GmbH,Odoo Community Association (OCA)",
    "website": "https://github.com/OCA/ai",
    "depends": ["html_editor", "base_setup", "ai_connection"],
    "excludes": ["ai_oca_native_generate_ollama"],
    "data": ["views/res_config_settings_views.xml"],
    "demo": [],
}
