# Copyright 2026 Dixmit
# Copyright 2026 ForgeFlow
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, models

AI_KEYS = ("ai_call", "ai_scope_ids")


class IrRule(models.Model):
    _inherit = "ir.rule"

    def _compute_domain_keys(self):
        # The rules that apply depend on the groups, which an AI call reduces.
        return [*super()._compute_domain_keys(), *AI_KEYS]

    @api.model
    def _compute_domain(self, model_name, mode="read"):
        """Also apply the person's domain: dropping a group can lift its rule."""
        domain = super()._compute_domain(model_name, mode)
        if self.env.su or not self.env.context.get("ai_call"):
            return domain
        # None, as for the person, to reuse their cached domain.
        person = self.with_context(**dict.fromkeys(AI_KEYS))
        own = person._compute_domain(model_name, mode)
        return (domain & own).optimize(self.env[model_name])
