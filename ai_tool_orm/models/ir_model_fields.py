# Copyright 2026 Dixmit
# Copyright 2026 ForgeFlow
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class IrModelFields(models.Model):
    _inherit = "ir.model.fields"

    # Translatable: it is what Odoo lets change on the fields of a module.
    ai_description = fields.Char(
        string="AI Description",
        translate=True,
        help="What the field means in this company, for the AI. "
        "The help text of the field is used when this is empty.",
    )
