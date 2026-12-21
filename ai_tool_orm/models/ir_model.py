# Copyright 2026 Dixmit
# Copyright 2026 ForgeFlow
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class IrModel(models.Model):
    _inherit = "ir.model"

    ai_alias = fields.Char(
        string="AI Aliases",
        help="Words people use for these records, separated by spaces: "
        "'customer client contact' for partners. The AI finds the model by them.",
    )
    ai_instruction = fields.Text(
        string="AI Instructions",
        help="What the AI must know to work with this model: how it is used here, "
        "which filters to use, what to avoid.",
    )
