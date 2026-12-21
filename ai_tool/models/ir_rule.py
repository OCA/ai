# Copyright 2026 Dixmit
# Copyright 2026 ForgeFlow
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, models
from odoo.osv import expression

AI_KEYS = ("ai_call", "ai_scope_ids")


class _ScopedUser:
    """The ``user`` of the rules, with the groups the scopes leave."""

    def __init__(self, user):
        self._user = user

    def __getattr__(self, name):
        # Computed from the stored groups, they ignore the context.
        if name in ("all_group_ids", "group_ids", "groups_id"):
            return self._user.env["res.groups"].browse(self._user._get_group_ids())
        return getattr(self._user, name)


class IrRule(models.Model):
    _inherit = "ir.rule"

    def _compute_domain_keys(self):
        # The rules that apply depend on the groups, which an AI call reduces.
        return [*super()._compute_domain_keys(), *AI_KEYS]

    def _eval_context(self):
        """Give ``user`` back the keys of the AI call, which core strips."""
        values = super()._eval_context()
        context = self.env.context
        if context.get("ai_call"):
            keys = {key: context.get(key) for key in AI_KEYS}
            values["user"] = _ScopedUser(values["user"].with_context(**keys))
        return values

    @api.model
    def _compute_domain(self, model_name, mode="read"):
        """Also apply the person's domain: dropping a group can lift its rule."""
        domain = super()._compute_domain(model_name, mode)
        if self.env.su or not self.env.context.get("ai_call"):
            return domain
        # None, as for the person, to reuse their cached domain.
        person = self.with_context(**dict.fromkeys(AI_KEYS))
        own = person._compute_domain(model_name, mode)
        return expression.AND([domain, own])
