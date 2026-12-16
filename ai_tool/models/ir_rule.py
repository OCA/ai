# Copyright 2026 Dixmit
# Copyright 2026 ForgeFlow
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import models


class IrRule(models.Model):
    _inherit = "ir.rule"

    def _compute_domain_keys(self):
        # The rules that apply depend on the groups, which an AI call reduces.
        return [*super()._compute_domain_keys(), "ai_call", "ai_scope_ids"]
