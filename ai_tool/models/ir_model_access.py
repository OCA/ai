# Copyright 2026 Dixmit
# Copyright 2026 ForgeFlow
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import models, tools
from odoo.tools import SQL


class IrModelAccess(models.Model):
    _inherit = "ir.model.access"

    def _get_allowed_models(self, mode="read"):
        """
        We need to apply this change in order to break ormcache for AI calls.
        """
        if self.env.context.get("ai_call"):
            return self._ai_allowed_models(mode)
        return super()._get_allowed_models(mode)

    @tools.ormcache("frozenset(self.env.user._get_group_ids())", "mode")
    def _ai_allowed_models(self, mode):
        """``_get_allowed_models()`` for the groups of an AI call. Same query as
        the original, with the groups as the key of the cache."""
        assert mode in ("read", "write", "create", "unlink"), "Invalid access mode"
        group_ids = self.env.user._get_group_ids()
        self.flush_model()
        rows = self.env.execute_query(
            SQL(
                """
                SELECT m.model
                  FROM ir_model_access a
                  JOIN ir_model m ON (m.id = a.model_id)
                 WHERE a.perm_%s
                   AND a.active
                   AND (a.group_id IS NULL OR a.group_id IN %s)
                 GROUP BY m.model
                """,
                SQL(mode),
                tuple(group_ids) or (None,),
            )
        )
        return frozenset(row[0] for row in rows)
