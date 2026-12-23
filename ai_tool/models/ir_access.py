# Copyright 2026 Dixmit
# Copyright 2026 ForgeFlow
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import models

AI_KEYS = ("ai_call", "ai_scope_ids")


class _ScopedUser:
    """The ``user`` of the access domains, with the groups the scopes leave."""

    def __init__(self, user):
        self._user = user

    def __getattr__(self, name):
        # Computed from the stored groups, they ignore the context.
        if name in ("all_group_ids", "group_ids"):
            return self._user.env["res.groups"].browse(self._user._get_group_ids())
        return getattr(self._user, name)


class IrAccess(models.Model):
    _inherit = "ir.access"

    def _get_access_context(self):
        """The access that applies depends on the groups, which an AI call reduces.
        Both the cache of the access domains and the one of the readable records
        are keyed by this."""
        yield from super()._get_access_context()
        if self.env.context.get("ai_call"):
            yield ("ai_call", self.env["ai.scope"]._forced_ids())

    def _eval_context(self):
        """Give ``user`` back the keys of the AI call, which core strips."""
        values = super()._eval_context()
        context = self.env.context
        if context.get("ai_call"):
            keys = {key: context.get(key) for key in AI_KEYS}
            values["user"] = _ScopedUser(values["user"].with_context(**keys))
        return values
