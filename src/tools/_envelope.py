"""The one response envelope every tool returns.

Kept in its own module so both `_common` and `session` can import it without a
cycle: `_common` needs the session manager, and `session` needs the envelope.

    success     bool, always present
    error       str, present iff success is False, and must say what to do next
    ...payload  layer-specific keys

A partially successful batch sets ``success=False`` and adds the per-item detail
under ``failed`` / ``property_errors``.
"""

from __future__ import annotations

from typing import Any

__all__ = ["ok", "fail"]


def ok(**payload: Any) -> dict:
    """Build a success envelope."""
    return {"success": True, **payload}


def fail(message: str, **payload: Any) -> dict:
    """Build a failure envelope.

    ``message`` must name what failed and the next action; a bare exception repr
    is not actionable and is rejected here rather than shipped to the client.
    """
    if not message or not str(message).strip():
        raise ValueError("fail() requires a non-empty error message")
    return {"success": False, "error": str(message), **payload}
