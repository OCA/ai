# Copyright 2026 Dixmit
# Copyright 2026 ForgeFlow
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import re

from odoo import api, fields, models, tools
from odoo.exceptions import ValidationError

# Fields with these words in their name are never offered, whatever the person may
# read: a secret that is not worth the risk of showing.
SENSITIVE_FIELD_RE = re.compile(
    r"(^|_)(password|passwd|secret|token|api_?key|private_?key|signature_?key)($|_)"
)

LEVELS = [
    ("none", "Hidden"),
    ("read", "Read only"),
]


class AiToolOrmRestriction(models.Model):
    """What the AI tools may never do on a model or on a field, whatever the
    rights of the person: it cannot see it, or it cannot change it.

    The access rights of the person still apply on top of this.
    """

    _name = "ai.tool.orm.restriction"
    _description = "AI Tool ORM Restriction"
    _order = "model_name, field_name, id"

    model_id = fields.Many2one(
        "ir.model", required=True, ondelete="cascade", index=True
    )
    field_id = fields.Many2one(
        "ir.model.fields",
        domain="[('model_id', '=', model_id)]",
        ondelete="cascade",
        help="Leave empty to restrict the whole model.",
    )
    level = fields.Selection(LEVELS, required=True, default="read")
    note = fields.Char(help="Why.")
    model_name = fields.Char(
        related="model_id.model", store=True, index=True, string="Model Name"
    )
    field_name = fields.Char(related="field_id.name", store=True)

    @api.constrains("model_id", "field_id")
    def _check_field_of_model(self):
        for restriction in self:
            if restriction.field_id and restriction.field_id.model_id != (
                restriction.model_id
            ):
                raise ValidationError(
                    self.env._("The field is not a field of the model.")
                )

    @api.model_create_multi
    def create(self, vals_list):
        self.env.registry.clear_cache()
        return super().create(vals_list)

    def write(self, vals):
        self.env.registry.clear_cache()
        return super().write(vals)

    def unlink(self):
        self.env.registry.clear_cache()
        return super().unlink()

    @api.model
    @tools.ormcache("model_name")
    def _levels(self, model_name):
        """``(level of the model, {field: level})`` for a model."""
        restrictions = self.sudo().search([("model_name", "=", model_name)])
        model_level = "full"
        field_levels = {}
        for restriction in restrictions:
            if restriction.field_name:
                field_levels[restriction.field_name] = restriction.level
            elif restriction.level == "none" or model_level == "full":
                model_level = restriction.level
        return model_level, field_levels

    @api.model
    def _model_level(self, model_name):
        """``none``, ``read`` or ``full``: what the tools may do on the model."""
        return self._levels(model_name)[0]

    @api.model
    def _field_level(self, model_name, field_name):
        """``none``, ``read`` or ``full``: what the tools may do on the field."""
        model_level, field_levels = self._levels(model_name)
        if model_level == "none" or SENSITIVE_FIELD_RE.search(field_name):
            return "none"
        level = field_levels.get(field_name, "full")
        if model_level == "read" and level == "full":
            return "read"
        return level
