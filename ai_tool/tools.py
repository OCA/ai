# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.orm.decorators import attrsetter


def _resolve(value, tool):
    value = value(tool) if callable(value) else value
    return value or {}


# What a tool may need to do, from the least to the most. "method" is apart: it
# runs code that the other three do not describe.
NEEDS = ("read", "write", "delete", "method")


def aitool(
    input_schema=None,
    output_schema=None,
    required_inputs=None,
    *,
    function=None,
    need=None,
):
    """Declare a method as an AI tool.

    ``input_schema`` and ``output_schema`` are the properties of the JSON schema of
    the arguments and of the answer, and ``required_inputs`` the names of the
    arguments the call needs. Any of the three can be a function of the tool (the
    ``ai.tool`` record), so that a tool with settings tells what it takes from
    them: the fields it may use, the values a field accepts...

    Instead of them, ``function`` can name a method of the same model that returns
    ``{"input": ..., "required": [...], "output": ...}``, the same three things.
    It is found by name when the tool is described, so another module can
    override it.

    ``need`` says what the tool does to the data (one of ``NEEDS``), so that a
    scope that only lets the AI read can leave it out. Without it the tool is not
    limited by the ceiling of a scope.
    """
    if need is not None and need not in NEEDS:
        raise ValueError(f"need must be one of {NEEDS}, not {need!r}")

    def schema(tool):
        if function:
            return getattr(tool._get_target(), function)()
        return {
            "input": _resolve(input_schema, tool),
            "required": _resolve(required_inputs, tool),
            "output": _resolve(output_schema, tool),
        }

    def decorate(method):
        attrsetter("_ai_tool", schema)(method)
        return attrsetter("_ai_need", need)(method)

    return decorate
