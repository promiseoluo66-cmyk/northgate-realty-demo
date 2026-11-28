"""Contract tests for editable native graphics (Task 2.9).

These tests are intentionally added before the implementation. The public
validator contract is validate_graphic(value) -> normalized dict.
"""
import copy
import math

import pytest

from graphics import (
    GraphicValidationError,
    SUPPORTED_GRAPHIC_TYPES,
    validate_graphic,
)


def valid_graphic(kind="rectangle"):
    value = {
        "type": kind,
        "x": 0.1,
        "y": 0.2,
        "width": 0.5,
        "height": 0.3,
        "rotation_deg": 0,
        "opacity": 1,
        "fill": "#336699",
        "stroke": "#FFFFFF",
        "stroke_width": 4,
    }
    if kind == "arrow":
        value["arrow"] = {"x1": 0.0, "y1": 0.0, "x2": 1.0, "y2": 1.0}
    return value


def test_supported_graphic_types_are_exactly_the_approved_set():
    assert SUPPORTED_GRAPHIC_TYPES == frozenset(
        {"rectangle", "ellipse", "arrow", "frame"}
    )
    for kind in SUPPORTED_GRAPHIC_TYPES:
        assert validate_graphic(valid_graphic(kind))["type"] == kind


def test_validation_returns_an_independent_normalized_value():
    original = valid_graphic()
    result = validate_graphic(original)
    assert result == original
    assert result is not original
    result["x"] = 0.8
    assert original["x"] == 0.1


@pytest.mark.parametrize("field,value", [
    ("x", float("nan")),
    ("y", float("inf")),
    ("width", float("-inf")),
    ("rotation_deg", float("nan")),
    ("opacity", float("nan")),
    ("stroke_width", float("inf")),
])
def test_non_finite_numbers_are_rejected(field, value):
    graphic = valid_graphic()
    graphic[field] = value
    with pytest.raises(GraphicValidationError):
        validate_graphic(graphic)


@pytest.mark.parametrize("field,value", [
    ("x", -0.01), ("x", 1.0), ("y", -0.01), ("y", 1.0),
    ("width", 0), ("width", 1.01), ("height", 0), ("height", 1.01),
    ("rotation_deg", 361), ("rotation_deg", -361),
    ("opacity", -0.01), ("opacity", 1.01),
    ("stroke_width", -1), ("stroke_width", 129),
])
def test_geometry_and_style_bounds_are_enforced(field, value):
    graphic = valid_graphic()
    graphic[field] = value
    with pytest.raises(GraphicValidationError):
        validate_graphic(graphic)


@pytest.mark.parametrize("graphic", [
    {**valid_graphic(), "x": 0.8},
    {**valid_graphic(), "y": 0.8},
])
def test_graphic_rectangle_must_remain_inside_the_project_frame(graphic):
    with pytest.raises(GraphicValidationError):
        validate_graphic(graphic)


@pytest.mark.parametrize("field,value", [
    ("fill", "url(https://example.test/x)"),
    ("fill", "red;system()"),
    ("stroke", "<svg onload=alert(1)>"),
    ("stroke", "#12GG00"),
])
def test_colours_accept_only_literal_supported_hex_values(field, value):
    graphic = valid_graphic()
    graphic[field] = value
    with pytest.raises(GraphicValidationError):
        validate_graphic(graphic)


def test_closed_schema_rejects_unknown_fields_and_markup():
    graphic = valid_graphic()
    graphic["onclick"] = "alert(1)"
    with pytest.raises(GraphicValidationError):
        validate_graphic(graphic)

    graphic = valid_graphic()
    graphic["svg"] = "<svg><script>alert(1)</script></svg>"
    with pytest.raises(GraphicValidationError):
        validate_graphic(graphic)


def test_arrow_requires_bounded_nonzero_endpoints():
    graphic = valid_graphic("arrow")
    graphic["arrow"] = {"x1": 0.2, "y1": 0.3, "x2": 0.2, "y2": 0.3}
    with pytest.raises(GraphicValidationError):
        validate_graphic(graphic)

    graphic = valid_graphic("arrow")
    graphic["arrow"]["x2"] = 1.1
    with pytest.raises(GraphicValidationError):
        validate_graphic(graphic)


def test_non_arrow_shapes_reject_arrow_only_geometry():
    graphic = valid_graphic("rectangle")
    graphic["arrow"] = {"x1": 0, "y1": 0, "x2": 1, "y2": 1}
    with pytest.raises(GraphicValidationError):
        validate_graphic(graphic)


def test_booleans_are_not_accepted_as_numeric_geometry():
    graphic = valid_graphic()
    graphic["x"] = True
    with pytest.raises(GraphicValidationError):
        validate_graphic(graphic)
