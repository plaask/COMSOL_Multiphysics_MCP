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


def build_server(name: str = "COMSOL MCP") -> FastMCP:
    """Create the server with every tool and resource registered."""
    mcp = FastMCP(name)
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
