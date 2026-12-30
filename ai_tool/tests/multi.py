# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from ..tools import aitool


@aitool(
    input_schema={"word": {"type": "string"}},
    output_schema={"answer": {"type": "string"}},
    need="read",
    suffix="_look",
    also=["_ai_test_change"],
    description="Look at it.",
)
def _ai_test_look(self, word=None, **kwargs):
    return {"answer": f"look {word}"}


@aitool(
    input_schema={},
    output_schema={"answer": {"type": "string"}},
    need="write",
    suffix="_change",
)
def _ai_test_change(self, **kwargs):
    return {"answer": "change"}


def make_multi_tool(case):
    """A tool of two functions for the tests of ``case``: ``multi_look``, that
    only reads, and ``multi_change``, that writes."""
    model = type(case.env["ai.tool"])
    for function in (_ai_test_look, _ai_test_change):
        patcher = patch.object(model, function.__name__, function, create=True)
        patcher.start()
        case.addClassCleanup(patcher.stop)
    return case.env["ai.tool"].create(
        {
            "name": "multi",
            "description": "Of the record",
            "model_id": case.env["ir.model"]._get("ai.tool").id,
            "function_name": "_ai_test_look",
            "kind": "generic",
        }
    )
