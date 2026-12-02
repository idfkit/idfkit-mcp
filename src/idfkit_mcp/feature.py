"""The model-knowledge-graph switch: ``IDFKIT_MCP_MODEL_GRAPH`` (``on``, the default, or ``off``).

The switch exists for evaluation only (``eval/``); it is not a supported user setting. The harness
measures whether the HVAC-topology and linked-results capabilities help an agent by running the same
tasks against two servers built from one checkout and one lock file. The baseline arm sets
``IDFKIT_MCP_MODEL_GRAPH=off``, and the server then behaves as it did before the feature existed:

- the feature's tools and resource templates are not registered (``FEATURE_TOOLS``,
  ``FEATURE_RESOURCE_TEMPLATES``);
- ``check_model_integrity`` neither runs nor describes its ``hvac_topology`` group;
- the fields the feature added to existing responses are absent (``excluded_when_off``), and
  ``analyze_peak_loads`` lists the output schema it had before them;
- the server instructions do not name the feature's tools or resources.

The variable is read once, when a server is built (``idfkit_mcp.server.create_server``). A server
built with the switch off carries ``ModelGraphOffMiddleware``, which marks every request it serves;
``model_graph_enabled()`` answers for the request being served. Code that runs outside a request,
or under a server built with the switch on, sees the feature enabled.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

import mcp.types as mt
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import Tool

if TYPE_CHECKING:
    from fastmcp import FastMCP

ENV_VAR = "IDFKIT_MCP_MODEL_GRAPH"

FEATURE_TOOLS: frozenset[str] = frozenset({
    "trace_hvac",
    "get_hvac_topology",
    "rename_node",
    "get_object_neighbourhood",
    "get_object_results",
})
"""Tools the feature added (``tools/topology.py``, ``tools/graph.py``, ``tools/results.py``)."""

FEATURE_RESOURCE_TEMPLATES: frozenset[str] = frozenset({
    "idfkit://model/hvac/{loop}",
    "idfkit://simulation/objects/{object_type}/{name}",
})
"""Resource templates the feature added (``tools/resources.py``)."""

_FEATURE_INSTRUCTION_MARKERS = ("idfkit://simulation/objects/", "idfkit://model/hvac/", *sorted(FEATURE_TOOLS))

_enabled: ContextVar[bool] = ContextVar("idfkit_mcp_model_graph", default=True)


def read_switch(environ: Mapping[str, str] | None = None) -> bool:
    """Whether ``IDFKIT_MCP_MODEL_GRAPH`` leaves the feature on. Unset or empty means on.

    Raises:
        ValueError: For any value other than ``on`` or ``off``; a misspelt switch must not silently
            run the other arm of an evaluation.
    """
    raw = (os.environ if environ is None else environ).get(ENV_VAR, "")
    value = raw.strip().lower()
    if value in ("", "on"):
        return True
    if value == "off":
        return False
    msg = f"{ENV_VAR} must be 'on' or 'off', got {raw!r}"
    raise ValueError(msg)


def model_graph_enabled() -> bool:
    """Whether the feature is on for the request being served (see the module docstring)."""
    return _enabled.get()


def excluded_when_off(_value: object) -> bool:
    """Pydantic ``exclude_if`` for a response field the feature added: drop it when the switch is off."""
    return not _enabled.get()


def instructions_without_feature(instructions: str) -> str:
    """The server instructions without the lines that name the feature's tools or resources."""
    kept = [
        line
        for line in instructions.splitlines(keepends=True)
        if not any(marker in line for marker in _FEATURE_INSTRUCTION_MARKERS)
    ]
    return "".join(kept)


class ModelGraphOffMiddleware(Middleware):
    """Serve every request as the server did before the feature (see the module docstring)."""

    async def on_message(self, context: MiddlewareContext[Any], call_next: CallNext[Any, Any]) -> Any:
        token = _enabled.set(False)
        try:
            return await call_next(context)
        finally:
            _enabled.reset(token)

    async def on_list_tools(
        self,
        context: MiddlewareContext[mt.ListToolsRequest],
        call_next: CallNext[mt.ListToolsRequest, Sequence[Tool]],
    ) -> Sequence[Tool]:
        return [_pre_feature_listing(tool) for tool in await call_next(context)]


def _pre_feature_listing(tool: Tool) -> Tool:
    """The listing an existing tool had before the feature changed its description or output schema."""
    if tool.name == "check_model_integrity":
        from idfkit_mcp.tools.integrity import integrity_description

        return tool.model_copy(update={"description": integrity_description(hvac_topology=False)})
    if tool.name == "analyze_peak_loads":
        from idfkit_mcp.tools.peak_loads import pre_feature_output_schema

        return tool.model_copy(update={"output_schema": pre_feature_output_schema()})
    return tool


def switch_off(server: FastMCP) -> None:
    """Make *server* behave as it did before the feature: hide its components, mark its requests."""
    server.disable(names=set(FEATURE_TOOLS), components={"tool"})
    server.disable(names=set(FEATURE_RESOURCE_TEMPLATES), components={"template"})
    server.add_middleware(ModelGraphOffMiddleware())
