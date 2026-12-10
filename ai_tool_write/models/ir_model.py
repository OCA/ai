# Copyright 2026 Quartile (https://www.quartile.co)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import Command, _, fields, models
from odoo.exceptions import UserError

from odoo.addons.ai_tool.tools import aitool
from odoo.addons.ai_tool_read.models.ir_model import MAX_LIMIT

RECORDS_OUTPUT = {
    "records": {
        "type": "array",
        "items": {"type": "object", "additionalProperties": True},
    },
}


class IrModel(models.Model):
    _inherit = "ir.model"

    ai_write_allowed = fields.Boolean(
        string="AI Write Allowed",
        help="If enabled, the generic AI write tools may create, update and delete "
        "records of this model, within the access rights of the calling user.",
    )

    def _ai_write_target(self, model, operation):
        """Resolve ``model`` for ``operation`` (create, write or unlink), checking
        that it is opted in and that the caller has the access right."""
        target = self._ai_target(model)
        if not self.sudo()._get(model).ai_write_allowed:
            raise UserError(
                _("Model '%(model)s' is not open to AI writes.", model=model)
            )
        target.check_access_rights(operation)
        return target

    def _ai_ids(self, ids):
        # bool is a subclass of int, and JSON true must not pass for record 1.
        if not isinstance(ids, list) or not all(
            isinstance(i, int) and not isinstance(i, bool) for i in ids
        ):
            raise UserError(_("Record ids must be a list of integers."))
        return ids

    def _ai_records(self, target, ids):
        """Browse ``ids`` of ``target``, refusing missing ones and too many."""
        ids = self._ai_ids(ids)
        if not ids or len(ids) > MAX_LIMIT:
            raise UserError(_("Give between 1 and %(max)s record ids.", max=MAX_LIMIT))
        records = target.browse(ids).exists()
        missing = set(ids) - set(records.ids)
        if missing:
            raise UserError(
                _(
                    "Records %(ids)s of '%(model)s' do not exist.",
                    ids=sorted(missing),
                    model=target._name,
                )
            )
        return records

    def _ai_states(self, records):
        """The ``state`` values the readonly checks must hold for: those of
        ``records``, or the default one for a record to create."""
        if "state" not in records._fields:
            return {None}
        if records:
            return set(records.mapped("state"))
        return {records.default_get(["state"]).get("state")}

    def _ai_is_readonly(self, field, state):
        """Whether ``field`` is declared readonly in ``state``, by its ``readonly``
        and ``states``; a view's ``attrs`` are not evaluated."""
        readonly = field.readonly
        for attr, value in (field.states or {}).get(state, []):
            if attr == "readonly":
                readonly = value
        return readonly

    def _ai_path_field(self, model_name, path):
        """Return the field a dotted ``path`` from ``model_name`` ends on, or None."""
        field = None
        for name in path.split("."):
            if model_name is None or name not in self.env[model_name]._fields:
                return None
            field = self.env[model_name]._fields[name]
            model_name = field.comodel_name
        return field

    def _ai_written_fields(self, field, written=None):
        """Return the fields a write on ``field`` may change: itself and,
        recursively, the target of a related field or the dependencies of an
        inverse, with the ``id`` of the records a relational dependency points
        to. None stands for an inverse whose targets cannot be told."""
        written = set() if written is None else written
        if field in written:
            return written
        written.add(field)
        if field.related:
            targets = [field.related_field]
        elif field.inverse and not field.company_dependent:
            # A company-dependent inverse sets only the field's own ir.property.
            # Odoo does not say what an inverse writes: take its dependencies.
            depends = field.get_depends(self.env[field.model_name])[0]
            targets = [self._ai_path_field(field.model_name, path) for path in depends]
            if not targets or None in targets:
                written.add(None)
                return written
            # The records a relational dependency points to may be written too.
            targets += [
                self.env[dep.comodel_name]._fields["id"]
                for dep in targets
                if dep.relational
            ]
        else:
            targets = []
        for target_field in targets:
            self._ai_written_fields(target_field, written)
        return written

    def _ai_writable_field_names(self, target, state):
        """Return the field names of ``target`` the tools may set in ``state``.

        Only readable fields qualify, and only those writing no forbidden field
        nor any model closed to AI writes. One2many fields are refused, as
        unlinking a line usually deletes it; so is ``state``, whose changes
        belong to the model's action methods.
        """
        forbidden = self._ai_flagged_fields("ai_no_write") | {None}
        open_models = set(
            self.sudo().search([("ai_write_allowed", "=", True)]).mapped("model")
        )
        return {
            name
            for name in self._ai_readable_field_names(target._name)
            if name not in models.MAGIC_COLUMNS
            and name != "state"
            and target._fields[name].type != "one2many"
            and not self._ai_is_readonly(target._fields[name], state)
            and not any(
                field in forbidden or field.model_name not in open_models
                for field in self._ai_written_fields(target._fields[name])
            )
        }

    def _ai_check_values(self, target, values, states):
        if not isinstance(values, dict) or not values:
            raise UserError(_("Give the field values as a non-empty object."))
        for state in states:
            refused = set(values) - self._ai_writable_field_names(target, state)
            if refused:
                raise UserError(
                    _(
                        "Fields %(fields)s of '%(model)s' cannot be written by AI.",
                        fields=", ".join(sorted(refused)),
                        model=target._name,
                    )
                )

    def _ai_check_linked(self, field, ids):
        """Refuse to link records that do not exist or the caller cannot read."""
        records = self.env[field.comodel_name].browse(self._ai_ids(ids))
        if len(set(records.exists().ids)) != len(set(ids)):
            raise UserError(
                _(
                    "Records %(ids)s of '%(model)s' do not exist.",
                    ids=ids,
                    model=field.comodel_name,
                )
            )
        records.check_access_rights("read")
        records.check_access_rule("read")

    def _ai_convert_value(self, field, value):
        """Convert an AI value of ``field`` to an ORM one. A many2many takes a
        list of ids to set, or ``{"add": [...], "remove": [...]}``."""
        if field.type == "many2one" and value:
            self._ai_check_linked(field, [value])
        elif field.type == "many2many":
            if isinstance(value, list):
                self._ai_check_linked(field, value)
                return [Command.set(value)]
            if not isinstance(value, dict) or not set(value) <= {"add", "remove"}:
                raise UserError(
                    _(
                        "Field '%(field)s' takes a list of ids, or an object with "
                        "'add' and 'remove' lists.",
                        field=field.name,
                    )
                )
            add = value.get("add", [])
            self._ai_check_linked(field, add)
            return [Command.link(i) for i in add] + [
                Command.unlink(i) for i in self._ai_ids(value.get("remove", []))
            ]
        return value

    def _ai_convert_values(self, target, values):
        return {
            name: self._ai_convert_value(target._fields[name], value)
            for name, value in values.items()
        }

    def _ai_written(self, records, field_names):
        """Return ``records`` with the values of ``field_names`` as stored."""
        # Surface SQL constraint errors here, inside the caller's savepoint.
        self.env.flush_all()
        rows, __ = self._ai_read(records, list(field_names))
        return {"records": [self._ai_jsonify(row) for row in rows]}

    @aitool(
        input_schema={
            "model": {"type": "string"},
            "values": {"type": "object", "additionalProperties": True},
        },
        required_inputs=["model", "values"],
        output_schema=RECORDS_OUTPUT,
    )
    def _ai_create_record(self, model, values):
        """Create a record of ``model`` with the caller's rights."""
        target = self._ai_write_target(model, "create")
        self._ai_check_values(target, values, self._ai_states(target))
        record = target.create(self._ai_convert_values(target, values))
        return self._ai_written(record, values)

    @aitool(
        input_schema={
            "model": {"type": "string"},
            "ids": {"type": "array", "items": {"type": "integer"}},
            "values": {"type": "object", "additionalProperties": True},
        },
        required_inputs=["model", "ids", "values"],
        output_schema=RECORDS_OUTPUT,
    )
    def _ai_write_record(self, model, ids, values):
        """Write ``values`` on records of ``model`` with the caller's rights."""
        target = self._ai_write_target(model, "write")
        records = self._ai_records(target, ids)
        self._ai_check_values(target, values, self._ai_states(records))
        records.write(self._ai_convert_values(target, values))
        return self._ai_written(records, values)

    @aitool(
        input_schema={
            "model": {"type": "string"},
            "ids": {"type": "array", "items": {"type": "integer"}},
        },
        required_inputs=["model", "ids"],
        output_schema={"ids": {"type": "array", "items": {"type": "integer"}}},
    )
    def _ai_unlink_record(self, model, ids):
        """Delete records of ``model`` with the caller's rights."""
        target = self._ai_write_target(model, "unlink")
        self._ai_records(target, ids).unlink()
        self.env.flush_all()
        return {"ids": ids}
