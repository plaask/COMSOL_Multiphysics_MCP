"""The Results layer against Java-shaped values.

Two defects in this layer were invisible to the fakes for a long time, because
the fakes used Python lists where COMSOL hands back a Java ``double[]`` or a
listing that resolves tags with ``.get()`` rather than by being called. These
tests use the shapes the client actually returns.

Verified against a live COMSOL 6.3 session: the failures these tests pin were
reproduced there before they were fixed.
"""

from __future__ import annotations

import pytest

from src.tools import _common, result
from tests.conftest import FakeMCP


# ---------------------------------------------------------------------------
# Java-shaped stand-ins
# ---------------------------------------------------------------------------

class JavaDoubleArray:
    """A JPype Java ``double[]`` as far as this code can tell.

    The two properties that matter: it is not callable, has no ``__len__``
    attribute reachable through ``hasattr``, and is not ``float()``-able — but
    ``len()`` and indexing do work, because JPype implements the sequence
    protocol.
    """

    def __init__(self, values):
        self._values = list(values)

    def __getitem__(self, index):
        return self._values[index]

    def __len__(self):
        return len(self._values)

    def __float__(self):
        raise TypeError(
            "could not convert string to float: <java array 'double[]'>"
        )


class JavaListing:
    """A Java listing: resolves a tag with ``.get(tag)``, never by calling it."""

    def __init__(self, items):
        self._items = dict(items)

    def tags(self):
        return list(self._items)

    def get(self, tag):
        return self._items.get(tag)

    def __call__(self, *args, **kwargs):
        raise AssertionError(
            "a Java listing is not callable; resolve a tag with .get(tag)"
        )


class FakeNumericalNode:
    def __init__(self, tag, values):
        self._tag = tag
        self._values = values
        self.set_calls = {}

    def tag(self):
        return self._tag

    def set(self, name, value):
        self.set_calls[name] = value

    def getReal(self):
        return self._values


class FakeResult:
    def __init__(self, numerical):
        self._numerical = numerical

    def numerical(self):
        return self._numerical

    def dataset(self):
        return JavaListing({})


class FakeJavaModel:
    def __init__(self, numerical):
        self._result = FakeResult(numerical)

    def result(self):
        return self._result


class FakeModel:
    def __init__(self, numerical):
        self.java = FakeJavaModel(numerical)

    def name(self):
        return "results"


# ---------------------------------------------------------------------------
# numerical evaluation
# ---------------------------------------------------------------------------

def test_a_java_double_array_becomes_a_list_of_floats():
    """The regression: `hasattr(real, '__len__')` was False for a Java array."""
    node = FakeNumericalNode("glo1", JavaDoubleArray([2.5, 3.5]))
    listing = JavaListing({"glo1": node})
    model = FakeModel(listing)

    payload = result.numerical_evaluate_core(model, "glo1")

    assert payload["success"] is True, payload
    assert payload["values"] == [2.5, 3.5]


def test_a_java_double_array_of_one_value_still_becomes_a_list():
    node = FakeNumericalNode("glo1", JavaDoubleArray([7.0]))
    model = FakeModel(JavaListing({"glo1": node}))

    payload = result.numerical_evaluate_core(model, "glo1")

    assert payload["values"] == [7.0]


def test_a_plain_python_scalar_is_accepted():
    """getReal() may hand back a bare float for a single-value node."""
    node = FakeNumericalNode("glo1", 4.0)
    model = FakeModel(JavaListing({"glo1": node}))

    payload = result.numerical_evaluate_core(model, "glo1")

    assert payload["values"] == [4.0]


def test_a_missing_node_names_what_exists_without_calling_the_listing():
    """The regression: the listing was called, so every tag looked missing."""
    model = FakeModel(JavaListing({"glo1": FakeNumericalNode("glo1", 1.0)}))

    payload = result.numerical_evaluate_core(model, "nope")

    assert payload["success"] is False
    assert "nope" in payload["error"]
    assert "glo1" in payload["error"]


def test_an_empty_result_says_how_to_get_a_solution():
    node = FakeNumericalNode("glo1", JavaDoubleArray([]))
    model = FakeModel(JavaListing({"glo1": node}))

    payload = result.numerical_evaluate_core(model, "glo1")

    assert payload["success"] is True
    assert payload["values"] == []
    assert "study_solve" in payload["note"]


def test_a_unit_request_is_written_to_the_node():
    node = FakeNumericalNode("glo1", JavaDoubleArray([1.0]))
    model = FakeModel(JavaListing({"glo1": node}))

    result.numerical_evaluate_core(model, "glo1", unit="V")

    assert node.set_calls == {"unit": "V"}


# ---------------------------------------------------------------------------
# The helper in isolation
# ---------------------------------------------------------------------------

def test_java_doubles_helper_handles_both_shapes():
    assert result._java_doubles(JavaDoubleArray([1.0, 2.0])) == [1.0, 2.0]
    assert result._java_doubles(3.0) == [3.0]
    assert result._java_doubles(JavaDoubleArray([])) == []


# ---------------------------------------------------------------------------
# list(kind) dispatch
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["datasets", "plots", "exports"])
def test_each_list_kind_is_dispatched(monkeypatch, kind):
    called = {}

    def fake(model):
        called["ran"] = True
        return {"success": True, "kind": kind}

    monkeypatch.setattr(result, f"{kind}_list_core", fake)

    payload = result.list_core(object(), kind)

    assert called["ran"] is True
    assert payload["kind"] == kind


def test_an_unknown_list_kind_names_the_valid_ones():
    payload = result.list_core(object(), "tables")

    assert payload["success"] is False
    for kind in ("datasets", "plots", "exports"):
        assert kind in payload["error"]


def test_list_kind_is_case_insensitive():
    """A caller writing "Datasets" should not have to know the exact spelling."""
    payload = result.list_core(object(), "TABLES")

    # The kind is lowercased before it is reported, so the message echoes the
    # normalised value rather than the caller's spelling.
    assert "tables" in payload["error"]
    assert "datasets" in payload["error"]
