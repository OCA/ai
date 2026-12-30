This module is technical, however, it adds some specific functions that might be used in glue modules.

For example, if we want to add on sales a functionality to find the sales on a period, we should do:

```xml
<odoo>
    <record model="ai.tool" id="total_sale_order_tool">
        <field name="name">total_sale_order</field>
        <field
            name="description"
        >Calculate the total amount of sale orders within a date range and optionally for a specific customer.</field>
        <field name="model_id" ref="model_sale_order" />
        <field name="function_name">_mcp_total_sale_order</field>
    </record>
</odoo>
```

```python
from odoo.addons.ai_tool.tools import aitool

class SaleOrder(models.Model):
    _inherit = "sale.order"

    @aitool(
        input_schema={
            "start_date": {"type": "date"},
            "end_date": {"type": "date"},
            "customer_id": {"type": "integer"},
        },
        required_inputs=["start_date", "end_date"],
        output_schema={
            "amount_total": {"type": "number"},
        },
    )
    def _mcp_total_sale_order(self, start_date, end_date, customer_id=None):
        domain = [("date_order", ">=", start_date), ("date_order", "<=", end_date)]
        if customer_id:
            domain.append(("partner_id", "=", customer_id))
        orders = self.read_group(domain, ["amount_total"], [])
        return {
            "amount_total": (orders[0]["amount_total"] or 0) if orders else 0,
        }

```

Be aware that this kind of elements must allways return a dict. All the elements will be defined in output_schema.

Also, for the signature of the functions, all fields must be in the inputs with the exception of record.
This argument is protected and is used to define integrations with automation.
This argument is required in `generic_model` and `record` tools.

On `generic_model`s we are expecting this value because we want to do a specific action with the model.

## Tools with settings

The schema of a tool can be a function of the tool, so that a tool that has
settings tells what it takes from them. Any of `input_schema`, `output_schema` and
`required_inputs` of `@aitool` can be a function that receives the `ai.tool`
record. A tool defined in `ai.tool` itself runs on its own record, so it can read
its settings from `self`.

```python
class AiTool(models.Model):
    _inherit = "ai.tool"

    @aitool(
        input_schema=lambda tool: {"color": {"enum": tool._allowed_colors()}},
        output_schema={},
    )
    def _ai_paint(self, color=None):
        ...
```

When the three depend on the same settings, `function` names a method of the same
model that returns all of them. It is found by name when the tool is described, so
another module can override it. It cannot be combined with the other arguments.

```python
class AiTool(models.Model):
    _inherit = "ai.tool"

    @aitool(function="_ai_paint_schema")
    def _ai_paint(self, color=None):
        ...

    def _ai_paint_schema(self):
        return {
            "input": {"color": {"enum": self._allowed_colors()}},
            "required": ["color"],
            "output": {},
        }
```

## Tools with several functions

A tool is one function, but a function can bring others with it, so that one
record of `ai.tool` gives the AI several tools that belong together. `also` names
the other methods of the model, each declared with its own `@aitool`. The AI
sees one tool for each function, named after the record plus the `suffix` of the
function, and told by the `description` of the function (the record's, if it has
none).

```python
class AiTool(models.Model):
    _inherit = "ai.tool"

    @aitool(need="read", suffix="_read", also=["_ai_form_fill"], description="...")
    def _ai_form_read(self, model=None):
        ...

    @aitool(need="write", suffix="_fill", description="...")
    def _ai_form_fill(self, model=None):
        ...
```

For a record named `form` they are `form_read` and `form_fill`. Each function has
its own `need`, so a scope allows them one by one. Code that finds a tool by the
name the AI used goes through `ai.tool._ai_pick(name)`, and the list of what
to offer comes from `_get_tool_definitions()`. What is approved or confirmed by
the person is set on the record, so it covers all its functions.

## AI calls

Every tool runs through `ai.tool._execute_tool` and `_get_tool_definition`, which mark the
environment as an AI call, with the context key `ai_call`. While it is marked, `res.users._get_group_ids()` goes through
the hook `_ai_restrict_group_ids()`, so another module can give the AI fewer groups than
the person has. The caches that depend on the groups of the user (model access and record
rules) are kept apart from those of the person. The hook returns every group by default.

During an AI call the record rules of the person apply too: dropping a group can lift
its rule, and the AI must never see more than the person.
Rules that read the groups of `user` get the ones the scopes leave.
An excluded group (`groups="!x"`) is looked up in the groups of the person.

A caller can narrow a call with scopes by putting their ids in the context key `ai_scope_ids`.
The key only narrows: it never gives what the person does not have.
