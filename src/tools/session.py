"""Session: the COMSOL process the server talks to.

This layer is the JVM and the MPh client, one level above any model file. Nothing
here touches a model tree.

Two ordering constraints are load-bearing and explained where they are enforced:

* The JVM must be started before ``mcp.run()`` on the stdio transport, because
  the transport immediately blocks a thread on stdin (fd 0) and JPype's
  ``startJVM`` deadlocks while fd 0 is being read elsewhere.
* Starting and connecting block, so both run in a worker thread to keep the event
  loop responsive.
"""

from __future__ import annotations

import os
from typing import Optional

import anyio
import mph
import mph.session as mph_session
from mcp.server.fastmcp import FastMCP

from ._annotations import DESTROY, READ, WRITE
from ._envelope import fail, ok


class SessionManager:
    """Singleton manager for the COMSOL client session."""

    _instance: Optional["SessionManager"] = None
    _client: Optional[mph.Client] = None
    _models: dict[str, mph.Model] = {}
    _current_model: Optional[str] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    @property
    def client(self) -> Optional[mph.Client]:
        return self._client

    @property
    def is_connected(self) -> bool:
        return self._client is not None

    @property
    def current_model(self) -> Optional[str]:
        return self._current_model

    @property
    def models(self) -> dict[str, mph.Model]:
        return self._models.copy()

    def start(self, cores: Optional[int] = None, version: Optional[str] = None,
              products: Optional[list[str]] = None) -> dict:
        """Start a COMSOL client session."""
        # Several COMSOL installations may coexist; COMSOL_MCP_VERSION selects
        # the default back-end when no version is given.
        version = version or os.environ.get("COMSOL_MCP_VERSION") or None

        if self._client is not None:
            try:
                self._client.clear()
                self._models.clear()
                self._current_model = None
                return ok(
                    version=self._client.version,
                    cores=self._client.cores,
                    standalone=self._client.standalone,
                    message="Cleared the existing session and it is ready.",
                )
            except Exception:
                self._client = None
                self._models.clear()
                self._current_model = None

        if self._client is None:
            try:
                if mph_session.client is not None:
                    self._client = mph_session.client
                    return ok(
                        version=self._client.version,
                        cores=self._client.cores,
                        standalone=self._client.standalone,
                        message="Reused the client already present in the MPh session.",
                    )
            except Exception:
                pass

            try:
                kwargs = {"cores": cores, "version": version}
                if products:
                    kwargs["products"] = products
                self._client = mph.Client(
                    **{k: v for k, v in kwargs.items() if v is not None}
                )
                return ok(
                    version=self._client.version,
                    cores=self._client.cores,
                    standalone=self._client.standalone,
                )
            except Exception as exc:
                return fail(
                    f"Failed to start COMSOL: {exc}. Check that a licensed COMSOL "
                    "installation is on the path, and pass version='6.3' when "
                    "several are installed."
                )
        return fail("Unexpected session state; call session_start again.")

    def connect(self, port: int, host: str = "localhost") -> dict:
        """Connect to a remote COMSOL server."""
        if self._client is not None:
            return fail(
                "A COMSOL session is already running. Call session_disconnect first."
            )
        try:
            if mph_session.client is not None:
                self._client = mph_session.client
                return ok(
                    version=self._client.version,
                    port=port,
                    host=host,
                    message="Reused the client already present in the MPh session.",
                )
        except Exception:
            pass
        try:
            self._client = mph.Client(port=port, host=host)
            return ok(version=self._client.version, port=port, host=host)
        except Exception as exc:
            return fail(
                f"Failed to connect to {host}:{port}: {exc}. Confirm that a COMSOL "
                "server is listening on that port and that a license is available."
            )

    def disconnect(self) -> dict:
        """Disconnect and clear the session."""
        if self._client is None:
            return ok(message="No active session.")
        try:
            self._client.clear()
        except Exception:
            pass
        self._client = None
        self._models.clear()
        self._current_model = None
        try:
            mph_session.client = None
            mph_session.server = None
            mph_session.thread = None
        except Exception:
            pass
        return ok(message="Session disconnected and the client was destroyed.")

    def get_status(self) -> dict:
        """Report the current session state."""
        if self._client is None:
            return ok(connected=False, message="No active COMSOL session.")

        model_entries = []
        for name in self._client.names():
            entry = {"name": name}
            if name in self._models:
                model = self._models[name]
                try:
                    entry["file"] = model.file()
                except Exception:
                    entry["file"] = None
            model_entries.append(entry)

        return ok(
            connected=True,
            version=self._client.version,
            cores=self._client.cores,
            standalone=self._client.standalone,
            models=model_entries,
            current_model=self._current_model,
        )

    def add_model(self, model: mph.Model) -> str:
        """Track a model and make it current when nothing else is."""
        name = model.name()
        self._models[name] = model
        if self._current_model is None:
            self._current_model = name
        return name

    def get_model(self, name: Optional[str] = None) -> Optional[mph.Model]:
        """Return a model by name, or the current model."""
        if name is None:
            name = self._current_model
        return self._models.get(name)

    def set_current_model(self, name: str) -> bool:
        """Make a tracked model current."""
        if name in self._models:
            self._current_model = name
            return True
        return False

    def remove_model(self, name: str) -> bool:
        """Untrack a model and remove it from the client."""
        if name in self._models and self._client is not None:
            try:
                self._client.remove(self._models[name])
                del self._models[name]
                if self._current_model == name:
                    self._current_model = next(iter(self._models.keys()), None)
                return True
            except Exception:
                pass
        return False


session_manager = SessionManager()


def register(mcp: FastMCP) -> None:
    """Register the session_* tools."""

    @mcp.tool(annotations=WRITE)
    async def session_start(
        cores: Optional[int] = None,
        version: Optional[str] = None,
        products: Optional[list[str]] = None,
    ) -> dict:
        """Start a local COMSOL client session.

        An already-running session is cleared first, so this also serves as a
        reset. Starting the JVM blocks, so it runs in a worker thread.

        Args:
            cores: Processor cores to use (default: all available)
            version: COMSOL version, e.g. '6.3' (default: $COMSOL_MCP_VERSION,
                else the latest installed)
            products: Products to load, e.g. ["ACDC"], ["ACDC", "CADImport"]
                (default: every available product)

        Returns:
            Session version, core count and mode.
        """
        return await anyio.to_thread.run_sync(
            lambda: session_manager.start(cores=cores, version=version,
                                          products=products)
        )

    @mcp.tool(annotations=WRITE)
    async def session_connect(port: int, host: str = "localhost") -> dict:
        """Connect to a remote COMSOL server.

        Args:
            port: Port the COMSOL server listens on
            host: Server hostname or IP (default: 'localhost')

        Returns:
            Session version and endpoint.
        """
        return await anyio.to_thread.run_sync(
            lambda: session_manager.connect(port=port, host=host)
        )

    @mcp.tool(annotations=DESTROY)
    def session_disconnect() -> dict:
        """Disconnect and destroy the client, clearing every loaded model.

        Unsaved in-memory edits are lost. Call ``model_save`` or
        ``model_save_version`` first.

        Returns:
            Confirmation.
        """
        return session_manager.disconnect()

    @mcp.tool(annotations=READ)
    def session_status() -> dict:
        """Report the current session: connection, version, loaded models.

        Returns:
            Session state with every loaded model and which one is current.
        """
        return session_manager.get_status()
