"""COMSOL MCP Server - entry point.

Tool registration lives in ``src.tools.LAYERS``, whose order follows the Model
Builder tree. This module only builds the server, registers the domains and
resources, and picks a transport.
"""

import logging
import os

from mcp.server.fastmcp import FastMCP

from .tools import LAYERS
from .resources.model_resources import register_model_resources
from .tools.session import session_manager

logging.basicConfig(level=logging.INFO)
# MPh logs at INFO while the JVM starts, which deadlocks with JPype (reproduced on
# Windows + COMSOL 6.3), so its logger is quietened before anything imports it.
logging.getLogger("mph").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

# Conventions that hold for every tool, stated once here instead of repeated in
# 83 docstrings. The three addressing arguments alone were 138 near-identical
# lines, and the return envelope was described 83 times.
INSTRUCTIONS = """\
Tool names are `<layer>_<object>_<action>`. The layer is a branch of the COMSOL
Model Builder — session, model, global, geometry, material, physics, mesh,
study, result — or one of `node`, `catalog`, `audit`, `docs`. A physics topic is
a value of `physics_type`, never part of a name.

Every tool accepts three addressing arguments, all optional:

  model_name      default: the session's current model
  component_name  default: the component's first, by tag
  geometry_name   default: that component's first geometry

Omit them unless a model has several. A missing model returns an error naming
`session_start` rather than raising.

Responses are dicts with `success`. On success they carry the requested data; on
failure `success` is false and `error` says what to do next. A property write
that COMSOL rejected is always reported under `property_errors` — never
swallowed — because a node that silently ignored its value is worse than a
failed call.

`node_create` / `node_get` / `node_set` / `node_delete` address any node of any
branch by path: `geometry/geom1/blk1`, `physics/lb/es2/er1`,
`result/numerical/gev1`, `solver/sol1/t1`."""


def build_server(name: str = "COMSOL MCP") -> FastMCP:
    """Create the server with every tool and resource registered."""
    mcp = FastMCP(name, instructions=INSTRUCTIONS)
    for register in LAYERS:
        register(mcp)
    register_model_resources(mcp)
    logger.info("Registered %d tool domains and the model resources", len(LAYERS))
    return mcp


def main() -> None:
    """Run the MCP server."""
    logger.info("Starting COMSOL MCP Server...")
    mcp = build_server()

    transport = os.environ.get("COMSOL_MCP_TRANSPORT", "stdio").strip().lower()

    if transport == "stdio":
        # The stdio transport immediately spawns a thread blocked on stdin (fd 0),
        # and JPype's startJVM deadlocks forever while fd 0 is read by another
        # thread, so the JVM must start before mcp.run() (reproduced on Windows +
        # COMSOL 6.3).
        logger.info("COMSOL pre-start: %s", session_manager.start())
    else:
        mcp.settings.host = os.environ.get("COMSOL_MCP_HOST", "127.0.0.1")
        mcp.settings.port = int(os.environ.get("COMSOL_MCP_PORT", "8765"))
        logger.info(
            "HTTP transport %r on %s:%s (COMSOL starts lazily on the first tool call)",
            transport, mcp.settings.host, mcp.settings.port,
        )

    mcp.run(transport=transport)


if __name__ == "__main__":
    main()
