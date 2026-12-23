# Copyright 2026 Dixmit
# Copyright 2026 ForgeFlow
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, models

from .ir_access import AI_KEYS


class Base(models.AbstractModel):
    _inherit = "base"

    @api.model
    def _access_domain(self, operation):
        """Also apply the person's domain: a domain that asks for the groups of the
        user can let more records through once a group is dropped.

        Sudo is not left out: the ``access`` operator of the domains gets here from
        a sudo environment, and what bypasses the access does not call this."""
        domain = super()._access_domain(operation)
        if not self.env.context.get("ai_call"):
            return domain
        # None, as for the person, to reuse their cached domain.
        person = self.with_context(**dict.fromkeys(AI_KEYS))
        return domain & person._access_domain(operation)
