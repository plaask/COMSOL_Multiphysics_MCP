"""Shared test fixtures.

The `FakeMCP` here replaces six near-identical copies that used to live in
individual test modules. It records tools by name *and* keeps their annotations,
so `tests/test_architecture.py` can assert that every tool is annotated.

None of this needs a COMSOL installation: the tools are exercised against
hand-written fakes of the Java API surface they touch.
"""

from __future__ import annotations

import pytest


class FakeMCP:
    """Minimal stand-in for FastMCP that records tools and their annotations."""

    def __init__(self):
        self.tools = {}
        self.annotations = {}

    def tool(self, name=None, **kwargs):
        """Return a decorator that records the function and its annotations."""
        annotations = kwargs.get("annotations")

        def decorator(function):
            registered = name or function.__name__
            self.tools[registered] = function
            self.annotations[registered] = annotations
            return function

        return decorator


@pytest.fixture
def fake_mcp():
    """A fresh FakeMCP."""
    return FakeMCP()


def register_all(mcp):
    """Register every layer into a FakeMCP and return the tool dict."""
    from src.tools import LAYERS

    for register in LAYERS:
        register(mcp)
    return mcp.tools
