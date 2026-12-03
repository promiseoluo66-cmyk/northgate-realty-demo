"""Strict parser for untrusted, text-only 3D .cube LUT files.

Only the bounded 3D subset used by the editor is accepted. This module does
not load files from paths; callers pass the exact uploaded/downloaded bytes.
"""
from __future__ import annotations

import math
import re
from typing import Any

MAX_CUBE_FILE_BYTES = 16 * 1024 * 1024
MAX_CUBE_LINE_BYTES = 512
MIN_CUBE_SIZE = 2
MAX_CUBE_SIZE = 65
MIN_CUBE_VALUE = -16.0
MAX_CUBE_VALUE = 16.0

_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")


class CubeLutError(ValueError):
    """Raised when an uploaded .cube LUT is malformed or outside safe bounds."""


def _numbers(parts: list[str], *, line_number: int, label: str) -> tuple[float, float, float]:
    if len(parts) != 3 or any(not _NUMBER.fullmatch(part) for part in parts):
        raise CubeLutError(f"Line {line_number}: {label} must contain exactly three decimal numbers.")
    values = tuple(float(part) for part in parts)
    if not all(math.isfinite(value) for value in values):
        raise CubeLutError(f"Line {line_number}: {label} values must be finite.")
    if any(value < MIN_CUBE_VALUE or value > MAX_CUBE_VALUE for value in values):
        raise CubeLutError(f"Line {line_number}: {label} values must be between -16 and 16.")
    return values


def parse_cube_lut(payload: bytes | bytearray | memoryview) -> dict[str, Any]:
    """Parse and validate a bounded 3D .cube LUT, returning normalized metadata."""
    if not isinstance(payload, (bytes, bytearray, memoryview)):
        raise CubeLutError("LUT content must be supplied as bytes.")
    raw = bytes(payload)
    if not raw:
        raise CubeLutError("LUT file is empty.")
    if len(raw) > MAX_CUBE_FILE_BYTES:
        raise CubeLutError("LUT file exceeds the 16 MiB limit.")
    if b"\x00" in raw:
        raise CubeLutError("LUT file must be text and cannot contain NUL bytes.")
    if raw.startswith(b"\xef\xbb\xbf"):
        raise CubeLutError("UTF-8 byte-order marks are not supported.")
    try:
        source = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise CubeLutError("LUT file must contain valid UTF-8 text.") from exc

    size: int | None = None
    title: str | None = None
    domain_min: tuple[float, float, float] | None = None
    domain_max: tuple[float, float, float] | None = None
    values: list[tuple[float, float, float]] = []
    data_started = False

    for line_number, raw_line in enumerate(source.splitlines(), start=1):
        if len(raw_line.encode("utf-8")) > MAX_CUBE_LINE_BYTES:
            raise CubeLutError(f"Line {line_number}: line exceeds the 512-byte limit.")
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        directive = parts[0]

        if directive == "TITLE":
            if data_started or title is not None or len(parts) < 2:
                raise CubeLutError(f"Line {line_number}: TITLE is misplaced or duplicated.")
            match = re.fullmatch(r'TITLE\s+"([^"\r\n]{1,128})"', line)
            if not match:
                raise CubeLutError(f"Line {line_number}: TITLE must be one quoted string of at most 128 characters.")
            title = match.group(1)
            continue

        if directive == "LUT_3D_SIZE":
            if data_started or size is not None or len(parts) != 2 or not parts[1].isdigit():
                raise CubeLutError(f"Line {line_number}: LUT_3D_SIZE is invalid, misplaced or duplicated.")
            size = int(parts[1])
            if not MIN_CUBE_SIZE <= size <= MAX_CUBE_SIZE:
                raise CubeLutError(f"Line {line_number}: LUT_3D_SIZE must be between 2 and 65.")
            continue

        if directive in {"DOMAIN_MIN", "DOMAIN_MAX"}:
            if data_started:
                raise CubeLutError(f"Line {line_number}: domain headers must precede LUT data.")
            if size is None:
                raise CubeLutError(f"Line {line_number}: LUT_3D_SIZE must precede domain headers.")
            if directive == "DOMAIN_MIN":
                if domain_min is not None:
                    raise CubeLutError(f"Line {line_number}: DOMAIN_MIN is duplicated.")
                domain_min = _numbers(parts[1:], line_number=line_number, label=directive)
            else:
                if domain_max is not None:
                    raise CubeLutError(f"Line {line_number}: DOMAIN_MAX is duplicated.")
                domain_max = _numbers(parts[1:], line_number=line_number, label=directive)
            continue

        if directive.startswith("LUT_") or directive.startswith("DOMAIN_"):
            raise CubeLutError(f"Line {line_number}: unsupported LUT directive {directive!r}.")

        if size is None:
            raise CubeLutError(f"Line {line_number}: LUT_3D_SIZE must appear before LUT data.")
        data_started = True
        if len(values) >= size ** 3:
            raise CubeLutError("LUT contains more RGB entries than declared.")
        values.append(_numbers(parts, line_number=line_number, label="RGB entry"))

    if size is None:
        raise CubeLutError("LUT_3D_SIZE header is required.")
    expected = size ** 3
    if len(values) != expected:
        raise CubeLutError(f"LUT must contain exactly {expected} RGB entries; found {len(values)}.")

    minimum = domain_min if domain_min is not None else (0.0, 0.0, 0.0)
    maximum = domain_max if domain_max is not None else (1.0, 1.0, 1.0)
    if any(high <= low for low, high in zip(minimum, maximum)):
        raise CubeLutError("Each DOMAIN_MAX component must be greater than DOMAIN_MIN.")

    return {
        "size": size,
        "title": title,
        "domain_min": minimum,
        "domain_max": maximum,
        "values": values,
    }
