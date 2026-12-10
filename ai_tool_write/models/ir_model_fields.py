# Copyright 2026 Quartile (https://www.quartile.co)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class IrModelFields(models.Model):
    _inherit = "ir.model.fields"

    ai_no_write = fields.Boolean(
        string="AI Write Forbidden",
        index=True,
        help="If enabled, the generic AI write tools refuse to set this field, and "
        "any field that writes through to it.",
    )

    def _ai_flag_names(self):
        return super()._ai_flag_names() + ["ai_no_write"]
