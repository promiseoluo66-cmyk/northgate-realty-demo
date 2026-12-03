"""Safe validation for editable native graphics (Stage 2 Task 2.9).

Graphic geometry is normalized to the project frame. This module deliberately
contains no SVG, HTML, CSS, or script parsing: graphics are data, not markup.
"""
from __future__ import annotations

from copy import deepcopy
import math
import re
from typing import Any


SUPPORTED_GRAPHIC_TYPES = frozenset({"rectangle", "ellipse", "arrow", "frame"})
_BASE_FIELDS = {
    "type", "x", "y", "width", "height", "rotation_deg",
    "opacity", "fill", "stroke", "stroke_width",
}
_ARROW_FIELDS = {"x1", "y1", "x2", "y2"}
_HEX_COLOUR = re.compile(r"^#[0-9A-Fa-f]{6}$")


class GraphicValidationError(ValueError):
    """Raised when an editable graphic is outside the safe data contract."""


def _number(value: Any, field: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GraphicValidationError(f"{field} must be a number.")
    if not math.isfinite(value):
        raise GraphicValidationError(f"{field} must be finite.")
    result = float(value)
    if result < minimum or result > maximum:
        raise GraphicValidationError(
            f"{field} must be between {minimum:g} and {maximum:g}."
        )
    return result


def _colour(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _HEX_COLOUR.fullmatch(value):
        raise GraphicValidationError(f"{field} must be a literal #RRGGBB colour.")
    return value.upper()


def validate_graphic(value: Any) -> dict[str, Any]:
    """Return a validated independent copy of one normalized graphic object."""
    if not isinstance(value, dict):
        raise GraphicValidationError("Graphic must be an object.")

    kind = value.get("type")
    if not isinstance(kind, str) or kind not in SUPPORTED_GRAPHIC_TYPES:
        raise GraphicValidationError("Graphic type is not supported.")

    allowed = _BASE_FIELDS | ({"arrow"} if kind == "arrow" else set())
    unknown = set(value) - allowed
    missing = _BASE_FIELDS - set(value)
    if unknown:
        raise GraphicValidationError(
            "Unsupported graphic fields: " + ", ".join(sorted(map(str, unknown)))
        )
    if missing:
        raise GraphicValidationError(
            "Missing graphic fields: " + ", ".join(sorted(missing))
        )

    result = deepcopy(value)
    result["x"] = _number(value["x"], "x", 0.0, 1.0)
    result["y"] = _number(value["y"], "y", 0.0, 1.0)
    result["width"] = _number(value["width"], "width", 0.000001, 1.0)
    result["height"] = _number(value["height"], "height", 0.000001, 1.0)
    if result["x"] + result["width"] > 1.0 + 1e-12:
        raise GraphicValidationError("Graphic extends beyond the right frame edge.")
    if result["y"] + result["height"] > 1.0 + 1e-12:
        raise GraphicValidationError("Graphic extends beyond the bottom frame edge.")
    result["rotation_deg"] = _number(
        value["rotation_deg"], "rotation_deg", -360.0, 360.0
    )
    result["opacity"] = _number(value["opacity"], "opacity", 0.0, 1.0)
    result["fill"] = _colour(value["fill"], "fill")
    result["stroke"] = _colour(value["stroke"], "stroke")
    result["stroke_width"] = _number(
        value["stroke_width"], "stroke_width", 0.0, 128.0
    )

    if kind == "arrow":
        arrow = value.get("arrow")
        if not isinstance(arrow, dict) or set(arrow) != _ARROW_FIELDS:
            raise GraphicValidationError(
                "Arrow geometry must contain exactly x1, y1, x2 and y2."
            )
        normalized = {
            key: _number(arrow[key], f"arrow.{key}", 0.0, 1.0)
            for key in ("x1", "y1", "x2", "y2")
        }
        if math.isclose(normalized["x1"], normalized["x2"], abs_tol=1e-12) and math.isclose(
            normalized["y1"], normalized["y2"], abs_tol=1e-12
        ):
            raise GraphicValidationError("Arrow endpoints must be different.")
        result["arrow"] = normalized
    elif "arrow" in value:
        raise GraphicValidationError("Arrow geometry is only valid for arrow graphics.")

    return result
