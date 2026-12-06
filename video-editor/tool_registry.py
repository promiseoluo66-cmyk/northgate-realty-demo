"""Registered contracts for the independently implemented editor tools.

Only capabilities with a tested project operation or renderer path appear here.
The AI never receives a shell, filesystem, network, or arbitrary-code tool.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import math
import re
from typing import Any


class ToolValidationError(ValueError):
    """Raised when an AI tool call is outside the approved contract."""


_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    category: str
    description: str
    input_schema: dict[str, Any]
    requires_confirmation: bool = False
    read_only: bool = False


def _schema(properties: dict[str, Any] | None = None, required: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties or {},
        "required": list(required),
        "additionalProperties": False,
    }


def _field(
    kind: str,
    *,
    minimum: float | int | None = None,
    maximum: float | int | None = None,
    choices: tuple[str, ...] | None = None,
    max_length: int | None = None,
    nested: dict[str, Any] | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {"type": kind}
    if minimum is not None:
        result["minimum"] = minimum
    if maximum is not None:
        result["maximum"] = maximum
    if choices is not None:
        result["enum"] = list(choices)
    if kind == "array" and nested is not None:
        result.update(nested)
    if kind == "string":
        result["minLength"] = 1
    if max_length is not None:
        result["maxLength"] = max_length
    if nested is not None:
        result.update(nested)
    return result


_TEXT_STYLE_SCHEMA = {
    "type": "object",
    "properties": {
        "family": _field("string", max_length=80),
        "size": _field("integer", minimum=8, maximum=256),
        "weight": _field("integer", minimum=100, maximum=1000),
        "fgcolour": _field("string", max_length=16),
        "highlight_colour": _field("string", max_length=16),
        "bgcolour": _field("string", max_length=16),
        "bgopacity": _field("number", minimum=0, maximum=1),
        "background_fill": _field("boolean"),
        "pad": _field("integer", minimum=0, maximum=128),
        "shadow_color": _field("string", max_length=16),
        "shadow_x": _field("integer", minimum=-32, maximum=32),
        "shadow_y": _field("integer", minimum=-32, maximum=32),
        "shadow_opacity": _field("number", minimum=0, maximum=1),
        "shadow_blur": _field("number", minimum=0, maximum=10),
        "letter_spacing_px": _field("number", minimum=-10, maximum=40),
        "line_spacing_px": _field("integer", minimum=-40, maximum=120),
        "opacity": _field("number", minimum=0, maximum=1),
        "style": _field("string", choices=("normal", "italic")),
        "underline": _field("boolean"),
        "strikethrough": _field("boolean"),
        "olcolour": _field("string", max_length=16),
        "outline": _field("integer", minimum=0, maximum=3),
        "halign": _field("string", choices=("left", "center", "right")),
        "valign": _field("string", choices=("top", "middle", "bottom")),
        "x_percent": _field("number", minimum=0, maximum=99),
        "y_percent": _field("number", minimum=0, maximum=99),
        "width_percent": _field("number", minimum=1, maximum=100),
        "height_percent": _field("number", minimum=1, maximum=100),
    },
    "additionalProperties": False,
}

_TEXT_UPDATE_SCHEMA = {
    "type": "object",
    "properties": {
        "family": _field("string", max_length=80),
        "size": _field("integer", minimum=8, maximum=256),
        "weight": _field("integer", minimum=100, maximum=1000),
        "fgcolour": _field("string", max_length=16),
        "highlight_colour": _field("string", max_length=16),
        "bgcolour": _field("string", max_length=16),
        "bgopacity": _field("number", minimum=0, maximum=1),
        "background_fill": _field("boolean"),
        "pad": _field("integer", minimum=0, maximum=128),
        "shadow_color": _field("string", max_length=16),
        "shadow_x": _field("integer", minimum=-32, maximum=32),
        "shadow_y": _field("integer", minimum=-32, maximum=32),
        "shadow_opacity": _field("number", minimum=0, maximum=1),
        "shadow_blur": _field("number", minimum=0, maximum=10),
        "letter_spacing_px": _field("number", minimum=-10, maximum=40),
        "line_spacing_px": _field("integer", minimum=-40, maximum=120),
        "opacity": _field("number", minimum=0, maximum=1),
        "style": _field("string", choices=("normal", "italic")),
        "underline": _field("boolean"),
        "strikethrough": _field("boolean"),
        "olcolour": _field("string", max_length=16),
        "outline": _field("integer", minimum=0, maximum=3),
        "halign": _field("string", choices=("left", "center", "right")),
        "valign": _field("string", choices=("top", "middle", "bottom")),
        "x_percent": _field("number", minimum=0, maximum=99),
        "y_percent": _field("number", minimum=0, maximum=99),
        "width_percent": _field("number", minimum=1, maximum=100),
        "height_percent": _field("number", minimum=1, maximum=100),
    },
    "additionalProperties": False,
}

_PARAMETER_SCHEMA = {
    "type": "object",
    "properties": {
        "level": _field("number", minimum=0, maximum=15),
        "value": _field("number", minimum=0, maximum=4),
        "exposure": _field("number", minimum=-3, maximum=3),
        "black": _field("number", minimum=-1, maximum=1),
        "temperature": _field("number", minimum=1000, maximum=40000),
        "mix": _field("number", minimum=0, maximum=1),
        "preserve_lightness": _field("boolean"),
        "hue_degrees": _field("number", minimum=-180, maximum=180),
        "saturation": _field("number", minimum=0, maximum=3),
        "brightness": _field("number", minimum=-1, maximum=1),
        "red_shadows": _field("number", minimum=-1, maximum=1),
        "green_shadows": _field("number", minimum=-1, maximum=1),
        "blue_shadows": _field("number", minimum=-1, maximum=1),
        "red_midtones": _field("number", minimum=-1, maximum=1),
        "green_midtones": _field("number", minimum=-1, maximum=1),
        "blue_midtones": _field("number", minimum=-1, maximum=1),
        "red_highlights": _field("number", minimum=-1, maximum=1),
        "green_highlights": _field("number", minimum=-1, maximum=1),
        "blue_highlights": _field("number", minimum=-1, maximum=1),
        "master": _field("string", max_length=128),
        "red": _field("string", max_length=128),
        "green": _field("string", max_length=128),
        "blue": _field("string", max_length=128),
        "intensity": _field("number", minimum=-2, maximum=2),
        "color_range": _field("string", choices=("red", "yellow", "green", "cyan", "blue", "magenta")),
        "hue_degrees": _field("number", minimum=-180, maximum=180),
        "range_saturation": _field("number", minimum=-1, maximum=1),
        "range_intensity": _field("number", minimum=-1, maximum=1),
        "asset_id": _field("string", max_length=64),
        "interpolation": _field("string", choices=("nearest", "trilinear", "tetrahedral", "pyramid", "prism")),
        "strength": _field("integer", minimum=0, maximum=100),
        "seed": _field("integer", minimum=-1, maximum=2147483647),
        "angle": _field("number", minimum=0, maximum=1.5),
        "amount": _field("number", minimum=-2, maximum=5),
        "size": _field("integer", minimum=3, maximum=23),
        "key": _field("string", max_length=7),
        "variance": _field("number", minimum=0, maximum=1),
        "similarity": _field("number", minimum=0.00001, maximum=1),
        "blend": _field("number", minimum=0, maximum=1),
        "gain_db": _field("number", minimum=-96, maximum=24),
        "frequency_hz": _field("number", minimum=20, maximum=1000),
        "poles": _field("integer", minimum=1, maximum=4),
        "threshold_db": _field("number", minimum=-60, maximum=0),
        "ratio": _field("number", minimum=1, maximum=20),
        "attack_ms": _field("number", minimum=0.1, maximum=200),
        "release_ms": _field("number", minimum=10, maximum=1000),
        "fade_in_us": _field("integer", minimum=0),
        "fade_out_us": _field("integer", minimum=0),
    },
    "additionalProperties": False,
}


_GRAPHIC_SCHEMA = {
    "type": "object",
    "properties": {
        "type": _field("string", choices=("rectangle", "ellipse", "arrow", "frame")),
        "x": _field("number", minimum=0, maximum=1),
        "y": _field("number", minimum=0, maximum=1),
        "width": _field("number", minimum=0.000001, maximum=1),
        "height": _field("number", minimum=0.000001, maximum=1),
        "rotation_deg": _field("number", minimum=-360, maximum=360),
        "opacity": _field("number", minimum=0, maximum=1),
        "fill": _field("string", max_length=7),
        "stroke": _field("string", max_length=7),
        "stroke_width": _field("number", minimum=0, maximum=128),
        "arrow": _field("object", nested={
            "type": "object",
            "properties": {
                "x1": _field("number", minimum=0, maximum=1),
                "y1": _field("number", minimum=0, maximum=1),
                "x2": _field("number", minimum=0, maximum=1),
                "y2": _field("number", minimum=0, maximum=1),
            },
            "required": ["x1", "y1", "x2", "y2"],
            "additionalProperties": False,
        }),
    },
    "required": ["type", "x", "y", "width", "height", "rotation_deg", "opacity", "fill", "stroke", "stroke_width"],
    "additionalProperties": False,
}


TOOL_DEFINITIONS = (
    ToolDefinition(
        "title_templates.list", "text",
        "List the built-in, versioned and validated editable title templates.",
        _schema(), read_only=True,
    ),
    ToolDefinition(
        "project.inspect", "project",
        "Read the current project revision, profile, tracks, clips and assets.",
        _schema(), read_only=True,
    ),
    ToolDefinition(
        "media.list", "media",
        "List imported media assets and metadata; this does not search outside the project.",
        _schema({
            "media_type": _field("string", choices=("video", "audio", "image", "font")),
            "folder": _field("string", max_length=64),
        }),
        read_only=True,
    ),
    ToolDefinition(
        "media.organize_asset", "media",
        "Assign a project media asset to a simple folder and update its searchable tags.",
        _schema({
            "media_id": _field("string", max_length=64),
            "folder": _field("string", max_length=64),
            "tags": _field("array", nested={
                "minItems": 0,
                "maxItems": 12,
                "items": {"type": "string", "minLength": 1, "maxLength": 32},
            }),
        }, ("media_id", "folder")),
    ),
    ToolDefinition(
        "quality.inspect_media", "quality",
        "Measure a project's video asset: streams, dimensions, frame rate, black intervals and audio silence. This is technical evidence, not semantic visual approval.",
        _schema({
            "media_id": _field("string", max_length=64),
            "analysis_seconds": _field("integer", minimum=1, maximum=600),
        }, ("media_id",)),
        read_only=True,
    ),
    ToolDefinition(
        "audio.analyze_media", "audio",
        "Measure audio streams, bounded silence intervals and EBU-style loudness measurements when FFmpeg reports them. Read-only signal analysis; it does not identify speech, music or beats.",
        _schema({
            "media_id": _field("string", max_length=64),
            "analysis_seconds": _field("integer", minimum=1, maximum=600),
            "silence_threshold_db": _field("number", minimum=-80, maximum=-10),
        }, ("media_id",)),
        read_only=True,
    ),
    ToolDefinition(
        "audio.detect_beats", "audio",
        "Suggest heuristic beat/transient timestamps from a bounded local audio scan. Results are suggestions only; no timeline markers are created.",
        _schema({
            "media_id": _field("string", max_length=64),
            "analysis_seconds": _field("integer", minimum=1, maximum=600),
        }, ("media_id",)),
        read_only=True,
    ),
    ToolDefinition(
        "audio.suggest_sync", "audio",
        "Estimate an audio clip's offset against audio embedded in a selected video clip. Returns a read-only preview; it never moves clips.",
        _schema({
            "video_clip_id": _field("string", max_length=64),
            "audio_clip_id": _field("string", max_length=64),
            "analysis_seconds": _field("integer", minimum=3, maximum=60),
            "max_offset_ms": _field("integer", minimum=500, maximum=10000),
        }, ("video_clip_id", "audio_clip_id")),
        read_only=True,
    ),
    ToolDefinition(
        "audio.apply_sync", "audio",
        "Apply a previously reviewed audio offset to the selected audio clip. This changes timeline position and always requires explicit confirmation.",
        _schema({
            "video_clip_id": _field("string", max_length=64),
            "audio_clip_id": _field("string", max_length=64),
            "offset_us": _field("integer", minimum=-10000000, maximum=10000000),
        }, ("video_clip_id", "audio_clip_id", "offset_us")),
        requires_confirmation=True,
    ),
    ToolDefinition(
        "media.create_proxy", "media",
        "Create a bounded low-resolution H.264 proxy for a video asset. The original remains unchanged and the proxy is stored with the project.",
        _schema({"media_id": _field("string", max_length=64)}, ("media_id",)),
    ),
    ToolDefinition(
        "media.extract_audio", "audio",
        "Extract the first audio stream from a video into a new project audio asset. The generated asset is saved to private project storage by the render runner.",
        _schema({
            "media_id": _field("string", max_length=64),
            "format": _field("string", choices=("m4a", "mp3", "wav")),
        }, ("media_id",)),
    ),
    ToolDefinition(
        "timeline.create_freeze_frame", "timeline",
        "Extract a real still frame from a video and add it as an image clip on an unlocked overlay track for the requested hold duration. The generated image is saved to private project storage by the render runner.",
        _schema({
            "media_id": _field("string", max_length=64),
            "track_id": _field("string", max_length=64),
            "timestamp_us": _field("integer", minimum=0),
            "start_us": _field("integer", minimum=0),
            "duration_us": _field("integer", minimum=1, maximum=600000000),
        }, ("media_id", "track_id", "timestamp_us", "start_us", "duration_us")),
    ),
    ToolDefinition(
        "media.detect_scenes", "analysis",
        "Find candidate visual scene changes in a video using FFmpeg's scene-change score. Results are timestamp candidates, not confirmed semantic cuts.",
        _schema({
            "media_id": _field("string", max_length=64),
            "threshold": _field("number", minimum=0.05, maximum=0.95),
            "analysis_seconds": _field("integer", minimum=1, maximum=600),
        }, ("media_id",)),
        read_only=True,
    ),
    ToolDefinition(
        "project.set_profile", "project",
        "Set the project frame size and frame rate.",
        _schema({
            "width": _field("integer", minimum=144, maximum=8192),
            "height": _field("integer", minimum=144, maximum=8192),
            "fps_numerator": _field("integer", minimum=1, maximum=240000),
            "fps_denominator": _field("integer", minimum=1, maximum=100000),
        }, ("width", "height", "fps_numerator", "fps_denominator")),
    ),
    ToolDefinition(
        "timeline.add_track", "timeline",
        "Create a video, overlay, text or audio track.",
        _schema({
            "track_type": _field("string", choices=("video", "overlay", "text", "audio")),
            "name": _field("string", max_length=80),
            "language": _field("string", max_length=35),
            "order": _field("integer", minimum=0),
        }, ("track_type", "name")),
    ),
    ToolDefinition(
        "timeline.remove_track", "timeline",
        "Remove a track and all its clips; this destructive change needs approval.",
        _schema({"track_id": _field("string", max_length=64)}, ("track_id",)),
        requires_confirmation=True,
    ),
    ToolDefinition(
        "timeline.replace_clip_media", "timeline",
        "Replace the source asset of an existing clip with another asset of the same media type while preserving its timeline position and supported clip properties.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "media_id": _field("string", max_length=64),
        }, ("clip_id", "media_id")),
    ),
    ToolDefinition(
        "timeline.ripple_insert_clip", "timeline",
        "Insert a video, image or audio asset and shift later clips forward on the selected track and any explicitly listed unlocked tracks.",
        _schema({
            "track_id": _field("string", max_length=64),
            "ripple_track_ids": _field("array", nested={"minItems": 1, "maxItems": 20, "items": {"type": "string", "minLength": 1, "maxLength": 64}}),
            "kind": _field("string", choices=("video", "image", "audio")),
            "media_id": _field("string", max_length=64),
            "start_us": _field("integer", minimum=0),
            "duration_us": _field("integer", minimum=1),
            "source_in_us": _field("integer", minimum=0),
            "source_out_us": _field("integer", minimum=1),
            "playback_rate": _field("number", minimum=0.05, maximum=16),
        }, ("track_id", "kind", "media_id", "start_us", "duration_us")),
    ),
    ToolDefinition(
        "timeline.ripple_overwrite_clip", "timeline",
        "Replace a clip source and ripple following clips on its track by the duration difference.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "media_id": _field("string", max_length=64),
            "duration_us": _field("integer", minimum=1),
        }, ("clip_id", "media_id")),
    ),
    ToolDefinition(
        "timeline.add_clip", "timeline",
        "Place an existing video, image or audio asset on a compatible track.",
        _schema({
            "track_id": _field("string", max_length=64),
            "kind": _field("string", choices=("video", "image", "audio")),
            "media_id": _field("string", max_length=64),
            "start_us": _field("integer", minimum=0),
            "duration_us": _field("integer", minimum=1),
            "source_in_us": _field("integer", minimum=0),
            "source_out_us": _field("integer", minimum=1),
            "playback_rate": _field("number", minimum=0.05, maximum=16),
        }, ("track_id", "kind", "media_id", "start_us", "duration_us")),
    ),
    ToolDefinition(
        "graphics.add_clip", "graphics",
        "Add a timed editable native shape on an unlocked overlay track.",
        _schema({
            "track_id": _field("string", max_length=64),
            "start_us": _field("integer", minimum=0),
            "duration_us": _field("integer", minimum=1),
            "graphic": _field("object", nested=_GRAPHIC_SCHEMA),
        }, ("track_id", "start_us", "duration_us", "graphic")),
    ),
    ToolDefinition(
        "graphics.update_clip", "graphics",
        "Update an existing native graphic's editable shape properties and optionally its duration.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "duration_us": _field("integer", minimum=1),
            "graphic": _field("object", nested=_GRAPHIC_SCHEMA),
        }, ("clip_id", "graphic")),
    ),
    ToolDefinition(
        "timeline.add_text_clip", "timeline",
        "Add a timed text, title or caption clip on a text track.",
        _schema({
            "track_id": _field("string", max_length=64),
            "content": _field("string", max_length=20000),
            "start_us": _field("integer", minimum=0),
            "duration_us": _field("integer", minimum=1),
            "template_id": _field("string", max_length=64),
            "text_style": _field("object", nested=_TEXT_STYLE_SCHEMA),
        }, ("track_id", "content", "start_us", "duration_us")),
    ),
    ToolDefinition(
        "captions.import_subtitles", "captions",
        "Create timed caption clips from supplied subtitle cue text and timestamps. This does not transcribe audio.",
        _schema({
            "track_id": _field("string", max_length=64),
            "cues": _field("array", nested={
                "minItems": 1, "maxItems": 500,
                "items": {
                    "type": "object",
                    "properties": {
                        "text": _field("string", max_length=2000),
                        "start_us": _field("integer", minimum=0),
                        "end_us": _field("integer", minimum=1),
                    },
                    "required": ["text", "start_us", "end_us"],
                    "additionalProperties": False,
                },
            }),
            "text_style": _field("object", nested=_TEXT_STYLE_SCHEMA),
        }, ("track_id", "cues")),
    ),
    ToolDefinition(
        "captions.add_word_timed", "captions",
        "Create sequential word-synchronised caption clips or one ASS karaoke caption from supplied transcript words and verified start/end timestamps. This tool does not transcribe audio.",
        _schema({
            "track_id": _field("string", max_length=64),
            "mode": _field("string", choices=("sequential", "karaoke")),
            "words": _field("array", nested={
                "minItems": 1,
                "maxItems": 500,
                "items": {
                    "type": "object",
                    "properties": {
                        "text": _field("string", max_length=100),
                        "start_us": _field("integer", minimum=0),
                        "end_us": _field("integer", minimum=1),
                    },
                    "required": ["text", "start_us", "end_us"],
                    "additionalProperties": False,
                },
            }),
            "text_style": _field("object", nested=_TEXT_STYLE_SCHEMA),
        }, ("track_id", "words")),
    ),
    ToolDefinition(
        "transcript.review_silence", "transcript",
        "Measure silence intervals between adjacent transcript words and preview safe cut candidates without changing the project.",
        _schema({
            "transcript_id": _field("string", max_length=64),
            "clip_id": _field("string", max_length=64),
            "analysis_seconds": _field("integer", minimum=1, maximum=600),
            "silence_threshold_db": _field("number", minimum=-80, maximum=-10),
            "minimum_silence_us": _field("integer", minimum=20_000, maximum=10_000_000),
        }, ("transcript_id", "clip_id", "analysis_seconds", "silence_threshold_db", "minimum_silence_us")),
        read_only=True,
    ),
    ToolDefinition(
        "transcript.apply_silence_cut", "transcript",
        "Apply one freshly remeasured silence interval between adjacent transcript words. This destructive edit requires explicit confirmation and is undoable.",
        _schema({
            "transcript_id": _field("string", max_length=64),
            "clip_id": _field("string", max_length=64),
            "source_start_us": _field("integer", minimum=0),
            "source_end_us": _field("integer", minimum=1),
            "analysis_seconds": _field("integer", minimum=1, maximum=600),
            "silence_threshold_db": _field("number", minimum=-80, maximum=-10),
            "minimum_silence_us": _field("integer", minimum=20_000, maximum=10_000_000),
        }, ("transcript_id", "clip_id", "source_start_us", "source_end_us")),
        requires_confirmation=True,
    ),
    ToolDefinition(
        "transcript.propose_cut", "transcript",
        "Preview removal of an inclusive timed word range from one selected source clip. Does not change the project.",
        _schema({
            "transcript_id": _field("string", max_length=64),
            "word_start_index": _field("integer", minimum=0, maximum=19999),
            "word_end_index": _field("integer", minimum=0, maximum=19999),
            "clip_id": _field("string", max_length=64),
        }, ("transcript_id", "word_start_index", "word_end_index", "clip_id")),
        read_only=True,
    ),
    ToolDefinition(
        "transcript.apply_cut", "transcript",
        "Apply a reviewable transcript word-range cut to one selected source clip. The operation is atomic, undoable and requires explicit user confirmation.",
        _schema({
            "transcript_id": _field("string", max_length=64),
            "word_start_index": _field("integer", minimum=0, maximum=19999),
            "word_end_index": _field("integer", minimum=0, maximum=19999),
            "clip_id": _field("string", max_length=64),
        }, ("transcript_id", "word_start_index", "word_end_index", "clip_id")),
        requires_confirmation=True,
    ),
    ToolDefinition(
        "transcript.update_words", "transcript",
        "Correct the text of an inclusive timed word range while preserving each word's timestamps, speaker and confidence metadata.",
        _schema({
            "transcript_id": _field("string", max_length=64),
            "word_start_index": _field("integer", minimum=0, maximum=19999),
            "word_end_index": _field("integer", minimum=0, maximum=19999),
            "text": _field("string", max_length=2000),
        }, ("transcript_id", "word_start_index", "word_end_index", "text")),
    ),
    ToolDefinition(
        "transcript.import_words", "transcript",
        "Store a source-media transcript supplied as word-level text and timestamps. Timestamps are relative to the original source media; this tool does not perform speech recognition.",
        _schema({
            "media_id": _field("string", max_length=64),
            "name": _field("string", max_length=120),
            "language": _field("string", max_length=35),
            "words": _field("array", nested={
                "minItems": 1, "maxItems": 20000,
                "items": {
                    "type": "object",
                    "properties": {
                        "text": _field("string", max_length=100),
                        "start_us": _field("integer", minimum=0),
                        "end_us": _field("integer", minimum=1),
                        "speaker_id": _field("string", max_length=64),
                        "confidence": _field("number", minimum=0, maximum=1),
                    },
                    "required": ["text", "start_us", "end_us"],
                    "additionalProperties": False,
                },
            }),
        }, ("media_id", "words")),
    ),
    ToolDefinition(
        "transcript.search", "transcript",
        "Search a stored timed transcript for exact words or phrases and map source-time matches to compatible timeline clips. Matching is lexical, not semantic.",
        _schema({
            "transcript_id": _field("string", max_length=64),
            "query": _field("string", max_length=200),
            "case_sensitive": {"type": "boolean"},
            "limit": _field("integer", minimum=1, maximum=100),
        }, ("transcript_id", "query")),
        read_only=True,
    ),
    ToolDefinition(
        "text.update_clip", "text",
        "Update a caption/title's content and renderer-supported text styling.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "content": _field("string", max_length=20000),
            "text_style": _field("object", nested=_TEXT_UPDATE_SCHEMA),
        }, ("clip_id",)),
    ),
    ToolDefinition(
        "timeline.move_clip", "timeline",
        "Move a clip to a new timeline position and optionally to another compatible track.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "start_us": _field("integer", minimum=0),
            "track_id": _field("string", max_length=64),
        }, ("clip_id", "start_us")),
    ),
    ToolDefinition(
        "timeline.group_clips", "timeline",
        "Link two or more clips so a move on one member moves all members together.",
        _schema({
            "clip_ids": _field("array", nested={"minItems": 2, "maxItems": 40, "items": {"type": "string", "minLength": 1, "maxLength": 64}}),
            "name": _field("string", max_length=80),
        }, ("clip_ids",)),
    ),
    ToolDefinition(
        "timeline.ungroup_clips", "timeline",
        "Unlink selected clips from their linked group.",
        _schema({
            "clip_ids": _field("array", nested={"minItems": 1, "maxItems": 40, "items": {"type": "string", "minLength": 1, "maxLength": 64}}),
        }, ("clip_ids",)),
    ),
    ToolDefinition(
        "timeline.add_marker", "timeline",
        "Add a labelled marker at a timeline time.",
        _schema({"time_us": _field("integer", minimum=0), "label": _field("string", max_length=120), "colour": _field("string", max_length=16)}, ("time_us", "label")),
    ),
    ToolDefinition(
        "timeline.move_marker", "timeline",
        "Move an existing timeline marker and optionally rename it.",
        _schema({"marker_id": _field("string", max_length=64), "time_us": _field("integer", minimum=0), "label": _field("string", max_length=120)}, ("marker_id", "time_us")),
    ),
    ToolDefinition(
        "timeline.remove_marker", "timeline",
        "Remove an existing timeline marker.",
        _schema({"marker_id": _field("string", max_length=64)}, ("marker_id",)),
    ),
    ToolDefinition(
        "timeline.duplicate_clip", "timeline",
        "Duplicate an existing clip with its effects, keyframes and media reference.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "start_us": _field("integer", minimum=0),
            "track_id": _field("string", max_length=64),
        }, ("clip_id", "start_us")),
    ),
    ToolDefinition(
        "timeline.slip_clip", "timeline",
        "Shift the source in/out window of a video/audio clip while keeping its timeline start and duration unchanged.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "delta_us": _field("integer", minimum=-86400000000, maximum=86400000000),
        }, ("clip_id", "delta_us")),
    ),
    ToolDefinition(
        "timeline.trim_clip", "timeline",
        "Trim source in/out points of a clip without changing its source file.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "source_in_us": _field("integer", minimum=0),
            "source_out_us": _field("integer", minimum=1),
        }, ("clip_id", "source_in_us", "source_out_us")),
    ),
    ToolDefinition(
        "timeline.split_clip", "timeline",
        "Split a clip at a timeline-local position measured from its beginning.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "at_us": _field("integer", minimum=1),
        }, ("clip_id", "at_us")),
    ),
    ToolDefinition(
        "timeline.delete_clip", "timeline",
        "Delete a clip and transitions that reference it; this destructive change needs approval.",
        _schema({"clip_id": _field("string", max_length=64)}, ("clip_id",)),
        requires_confirmation=True,
    ),
    ToolDefinition(
        "timeline.ripple_delete_clip", "timeline",
        "Delete a clip and close the resulting gap by shifting later clips on the same track left by the deleted clip duration. This destructive change needs approval.",
        _schema({"clip_id": _field("string", max_length=64)}, ("clip_id",)),
        requires_confirmation=True,
    ),
    ToolDefinition(
        "track.set_state", "timeline",
        "Enable/disable, mute/solo, set visibility, and adjust audio level or stereo pan on a track.",
        _schema({
            "track_id": _field("string", max_length=64),
            "enabled": _field("boolean"),
            "muted": _field("boolean"),
            "solo": _field("boolean"),
            "visible": _field("boolean"),
            "audio_gain_db": _field("number", minimum=-96, maximum=24),
            "audio_pan": _field("number", minimum=-1, maximum=1),
            "blend_mode": _field("string", choices=("normal", "multiply", "screen", "overlay", "darken", "lighten", "difference")),
        }, ("track_id",)),
    ),
    ToolDefinition(
        "track.reorder", "timeline",
        "Move a track to a new position in the project track stack without changing its clips.",
        _schema({
            "track_id": _field("string", max_length=64),
            "order": _field("integer", minimum=0, maximum=999),
        }, ("track_id", "order")),
    ),
    ToolDefinition(
        "track.rename", "timeline",
        "Rename an existing timeline track and optionally update a text track's language tag without changing its clips.",
        _schema({
            "track_id": _field("string", max_length=64),
            "name": _field("string", max_length=80),
            "language": _field("string", max_length=35),
        }, ("track_id", "name")),
    ),
    ToolDefinition(
        "track.set_locked", "timeline",
        "Lock or unlock a track to prevent or allow clip edits on it.",
        _schema({
            "track_id": _field("string", max_length=64),
            "locked": _field("boolean"),
        }, ("track_id", "locked")),
    ),
    ToolDefinition(
        "clip.set_speed", "speed",
        "Set constant playback speed or update pitch mode on an existing speed curve, recalculate timeline duration, and optionally sync linked video/audio clips. Pitch is preserved by default.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "playback_rate": _field("number", minimum=0.05, maximum=16),
            "sync_linked": _field("boolean"),
            "preserve_pitch": _field("boolean"),
        }, ("clip_id", "playback_rate")),
    ),
    ToolDefinition(
        "clip.set_transform", "transform",
        "Set static position, scale, rotation or opacity on a visual clip.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "position_x": _field("number", minimum=-100000, maximum=100000),
            "position_y": _field("number", minimum=-100000, maximum=100000),
            "scale_x": _field("number", minimum=0.001, maximum=100),
            "scale_y": _field("number", minimum=0.001, maximum=100),
            "rotation_deg": _field("number", minimum=-360000, maximum=360000),
            "opacity": _field("number", minimum=0, maximum=1),
            "anchor_x": _field("number", minimum=0, maximum=1),
            "anchor_y": _field("number", minimum=0, maximum=1),
            "flip_horizontal": _field("boolean"),
            "flip_vertical": _field("boolean"),
        }, ("clip_id",)),
    ),
    ToolDefinition(
        "clip.set_framing", "framing",
        "Set how a video/image clip fits the project frame: fit keeps the whole image visible, fill preserves aspect ratio and crops overflow, stretch fills the frame without preserving aspect ratio, and none restores default framing.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "mode": _field("string", choices=("fit", "fill", "stretch", "none")),
            "horizontal_alignment": _field("string", choices=("left", "center", "right")),
            "vertical_alignment": _field("string", choices=("top", "middle", "bottom")),
        }, ("clip_id", "mode")),
    ),
    ToolDefinition(
        "clip.set_crop", "framing",
        "Set or clear a normalized manual source crop rectangle for a video or image clip. Coordinates and dimensions are fractions of the original source frame.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "mode": _field("string", choices=("custom", "none")),
            "x": _field("number", minimum=0, maximum=1),
            "y": _field("number", minimum=0, maximum=1),
            "width": _field("number", minimum=0.001, maximum=1),
            "height": _field("number", minimum=0.001, maximum=1),
        }, ("clip_id", "mode")),
    ),
    ToolDefinition(
        "animation.set_keyframe", "animation",
        "Add or replace a visual, volume or video/audio playback-speed keyframe; optionally sync linked AV clips and their pitch mode.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "property": _field("string", choices=(
                "position_x", "position_y", "scale_x", "scale_y",
                "rotation_deg", "opacity", "volume_db", "playback_rate",
                "crop_x", "crop_y", "crop_width", "crop_height",
            )),
            "time_us": _field("integer", minimum=0),
            "value": _field("number"),
            "interpolation": _field("string", choices=(
                "hold", "linear", "ease_in", "ease_out", "ease_in_out",
                "ease_in_quad", "ease_out_quad", "ease_in_out_quad",
                "ease_in_cubic", "ease_out_cubic", "ease_in_out_cubic",
                "ease_in_quart", "ease_out_quart", "ease_in_out_quart",
                "smoothstep", "bezier",
            )),
            "sync_linked": _field("boolean"),
            "preserve_pitch": _field("boolean"),
            "bezier": _field("object", nested={
                "properties": {
                    "x1": _field("number", minimum=0, maximum=1),
                    "y1": _field("number", minimum=0, maximum=1),
                    "x2": _field("number", minimum=0, maximum=1),
                    "y2": _field("number", minimum=0, maximum=1),
                },
                "required": ["x1", "y1", "x2", "y2"],
                "additionalProperties": False,
            }),
        }, ("clip_id", "property", "time_us", "value")),
    ),
    ToolDefinition(
        "animation.clear_keyframes", "animation",
        "Remove all keyframes from a clip, or only the selected property; playback-rate curves can also be cleared across linked AV clips.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "property": _field("string", choices=(
                "position_x", "position_y", "scale_x", "scale_y",
                "rotation_deg", "opacity", "volume_db", "playback_rate",
                "crop_x", "crop_y", "crop_width", "crop_height",
            )),
            "sync_linked": _field("boolean"),
        }, ("clip_id",)),
    ),
    ToolDefinition(
        "animation.remove_keyframe", "animation",
        "Remove one keyframe by property and clip-local time; playback-rate points can also be removed across linked AV clips.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "property": _field("string", choices=(
                "position_x", "position_y", "scale_x", "scale_y",
                "rotation_deg", "opacity", "volume_db", "playback_rate",
                "crop_x", "crop_y", "crop_width", "crop_height",
            )),
            "time_us": _field("integer", minimum=0),
            "sync_linked": _field("boolean"),
        }, ("clip_id", "property", "time_us")),
    ),
    ToolDefinition(
        "effect.add", "effects",
        "Add verified colour corrections, 3D LUT, grain, vignette, sharpening, chroma-key, gain, fade, voice high-pass and compressor effects.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "effect_type": _field("string", choices=(
                "brightness", "contrast", "saturation", "exposure", "temperature",
                "hue", "color_balance", "curves", "vibrance", "hsl_range",
                "lut3d", "film_grain", "vignette", "sharpen",
                "chroma", "gain", "fade", "voice_highpass", "voice_compressor",
            )),
            "parameters": _field("object", nested=_PARAMETER_SCHEMA),
        }, ("clip_id", "effect_type", "parameters")),
    ),
    ToolDefinition(
        "effect.remove", "effects",
        "Remove an effect from a clip by effect ID.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "effect_id": _field("string", max_length=64),
        }, ("clip_id", "effect_id")),
    ),
    ToolDefinition(
        "effect.set_enabled", "effects",
        "Enable or bypass an existing allowlisted clip effect without deleting it.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "effect_id": _field("string", max_length=64),
            "enabled": _field("boolean"),
        }, ("clip_id", "effect_id", "enabled")),
    ),
    ToolDefinition(
        "timeline.add_transition", "transitions",
        "Add a dissolve or horizontal wipe between adjacent overlapping visual clips.",
        _schema({
            "from_clip_id": _field("string", max_length=64),
            "to_clip_id": _field("string", max_length=64),
            "transition_type": _field("string", choices=("dissolve", "wipe")),
            "duration_us": _field("integer", minimum=1),
            "parameters": _field("object", nested={
                "properties": {
                    "direction": _field("string", choices=("left_to_right", "right_to_left")),
                    "softness": _field("number", minimum=0, maximum=1),
                },
                "additionalProperties": False,
            }),
        }, ("from_clip_id", "to_clip_id", "transition_type", "duration_us")),
    ),
    ToolDefinition(
        "timeline.update_transition", "transitions",
        "Change an existing transition's supported style parameters without changing its clip pair or overlap duration.",
        _schema({
            "transition_id": _field("string", max_length=64),
            "transition_type": _field("string", choices=("dissolve", "wipe")),
            "parameters": _field("object", nested={
                "properties": {
                    "direction": _field("string", choices=("left_to_right", "right_to_left")),
                    "softness": _field("number", minimum=0, maximum=1),
                },
                "additionalProperties": False,
            }),
        }, ("transition_id", "transition_type", "parameters")),
    ),
    ToolDefinition(
        "timeline.remove_transition", "transitions",
        "Remove one transition by its stable transition ID; the clips and their overlap remain unchanged.",
        _schema({"transition_id": _field("string", max_length=64)}, ("transition_id",)),
    ),
    ToolDefinition(
        "audio.set_gain", "audio",
        "Set an audio clip's gain in decibels.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "gain_db": _field("number", minimum=-96, maximum=24),
        }, ("clip_id", "gain_db")),
    ),
    ToolDefinition(
        "audio.set_fade", "audio",
        "Set an audio clip's fade-in and/or fade-out duration in microseconds.",
        _schema({
            "clip_id": _field("string", max_length=64),
            "fade_in_us": _field("integer", minimum=0),
            "fade_out_us": _field("integer", minimum=0),
        }, ("clip_id",)),
    ),
    ToolDefinition(
        "history.undo", "history",
        "Undo the last committed project-edit transaction.",
        _schema(), read_only=False,
    ),
    ToolDefinition(
        "history.redo", "history",
        "Redo the most recently undone project-edit transaction.",
        _schema(), read_only=False,
    ),
    ToolDefinition(
        "scene3d.create_clip", "3d",
        "Render a validated real 3D scene and camera path with Blender, then add the resulting MP4 as a generated video clip on the selected timeline track.",
        _schema({
            "scene_json": _field("string", max_length=20000),
            "start_us": _field("integer", minimum=0),
            "track_id": _field("string", max_length=64),
        }, ("scene_json", "start_us", "track_id")),
    ),
    ToolDefinition(
        "render.export", "export",
        "Render the current canonical project to MP4 using the verified MLT adapter.",
        _schema({
            "output_filename": _field("string", max_length=100),
            "width": _field("integer", minimum=144, maximum=1920),
            "height": _field("integer", minimum=144, maximum=1920),
            "fps_numerator": _field("integer", minimum=1, maximum=60),
            "fps_denominator": _field("integer", minimum=1, maximum=1001),
            "quality": _field("string", choices=("renderer_default", "draft", "standard", "high")),
        }, ("output_filename",)),
        requires_confirmation=True,
    ),
)

_TOOL_MAP = {item.name: item for item in TOOL_DEFINITIONS}


def _validate_value(value: Any, definition: dict[str, Any], path: str) -> None:
    expected = definition["type"]
    if expected == "array":
        if not isinstance(value, list):
            raise ToolValidationError(f"{path} must be an array.")
        if len(value) < definition.get("minItems", 0):
            raise ToolValidationError(f"{path} has too few items.")
        if "maxItems" in definition and len(value) > definition["maxItems"]:
            raise ToolValidationError(f"{path} has too many items.")
        item_schema = definition.get("items")
        if item_schema:
            for index, item in enumerate(value):
                _validate_value(item, item_schema, f"{path}[{index}]")
        return

    if expected == "object":
        if not isinstance(value, dict):
            raise ToolValidationError(f"{path} must be an object.")
        properties = definition.get("properties", {})
        missing = [key for key in definition.get("required", []) if key not in value]
        if missing:
            raise ToolValidationError(
                f"{path} is missing required field(s): {', '.join(missing)}."
            )
        if definition.get("additionalProperties") is False:
            unknown = sorted(set(value) - set(properties))
            if unknown:
                raise ToolValidationError(
                    f"{path} contains unsupported field(s): {', '.join(unknown)}."
                )
        for key, item in value.items():
            if key in properties:
                _validate_value(item, properties[key], f"{path}.{key}")
        return

    if expected == "string":
        if not isinstance(value, str):
            raise ToolValidationError(f"{path} must be text.")
        if definition.get("minLength") and len(value) < definition["minLength"]:
            raise ToolValidationError(f"{path} cannot be empty.")
        if "maxLength" in definition and len(value) > definition["maxLength"]:
            raise ToolValidationError(f"{path} is too long.")
    elif expected == "boolean":
        if not isinstance(value, bool):
            raise ToolValidationError(f"{path} must be true or false.")
    elif expected == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ToolValidationError(f"{path} must be a whole number.")
    elif expected == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ToolValidationError(f"{path} must be a finite number.")
    else:
        raise ToolValidationError(f"{path} uses an unsupported schema type.")

    if expected in {"integer", "number"}:
        if "minimum" in definition and value < definition["minimum"]:
            raise ToolValidationError(f"{path} is below the allowed minimum.")
        if "maximum" in definition and value > definition["maximum"]:
            raise ToolValidationError(f"{path} is above the allowed maximum.")
    if "enum" in definition and value not in definition["enum"]:
        raise ToolValidationError(f"{path} is not one of the allowed choices.")


def _validate_identifier_values(value: Any, path: str = "arguments") -> None:
    """Reject path-like or malformed identifiers before executor lookup."""
    if isinstance(value, dict):
        for key, item in value.items():
            item_path = f"{path}.{key}"
            if key.endswith("_id") and isinstance(item, str):
                if not _IDENTIFIER_RE.fullmatch(item):
                    raise ToolValidationError(
                        f"{item_path} must be a valid project identifier."
                    )
            if key.endswith("_ids") and isinstance(item, list):
                for index, identifier in enumerate(item):
                    if isinstance(identifier, str) and not _IDENTIFIER_RE.fullmatch(identifier):
                        raise ToolValidationError(
                            f"{item_path}[{index}] must be a valid project identifier."
                        )
            _validate_identifier_values(item, item_path)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _validate_identifier_values(item, f"{path}[{index}]")


def get_tool_catalog() -> list[dict[str, Any]]:
    """Return only tools that have an execution handler."""
    return [
        {
            "name": item.name,
            "category": item.category,
            "description": item.description,
            "input_schema": deepcopy(item.input_schema),
            "requires_confirmation": item.requires_confirmation,
            "read_only": item.read_only,
        }
        for item in TOOL_DEFINITIONS
    ]


def get_tool_definition(name: str) -> ToolDefinition:
    definition = _TOOL_MAP.get(name)
    if definition is None:
        raise ToolValidationError("This tool is not registered.")
    return definition


def validate_tool_call(name: str, arguments: Any) -> dict[str, Any]:
    """Validate a proposed call and return a copy of its accepted arguments."""
    definition = get_tool_definition(name)
    if not isinstance(arguments, dict):
        raise ToolValidationError("Tool arguments must be an object.")
    clean = deepcopy(arguments)
    _validate_value(clean, definition.input_schema, name)
    _validate_identifier_values(clean)

    if name == "effect.add":
        effect_type = clean["effect_type"]
        parameters = clean["parameters"]
        if effect_type == "curves":
            if not parameters or not set(parameters).issubset({"master", "red", "green", "blue"}):
                raise ToolValidationError("curves requires one or more master/red/green/blue curves.")
            for channel, curve in parameters.items():
                points = curve.split()
                if len(points) < 2 or len(points) > 8:
                    raise ToolValidationError(f"curves.{channel} requires 2 to 8 x/y points.")
                parsed = []
                for point in points:
                    if point.count("/") != 1:
                        raise ToolValidationError(f"curves.{channel} points must use x/y notation.")
                    try:
                        x, y = (float(part) for part in point.split("/"))
                    except (TypeError, ValueError):
                        raise ToolValidationError(f"curves.{channel} contains an invalid point.") from None
                    if not math.isfinite(x) or not math.isfinite(y) or not 0 <= x <= 1 or not 0 <= y <= 1:
                        raise ToolValidationError(f"curves.{channel} points must be between 0 and 1.")
                    parsed.append((x, y))
                if parsed[0][0] != 0 or parsed[-1][0] != 1 or any(
                    left[0] >= right[0] for left, right in zip(parsed, parsed[1:])
                ):
                    raise ToolValidationError(f"curves.{channel} x coordinates must increase from 0 to 1.")
        elif effect_type == "hsl_range":
            if not {"color_range", "hue_degrees", "range_saturation", "range_intensity"}.issubset(parameters):
                raise ToolValidationError("hsl_range requires a colour range, hue, saturation and intensity.")
    if name in {"timeline.trim_clip", "timeline.add_clip"}:
        source_in = clean.get("source_in_us", 0)
        source_out = clean.get("source_out_us")
        if source_out is not None and source_out <= source_in:
            raise ToolValidationError("source_out_us must be greater than source_in_us.")
    if name == "timeline.add_transition":
        if clean["from_clip_id"] == clean["to_clip_id"]:
            raise ToolValidationError("A transition must connect two different clips.")
        parameters = clean.get("parameters", {})
        if clean["transition_type"] == "dissolve" and parameters:
            raise ToolValidationError("Dissolve does not accept parameters in this engine.")
    if name == "clip.set_transform" and not any(key != "clip_id" for key in clean):
        raise ToolValidationError("Set at least one transform property.")
    if name == "animation.set_keyframe":
        prop = clean["property"]
        value = clean["value"]
        limits = {
            "scale_x": (0.001, 100), "scale_y": (0.001, 100),
            "opacity": (0, 1), "volume_db": (-96, 24),
            "playback_rate": (0.05, 16),
            "crop_x": (0, 1), "crop_y": (0, 1),
            "crop_width": (0.001, 1), "crop_height": (0.001, 1),
            "position_x": (-100000, 100000), "position_y": (-100000, 100000),
            "rotation_deg": (-360000, 360000),
        }
        low, high = limits[prop]
        if not low <= value <= high:
            raise ToolValidationError(f"value is outside the allowed range for {prop}.")
        if clean.get("interpolation") == "bezier" and "bezier" not in clean:
            raise ToolValidationError("Bezier interpolation requires control points.")
        if clean.get("interpolation") != "bezier" and "bezier" in clean:
            raise ToolValidationError("Bezier control points require bezier interpolation.")
    if name == "audio.set_fade":
        if clean.get("fade_in_us", 0) == 0 and clean.get("fade_out_us", 0) == 0:
            raise ToolValidationError("At least one audio fade duration must be greater than zero.")
    if name == "text.update_clip" and not any(
        key in clean for key in ("content", "text_style")
    ):
        raise ToolValidationError("text.update_clip must change content and/or text_style.")
    if name == "transcript.update_words" and not clean["text"].strip():
        raise ToolValidationError("Transcript correction text cannot be empty.")
    return clean


def tool_requires_confirmation(name: str) -> bool:
    return get_tool_definition(name).requires_confirmation
