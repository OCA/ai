# Copyright 2026 Dixmit
# Copyright 2026 ForgeFlow
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import ast
import re

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.ai_tool.tools import aitool

from .ai_tool_orm import (
    FUNCTIONS as AGGREGATE_FUNCTIONS,
)
from .ai_tool_orm import (
    GRANULARITIES,
    MAX_BATCH,
    MAX_GROUPS,
    MAX_LIMIT,
    MEASURE_TYPES,
    Scope,
)

MODEL = {
    "type": "string",
    "description": "Technical name of the model, for example res.partner.",
}
IDS = {
    "type": "array",
    "items": {"type": "integer"},
    "description": f"Ids of the records, at most {MAX_BATCH}.",
}
FIELDS = {
    "type": "array",
    "items": {"type": "string"},
    "description": "Names of the fields to return. By default only id and "
    "display_name.",
}
OBJECT_LIST = {"type": "array", "items": {"type": "object"}}
SEARCH_OUTPUT = {
    "records": OBJECT_LIST,
    "count": {"type": "integer"},
    "groups": OBJECT_LIST,
}


OPERATIONS = [
    ("search", "Search"),
    ("read", "Read"),
    ("create", "Create"),
    ("update", "Update"),
    ("archive", "Archive"),
    ("delete", "Delete"),
    ("aggregate", "Add up"),
]
FUNCTIONS = {operation: f"_ai_orm_cfg_{operation}" for operation, _label in OPERATIONS}
# The name of a tool is what the AI calls it by.
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
# What a configured tool never works with, as the generic ones.
HIDDEN_TYPES = ("binary", "one2many", "properties", "properties_definition", "json")


class AiTool(models.Model):
    """Two kinds of tools on the records of Odoo.

    The generic ones work on any model: the person says which one. The configured
    ones have an operation, one model, the fields they may use and a domain that
    every record they reach must match: each is set up for what it is needed for,
    and what is not listed in it is out of reach.
    """

    _inherit = "ai.tool"

    orm_operation = fields.Selection(
        OPERATIONS,
        string="Operation",
        help="What the tool does with the records. Empty for any other tool.",
    )
    orm_model_id = fields.Many2one(
        "ir.model",
        string="ORM Model",
        ondelete="cascade",
        domain=[("transient", "=", False)],
    )
    orm_field_ids = fields.Many2many(
        "ir.model.fields",
        relation="ai_tool_orm_field_rel",
        column1="tool_id",
        column2="field_id",
        string="Fields",
        help="The only fields the tool can use: to filter, to return or to write.",
    )
    orm_measure_field_ids = fields.Many2many(
        "ir.model.fields",
        relation="ai_tool_orm_measure_rel",
        column1="tool_id",
        column2="field_id",
        string="Fields to Add Up",
        help="The numbers the tool can add up, average or take the least or the "
        "most of. The fields above are then the ones to group and filter by.",
    )
    orm_functions = fields.Char(
        string="Functions",
        default="sum,avg,min,max",
        help="What the tool may do with the numbers: sum, avg, min, max.",
    )
    orm_min_group_size = fields.Integer(
        string="Smallest Group",
        help="A group of fewer records is not shown, so that a total cannot give "
        "away one record. 0 shows all.",
    )
    orm_domain = fields.Char(
        string="Base Domain",
        default="[]",
        help="Every record the tool reaches must match it, whatever the AI asks. "
        "For example [('state', '=', 'draft')].",
    )
    orm_limit = fields.Integer(
        string="Limit",
        default=50,
        help="The most records a call returns.",
    )

    @aitool(
        input_schema={
            "pattern": {
                "type": "string",
                "description": "Words to look for in the name of the model, its "
                "technical name or its aliases, for example invoice.",
            },
            "limit": {"type": "integer", "description": "Models to return."},
        },
        output_schema={
            "models": OBJECT_LIST,
            "truncated": {"type": "boolean"},
        },
    )
    def _ai_orm_list_models(self, pattern=None, limit=None, **kwargs):
        orm = self.env["ai.tool.orm"]
        orm._orm_no_extra(kwargs)
        limit = orm._clean_limit(limit, 30, 100)
        domain = [("transient", "=", False)]
        for word in (pattern or "").split():
            domain += [
                "|",
                "|",
                ("name", "ilike", word),
                ("model", "ilike", word),
                ("ai_alias", "ilike", word),
            ]
        found = []
        truncated = False
        # ir.model is not readable by people: only the model's own name and aliases
        # are taken from it, and only for the models they may read.
        for record in self.env["ir.model"].sudo().search(domain, order="model"):
            try:
                orm._orm_model(record.model)
            except UserError:
                continue
            if len(found) == limit:
                truncated = True
                break
            found.append(
                {
                    "model": record.model,
                    "name": record.name,
                    "aliases": record.ai_alias or None,
                }
            )
        return {"models": found, "truncated": truncated}

    @aitool(
        input_schema={
            "model": MODEL,
            "fields": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Describe only these fields. By default all.",
            },
        },
        required_inputs=["model"],
        output_schema={
            "model": {"type": "string"},
            "name": {"type": "string"},
            "instructions": {"type": "string"},
            "operations": {"type": "object"},
            "fields": OBJECT_LIST,
        },
    )
    def _ai_orm_describe_model(self, model=None, fields=None, **kwargs):
        orm = self.env["ai.tool.orm"]
        orm._orm_no_extra(kwargs)
        records = orm._orm_model(model)
        available = orm._orm_fields(records)
        if fields:
            if not isinstance(fields, list):
                raise UserError(self.env._("fields must be a list of names."))
            available = {name: available[name] for name in fields if name in available}
        meta = self.env["ir.model"].sudo()._get(model)
        descriptions = {
            field.name: field.ai_description
            for field in meta.field_id.filtered(lambda f: f.name in available)
            if field.ai_description
        }
        level = self.env["ai.tool.orm.restriction"]._model_level(model)
        operations = {"read": True}
        for operation in ("create", "write", "unlink"):
            operations[operation] = level == "full" and records.has_access(operation)
        return {
            "model": model,
            "name": meta.name,
            "instructions": meta.ai_instruction or None,
            "operations": operations,
            "fields": [
                self._ai_orm_field_entry(name, info, descriptions.get(name))
                for name, info in available.items()
            ],
        }

    def _ai_orm_field_entry(self, name, info, description):
        entry = {"name": name, "label": info["string"], "type": info["type"]}
        if info["type"] == "selection":
            entry["values"] = [key for key, _label in info.get("selection") or []]
        if info.get("relation"):
            entry["relation"] = info["relation"]
        for flag in ("required", "readonly"):
            if info.get(flag):
                entry[flag] = True
        entry["stored"] = bool(info.get("store"))
        text = description or info.get("help")
        if text:
            entry["description"] = text[:200]
        return entry

    @aitool(
        input_schema={
            "model": MODEL,
            "domain": {
                "type": "array",
                "items": {},
                "description": "Odoo domain: a list of [field, operator, value] "
                "conditions, with '&', '|' and '!' in prefix notation. Fields can "
                "go through relations: partner_id.country_id.code.",
            },
            "fields": FIELDS,
            "limit": {"type": "integer", "description": "Records to return."},
            "offset": {"type": "integer", "description": "Records to skip."},
            "order": {
                "type": "string",
                "description": "For example 'name asc, id desc'.",
            },
            "count_only": {
                "type": "boolean",
                "description": "Return only how many records match.",
            },
            "group_by": {
                "type": "string",
                "description": "Return how many records there are for each value "
                "of this field, and not the records. A date is written "
                f"field:period, with the period one of {', '.join(GRANULARITIES)}.",
            },
            "aggregates": {
                "type": "array",
                "items": {"type": "string"},
                "description": "With group_by, or alone for the total: numbers to "
                "calculate as field:function, with the function one of "
                f"{', '.join(AGGREGATE_FUNCTIONS)}, for example amount_total:sum.",
            },
            "include_archived": {
                "type": "boolean",
                "description": "Also find the archived records.",
            },
        },
        required_inputs=["model"],
        output_schema=SEARCH_OUTPUT,
    )
    def _ai_orm_search_records(self, model=None, **kwargs):
        return self.env["ai.tool.orm"]._orm_op_search(None, model, **kwargs)

    @aitool(
        input_schema={"model": MODEL, "ids": IDS, "fields": FIELDS},
        required_inputs=["model", "ids"],
        output_schema={"records": OBJECT_LIST},
    )
    def _ai_orm_read_records(self, model=None, **kwargs):
        return self.env["ai.tool.orm"]._orm_op_read(None, model, **kwargs)

    @aitool(
        input_schema={
            "model": MODEL,
            "records": {
                "type": "array",
                "items": {"type": "object"},
                "description": f"The values of each record to create, at most "
                f"{MAX_BATCH}. Many2one fields take the id, many2many fields a "
                "list of ids.",
            },
        },
        required_inputs=["model", "records"],
        output_schema={"created": OBJECT_LIST},
    )
    def _ai_orm_create_records(self, model=None, **kwargs):
        return self.env["ai.tool.orm"]._orm_op_create(None, model, **kwargs)

    @aitool(
        input_schema={
            "model": MODEL,
            "ids": IDS,
            "values": {
                "type": "object",
                "description": "The fields to change and their new values, for all "
                "the records. Many2one fields take the id, many2many fields a list "
                "of ids.",
            },
        },
        required_inputs=["model", "ids", "values"],
        output_schema={"updated": OBJECT_LIST},
    )
    def _ai_orm_update_records(self, model=None, **kwargs):
        return self.env["ai.tool.orm"]._orm_op_update(None, model, **kwargs)

    @aitool(
        input_schema={"model": MODEL, "ids": IDS},
        required_inputs=["model", "ids"],
        output_schema={"archived": OBJECT_LIST},
    )
    def _ai_orm_archive_records(self, model=None, **kwargs):
        return self.env["ai.tool.orm"]._orm_op_archive(None, model, **kwargs)

    @aitool(
        input_schema={"model": MODEL, "ids": IDS},
        required_inputs=["model", "ids"],
        output_schema={"deleted": OBJECT_LIST},
    )
    def _ai_orm_delete_records(self, model=None, **kwargs):
        return self.env["ai.tool.orm"]._orm_op_delete(None, model, **kwargs)

    # ------------------------------------------------------------------
    # Configured tools
    # ------------------------------------------------------------------

    @api.constrains(
        "name",
        "description",
        "orm_operation",
        "orm_model_id",
        "orm_field_ids",
        "orm_measure_field_ids",
        "orm_functions",
        "orm_min_group_size",
        "orm_domain",
        "orm_limit",
    )
    def _check_orm_config(self):
        for tool in self.filtered("orm_operation").sudo():
            if not NAME_RE.match(tool.name or ""):
                raise ValidationError(
                    self.env._(
                        "The name of the tool is what the AI calls it by: letters, "
                        "numbers, - and _, at most 64."
                    )
                )
            if self.search_count([("name", "=", tool.name), ("id", "!=", tool.id)]):
                raise ValidationError(
                    self.env._("There is already a tool with that name.")
                )
            if not tool.description:
                raise ValidationError(
                    self.env._("Say what the tool is for: the AI reads it to choose.")
                )
            if not tool.orm_model_id:
                raise ValidationError(self.env._("The tool needs a model."))
            if tool.orm_field_ids.model_id - tool.orm_model_id:
                raise ValidationError(
                    self.env._("The fields must be fields of the model.")
                )
            if tool.orm_operation in ("create", "update") and not tool.orm_field_ids:
                raise ValidationError(
                    self.env._("Choose the fields the tool may write.")
                )
            if tool.orm_operation == "aggregate":
                tool._check_orm_aggregate()
            if not 0 < tool.orm_limit <= MAX_LIMIT:
                raise ValidationError(
                    self.env._("The limit must be from 1 to %s.", MAX_LIMIT)
                )
            tool._orm_base_domain()
            if tool.orm_operation == "create":
                tool._orm_check_required_fields()

    def _check_orm_aggregate(self):
        self.ensure_one()
        if (self.orm_measure_field_ids | self.orm_field_ids).model_id - (
            self.orm_model_id
        ):
            raise ValidationError(self.env._("The fields must be fields of the model."))
        for field in self.orm_measure_field_ids:
            if field.ttype not in MEASURE_TYPES or not field.store:
                raise ValidationError(
                    self.env._("%s is not a number that can be added up.", field.name)
                )
        functions = self._orm_functions()
        if not functions or not set(functions) <= set(AGGREGATE_FUNCTIONS):
            raise ValidationError(
                self.env._(
                    "The functions must be some of: %s.", ", ".join(AGGREGATE_FUNCTIONS)
                )
            )
        if not (self.orm_field_ids or self.orm_measure_field_ids):
            raise ValidationError(
                self.env._("Choose the fields to group by or to add up.")
            )
        if self.orm_min_group_size < 0:
            raise ValidationError(self.env._("The smallest group cannot be negative."))

    def _orm_functions(self):
        return [
            name.strip()
            for name in (self.orm_functions or "").split(",")
            if name.strip()
        ]

    def _orm_base_domain(self):
        """The domain every record of the tool matches, from its text."""
        self.ensure_one()
        try:
            value = ast.literal_eval(self.orm_domain or "[]")
            if not isinstance(value, list):
                raise ValueError
            self.env[self.orm_model_id.model].sudo().search_count(value, limit=1)
        except (ValueError, SyntaxError, KeyError, TypeError, UserError) as error:
            raise ValidationError(
                self.env._(
                    "The base domain is not a valid domain of %s.",
                    self.orm_model_id.model,
                )
            ) from error
        return value

    def _orm_check_required_fields(self):
        """A tool that creates records lists the fields they need, or the database
        will have them filled by a default."""
        allowed = set(self.orm_field_ids.mapped("name"))
        needed = [
            field.name
            for field in self.orm_model_id.field_id
            if field.required
            and not field.readonly
            and field.ttype not in HIDDEN_TYPES
            and field.name not in allowed
        ]
        defaults = self.env[self.orm_model_id.model].sudo().default_get(needed)
        missing = [name for name in needed if name not in defaults]
        if missing:
            raise ValidationError(
                self.env._("Add the fields the records need: %s", ", ".join(missing))
            )

    def _orm_cfg_base_vals(self, operation):
        return {
            "model_id": self.env["ir.model"]._get_id(self._name),
            "function_name": FUNCTIONS[operation],
            "kind": "generic",
        }

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("orm_operation"):
                vals.update(self._orm_cfg_base_vals(vals["orm_operation"]))
        return super().create(vals_list)

    def write(self, vals):
        if vals.get("orm_operation"):
            vals = {**vals, **self._orm_cfg_base_vals(vals["orm_operation"])}
        return super().write(vals)

    def _orm_scope(self):
        """What the tool is limited to."""
        self.ensure_one()
        tool = self.sudo()
        aggregate = tool.orm_operation == "aggregate"
        return Scope(
            frozenset(tool.orm_field_ids.mapped("name")),
            tool._orm_base_domain(),
            tool.orm_limit,
            frozenset(tool.orm_measure_field_ids.mapped("name")) if aggregate else None,
            frozenset(tool._orm_functions()) if aggregate else None,
            tool.orm_min_group_size if aggregate else 0,
        )

    def _orm_cfg_run(self, operation, arguments):
        self.ensure_one()
        orm = self.env["ai.tool.orm"]
        return getattr(orm, f"_orm_op_{operation}")(
            self._orm_scope(), self.sudo().orm_model_id.model, **arguments
        )

    def _orm_json_property(self, info):
        """The JSON schema of the values a field takes."""
        kind = info["type"]
        text = info["string"]
        if info.get("help"):
            text = f"{text}. {info['help']}"[:200]
        if kind == "selection":
            values = [key for key, _label in info.get("selection") or []]
            result = {"type": "string", "enum": values}
        elif kind == "integer":
            result = {"type": "integer"}
        elif kind in ("float", "monetary"):
            result = {"type": "number"}
        elif kind == "boolean":
            return {"type": "boolean", "description": text}
        elif kind == "many2one":
            result = {"type": "integer"}
            text += f" (id of a {info['relation']})"
        elif kind == "many2many":
            result = {"type": "array", "items": {"type": "integer"}}
            text += f" (ids of {info['relation']})"
        elif kind == "date":
            result = {"type": "string"}
            text += " (YYYY-MM-DD)"
        elif kind == "datetime":
            result = {"type": "string"}
            text += " (YYYY-MM-DD HH:MM:SS, in UTC)"
        else:
            result = {"type": "string"}
        if not info.get("required") and kind not in ("many2many", "boolean"):
            result = {**result, "type": [result["type"], "null"]}
            if "enum" in result:
                result["enum"] = result["enum"] + [None]
        return {**result, "description": text}

    def _orm_cfg_properties(self, operation):
        """The arguments of the tool, from the fields it may use."""
        self.ensure_one()
        tool = self.sudo()
        orm = self.env["ai.tool.orm"].sudo()
        model = self.env[tool.orm_model_id.model].sudo()
        scope = self._orm_scope()
        kind = "write" if operation in ("create", "update") else "read"
        infos = orm._orm_fields(model, kind, scope)
        names = list(infos)
        ids = {
            "type": "array",
            "items": {"type": "integer"},
            "minItems": 1,
            "maxItems": MAX_BATCH,
            "description": "Ids of the records.",
        }
        shown = {
            "type": "array",
            "items": {"type": "string", "enum": ["id", "display_name"] + names},
            "description": "Fields to return. By default all of them.",
        }
        if operation == "search":
            properties = {
                "domain": {
                    "type": "array",
                    "items": {},
                    "description": "List of [field, operator, value] conditions, "
                    "with '&', '|' and '!' in prefix notation. Only on these "
                    f"fields: {', '.join(names) or 'none'}.",
                },
                "fields": shown,
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": tool.orm_limit,
                    "description": "Records to return.",
                },
                "offset": {"type": "integer", "minimum": 0},
                "order": {
                    "type": "string",
                    "description": "For example 'name asc, id desc', with these "
                    f"fields: {', '.join(n for n in names if infos[n]['sortable'])}.",
                },
                "count_only": {"type": "boolean", "description": "Only how many."},
            }
            return properties
        if operation == "aggregate":
            return self._orm_cfg_aggregate_properties(tool, infos, scope)
        if operation == "read":
            return {"ids": ids, "fields": shown}
        values = {name: self._orm_json_property(info) for name, info in infos.items()}
        if operation == "create":
            required = [name for name, info in infos.items() if info.get("required")]
            return {
                "records": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": MAX_BATCH,
                    "items": {
                        "type": "object",
                        "properties": values,
                        "required": required,
                        "additionalProperties": False,
                    },
                }
            }
        if operation == "update":
            return {
                "ids": ids,
                "values": {
                    "type": "object",
                    "properties": values,
                    "minProperties": 1,
                    "additionalProperties": False,
                    "description": "The new values, for all the records.",
                },
            }
        return {"ids": ids}

    def _orm_cfg_aggregate_properties(self, tool, infos, scope):
        orm = self.env["ai.tool.orm"].sudo()
        model = self.env[tool.orm_model_id.model].sudo()
        measurable = orm._orm_fields(model, scope=scope._replace(fields=scope.measures))
        groups = []
        for name, info in infos.items():
            if info.get("groupable"):
                if info["type"] in ("date", "datetime"):
                    groups += [f"{name}:{period}" for period in GRANULARITIES]
                else:
                    groups.append(name)
        wanted = [
            f"{name}:{function}"
            for name, info in measurable.items()
            if info["type"] in MEASURE_TYPES and info.get("store")
            for function in AGGREGATE_FUNCTIONS
            if function in scope.functions
        ]
        small = scope.min_group
        properties = {
            "domain": {
                "type": "array",
                "items": {},
                "description": "List of [field, operator, value] conditions, with "
                "'&', '|' and '!' in prefix notation. Only on these fields: "
                f"{', '.join(infos) or 'none'}.",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": tool.orm_limit,
                "description": "Groups to return.",
            },
        }
        if groups:
            properties["group_by"] = {
                "type": "array",
                "items": {"type": "string", "enum": groups},
                "maxItems": MAX_GROUPS,
                "description": "What to group by. A date is grouped by a period. "
                "Without it the answer is a single total."
                + (
                    f" Groups of fewer than {small} records are not shown."
                    if small
                    else ""
                ),
            }
        if wanted:
            properties["measures"] = {
                "type": "array",
                "items": {"type": "string", "enum": wanted},
                "description": "Numbers to calculate for each group, besides how "
                "many records it has.",
            }
        return properties

    def _ai_orm_cfg_aggregate(self, **kwargs):
        return self._orm_cfg_run("aggregate", kwargs)

    def _ai_orm_cfg_aggregate_schema(self):
        return {
            "input": self._orm_cfg_properties("aggregate"),
            "required": [],
            "output": {
                "groups": OBJECT_LIST,
                "hidden_groups": {"type": "integer"},
            },
        }

    def _ai_orm_cfg_search(self, **kwargs):
        return self._orm_cfg_run("search", kwargs)

    def _ai_orm_cfg_search_schema(self):
        return {
            "input": self._orm_cfg_properties("search"),
            "required": [],
            "output": SEARCH_OUTPUT,
        }

    def _ai_orm_cfg_read(self, **kwargs):
        return self._orm_cfg_run("read", kwargs)

    def _ai_orm_cfg_read_schema(self):
        return {
            "input": self._orm_cfg_properties("read"),
            "required": ["ids"],
            "output": {"records": OBJECT_LIST},
        }

    def _ai_orm_cfg_create(self, **kwargs):
        return self._orm_cfg_run("create", kwargs)

    def _ai_orm_cfg_create_schema(self):
        return {
            "input": self._orm_cfg_properties("create"),
            "required": ["records"],
            "output": {"created": OBJECT_LIST},
        }

    def _ai_orm_cfg_update(self, **kwargs):
        return self._orm_cfg_run("update", kwargs)

    def _ai_orm_cfg_update_schema(self):
        return {
            "input": self._orm_cfg_properties("update"),
            "required": ["ids", "values"],
            "output": {"updated": OBJECT_LIST},
        }

    def _ai_orm_cfg_archive(self, **kwargs):
        return self._orm_cfg_run("archive", kwargs)

    def _ai_orm_cfg_archive_schema(self):
        return {
            "input": self._orm_cfg_properties("archive"),
            "required": ["ids"],
            "output": {"archived": OBJECT_LIST},
        }

    def _ai_orm_cfg_delete(self, **kwargs):
        return self._orm_cfg_run("delete", kwargs)

    def _ai_orm_cfg_delete_schema(self):
        return {
            "input": self._orm_cfg_properties("delete"),
            "required": ["ids"],
            "output": {"deleted": OBJECT_LIST},
        }

    # ------------------------------------------------------------------
    # What ai.tool asks of a tool
    # ------------------------------------------------------------------

    def _get_tool_definition(self):
        """A tool set up for records tells its arguments from its own settings.

        Odoo 18 has no ``aitool(function=...)`` and no callable schema: the
        definition of such a tool is built here, on the tool record, instead of
        being read once for all from the method.
        """
        if not self.orm_operation:
            return super()._get_tool_definition()
        self.ensure_one()
        schema = getattr(self, f"{self.function_name}_schema")()
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": {
                "type": "object",
                "properties": schema["input"],
                "required": schema["required"],
            },
            "outputSchema": {"type": "object", "properties": schema["output"]},
        }

    def _execute_tool(self, *args, record=None, **kwargs):
        """A tool set up for records runs on its own record: that is where its
        settings are, and where its scope comes from.

        The model of the generic tools is read as an administrator: Odoo 19 reads
        it with sudo for the same reason, and a person who is not an
        administrator cannot read ``ir.model`` here. The function itself still
        runs in the environment of the call, where the access rights of the
        person apply again.
        """
        if self.orm_operation:
            return getattr(self, self.function_name)(*args, **kwargs) or {}
        if self.kind == "generic" and self.function_name.startswith("_ai_orm_"):
            target = self.env[self.sudo().model_id.model]
            return getattr(target, self.function_name)(*args, **kwargs) or {}
        return super()._execute_tool(*args, record=record, **kwargs)
