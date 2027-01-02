# Copyright 2026 Quartile (https://www.quartile.co)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import date

from odoo import models
from odoo.exceptions import UserError

from odoo.addons.ai_tool.tools import aitool

MAX_LIMIT = 200
# Text search on a relational field delegates to the comodel's name search,
# whose fields are unknown here and may be hidden. Only operators comparing
# record ids are safe on a relational field itself.
RELATIONAL_SAFE_OPERATORS = {"=", "!=", "in", "not in", "child_of", "parent_of"}


class IrModel(models.Model):
    _inherit = "ir.model"

    def _ai_forbidden_fields(self):
        """Return the fields forbidden to AI.

        A flag set on a mixin's field applies to the models inheriting it. Every
        field that depends on a flagged one is forbidden too, as it exposes its
        value: related fields, ``_inherits`` included, and computed fields,
        transitively (``res.partner.email`` takes ``email_formatted`` and
        ``res.users.email`` along). The flags are metadata regular users cannot
        read, hence the sudo.
        """
        registry = self.env.registry
        forbidden = set()
        flags = self.env["ir.model.fields"].sudo().search([("ai_no_read", "=", True)])
        if not flags:
            return forbidden
        # Skip a flag left on a model or field that is gone from the code.
        for flag in flags.filtered(
            lambda rec: rec.model in registry
            and rec.name in registry[rec.model]._fields
        ):
            flagged_class = registry[flag.model]
            forbidden.update(
                model_class._fields[flag.name]
                for model_class in registry.models.values()
                if issubclass(model_class, flagged_class)
            )
        for field in list(forbidden):
            forbidden.update(registry.get_dependent_fields(field))
        return forbidden

    def _ai_readable_field_names(self, model, forbidden=None):
        """Return the field names of ``model`` the tools may return.

        A field is left out when it is forbidden to AI, binary, restricted by
        ``groups=`` for the caller (as ``fields_get`` does), or relational to a
        model the caller cannot read, which would fail the whole read. So is a
        ``display_name`` computed on the fly: it may show another record's name
        (``mail.followers``) with nothing in its dependencies to tell. A stored
        one would declare its dependencies, like any computed field, but
        ``display_name`` is never stored, so it is always left out.
        """
        target = self.env[model]
        if forbidden is None:
            forbidden = self._ai_forbidden_fields()
        return {
            name
            for name, field in target._fields.items()
            if self._ai_is_readable_field(name, field, forbidden)
        }

    def _ai_is_readable_field(self, name, field, forbidden):
        """Whether ``field`` may be exposed to or used by the AI tools."""
        return (
            field not in forbidden
            and field.type != "binary"
            and (field.store or name != "display_name")
            and (
                not field.groups
                or self.env.su
                or self.env.user.has_groups(field.groups)
            )
            and (
                not field.relational or self.env[field.comodel_name].has_access("read")
            )
        )

    def _ai_validate_field_path(self, model, path, forbidden=None):
        """Check that every field in a dot-separated path is AI-readable.

        Domains and ordering are otherwise oracle attacks: even when a field is
        filtered out of the result, searching or ordering by it leaks its value.
        Return the comodel and field of a relational path, False and the field
        otherwise. ``id`` has no field object and returns ``(False, None)``.
        """
        if forbidden is None:
            forbidden = self._ai_forbidden_fields()
        current_model = model
        parts = path.split(".")
        for index, part in enumerate(parts):
            is_leaf = index == len(parts) - 1
            if part == "id" and is_leaf:
                return False, None
            target = self.env[current_model]
            field = target._fields.get(part)
            # A non-relational field with neither storage nor compute is a
            # search-only field: its search method can probe arbitrary other
            # fields, without dependency metadata linking it to them.
            if (
                not field
                or not self._ai_is_readable_field(part, field, forbidden)
                or (not field.relational and not field.store and not field.compute)
            ):
                raise UserError(
                    self.env._(
                        "Field '%(field)s' cannot be used in this search.", field=path
                    )
                )
            if is_leaf:
                if field.relational:
                    return field.comodel_name, field
                return False, field
            if not field.relational:
                raise UserError(
                    self.env._(
                        "Field '%(field)s' cannot be used in this search.", field=path
                    )
                )
            current_model = field.comodel_name
        return False, None

    def _ai_validate_domain(self, model, domain, forbidden=None):
        """Check the fields used by a domain, including nested ``any`` domains."""
        if forbidden is None:
            forbidden = self._ai_forbidden_fields()
        for term in domain or []:
            if isinstance(term, str):
                continue
            if not isinstance(term, list | tuple) or len(term) != 3:
                raise UserError(self.env._("Invalid search domain."))
            field_path, operator, value = term
            if field_path in (0, 1):
                continue
            if not isinstance(field_path, str):
                raise UserError(self.env._("Invalid search domain."))
            comodel, leaf_field = self._ai_validate_field_path(
                model, field_path, forbidden
            )
            if operator in ("any", "not any"):
                if not comodel:
                    raise UserError(self.env._("Invalid search domain."))
                self._ai_validate_domain(comodel, value or [], forbidden)
            elif leaf_field and leaf_field.relational:
                # Text searches must use an explicit readable dot path instead
                # (partner_id.name).
                values = value if isinstance(value, list | tuple | set) else [value]
                if operator not in RELATIONAL_SAFE_OPERATORS or any(
                    isinstance(operand, str | bytes) for operand in values
                ):
                    raise UserError(
                        self.env._(
                            "Field '%(field)s' cannot be used in this search.",
                            field=field_path,
                        )
                    )

    def _ai_validate_order(self, model, order, forbidden=None):
        """Check the fields used in an order clause."""
        if forbidden is None:
            forbidden = self._ai_forbidden_fields()
        for term in (order or "").split(","):
            term = term.strip()
            if term:
                path = term.split()[0]
                parts = path.split(".")
                self._ai_validate_field_path(model, path, forbidden)
                root_field = self.env[model]._fields.get(parts[0])
                # Ordering by a many2one follows the comodel's order rather
                # than its id, which can expose hidden fields. Ordering by the
                # relational id does not.
                if (
                    root_field
                    and root_field.relational
                    and not (len(parts) == 2 and parts[1] == "id")
                ):
                    raise UserError(
                        self.env._(
                            "Field '%(field)s' cannot be used in this search.",
                            field=path,
                        )
                    )

    def _ai_is_queryable_model(self, model):
        """Whether ``model`` is a concrete model. ``ir.model`` also lists
        abstract models, some with a read ACL (``board.board``), and wizards:
        neither can be searched."""
        return model in self.env and not (
            self.env[model]._abstract or self.env[model]._transient
        )

    def _ai_target(self, model):
        """Resolve ``model`` to a recordset, checking that it can be searched
        and that the caller has read access (data is never read as sudo)."""
        if not self._ai_is_queryable_model(model):
            raise UserError(
                self.env._(
                    "Model '%(model)s' does not exist or cannot be read.", model=model
                )
            )
        target = self.env[model]
        target.check_access("read")
        return target

    def _ai_can_read(self, records, field_names):
        """Whether ``field_names`` can be read on ``records`` by the caller."""
        try:
            records.read(field_names, load=None)
        except UserError:
            return False
        return True

    def _ai_read(self, records, field_names):
        """Read ``field_names`` on ``records``; return the rows and the names of
        the fields left out.

        Searching and reading do not always agree: a record can be found and
        then refused (``ir.attachment``), and a computed field can fail from its
        compute (``signup_url`` of a partner with a user). When the plain read
        fails, refused records are dropped without notice, as record rules would
        drop them, and refused fields are probed one by one and left out.
        ``AccessError`` is a ``UserError``; anything else still propagates.
        """
        try:
            return records.read(field_names, load=None), []
        except UserError:
            records = records.filtered(lambda rec: self._ai_can_read(rec, ["id"]))
        refused = [
            name for name in field_names if not self._ai_can_read(records, [name])
        ]
        kept = [name for name in field_names if name not in refused]
        # Never read an empty list: Odoo reads *all* fields for it.
        return records.read(kept or ["id"], load=None), refused

    def _ai_jsonify(self, row):
        """Make a ``search_read`` row JSON-serializable (dates to ISO strings).

        ``isinstance(value, date)`` also covers ``datetime``, a subclass."""

        return {
            key: value.isoformat() if isinstance(value, date) else value
            for key, value in row.items()
        }

    @aitool(
        need="read",
        input_schema={},
        output_schema={
            "models": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "model": {"type": "string"},
                        "name": {"type": "string"},
                    },
                },
            },
        },
    )
    def _ai_list_models(self):
        """List the concrete models the caller is allowed to read, leaving out
        those gone from the registry."""
        result = []
        for record in self.sudo().search([], order="model"):
            model = record.model
            if self._ai_is_queryable_model(model) and self.env[model].has_access(
                "read"
            ):
                result.append({"model": model, "name": record.name})
        return {"models": result}

    @aitool(
        need="read",
        input_schema={"model": {"type": "string"}},
        required_inputs=["model"],
        output_schema={
            "fields": {"type": "object", "additionalProperties": True},
            "hidden": {"type": "array", "items": {"type": "string"}},
        },
    )
    def _ai_get_fields(self, model):
        """Describe the readable fields of ``model``, and list under ``hidden``
        the fields forbidden to AI. A field the caller could not see anyway
        (``groups=``) is not listed, so as not to disclose it."""
        target = self._ai_target(model)
        forbidden = self._ai_forbidden_fields()
        readable = self._ai_readable_field_names(model, forbidden)
        meta = target.fields_get(
            attributes=["string", "help", "type", "selection", "relation", "required"]
        )
        return {
            "fields": {name: info for name, info in meta.items() if name in readable},
            # fields_get() also lists virtual fields (res.users' sel_groups_*).
            # Reporting forbidden fields under ``hidden`` is deliberate: it
            # tells the agent they exist but are off-limits, unlike
            # group-restricted fields which are not disclosed at all.
            "hidden": sorted(
                name for name in meta if target._fields.get(name) in forbidden
            ),
        }

    @aitool(
        need="read",
        input_schema={
            "model": {"type": "string"},
            "domain": {"type": "array"},
            "fields": {"type": "array", "items": {"type": "string"}},
            "limit": {"type": "integer", "minimum": 1, "maximum": MAX_LIMIT},
            "offset": {"type": "integer", "minimum": 0},
            "order": {"type": "string"},
        },
        required_inputs=["model"],
        output_schema={
            "records": {
                "type": "array",
                "items": {"type": "object", "additionalProperties": True},
            },
            "has_more": {"type": "boolean"},
            "inaccessible_fields": {"type": "array", "items": {"type": "string"}},
        },
    )
    def _ai_search_read(
        self, model, domain=None, fields=None, limit=MAX_LIMIT, offset=0, order=None
    ):
        """Search and read records of ``model`` with the caller's rights.

        Only readable fields are returned, the stored ones unless ``fields`` is
        given, which keeps the default read clear of computations that may fail
        for the caller; fields refused at read time are listed in
        ``inaccessible_fields`` (:meth:`_ai_read`). Many2one values are plain
        IDs (``load=None``): the display name core would add is built from the
        related record's fields, which may be forbidden there. ``has_more``
        tells whether a next page exists, read with ``offset`` under the same
        domain and order.
        """
        target = self._ai_target(model)
        forbidden = self._ai_forbidden_fields()
        readable = self._ai_readable_field_names(model, forbidden)
        # Searching or ordering by a hidden field leaks it even when the field
        # itself is filtered out of the rows returned.
        self._ai_validate_domain(model, domain, forbidden)
        self._ai_validate_order(model, order, forbidden)
        if fields is None:
            output_fields = [name for name in readable if target._fields[name].store]
        else:
            # An explicit empty list asks for ids only, not the defaults.
            output_fields = [name for name in fields if name in readable]
        # The schema bounds are not enforced by the caller (ai_oca_mcp passes the
        # arguments through). Odoo reads every record for a limit of 0 or less,
        # past the cap, and agents send -1 to mean "all": cap those too.
        if not limit or limit < 1 or limit > MAX_LIMIT:
            limit = MAX_LIMIT
        # PostgreSQL rejects a negative offset, failing the whole call.
        if not offset or offset < 0:
            offset = 0
        # One record past the page tells whether there is a next one.
        records = target.search(
            domain or [], offset=offset, limit=limit + 1, order=order
        )
        # Never read an empty list: Odoo reads *all* fields for it. ``id`` comes
        # with every row anyway.
        rows, inaccessible_fields = self._ai_read(
            records[:limit], output_fields or ["id"]
        )
        return {
            "records": [self._ai_jsonify(row) for row in rows],
            "has_more": len(records) > limit,
            "inaccessible_fields": inaccessible_fields,
        }
