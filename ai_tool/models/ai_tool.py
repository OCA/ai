# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import date

from odoo import fields, models
from odoo.exceptions import AccessError
from odoo.tools.mail import html_sanitize, plaintext2html

from ..tools import aitool

try:
    import markdown
except ImportError:
    markdown = None


class AiTool(models.Model):
    _name = "ai.tool"
    _description = "AI Tool"

    name = fields.Char(required=True)
    description = fields.Text()
    model_id = fields.Many2one(
        "ir.model", readonly=True, required=True, ondelete="cascade"
    )
    function_name = fields.Char(readonly=True, required=True)
    kind = fields.Selection(
        [
            ("generic", "Generic"),
            ("generic_model", "Generic but requires a record to work"),
            ("record", "Record"),
        ],
        readonly=True,
        required=True,
        default="record",
    )

    def _get_model_name(self):
        # Regular users cannot read ir.model, and the technical name is not
        # sensitive. The tool itself still runs with the current user.
        self.ensure_one()
        return self.sudo().model_id.model

    def _get_target(self):
        """What the function of the tool is called on. A tool defined in this model
        runs on its own record, which is where its settings are; the others run on
        the model."""
        self.ensure_one()
        model_name = self._get_model_name()
        return self if model_name == self._name else self.env[model_name]

    def _ai_bound(self):
        """``self`` as an AI call sees it. Every way into a tool goes through here, so
        no entry point has to remember the context key."""
        return self.with_context(ai_call=True)

    def _ai_functions(self):
        """``{name the AI calls: method}`` of the tool. Usually one, the tool; a
        function that declares ``also`` brings the others, named after the tool."""
        self.ensure_one()
        target = self._get_target()
        main = getattr(target, self.function_name, None)
        methods = [self.function_name, *getattr(main, "_ai_also", ())]
        methods = [method for method in methods if self._ai_function_enabled(method)]
        return {
            self.name + getattr(getattr(target, method, None), "_ai_suffix", ""): method
            for method in methods
        }

    def _ai_function_enabled(self, method):
        """Whether the tool gives this function: a function of the others can be
        left out by the settings of the tool."""
        return True

    def _ai_call_name(self):
        """What the AI calls the function this tool is bound to by ``_ai_pick``
        (the main one when it is not)."""
        self.ensure_one()
        functions = self._ai_functions()
        name = self.env.context.get("ai_function")
        return name if name in functions else next(iter(functions))

    def _ai_method(self):
        """The name of the method of the function this tool is bound to."""
        self.ensure_one()
        return self._ai_functions()[self._ai_call_name()]

    def _ai_function(self):
        return getattr(self._get_target(), self._ai_method())

    def _ai_pick(self, name):
        """The tool of these bound to the function the AI calls ``name``: empty if
        there is none. Every way in that finds a tool by the name the AI used goes
        through here."""
        for tool in self:
            if name in tool._ai_functions():
                return tool.with_context(ai_function=name)
        return self.browse()

    def _ai_picks(self):
        """The tool once for each of its functions that the scopes allow, bound to
        it."""
        self.ensure_one()
        picks = (self.with_context(ai_function=name) for name in self._ai_functions())
        return [tool for tool in picks if tool._ai_allowed()]

    def _ai_description(self):
        """What the AI is told the function this tool is bound to does."""
        self.ensure_one()
        description = self._ai_function()._ai_description
        if callable(description):
            description = description(self)
        return description or self.description

    def _ai_need(self):
        """What this tool does to the data: one of ``tools.NEEDS``, or ``None``
        when it does not say, which no scope limits."""
        self.ensure_one()
        return getattr(self._ai_function(), "_ai_need", None)

    def _ai_allowed(self):
        """Whether the scopes of the call let this tool be offered and run. A tool
        with several functions is allowed while one of them is."""
        self.ensure_one()
        if self.env.context.get("ai_function"):
            return not self.env["ai.scope"]._ceiling_refusal(self._ai_need())
        return bool(self._ai_picks())

    def _get_tool_definitions(self):
        """The definition of each function of these tools that the scopes allow."""
        return [
            pick._get_tool_definition() for tool in self for pick in tool._ai_picks()
        ]

    def _get_tool_definition(self):
        tool = self._ai_bound()
        function = tool._ai_function()
        parts = function._ai_tool(tool)
        return {
            "name": tool._ai_call_name(),
            "description": tool._ai_description(),
            "inputSchema": {
                "type": "object",
                "properties": parts["input"],
                "required": parts.get("required") or [],
            },
            "outputSchema": {"type": "object", "properties": parts["output"]},
        }

    @aitool(
        input_schema={},
        output_schema={
            "date": {"type": "string", "format": "date"},
        },
    )
    def _ai_get_date(self):
        return {"date": date.today().isoformat()}

    @aitool(
        input_schema={
            "message": {"type": "string"},
        },
        required_inputs=["message"],
        output_schema={},
        need="write",
    )
    def _ai_post_message(self, message=None, record=None, **kwargs):
        if not record or not record.exists():
            raise ValueError("Record must be provided and exist to post a message")
        record.message_post(body=self._ai_post_message_parse_body(message))
        return {}

    def _ai_post_message_parse_body(self, message):
        """
        Using markdown library if available to convert markdown to html,
        otherwise using plaintext2html as fallback
        """
        if markdown:
            return html_sanitize(markdown.markdown(message))
        return plaintext2html(message)

    def _execute_tool(self, *args, record=None, **kwargs):
        tool = self._ai_bound()
        method = tool._ai_method()
        refusal = tool.env["ai.scope"]._ceiling_refusal(tool._ai_need())
        if refusal:
            raise AccessError(refusal)
        if record:
            # The record carries its own environment: bring it into the call's.
            record = record.with_context(ai_call=True)
        if tool.kind == "generic":
            return getattr(tool._get_target(), method)(*args, **kwargs)
        if not record:
            raise ValueError("Record must be provided for non-generic tools")
        if tool.kind == "generic_model":
            return getattr(tool.env[tool._get_model_name()], method)(
                *args, record=record, **kwargs
            )
        elif record._name != tool._get_model_name():
            raise ValueError(
                f"Record model {record._name} does not match tool "
                f"model {tool._get_model_name()}"
            )
        return getattr(record, method)(*args, **kwargs) or {}
