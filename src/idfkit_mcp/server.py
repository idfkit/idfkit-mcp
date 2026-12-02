"""FastMCP server for idfkit — EnergyPlus model authoring, validation, and simulation."""

from __future__ import annotations

import argparse
import logging
import os
from collections.abc import AsyncIterator, Sequence
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING

from fastmcp import FastMCP

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response

from fastmcp.server.lifespan import lifespan
from fastmcp.server.providers import FileSystemProvider

from idfkit_mcp.app_meta import ClaudeAppDomainMiddleware
from idfkit_mcp.errors import FastMCPToolErrorLogFilter, ToolExecutionMiddleware
from idfkit_mcp.feature import instructions_without_feature, read_switch, switch_off
from idfkit_mcp.uploads import IdfUploadStore

_INSTRUCTIONS = """\
EnergyPlus model authoring via idfkit.

VALIDATION LEVELS — two distinct gates, both required for confidence:
  1. Schema validation (fast, no EnergyPlus required):
       validate_model        — field types, ranges, required fields, reference integrity (schema only)
       check_model_integrity — domain QA: orphan objects, missing controls, boundary mismatches
     Passing these does NOT guarantee a successful simulation.
  2. Runtime validation (requires EnergyPlus installation):
       run_simulation        — executes EnergyPlus; fatal errors mean the model is not simulation-ready
       idfkit://simulation/results — read this resource after every run for the full QA picture:
         unmet hours by zone, end-use energy breakdown, classified warnings, and actionable QA flags

QA LOOP — the recommended agent workflow:
  describe_object_type -> batch_add_objects -> validate_model -> check_model_integrity
  -> save_model -> run_simulation -> read idfkit://simulation/results
  -> fix issues -> run_simulation again -> repeat until qa_flags is empty

VERSION MIGRATION:
  migrate_model  — forward-migrate the loaded model to a newer EnergyPlus version via
                   the IDFVersionUpdater transition binaries. Replaces the in-memory
                   document on success; state.file_path is unchanged, so call
                   save_model(path=...) to persist. If target_version is omitted the
                   tool uses the installed EnergyPlus version; an EnergyPlus install is
                   always required since the transition binaries ship with it.
                   Read idfkit://migration/report for per-step stdout/stderr and the
                   structural diff.
                   Flow: load_model -> migrate_model -> validate_model -> save_model.

RESOURCES (read-only state, read any time):
  idfkit://model/summary                     — version, zones, object counts
  idfkit://model/objects/{type}/{name}       — all field values for one object
  idfkit://model/references/{name}           — bidirectional reference graph
  idfkit://docs/{type}                       — documentation URLs
  idfkit://simulation/results                — post-run QA diagnostics (primary QA signal)
  idfkit://simulation/peak-loads             — peak heating/cooling load decomposition
  idfkit://simulation/objects/{type}/{name}  — one object's linked results (as get_object_results)
  idfkit://migration/report                  — last migrate_model run (per-step logs + diff)

TIPS:
  - Prefer batch_add_objects over repeated add_object calls
  - Call describe_object_type before adding any object to learn required fields
  - get_zone_properties gives a typed summary of zone geometry, surfaces, constructions, and HVAC
  - analyze_peak_loads decomposes facility/zone peaks into components and flags QA issues
  - get_change_log shows recent mutations in the session
  - Remote clients with no shared filesystem can upload a file via the file_manager UI tool,
    then call load_model(upload_name=...) to load it.
"""


@lifespan
async def _configure_logging(_server: FastMCP) -> AsyncIterator[None]:
    """Configure logging for idfkit and the MCP server."""
    log_level = os.getenv("IDFKIT_MCP_LOG_LEVEL", "INFO")
    level = getattr(logging, log_level)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-5s [%(name)s] %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("idfkit").setLevel(level)
    yield


_upload_dir_env = os.environ.get("IDFKIT_MCP_UPLOAD_DIR")
uploads = IdfUploadStore(
    root=Path(_upload_dir_env) if _upload_dir_env else None,
    name="IDFFiles",
    title="Upload an EnergyPlus model",
    description="Drop an .idf or .epJSON file. Then call load_model(upload_name=...) to load it.",
    drop_label="Drop .idf / .epJSON here",
    max_file_size=50 * 1024 * 1024,
)


def _distribution_version(distribution: str) -> str:
    try:
        return metadata.version(distribution)
    except metadata.PackageNotFoundError:
        return "not installed"


_tools = FileSystemProvider(Path(__file__).parent / "tools")


async def _health_check(_request: Request) -> Response:
    """Health check endpoint for load balancer probes."""
    from starlette.responses import JSONResponse

    return JSONResponse({"status": "ok"})


def create_server(*, model_graph: bool | None = None) -> FastMCP:
    """Build the server.

    Args:
        model_graph: Whether the model-knowledge-graph feature is on. ``None`` reads
            ``IDFKIT_MCP_MODEL_GRAPH`` now (see ``idfkit_mcp.feature``); the variable is not read again.
    """
    enabled = read_switch() if model_graph is None else model_graph
    server = FastMCP(
        "idfkit",
        instructions=_INSTRUCTIONS if enabled else instructions_without_feature(_INSTRUCTIONS),
        version=_distribution_version("idfkit-mcp"),
        lifespan=_configure_logging,
        providers=[_tools, uploads],
    )
    if not enabled:
        # First, so that it is the outermost middleware and every later one runs inside its mark.
        switch_off(server)
    server.add_middleware(ToolExecutionMiddleware())
    server.add_middleware(ClaudeAppDomainMiddleware())
    server.custom_route("/health", methods=["GET"])(_health_check)
    return server


mcp = create_server()
logging.getLogger("fastmcp.server.server").addFilter(FastMCPToolErrorLogFilter())


def version_report() -> str:
    """This server's version and the idfkit version it is running against, read from the install.

    Every path that delivers this server to a person has to be able to say which level it runs
    (feature 004, FR-017): the editor plugin fetches it by name at a pinned version, and the hosted
    deployment builds it from a pinned release tag. Both numbers come from the installed
    distributions rather than from a literal, so the answer is what is running and not what somebody
    last typed.
    """
    return f"idfkit-mcp {_distribution_version('idfkit-mcp')} (idfkit {_distribution_version('idfkit')})"


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the idfkit MCP server."""
    parser = argparse.ArgumentParser(description="Run the idfkit MCP server.")
    parser.add_argument(
        "--version",
        action="version",
        version=version_report(),
        help="Print this server's version and the idfkit version it runs against, then exit.",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "sse", "http", "streamable-http"),
        default=os.getenv("IDFKIT_MCP_TRANSPORT", "stdio"),
        help="MCP transport (default: stdio, env: IDFKIT_MCP_TRANSPORT).",
    )
    parser.add_argument(
        "--host",
        default=os.getenv("IDFKIT_MCP_HOST", "127.0.0.1"),
        help="Host for HTTP/SSE transports (env: IDFKIT_MCP_HOST).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("IDFKIT_MCP_PORT", "8000")),
        help="Port for HTTP/SSE transports (env: IDFKIT_MCP_PORT).",
    )
    args = parser.parse_args(argv)
    if args.transport == "streamable-http":
        args.transport = "http"
    return args


def main() -> None:
    """CLI entry point with configurable transport."""
    args = _parse_args()
    kwargs: dict[str, object] = {"transport": args.transport}
    if args.transport != "stdio":
        kwargs["host"] = args.host
        kwargs["port"] = args.port
    mcp.run(**kwargs)  # type: ignore[arg-type]


if __name__ == "__main__":
    main()
