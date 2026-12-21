# Copyright 2026 Dixmit
# Copyright 2026 ForgeFlow
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import models


class ResUsers(models.Model):
    _inherit = "res.users"

    def _get_group_ids(self):
        """
        The original function returns the groups of the user, without considering
        AI restrictions. The original function takes the date from ORM Cache.

        By using super, we get the cache only for the original vale and we simplify
        the real results if it is an AI Call.
        """
        group_ids = super()._get_group_ids()
        if not self.env.context.get("ai_call"):
            return group_ids
        return self._ai_restrict_group_ids(group_ids)

    def _ai_restrict_group_ids(self, group_ids):
        """
        Reduce the groups for AI calls.
        Also, it allows to add a hook.
        """
        return self.env["ai.scope"]._reduce_group_ids(group_ids)

    def has_groups(self, group_spec):
        """Look up an excluded group ("!x") in the person's own groups."""
        allowed = super().has_groups(group_spec)
        if not allowed or "!" not in group_spec:
            return allowed
        if not self.env.context.get("ai_call"):
            return allowed
        person = self.with_context(ai_call=None)
        # No recursion: without the mark the override above returns early.
        return person.has_groups(group_spec)
