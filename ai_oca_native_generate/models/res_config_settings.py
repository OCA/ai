# Copyright 2026 Nitrokey GmbH
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    ai_generate_text_connection_id = fields.Many2one(
        "ai.connection",
        string="AI Text Generation Connection",
        config_parameter="ai_oca_native_generate.connection_id",
        help="AI connection used to generate text in the HTML editor. "
        "Without a connection, no text can be generated there. "
        "The editor never uses the Odoo IAP service.",
    )
