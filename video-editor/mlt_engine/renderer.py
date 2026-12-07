"""Compile canonical editor projects into MLT multi-track renders.

Verified prototype support:
- Video, overlay, still-image and text/caption tracks with audio mixing.
- Dissolves and horizontal luma-map wipes in both directions.
- Static transforms and position/scale/rotation/opacity keyframes, including
  hold, linear, ease-in, ease-out, ease-in-out and cubic Bezier interpolation.
- Constant playback speed and keyframed video/audio speed ramps.
- Audio gain/fades and clip-level volume keyframes.
- Allowlisted brightness, chroma, contrast and saturation effects.
- Transparent text/title/caption PNG overlays and timed still-image overlays.

Known combinations and advanced capabilities remain explicitly rejected.
This is an isolated engine prototype, not the production renderer.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from project_model import validate_project
from cube_lut import parse_cube_lut


logger = logging.getLogger(__name__)


class MltRenderError(RuntimeError):
    """Raised when an MLT render cannot be compiled or completed."""


def _frame_at_us(time_us: int, fps_num: int, fps_den: int) -> int:
    """Convert microseconds to the nearest project frame (half-up)."""
    numerator = time_us * fps_num
    denominator = 1_000_000 * fps_den
    return (2 * numerator + denominator) // (2 * denominator)


def _is_identity_transform(clip: dict[str, Any]) -> bool:
    transform = clip.get("transform")
    if transform is None:
        return True
    position = transform.get("position", {})
    scale = transform.get("scale", {})
    return (
        math.isclose(float(position.get("x", 0)), 0.0, abs_tol=1e-9)
        and math.isclose(float(position.get("y", 0)), 0.0, abs_tol=1e-9)
        and math.isclose(float(scale.get("x", 1)), 1.0, abs_tol=1e-9)
        and math.isclose(float(scale.get("y", 1)), 1.0, abs_tol=1e-9)
        and math.isclose(float(transform.get("rotation_deg", 0)), 0.0, abs_tol=1e-9)
        and math.isclose(float(transform.get("opacity", 1)), 1.0, abs_tol=1e-9)
        and math.isclose(float(transform.get("anchor_x", 0.5)), 0.5, abs_tol=1e-9)
        and math.isclose(float(transform.get("anchor_y", 0.5)), 0.5, abs_tol=1e-9)
        and not bool(transform.get("flip_horizontal", False))
        and not bool(transform.get("flip_vertical", False))
    )

_VISUAL_KEYFRAME_PROPERTIES = {
    "position_x", "position_y", "scale_x", "scale_y", "rotation_deg", "opacity",
    "crop_x", "crop_y", "crop_width", "crop_height",
}


def _bezier_coordinate(t: float, p1: float, p2: float) -> float:
    inverse = 1.0 - t
    return 3.0 * inverse * inverse * t * p1 + 3.0 * inverse * t * t * p2 + t * t * t


def _eased_ratio(ratio: float, keyframe: dict[str, Any]) -> float:
    """Evaluate the interpolation leaving this keyframe."""
    ratio = max(0.0, min(1.0, ratio))
    mode = keyframe.get("interpolation", "linear")
    if mode == "hold":
        return 0.0
    if mode == "linear":
        return ratio
    if mode in {"ease_in", "ease_in_cubic"}:
        return ratio ** 3
    if mode in {"ease_out", "ease_out_cubic"}:
        return 1.0 - (1.0 - ratio) ** 3
    if mode in {"ease_in_out", "ease_in_out_cubic"}:
        return 4.0 * ratio ** 3 if ratio < 0.5 else 1.0 - ((-2.0 * ratio + 2.0) ** 3) / 2.0
    if mode == "ease_in_quad":
        return ratio ** 2
    if mode == "ease_out_quad":
        return 1.0 - (1.0 - ratio) ** 2
    if mode == "ease_in_out_quad":
        return 2.0 * ratio ** 2 if ratio < 0.5 else 1.0 - ((-2.0 * ratio + 2.0) ** 2) / 2.0
    if mode == "ease_in_quart":
        return ratio ** 4
    if mode == "ease_out_quart":
        return 1.0 - (1.0 - ratio) ** 4
    if mode == "ease_in_out_quart":
        return 8.0 * ratio ** 4 if ratio < 0.5 else 1.0 - ((-2.0 * ratio + 2.0) ** 4) / 2.0
    if mode == "smoothstep":
        return ratio * ratio * (3.0 - 2.0 * ratio)
    if mode == "bezier":
        curve = keyframe.get("bezier", {})
        x1 = float(curve.get("x1", 0.25))
        y1 = float(curve.get("y1", 0.1))
        x2 = float(curve.get("x2", 0.25))
        y2 = float(curve.get("y2", 1.0))
        # Invert the Bezier x coordinate with a bounded binary search, then
        # evaluate y. The control points are validated by project_model.py.
        low, high = 0.0, 1.0
        for _ in range(28):
            middle = (low + high) / 2.0
            if _bezier_coordinate(middle, x1, x2) < ratio:
                low = middle
            else:
                high = middle
        return _bezier_coordinate((low + high) / 2.0, y1, y2)
    raise MltRenderError(f"Unsupported keyframe interpolation {mode!r}.")


def _compile_speed_segments(
    clip: dict[str, Any],
    duration_frames: int,
    fps_num: int,
    fps_den: int,
    source_in_frame: int,
) -> tuple[list[dict[str, Any]], float]:
    """Turn constant or keyframed speed into bounded MLT timewarp segments."""
    base_rate = float(clip.get("playback_rate", 1.0))
    keyframes = sorted(
        (
            item for item in clip.get("keyframes", [])
            if item["property"] == "playback_rate"
        ),
        key=lambda item: item["time_us"],
    )

    if keyframes and clip["kind"] not in {"video", "audio"}:
        raise MltRenderError("Speed-ramp keyframes require a video or audio clip.")
    if keyframes and any(
        item["property"] in _VISUAL_KEYFRAME_PROPERTIES
        for item in clip.get("keyframes", [])
    ):
        raise MltRenderError(
            "Speed-ramp keyframes cannot yet be combined with animated visual transforms."
        )
    if keyframes and clip.get("effects"):
        raise MltRenderError(
            "Speed-ramp keyframes cannot yet be combined with clip effects."
        )

    def speed_at_frame(frame: float) -> float:
        time_us = frame * 1_000_000 * fps_den / fps_num
        if not keyframes or time_us < keyframes[0]["time_us"]:
            return base_rate
        if len(keyframes) == 1:
            return float(keyframes[0]["value"])
        for left, right in zip(keyframes, keyframes[1:]):
            if time_us <= right["time_us"]:
                span = right["time_us"] - left["time_us"]
                if span <= 0:
                    raise MltRenderError("Playback speed keyframe times must increase.")
                ratio = (time_us - left["time_us"]) / span
                eased = _eased_ratio(ratio, left)
                return float(left["value"]) + (
                    float(right["value"]) - float(left["value"])
                ) * eased
        return float(keyframes[-1]["value"])

    # A curve is sampled into short constant-speed segments. The 1,024-segment
    # cap bounds the number of MLT producers even for long source clips.
    step = max(1, math.ceil(duration_frames / 1024)) if keyframes else duration_frames
    source_cursor = float(source_in_frame)
    segments: list[dict[str, Any]] = []
    for output_start in range(0, duration_frames, step):
        output_end = min(duration_frames, output_start + step)
        segment_frames = output_end - output_start
        rate = speed_at_frame((output_start + output_end) / 2.0)
        if not 0.05 <= rate <= 16.0 or not math.isfinite(rate):
            raise MltRenderError("Playback speed curve values must stay between 0.05x and 16x.")
        render_in = round(source_cursor / rate)
        segments.append({
            "output_start_frame": output_start,
            "duration_frames": segment_frames,
            "playback_rate": rate,
            "render_in_frame": render_in,
            "render_out_frame": render_in + segment_frames - 1,
        })
        source_cursor += rate * segment_frames

    if not segments:
        raise MltRenderError("A clip must contain at least one output frame.")
    return segments, source_cursor - source_in_frame



def _compile_pitchscale_animation(clips: list[dict[str, Any]]) -> str | None:
    """Build one track-wide, step-animated pitch correction for speed-changed AV clips."""
    points: dict[int, float] = {0: 1.0}
    pitch_adjusted: list[dict[str, Any]] = []

    for clip in sorted(clips, key=lambda item: (item["start_frame"], item["id"])):
        if clip.get("kind") not in {"video", "audio"}:
            continue
        start_frame = int(clip["start_frame"])
        end_frame = start_frame + int(clip["duration_frames"])
        preserve_pitch = bool(clip.get("preserve_pitch", True))
        segments = clip.get("speed_segments", [])
        if not segments:
            continue

        if preserve_pitch and any(
            not math.isclose(float(segment["playback_rate"]), 1.0, abs_tol=1e-9)
            for segment in segments
        ):
            pitch_adjusted.append(clip)

        for segment in segments:
            rate = float(segment["playback_rate"])
            if not math.isfinite(rate) or rate <= 0.0:
                raise MltRenderError("Pitch compensation requires a finite positive playback rate.")
            pitchscale = 1.0 / rate if preserve_pitch else 1.0
            if preserve_pitch and not 0.1 <= pitchscale <= 10.0:
                raise MltRenderError(
                    "MLT pitch preservation supports playback rates from 0.1x through 10x."
                )
            frame = start_frame + int(segment["output_start_frame"])
            points[frame] = pitchscale

        # Reset at the clip boundary. A following clip starting on the same
        # frame replaces this value with its own pitch scale.
        points[end_frame] = 1.0

    if not pitch_adjusted:
        return None

    # One playlist filter cannot independently correct two overlapping AV
    # producers. Fail closed rather than applying one source's ratio to both.
    for adjusted in pitch_adjusted:
        adjusted_start = int(adjusted["start_frame"])
        adjusted_end = adjusted_start + int(adjusted["duration_frames"])
        for other in clips:
            if other["id"] == adjusted["id"] or other.get("kind") not in {"video", "audio"}:
                continue
            other_start = int(other["start_frame"])
            other_end = other_start + int(other["duration_frames"])
            if other_start < adjusted_end and other_end > adjusted_start:
                raise MltRenderError(
                    "Pitch-preserving speed edits cannot overlap another AV clip on the same track."
                )

    return ";".join(
        f"{frame}|={value:.9f}" for frame, value in sorted(points.items())
    )


def _compile_clip_transform(
    clip: dict[str, Any], width: int, height: int,
    fps_num: int, fps_den: int, duration_frames: int,
    source_dimensions: tuple[int, int] | None = None,
) -> dict[str, Any] | None:
    """Compile visual transforms, animated crops and sampled easing into MLT."""
    raw_transform = clip.get("transform") or {}
    position = raw_transform.get("position", {})
    scale = raw_transform.get("scale", {})
    crop = clip.get("crop")
    crop_props = {"crop_x", "crop_y", "crop_width", "crop_height"}
    keyframes = clip.get("keyframes", [])
    crop_keyframes = any(item["property"] in crop_props for item in keyframes)
    crop_active = crop is not None or crop_keyframes
    framing = clip.get("framing")
    if crop_active and framing:
        raise MltRenderError("Manual crop cannot be combined with automatic framing.")
    if crop_active and source_dimensions is None:
        raise MltRenderError("Manual crop requires readable source width and height metadata.")
    base = {
        "position_x": float(position.get("x", 0.0)),
        "position_y": float(position.get("y", 0.0)),
        "scale_x": float(scale.get("x", 1.0)),
        "scale_y": float(scale.get("y", 1.0)),
        "rotation_deg": float(raw_transform.get("rotation_deg", 0.0)),
        "opacity": float(raw_transform.get("opacity", 1.0)),
        "anchor_x": float(raw_transform.get("anchor_x", 0.5)),
        "anchor_y": float(raw_transform.get("anchor_y", 0.5)),
        "flip_horizontal": bool(raw_transform.get("flip_horizontal", False)),
        "flip_vertical": bool(raw_transform.get("flip_vertical", False)),
        "crop_x": float((crop or {}).get("x", 0.0)),
        "crop_y": float((crop or {}).get("y", 0.0)),
        "crop_width": float((crop or {}).get("width", 1.0)),
        "crop_height": float((crop or {}).get("height", 1.0)),
    }
    if not keyframes and _is_identity_transform(clip) and not framing and not crop_active:
        return None

    grouped: dict[str, list[dict[str, Any]]] = {}
    for keyframe in keyframes:
        prop = keyframe["property"]
        if prop not in _VISUAL_KEYFRAME_PROPERTIES:
            if prop in {"playback_rate", "volume_db"}:
                continue
            raise MltRenderError(
                f"Keyframe property {prop!r} is not supported by this visual MLT adapter."
            )
        grouped.setdefault(prop, []).append(keyframe)
    for entries in grouped.values():
        entries.sort(key=lambda item: item["time_us"])

    def value_at(prop: str, time_us: int) -> float:
        entries = grouped.get(prop, [])
        if not entries or time_us < entries[0]["time_us"]:
            return base[prop]
        if len(entries) == 1:
            return float(entries[0]["value"])
        for left, right in zip(entries, entries[1:]):
            if time_us <= right["time_us"]:
                span = right["time_us"] - left["time_us"]
                if span <= 0:
                    raise MltRenderError("Keyframe times must increase.")
                ratio = (time_us - left["time_us"]) / span
                eased = _eased_ratio(ratio, left)
                return float(left["value"]) + (float(right["value"]) - float(left["value"])) * eased
        return float(entries[-1]["value"])

    framing_mode = framing.get("mode") if framing else None
    source_width = source_height = 0
    if crop_active or framing_mode in {"fit", "fill"}:
        if source_dimensions is None:
            requirement = "Manual crop" if crop_active else framing_mode.title() + " framing"
            raise MltRenderError(f"{requirement} requires readable source width and height metadata.")
        source_width, source_height = source_dimensions
        if source_width <= 0 or source_height <= 0:
            raise MltRenderError("Framing/crop requires positive source dimensions.")

    if framing_mode in {"fit", "fill"}:
        base_framing_scale = (
            min(width / source_width, height / source_height)
            if framing_mode == "fit" else max(width / source_width, height / source_height)
        )
        default_framing_width = source_width * base_framing_scale
        default_framing_height = source_height * base_framing_scale
    else:
        default_framing_width = float(width)
        default_framing_height = float(height)

    has_animation = any(len(entries) > 1 for entries in grouped.values())
    if has_animation:
        sample_step = max(1, math.ceil(duration_frames / 10000))
        sample_times = {
            frame: frame * 1_000_000 * fps_den // fps_num
            for frame in range(0, duration_frames, sample_step)
        }
        sample_times[duration_frames - 1] = (
            (duration_frames - 1) * 1_000_000 * fps_den // fps_num
        )
        for keyframe in keyframes:
            if keyframe["property"] in _VISUAL_KEYFRAME_PROPERTIES:
                frame = min(_frame_at_us(keyframe["time_us"], fps_num, fps_den), duration_frames - 1)
                sample_times[frame] = keyframe["time_us"]
    else:
        sample_times = {0: 0}

    points: list[tuple[int, str, float, float]] = []
    for frame, time_us in sorted(sample_times.items()):
        values = {prop: value_at(prop, time_us) for prop in base}
        framing_width = default_framing_width
        framing_height = default_framing_height
        crop_source_offset_x = crop_source_offset_y = 0.0
        crop_view_width, crop_view_height = float(width), float(height)
        if crop_active:
            crop_x, crop_y = values["crop_x"], values["crop_y"]
            crop_w, crop_h = values["crop_width"], values["crop_height"]
            if (
                crop_x < 0 or crop_y < 0 or crop_w <= 0 or crop_h <= 0
                or crop_x + crop_w > 1.000000001
                or crop_y + crop_h > 1.000000001
            ):
                raise MltRenderError("Animated crop rectangle must stay inside the source frame.")
            if values["flip_horizontal"]:
                crop_x = 1.0 - crop_x - crop_w
            if values["flip_vertical"]:
                crop_y = 1.0 - crop_y - crop_h
            crop_source_width = crop_w * source_width
            crop_source_height = crop_h * source_height
            crop_scale = max(width / crop_source_width, height / crop_source_height)
            framing_width, framing_height = source_width * crop_scale, source_height * crop_scale
            crop_source_offset_x = crop_x * source_width * crop_scale
            crop_source_offset_y = crop_y * source_height * crop_scale
            crop_view_width = crop_source_width * crop_scale
            crop_view_height = crop_source_height * crop_scale

        rect_width = framing_width * values["scale_x"]
        rect_height = framing_height * values["scale_y"]
        if rect_width > 8192 or rect_height > 8192:
            raise MltRenderError("Transformed clip dimensions exceed the 8192-pixel safety limit.")
        if rect_width <= 0 or rect_height <= 0:
            raise MltRenderError("Animated scale must remain greater than zero.")
        if crop_active:
            rect_x = (width - crop_view_width * values["scale_x"]) / 2.0
            rect_y = (height - crop_view_height * values["scale_y"]) / 2.0
            rect_x -= crop_source_offset_x * values["scale_x"]
            rect_y -= crop_source_offset_y * values["scale_y"]
        elif framing_mode in {"fit", "fill"}:
            horizontal = framing.get("horizontal_alignment", "center")
            vertical = framing.get("vertical_alignment", "middle")
            rect_x = 0.0 if horizontal == "left" else (
                (width - rect_width) / 2.0 if horizontal == "center" else width - rect_width
            )
            rect_y = 0.0 if vertical == "top" else (
                (height - rect_height) / 2.0 if vertical == "middle" else height - rect_height
            )
        else:
            rect_x, rect_y = (width - rect_width) / 2.0, (height - rect_height) / 2.0

        angle = math.radians(values["rotation_deg"])
        cosine, sine = math.cos(angle), math.sin(angle)
        center_to_pivot_x = (0.5 - values["anchor_x"]) * rect_width
        center_to_pivot_y = (0.5 - values["anchor_y"]) * rect_height
        pivot_shift_x = cosine * center_to_pivot_x - sine * center_to_pivot_y - center_to_pivot_x
        pivot_shift_y = sine * center_to_pivot_x + cosine * center_to_pivot_y - center_to_pivot_y
        rect_x += values["position_x"] + pivot_shift_x
        rect_y += values["position_y"] + pivot_shift_y
        rect = f"{rect_x:.3f}/{rect_y:.3f}:{rect_width:.3f}x{rect_height:.3f}:1.000"
        points.append((frame, rect, values["rotation_deg"], values["opacity"]))

    if len(points) == 1:
        rect_value = points[0][1]
        rotation_value: str | float = points[0][2]
    else:
        rect_value = ";".join(f"{frame}={rect}" for frame, rect, _, _ in points)
        rotation_value = ";".join(
            f"{frame}={rotation:.6f}" for frame, _, rotation, _ in points
        )
    opacity_alpha_value = (
        ";".join(f"{frame}={opacity:.3f}" for frame, _, _, opacity in points)
        if len(points) > 1 else f"{points[0][3]:.3f}"
    )
    return {
        "rect": rect_value,
        "rotation": rotation_value,
        "opacity_alpha": opacity_alpha_value,
        "opacity_enabled": (
            any(not math.isclose(point[3], 1.0, abs_tol=1e-9) for point in points)
            or len(grouped.get("opacity", [])) > 1
        ),
        "animated": has_animation,
        "rotation_animated": len(grouped.get("rotation_deg", [])) > 1,
        "framing": dict(framing) if framing else None,
        "crop": dict(crop) if crop else ({"animated": True} if crop_keyframes else None),
        "flip_horizontal": base["flip_horizontal"],
        "flip_vertical": base["flip_vertical"],
    }


def _compile_audio_keyframes(
    clip: dict[str, Any],
    fps_num: int,
    fps_den: int,
    duration_frames: int,
) -> str | None:
    """Compile clip-local volume keyframes to an animated linear-amplitude curve."""
    entries = [
        item for item in clip.get("keyframes", [])
        if item["property"] == "volume_db"
    ]
    unsupported = [
        item["property"] for item in clip.get("keyframes", [])
        if item["property"] not in {"volume_db", "playback_rate"}
    ]
    if unsupported:
        raise MltRenderError(
            "Audio clips currently support volume_db and playback_rate keyframes only; "
            + ", ".join(sorted(set(unsupported)))
        )
    if not entries:
        return None

    entries.sort(key=lambda item: item["time_us"])

    def db_at(time_us: int) -> float:
        if time_us < entries[0]["time_us"]:
            return 0.0
        if len(entries) == 1:
            return float(entries[0]["value"])
        for left, right in zip(entries, entries[1:]):
            if time_us <= right["time_us"]:
                span = right["time_us"] - left["time_us"]
                if span <= 0:
                    raise MltRenderError("Audio keyframe times must increase.")
                ratio = (time_us - left["time_us"]) / span
                eased = _eased_ratio(ratio, left)
                start = float(left["value"])
                return start + (float(right["value"]) - start) * eased
        return float(entries[-1]["value"])

    animated = len(entries) > 1 and any(
        item.get("interpolation", "linear") != "linear" for item in entries[:-1]
    )
    step = max(1, math.ceil(duration_frames / 10000)) if animated else duration_frames
    sample_frames = set(range(0, duration_frames, step))
    sample_frames.update(
        min(_frame_at_us(item["time_us"], fps_num, fps_den), duration_frames - 1)
        for item in entries
    )
    sample_frames.add(duration_frames - 1)

    points = []
    for frame in sorted(sample_frames):
        time_us = frame * 1_000_000 * fps_den // fps_num
        decibels = db_at(time_us)
        gain = 10.0 ** (decibels / 20.0)
        points.append(f"{frame}={gain:.9f}")
    return ";".join(points)


def _probe_media_dimensions(path: Path) -> tuple[int, int]:
    """Read the first video/image stream dimensions using bounded FFprobe input."""
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height", "-of", "json", str(path),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        report = json.loads(result.stdout)
    except FileNotFoundError as exc:
        raise MltRenderError("FFprobe is required for fill framing source dimensions.") from exc
    except subprocess.TimeoutExpired as exc:
        raise MltRenderError("FFprobe timed out while reading fill framing dimensions.") from exc
    except (subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        raise MltRenderError("FFprobe could not read fill framing source dimensions.") from exc

    streams = report.get("streams", [])
    if not streams:
        raise MltRenderError("Fill framing source has no readable video/image stream.")
    width = streams[0].get("width")
    height = streams[0].get("height")
    if (
        isinstance(width, bool) or not isinstance(width, int) or not 1 <= width <= 32768
        or isinstance(height, bool) or not isinstance(height, int) or not 1 <= height <= 32768
    ):
        raise MltRenderError("Fill framing source dimensions are missing or outside safe limits.")
    return width, height


def _resolve_asset(asset: dict[str, Any], asset_root: Path) -> Path:
    storage_key = asset["storage_key"]
    raw_candidate = asset_root / storage_key
    if raw_candidate.is_symlink():
        raise MltRenderError(f"Asset {asset['id']} cannot be a symlink.")
    candidate = raw_candidate.resolve(strict=True)
    try:
        candidate.relative_to(asset_root)
    except ValueError as exc:
        raise MltRenderError(
            f"Asset {asset['id']} resolves outside the approved media directory."
        ) from exc
    if not candidate.is_file():
        raise MltRenderError(f"Asset {asset['id']} is not a regular file.")
    return candidate


def _format_sox_time(microseconds: int) -> str:
    hours, remainder = divmod(microseconds, 3_600_000_000)
    minutes, remainder = divmod(remainder, 60_000_000)
    seconds, fraction = divmod(remainder, 1_000_000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{fraction:06d}"


def _validate_effects(
    clip: dict[str, Any], track_type: str,
    assets: dict[str, dict[str, Any]] | None = None,
    asset_root: Path | None = None,
) -> list[dict[str, Any]]:
    accepted: list[dict[str, Any]] = []
    for effect in clip.get("effects", []):
        if effect.get("enabled", True) is False:
            continue
        effect_type = effect["type"]
        parameters = effect.get("parameters", {})
        if track_type == "audio":
            if effect_type == "gain":
                gain_db = parameters.get("gain_db", 0.0)
                if isinstance(gain_db, bool) or not isinstance(gain_db, (int, float)):
                    raise MltRenderError("gain.gain_db must be a number.")
                if not math.isfinite(float(gain_db)) or not -96.0 <= float(gain_db) <= 24.0:
                    raise MltRenderError("gain.gain_db must be between -96 and 24 dB.")
                gain = 10.0 ** (float(gain_db) / 20.0)
                accepted.append({
                    "type": "avfilter.volume",
                    "volume": f"{gain:.9f}",
                })
            elif effect_type == "fade":
                fade_in_us = parameters.get("fade_in_us", 0)
                fade_out_us = parameters.get("fade_out_us", 0)
                for name, value in (("fade_in_us", fade_in_us), ("fade_out_us", fade_out_us)):
                    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                        raise MltRenderError(f"fade.{name} must be a non-negative integer.")
                duration_us = clip["duration_us"]
                if fade_in_us + fade_out_us > duration_us:
                    raise MltRenderError("Audio fade-in and fade-out cannot exceed the clip duration.")
                if fade_in_us == 0 and fade_out_us == 0:
                    raise MltRenderError("An audio fade must have a non-zero fade-in or fade-out.")
                if fade_in_us:
                    accepted.append({
                        "type": "avfilter.afade",
                        "direction": "in",
                        "start_time": f"{0.0:.6f}",
                        "duration": f"{fade_in_us / 1_000_000:.6f}",
                        "curve": "qsin",
                    })
                if fade_out_us:
                    start_time = (duration_us - fade_out_us) / 1_000_000
                    accepted.append({
                        "type": "avfilter.afade",
                        "direction": "out",
                        "start_time": f"{start_time:.6f}",
                        "duration": f"{fade_out_us / 1_000_000:.6f}",
                        "curve": "qsin",
                    })
            elif effect_type == "voice_highpass":
                if set(parameters) - {"frequency_hz", "poles"}:
                    raise MltRenderError("voice_highpass contains unsupported parameters.")
                frequency = parameters.get("frequency_hz", 80.0)
                poles = parameters.get("poles", 2)
                if (
                    isinstance(frequency, bool)
                    or not isinstance(frequency, (int, float))
                    or not math.isfinite(float(frequency))
                    or not 20.0 <= float(frequency) <= 1000.0
                ):
                    raise MltRenderError("voice_highpass.frequency_hz must be between 20 and 1000 Hz.")
                if isinstance(poles, bool) or not isinstance(poles, int) or not 1 <= poles <= 2:
                    raise MltRenderError("voice_highpass.poles must be an integer from 1 to 2.")
                accepted.append({
                    "type": "avfilter.highpass",
                    "frequency": float(frequency),
                    "poles": poles,
                })
            elif effect_type == "voice_compressor":
                if set(parameters) - {"threshold_db", "ratio", "attack_ms", "release_ms"}:
                    raise MltRenderError("voice_compressor contains unsupported parameters.")
                threshold_db = parameters.get("threshold_db", -18.0)
                ratio = parameters.get("ratio", 3.0)
                attack = parameters.get("attack_ms", 10.0)
                release = parameters.get("release_ms", 120.0)
                for name, value, minimum, maximum in (
                    ("threshold_db", threshold_db, -60.0, 0.0),
                    ("ratio", ratio, 1.0, 20.0),
                    ("attack_ms", attack, 0.1, 200.0),
                    ("release_ms", release, 10.0, 1000.0),
                ):
                    if (
                        isinstance(value, bool)
                        or not isinstance(value, (int, float))
                        or not math.isfinite(float(value))
                        or not minimum <= float(value) <= maximum
                    ):
                        raise MltRenderError(
                            f"voice_compressor.{name} must be between {minimum:g} and {maximum:g}."
                        )
                accepted.append({
                    "type": "avfilter.acompressor",
                    "threshold": round(10.0 ** (float(threshold_db) / 20.0), 9),
                    "ratio": float(ratio),
                    "attack": float(attack),
                    "release": float(release),
                })
            else:
                raise MltRenderError(
                    f"Audio effect {effect_type!r} is not in the approved audio filter allowlist."
                )
            continue
        if effect_type == "brightness":
            level = parameters.get("level", 1.0)
            if isinstance(level, bool) or not isinstance(level, (int, float)):
                raise MltRenderError("brightness.level must be a number.")
            if not math.isfinite(float(level)) or not 0.0 <= float(level) <= 15.0:
                raise MltRenderError("brightness.level must be between 0 and 15.")
            accepted.append({"type": "brightness", "level": float(level)})
        elif effect_type == "exposure":
            if set(parameters) - {"exposure", "black"}:
                raise MltRenderError("exposure contains unsupported parameters.")
            values = {}
            for name, default, minimum, maximum in (
                ("exposure", 0.0, -3.0, 3.0), ("black", 0.0, -1.0, 1.0),
            ):
                value = parameters.get(name, default)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not minimum <= float(value) <= maximum:
                    raise MltRenderError(f"exposure.{name} must be between {minimum:g} and {maximum:g}.")
                values[name] = float(value)
            accepted.append({"type": "avfilter.exposure", **values})
        elif effect_type == "temperature":
            if set(parameters) - {"temperature", "mix", "preserve_lightness"}:
                raise MltRenderError("temperature contains unsupported parameters.")
            temperature = parameters.get("temperature", 6500)
            mix = parameters.get("mix", 1.0)
            preserve = parameters.get("preserve_lightness", True)
            if isinstance(temperature, bool) or not isinstance(temperature, (int, float)) or not math.isfinite(float(temperature)) or not 1000 <= float(temperature) <= 40000:
                raise MltRenderError("temperature.temperature must be between 1000 and 40000 K.")
            if isinstance(mix, bool) or not isinstance(mix, (int, float)) or not math.isfinite(float(mix)) or not 0 <= float(mix) <= 1:
                raise MltRenderError("temperature.mix must be between 0 and 1.")
            if not isinstance(preserve, bool):
                raise MltRenderError("temperature.preserve_lightness must be boolean.")
            accepted.append({
                "type": "avfilter.colortemperature", "temperature": float(temperature),
                "mix": float(mix), "preserve_lightness": preserve,
            })
        elif effect_type == "hue":
            if set(parameters) - {"hue_degrees", "saturation", "brightness"}:
                raise MltRenderError("hue contains unsupported parameters.")
            values = {}
            for name, default, minimum, maximum in (
                ("hue_degrees", 0.0, -180.0, 180.0),
                ("saturation", 1.0, 0.0, 3.0),
                ("brightness", 0.0, -1.0, 1.0),
            ):
                value = parameters.get(name, default)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not minimum <= float(value) <= maximum:
                    raise MltRenderError(f"hue.{name} must be between {minimum:g} and {maximum:g}.")
                values[name] = float(value)
            accepted.append({
                "type": "avfilter.hue", "hue": values["hue_degrees"],
                "saturation": values["saturation"], "brightness": values["brightness"],
            })
        elif effect_type == "curves":
            if not parameters or set(parameters) - {"master", "red", "green", "blue"}:
                raise MltRenderError("curves requires supported master/red/green/blue channels.")
            mapped = {}
            for channel, curve in parameters.items():
                if not isinstance(curve, str) or len(curve) > 128:
                    raise MltRenderError(f"curves.{channel} must be a curve string.")
                points = curve.split()
                try:
                    parsed = [tuple(float(part) for part in point.split("/")) for point in points]
                except (TypeError, ValueError):
                    raise MltRenderError(f"curves.{channel} has invalid x/y points.") from None
                if not 2 <= len(parsed) <= 8 or any(len(p) != 2 or not all(math.isfinite(v) and 0 <= v <= 1 for v in p) for p in parsed):
                    raise MltRenderError(f"curves.{channel} points must be between 0 and 1.")
                if parsed[0][0] != 0 or parsed[-1][0] != 1 or any(a[0] >= b[0] for a,b in zip(parsed, parsed[1:])):
                    raise MltRenderError(f"curves.{channel} x coordinates must increase from 0 to 1.")
                mapped[channel] = curve
            accepted.append({"type": "avfilter.curves", **mapped})
        elif effect_type == "vibrance":
            intensity = parameters.get("intensity", 0.0)
            if set(parameters) - {"intensity"} or isinstance(intensity, bool) or not isinstance(intensity, (int, float)) or not math.isfinite(float(intensity)) or not -2 <= float(intensity) <= 2:
                raise MltRenderError("vibrance.intensity must be between -2 and 2.")
            accepted.append({"type": "avfilter.vibrance", "intensity": float(intensity)})
        elif effect_type == "hsl_range":
            names = {"red": "r", "yellow": "y", "green": "g", "cyan": "c", "blue": "b", "magenta": "m"}
            if set(parameters) != {"color_range", "hue_degrees", "range_saturation", "range_intensity"} or parameters.get("color_range") not in names:
                raise MltRenderError("hsl_range requires a supported colour range and all three adjustments.")
            mapped = {}
            for name, low, high in (("hue_degrees", -180, 180), ("range_saturation", -1, 1), ("range_intensity", -1, 1)):
                value = parameters[name]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not low <= float(value) <= high:
                    raise MltRenderError(f"hsl_range.{name} must be between {low} and {high}.")
                mapped[{"hue_degrees":"hue","range_saturation":"saturation","range_intensity":"intensity"}[name]] = float(value)
            mapped["colors"] = names[parameters["color_range"]]
            accepted.append({"type": "avfilter.huesaturation", **mapped})
        elif effect_type == "geometric_mask":
            shape = parameters.get("shape", "circle")
            cx, cy = float(parameters.get("center_x", 0.5)), float(parameters.get("center_y", 0.5))
            width, height = float(parameters.get("width", 0.5)), float(parameters.get("height", 0.5))
            softness = float(parameters.get("softness", 0.0))
            invert = bool(parameters.get("invert", False))
            if shape == "circle":
                distance = f"sqrt(((X-W*{cx:.8f})/(W*{width/2:.8f}))^2+((Y-H*{cy:.8f})/(H*{height/2:.8f}))^2)"
            else:
                distance = f"max(abs((X-W*{cx:.8f})/(W*{width/2:.8f})),abs((Y-H*{cy:.8f})/(H*{height/2:.8f})))"
            if softness > 0:
                coverage = f"clip((1-{distance})/{softness:.8f}+0.5,0,1)"
            else:
                coverage = f"if(lte({distance},1),1,0)"
            if invert:
                coverage = f"(1-({coverage}))"
            accepted.append({"type": "avfilter.geq", "alpha_expression": f"alpha(X,Y)*({coverage})"})
        elif effect_type == "lut3d":
            if set(parameters) - {"asset_id", "interpolation"}:
                raise MltRenderError("lut3d contains unsupported parameters.")
            asset_id = parameters.get("asset_id")
            lut_asset = (assets or {}).get(asset_id) if isinstance(asset_id, str) else None
            if not lut_asset or lut_asset.get("media_type") != "lut":
                raise MltRenderError("lut3d must reference a registered project LUT asset.")
            if asset_root is None:
                raise MltRenderError("lut3d asset root is unavailable.")
            interpolation = parameters.get("interpolation", "tetrahedral")
            if interpolation not in {"nearest", "trilinear", "tetrahedral", "pyramid", "prism"}:
                raise MltRenderError("lut3d interpolation is unsupported.")
            lut_path = _resolve_asset(lut_asset, asset_root)
            try:
                parse_cube_lut(lut_path.read_bytes())
            except (OSError, ValueError) as exc:
                raise MltRenderError("Registered LUT failed strict .cube validation.") from exc
            accepted.append({"type": "avfilter.lut3d", "file": str(lut_path),
                            "interpolation": interpolation})
        elif effect_type == "film_grain":
            strength, seed = parameters.get("strength", 0), parameters.get("seed", -1)
            if set(parameters) - {"strength", "seed"} or isinstance(strength, bool) or not isinstance(strength, int) or not 0 <= strength <= 100:
                raise MltRenderError("film_grain.strength must be an integer from 0 to 100.")
            if isinstance(seed, bool) or not isinstance(seed, int) or not -1 <= seed <= 2147483647:
                raise MltRenderError("film_grain.seed is outside the supported range.")
            if strength:
                accepted.append({"type": "avfilter.noise", "all_strength": strength,
                                "all_seed": seed, "all_flags": "t"})
        elif effect_type == "vignette":
            angle = parameters.get("angle", 0.0)
            if set(parameters) - {"angle"} or isinstance(angle, bool) or not isinstance(angle, (int, float)) or not math.isfinite(float(angle)) or not 0 <= angle <= 1.5:
                raise MltRenderError("vignette.angle must be between 0 and 1.5 radians.")
            if angle:
                accepted.append({"type": "avfilter.vignette", "angle": float(angle), "mode": "forward"})
        elif effect_type == "sharpen":
            amount, size = parameters.get("amount", 0.0), parameters.get("size", 5)
            if set(parameters) - {"amount", "size"} or isinstance(amount, bool) or not isinstance(amount, (int, float)) or not math.isfinite(float(amount)) or not -2 <= amount <= 5:
                raise MltRenderError("sharpen.amount must be between -2 and 5.")
            if isinstance(size, bool) or not isinstance(size, int) or not 3 <= size <= 23 or size % 2 == 0:
                raise MltRenderError("sharpen.size must be an odd integer from 3 to 23.")
            if amount:
                accepted.append({"type": "avfilter.unsharp", "luma_msize_x": size,
                                "luma_msize_y": size, "luma_amount": float(amount)})
        elif effect_type == "color_balance":
            channel_names = {
                "red_shadows": "rs", "green_shadows": "gs", "blue_shadows": "bs",
                "red_midtones": "rm", "green_midtones": "gm", "blue_midtones": "bm",
                "red_highlights": "rh", "green_highlights": "gh", "blue_highlights": "bh",
            }
            if set(parameters) - set(channel_names) - {"preserve_lightness"}:
                raise MltRenderError("color_balance contains unsupported parameters.")
            mapped = {}
            for name, option in channel_names.items():
                value = parameters.get(name, 0.0)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not -1 <= float(value) <= 1:
                    raise MltRenderError(f"color_balance.{name} must be between -1 and 1.")
                mapped[option] = float(value)
            preserve = parameters.get("preserve_lightness", True)
            if not isinstance(preserve, bool):
                raise MltRenderError("color_balance.preserve_lightness must be boolean.")
            mapped["pl"] = 1 if preserve else 0
            accepted.append({"type": "avfilter.colorbalance", **mapped})
        elif effect_type in {"contrast", "saturation"}:
            value = parameters.get("value", 1.0)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise MltRenderError(f"{effect_type}.value must be a number.")
            upper = 4.0 if effect_type == "contrast" else 3.0
            if not math.isfinite(float(value)) or not 0.0 <= float(value) <= upper:
                raise MltRenderError(f"{effect_type}.value must be between 0 and {upper:g}.")
            accepted.append({
                "type": "avfilter.eq",
                "contrast": float(value) if effect_type == "contrast" else 1.0,
                "saturation": float(value) if effect_type == "saturation" else 1.0,
            })
        elif effect_type == "chroma":
            key = parameters.get("key", "#00ff00")
            variance = parameters.get("variance", 0.15)
            if not isinstance(key, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", key):
                raise MltRenderError("chroma.key must be a #RRGGBB colour.")
            if isinstance(variance, bool) or not isinstance(variance, (int, float)):
                raise MltRenderError("chroma.variance must be a number.")
            if not math.isfinite(float(variance)) or not 0.0 <= float(variance) <= 1.0:
                raise MltRenderError("chroma.variance must be between 0 and 1.")
            spill = parameters.get("spill_suppression", 0.0)
            spill_type = parameters.get("spill_type", "green")
            if spill:
                accepted.append({"type": "avfilter.despill", "spill_type": spill_type,
                                "mix": float(spill), "expand": 0.0})
            if "similarity" in parameters or "blend" in parameters:
                similarity = parameters.get("similarity", 0.01)
                blend = parameters.get("blend", 0.0)
                for name, value, minimum, maximum in (
                    ("similarity", similarity, 0.00001, 1.0),
                    ("blend", blend, 0.0, 1.0),
                ):
                    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not minimum <= float(value) <= maximum:
                        raise MltRenderError(f"chroma.{name} must be between {minimum:g} and {maximum:g}.")
                accepted.append({
                    "type": "avfilter.colorkey",
                    "color": key,
                    "similarity": float(similarity),
                    "blend": float(blend),
                })
            else:
                accepted.append({
                    "type": "chroma",
                    "key": key,
                    "variance": float(variance),
                })
        else:
            raise MltRenderError(
                f"Effect {effect_type!r} is not in the approved MLT filter allowlist."
            )
    return accepted


def compile_render_plan(
    project_document: Any,
    asset_root: str | Path,
    output_settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate a project and produce a safe, frame-based MLT render plan."""
    project = validate_project(project_document)
    root = Path(asset_root).resolve(strict=True)
    if not root.is_dir():
        raise MltRenderError("The media root must be an existing directory.")

    profile = project["video_profile"]
    settings = output_settings or {}
    if not isinstance(settings, dict) or set(settings) - {
        "width", "height", "fps_numerator", "fps_denominator", "quality"
    }:
        raise MltRenderError("Video export settings contain unsupported fields.")
    if ("width" in settings) != ("height" in settings):
        raise MltRenderError("Video export width and height must be supplied together.")
    if ("fps_numerator" in settings) != ("fps_denominator" in settings):
        raise MltRenderError("Video export frame rate needs both numerator and denominator.")
    width = settings.get("width", profile["width"])
    height = settings.get("height", profile["height"])
    fps_num = settings.get("fps_numerator", profile["frame_rate"]["numerator"])
    fps_den = settings.get("fps_denominator", profile["frame_rate"]["denominator"])
    quality = settings.get("quality", "renderer_default")
    if "width" in settings or "height" in settings:
        if (isinstance(width, bool) or not isinstance(width, int) or
            isinstance(height, bool) or not isinstance(height, int) or
            width < 144 or height < 144 or width > 1920 or height > 1920 or
            width % 2 or height % 2):
            raise MltRenderError("Video export dimensions must be even whole numbers from 144 to 1920.")
    if "fps_numerator" in settings or "fps_denominator" in settings:
        if (isinstance(fps_num, bool) or not isinstance(fps_num, int) or
            isinstance(fps_den, bool) or not isinstance(fps_den, int) or
            (fps_num, fps_den) not in {
                (24, 1), (25, 1), (30, 1), (50, 1), (60, 1), (30000, 1001), (60000, 1001)
            }):
            raise MltRenderError("Video export frame rate is not supported.")
    if quality not in {"renderer_default", "draft", "standard", "high"}:
        raise MltRenderError("Video export quality is not supported.")
    assets = {asset["id"]: asset for asset in project["assets"]}

    tracks = project["tracks"]
    enabled_tracks = [
        track for track in tracks
        if track.get("enabled", True)
        and track["type"] in {"video", "overlay", "text", "audio"}
        and not (track["type"] == "audio" and track.get("muted", False))
    ]

    # Solo is evaluated independently for visual layers and audio sources.
    # Soloing a video/overlay hides other visual layers but keeps separate
    # music/audio tracks. Soloing an audio track keeps the picture intact and
    # suppresses audio from every non-solo source.
    visual_types = {"video", "overlay", "text"}
    visual_solo_active = any(
        track.get("solo", False) and track["type"] in visual_types
        for track in enabled_tracks
    )
    audio_solo_active = any(
        track.get("solo", False) and track["type"] == "audio"
        for track in enabled_tracks
    )
    if visual_solo_active:
        enabled_tracks = [
            track for track in enabled_tracks
            if track["type"] not in visual_types or track.get("solo", False)
        ]
    if audio_solo_active:
        enabled_tracks = [
            track for track in enabled_tracks
            if track["type"] != "audio" or track.get("solo", False)
        ]

    # First transition increment: isolated dissolves between adjacent clips
    # on one visual track. More complex transition graphs remain rejected.
    ordered_by_track = {
        track["id"]: sorted(track["clips"], key=lambda item: item["start_us"])
        for track in enabled_tracks
    }
    clip_locations: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    clip_positions: dict[str, int] = {}
    for track in enabled_tracks:
        for position, clip in enumerate(ordered_by_track[track["id"]]):
            clip_locations[clip["id"]] = (track, clip)
            clip_positions[clip["id"]] = position

    transitions_by_track: dict[str, list[dict[str, Any]]] = {
        track["id"]: [] for track in enabled_tracks
    }
    transition_clip_ids: set[str] = set()
    for transition in project.get("transitions", []):
        transition_type = transition["type"]
        parameters = transition.get("parameters", {})
        if transition_type == "dissolve":
            if parameters:
                raise MltRenderError("Dissolve transition parameters are not enabled yet.")
            clean_parameters: dict[str, Any] = {}
        elif transition_type == "wipe":
            unknown = sorted(set(parameters) - {"direction", "softness"})
            if unknown:
                raise MltRenderError("Unsupported wipe parameter(s): " + ", ".join(unknown))
            direction = parameters.get("direction", "left_to_right")
            if not isinstance(direction, str) or direction not in {"left_to_right", "right_to_left"}:
                raise MltRenderError("wipe.direction must be left_to_right or right_to_left.")
            softness = parameters.get("softness", 0.08)
            if isinstance(softness, bool) or not isinstance(softness, (int, float)) or not math.isfinite(float(softness)) or not 0 <= float(softness) <= 1:
                raise MltRenderError("wipe.softness must be a number from 0 to 1.")
            clean_parameters = {"direction": direction, "softness": float(softness)}
        else:
            raise MltRenderError("Only dissolve and wipe transitions are enabled in this adapter stage.")
        from_id = transition["from_clip_id"]
        to_id = transition["to_clip_id"]
        if from_id not in clip_locations or to_id not in clip_locations:
            raise MltRenderError(
                "A transition must reference clips on enabled video or overlay tracks."
            )
        from_track, from_clip = clip_locations[from_id]
        to_track, to_clip = clip_locations[to_id]
        if from_track["id"] != to_track["id"] or from_track["type"] not in {"video", "overlay"}:
            raise MltRenderError(
                "A dissolve must connect two clips on the same visual track."
            )
        if clip_positions[to_id] != clip_positions[from_id] + 1:
            raise MltRenderError("A dissolve must connect adjacent clips on its track.")
        if from_id in transition_clip_ids or to_id in transition_clip_ids:
            raise MltRenderError(
                "This adapter stage allows only isolated dissolve pairs; a clip cannot "
                "belong to two transitions yet."
            )
        duration_frames = _frame_at_us(transition["duration_us"], fps_num, fps_den)
        from_end_frame = _frame_at_us(
            from_clip["start_us"] + from_clip["duration_us"], fps_num, fps_den
        )
        to_start_frame = _frame_at_us(to_clip["start_us"], fps_num, fps_den)
        overlap_frames = from_end_frame - to_start_frame
        if duration_frames < 1 or overlap_frames != duration_frames:
            raise MltRenderError(
                "The dissolve duration must exactly match the timeline overlap "
                "between its two clips at the project frame rate."
            )
        transitions_by_track[from_track["id"]].append({
            "from_clip_id": from_id,
            "to_clip_id": to_id,
            "type": transition_type,
            "parameters": clean_parameters,
            "duration_frames": duration_frames,
        })
        transition_clip_ids.update((from_id, to_id))

    planned_tracks: list[dict[str, Any]] = []
    maximum_end_frame = 0
    clip_count = 0

    for track in sorted(enabled_tracks, key=lambda item: item["order"]):
        if not track["clips"]:
            continue
        planned_clips: list[dict[str, Any]] = []
        cursor_frame = 0
        previous_clip_id: str | None = None

        for clip in ordered_by_track[track["id"]]:
            clip_count += 1
            if clip_count > 250:
                raise MltRenderError("This adapter stage supports at most 250 clips per project.")

            allowed_kinds = {
                "video": {"video"},
                "overlay": {"video", "image", "graphic"},
                "text": {"text"},
                "audio": {"audio"},
            }[track["type"]]
            if clip["kind"] not in allowed_kinds:
                raise MltRenderError(
                    f"Clip type {clip['kind']!r} is not enabled on a {track['type']} track."
                )
            playback_rate = float(clip.get("playback_rate", 1.0))
            visual_asset = None
            visual_media_path = None
            source_dimensions = None
            if clip["kind"] in {"video", "image"}:
                visual_asset = assets[clip["media_id"]]
                expected_type = "video" if clip["kind"] == "video" else "image"
                if visual_asset["media_type"] != expected_type:
                    raise MltRenderError(
                        f"Asset type {visual_asset['media_type']!r} is not supported "
                        f"for a {clip['kind']} clip in this adapter stage."
                    )
                visual_media_path = _resolve_asset(visual_asset, root)
                if (
                    clip.get("framing", {}).get("mode") in {"fit", "fill"}
                    or clip.get("crop")
                    or any(item["property"] in {"crop_x", "crop_y", "crop_width", "crop_height"}
                           for item in clip.get("keyframes", []))
                ):
                    source_dimensions = _probe_media_dimensions(visual_media_path)
            if not 0.05 <= playback_rate <= 16.0:
                raise MltRenderError("Playback speed must be between 0.05x and 16x.")
            preserve_pitch = bool(clip.get(
                "preserve_pitch", clip["kind"] in {"video", "audio"}
            ))
            if preserve_pitch and (
                playback_rate < 0.1 or any(
                    frame["property"] == "playback_rate" and float(frame["value"]) < 0.1
                    for frame in clip.get("keyframes", [])
                )
            ):
                raise MltRenderError(
                    "Pitch preservation is supported from 0.1x speed upward."
                )
            if clip["kind"] in {"image", "text", "graphic"} and not math.isclose(
                playback_rate, 1.0, abs_tol=1e-9
            ):
                raise MltRenderError("Playback speed applies only to video and audio clips.")
            audio_keyframes = None
            if track["type"] == "audio":
                if clip.get("transform"):
                    raise MltRenderError("Audio clips cannot use visual transforms.")
                audio_keyframes = _compile_audio_keyframes(
                    clip, fps_num, fps_den,
                    _frame_at_us(clip["start_us"] + clip["duration_us"], fps_num, fps_den)
                    - _frame_at_us(clip["start_us"], fps_num, fps_den),
                )
                clip_transform = None
            elif clip["kind"] == "text":
                if clip.get("transform"):
                    logger.warning(
                        "Unsupported legacy text transform ignored; rendering the text clip statically.",
                        extra={
                            "event": "text_transform_static_fallback",
                            "clip_id": clip["id"],
                        },
                    )
                supported_text_properties = {
                    "position_x", "position_y", "scale_x", "scale_y",
                    "rotation_deg", "opacity",
                }
                unsupported_text_properties = sorted({
                    item["property"] for item in clip.get("keyframes", [])
                    if item["property"] not in supported_text_properties
                })
                if unsupported_text_properties:
                    raise MltRenderError(
                        "Unsupported text keyframe property: "
                        + ", ".join(unsupported_text_properties)
                    )
                _ffmpeg_text_opacity_filters(
                    clip.get("keyframes", []), fps_num, fps_den
                )
                _ffmpeg_text_transform_filters(
                    clip.get("keyframes", []), fps_num, fps_den, 0.0,
                    width, height,
                )
                clip_transform = None
            else:
                clip_transform = _compile_clip_transform(
                    clip, width, height,
                    fps_num, fps_den,
                    _frame_at_us(clip["start_us"] + clip["duration_us"], fps_num, fps_den)
                    - _frame_at_us(clip["start_us"], fps_num, fps_den),
                    source_dimensions=source_dimensions,
                )

            start_frame = _frame_at_us(clip["start_us"], fps_num, fps_den)
            end_frame = _frame_at_us(
                clip["start_us"] + clip["duration_us"], fps_num, fps_den
            )
            duration_frames = end_frame - start_frame
            if duration_frames < 1:
                raise MltRenderError("A clip is shorter than one output frame.")
            transition = (
                next(
                    (
                        item for item in transitions_by_track[track["id"]]
                        if item["from_clip_id"] == previous_clip_id
                        and item["to_clip_id"] == clip["id"]
                    ),
                    None,
                )
                if previous_clip_id is not None else None
            )
            if start_frame < cursor_frame:
                overlap_frames = cursor_frame - start_frame
                if transition is None or transition["duration_frames"] != overlap_frames:
                    raise MltRenderError(
                        f"Clips overlap on track {track['id']} without a matching "
                        "validated dissolve transition."
                    )
            elif transition is not None:
                raise MltRenderError(
                    "The dissolve duration must be represented as an overlap "
                    "between the two clips on the timeline."
                )

            if clip["kind"] in {"text", "graphic"}:
                source_in_frame = 0
                source_out_frame = duration_frames - 1
                render_in_frame = 0
                render_out_frame = duration_frames - 1
                speed_segments: list[dict[str, Any]] = []
                media_id = None
                media_path = None
                text_spec = dict(clip["text"]) if clip["kind"] == "text" else None
                graphic_spec = dict(clip["graphic"]) if clip["kind"] == "graphic" else None
            else:
                graphic_spec = None
                source_in_us = clip.get("source_in_us", 0)
                source_in_frame = _frame_at_us(source_in_us, fps_num, fps_den)
                speed_segments, expected_source_frames = _compile_speed_segments(
                    clip, duration_frames, fps_num, fps_den, source_in_frame
                )
                source_out_us = clip.get("source_out_us")
                if source_out_us is None:
                    source_out_us = source_in_us + round(
                        expected_source_frames * 1_000_000 * fps_den / fps_num
                    )
                source_out_exclusive = _frame_at_us(source_out_us, fps_num, fps_den)
                source_out_frame = source_out_exclusive - 1
                source_frames = source_out_exclusive - source_in_frame
                if abs(source_frames - expected_source_frames) > 1.01:
                    raise MltRenderError(
                        f"Clip {clip['id']} source range ({source_frames} frames) does not "
                        f"match the integrated playback speed curve "
                        f"({expected_source_frames:.3f} source frames)."
                    )
                render_in_frame = speed_segments[0]["render_in_frame"]
                render_out_frame = speed_segments[-1]["render_out_frame"]
                asset = assets[clip["media_id"]]
                expected_media_type = {
                    "video": "video", "image": "image", "audio": "audio",
                }[clip["kind"]]
                if asset["media_type"] != expected_media_type:
                    raise MltRenderError(
                        f"Asset type {asset['media_type']!r} is not supported for "
                        f"a {clip['kind']} clip in this adapter stage."
                    )
                media_id = clip["media_id"]
                media_path = (
                    visual_media_path if visual_media_path is not None
                    else _resolve_asset(asset, root)
                )
                text_spec = None

            effects = _validate_effects(clip, track["type"], assets, root)
            planned_clips.append({
                "id": clip["id"],
                "kind": clip["kind"],
                "media_id": media_id,
                "path": media_path,
                "text": text_spec,
                "graphic": graphic_spec,
                "start_frame": start_frame,
                "duration_frames": duration_frames,
                "source_in_frame": source_in_frame,
                "source_out_frame": source_out_frame,
                "source_in_us": int(clip.get("source_in_us", 0)),
                "render_in_frame": render_in_frame,
                "render_out_frame": render_out_frame,
                "playback_rate": playback_rate,
                "preserve_pitch": preserve_pitch,
                "speed_segments": speed_segments,
                "effects": effects,
                "transform": clip_transform,
                "audio_keyframes": audio_keyframes,
                "audio_volume_keyframes": [
                    dict(item) for item in clip.get("keyframes", [])
                    if item.get("property") == "volume_db"
                ],
                "keyframes": clip.get("keyframes", []) if clip["kind"] == "text" else [],
                "word_timings": clip.get("word_timings", []) if clip["kind"] == "text" else [],
                "duration_us": clip["duration_us"],
            })
            cursor_frame = end_frame
            previous_clip_id = clip["id"]
            maximum_end_frame = max(maximum_end_frame, end_frame)

        if planned_clips:
            planned_tracks.append({
                "id": track["id"],
                "type": track["type"],
                "order": track["order"],
                "muted": bool(
                    track.get("muted", False)
                    or (audio_solo_active and track["type"] != "audio")
                ),
                "solo": bool(track.get("solo", False)),
                "visible": bool(track.get("visible", True)),
                "audio_gain_db": float(track.get("audio_gain_db", 0)),
                "audio_pan": float(track.get("audio_pan", 0)),
                "blend_mode": track.get("blend_mode", "normal"),
                "clips": planned_clips,
                "transitions": transitions_by_track[track["id"]],
            })

    if not any(track["type"] in {"video", "overlay"} for track in planned_tracks):
        raise MltRenderError("The project has no enabled video clips to render.")
    if maximum_end_frame > 30 * 60 * fps_num / fps_den:
        raise MltRenderError("The first MLT adapter stage is limited to 30 minutes per render.")

    return {
        "project_id": project["id"],
        "revision": project.get("revision", 1),
        "width": width,
        "height": height,
        "fps_num": fps_num,
        "fps_den": fps_den,
        "quality": quality,
        "total_frames": maximum_end_frame,
        "tracks": planned_tracks,
    }


def _apply_track_audio_routing(
    mlt: Any, profile: Any, producer: Any, *, gain_db: float = 0.0, pan: float = 0.0,
) -> None:
    """Apply a track's volume and stereo-balance settings to its audio signal."""
    if not math.isfinite(float(gain_db)) or not -96.0 <= float(gain_db) <= 24.0:
        raise MltRenderError("Track audio gain must be between -96 and 24 dB.")
    if not math.isfinite(float(pan)) or not -1.0 <= float(pan) <= 1.0:
        raise MltRenderError("Track audio pan must be between -1 (left) and 1 (right).")
    if not math.isclose(float(gain_db), 0.0, abs_tol=1e-9):
        volume = mlt.Filter(profile, "avfilter.volume")
        if not volume.is_valid():
            raise MltRenderError("The required LGPL FFmpeg volume filter is not installed.")
        volume.set("av.volume", f"{10.0 ** (float(gain_db) / 20.0):.9f}")
        volume.set("av.precision", "double")
        producer.attach(volume)
    if not math.isclose(float(pan), 0.0, abs_tol=1e-9):
        panner = mlt.Filter(profile, "panner")
        if not panner.is_valid():
            raise MltRenderError("The required LGPL MLT panner filter is not installed.")
        panner.set("channel", -1)
        panner.set("gang", 1)
        panner.set("split", (float(pan) + 1.0) / 2.0)
        producer.attach(panner)


def _apply_clip_effects(mlt: Any, profile: Any, producer: Any,
                        effects: list[dict[str, Any]]) -> None:
    for effect in effects:
        service = effect["type"]
        filter_instance = mlt.Filter(profile, service)
        if not filter_instance.is_valid():
            raise MltRenderError(f"Required MLT filter {service!r} is not installed.")
        if service == "brightness":
            filter_instance.set("level", effect["level"])
        elif service == "chroma":
            filter_instance.set("key", effect["key"])
            filter_instance.set("variance", effect["variance"])
        elif service == "avfilter.geq":
            # geq requires a colour-plane expression before it will initialise.
            # Preserve each YUV plane and modify only alpha for the mask.
            filter_instance.set("av.lum_expr", "lum(X,Y)")
            filter_instance.set("av.cb_expr", "cb(X,Y)")
            filter_instance.set("av.cr_expr", "cr(X,Y)")
            filter_instance.set("av.alpha_expr", effect["alpha_expression"])
        elif service == "avfilter.despill":
            filter_instance.set("av.type", effect["spill_type"])
            filter_instance.set("av.mix", effect["mix"])
            filter_instance.set("av.expand", effect["expand"])
        elif service == "avfilter.colorkey":
            filter_instance.set("av.color", effect["color"])
            filter_instance.set("av.similarity", effect["similarity"])
            filter_instance.set("av.blend", effect["blend"])
        elif service == "avfilter.eq":
            filter_instance.set("av.contrast", effect["contrast"])
            filter_instance.set("av.saturation", effect["saturation"])
        elif service == "avfilter.exposure":
            filter_instance.set("av.exposure", effect["exposure"])
            filter_instance.set("av.black", effect["black"])
        elif service == "avfilter.colortemperature":
            filter_instance.set("av.temperature", effect["temperature"])
            filter_instance.set("av.mix", effect["mix"])
            filter_instance.set("av.pl", "1" if effect["preserve_lightness"] else "0")
        elif service == "avfilter.hue":
            filter_instance.set("av.h", effect["hue"])
            filter_instance.set("av.s", effect["saturation"])
            filter_instance.set("av.b", effect["brightness"])
        elif service == "avfilter.colorbalance":
            for option in ("rs", "gs", "bs", "rm", "gm", "bm", "rh", "gh", "bh", "pl"):
                filter_instance.set("av." + option, effect[option])
        elif service == "avfilter.curves":
            for option in ("master", "red", "green", "blue"):
                if option in effect:
                    filter_instance.set("av." + option, effect[option])
        elif service == "avfilter.vibrance":
            filter_instance.set("av.intensity", effect["intensity"])
        elif service == "avfilter.huesaturation":
            filter_instance.set("av.colors", effect["colors"])
            filter_instance.set("av.hue", effect["hue"])
            filter_instance.set("av.saturation", effect["saturation"])
            filter_instance.set("av.intensity", effect["intensity"])
        elif service == "avfilter.lut3d":
            filter_instance.set("av.file", effect["file"])
            filter_instance.set("av.interpolation", effect["interpolation"])
        elif service == "avfilter.noise":
            filter_instance.set("av.all_strength", effect["all_strength"])
            filter_instance.set("av.all_seed", effect["all_seed"])
            filter_instance.set("av.all_flags", effect["all_flags"])
        elif service == "avfilter.vignette":
            filter_instance.set("av.angle", effect["angle"])
            filter_instance.set("av.mode", effect["mode"])
        elif service == "avfilter.unsharp":
            filter_instance.set("av.luma_msize_x", effect["luma_msize_x"])
            filter_instance.set("av.luma_msize_y", effect["luma_msize_y"])
            filter_instance.set("av.luma_amount", effect["luma_amount"])
        elif service == "avfilter.highpass":
            filter_instance.set("av.frequency", effect["frequency"])
            filter_instance.set("av.f", effect["frequency"])
            filter_instance.set("av.poles", effect["poles"])
            filter_instance.set("av.p", effect["poles"])
            filter_instance.set("av.mix", 1.0)
            filter_instance.set("av.channels", "all")
        elif service == "avfilter.acompressor":
            filter_instance.set("av.threshold", effect["threshold"])
            filter_instance.set("av.ratio", effect["ratio"])
            filter_instance.set("av.attack", effect["attack"])
            filter_instance.set("av.release", effect["release"])
        elif service == "avfilter.volume":
            filter_instance.set("av.volume", effect["volume"])
            filter_instance.set("av.precision", "double")
        elif service == "avfilter.afade":
            filter_instance.set("av.type", effect["direction"])
            filter_instance.set("av.start_time", effect["start_time"])
            filter_instance.set("av.duration", effect["duration"])
            filter_instance.set("av.curve", effect["curve"])
        producer.attach(filter_instance)


def _apply_clip_transform(mlt: Any, profile: Any, producer: Any,
                          transform: dict[str, Any] | None) -> None:
    if transform is None:
        return
    # Flip the source pixels before affine positioning/scaling. When a manual
    # crop is also active, compile_render_plan adjusts the source crop origin
    # so that the user's crop rectangle still refers to the unflipped source.
    for enabled, service, label in (
        (transform.get("flip_horizontal", False), "avfilter.hflip", "horizontal"),
        (transform.get("flip_vertical", False), "avfilter.vflip", "vertical"),
    ):
        if enabled:
            flip_filter = mlt.Filter(profile, service)
            if not flip_filter.is_valid():
                raise MltRenderError(
                    f"The required MLT {label} flip filter {service!r} is not installed."
                )
            producer.attach(flip_filter)

    filter_instance = mlt.Filter(profile, "affine")
    if not filter_instance.is_valid():
        raise MltRenderError(
            "The LGPL MLT affine transform filter is not installed."
        )
    filter_instance.set("transition.rect", transform["rect"])
    filter_instance.set("transition.fix_rotate_z", transform["rotation"])
    framing = transform.get("framing")
    if framing:
        mode = framing["mode"]
        filter_instance.set("transition.fill", 1)
        filter_instance.set("transition.distort", 1 if mode == "stretch" else 0)
        filter_instance.set(
            "transition.halign", framing.get("horizontal_alignment", "center")
        )
        filter_instance.set(
            "transition.valign", framing.get("vertical_alignment", "middle")
        )
    elif transform.get("crop"):
        filter_instance.set("transition.fill", 1)
        filter_instance.set("transition.distort", 0)
        filter_instance.set("transition.halign", "center")
        filter_instance.set("transition.valign", "middle")
    if transform.get("rotation_animated"):
        # The affine plugin requires keyed=1 for rotate/shear/offset animation.
        filter_instance.set("transition.keyed", 1)
    producer.attach(filter_instance)

    if transform.get("opacity_enabled"):
        # The LGPL brightness filter exposes a separate, key-framable alpha
        # multiplier. Keep level at 1 so RGB brightness is unchanged.
        opacity_filter = mlt.Filter(profile, "brightness")
        if not opacity_filter.is_valid():
            raise MltRenderError("The required LGPL brightness alpha filter is not installed.")
        opacity_filter.set("level", 1.0)
        opacity_filter.set("alpha", transform["opacity_alpha"])
        producer.attach(opacity_filter)


def _escape_filter_path(path: Path) -> str:
    """Escape a path for an FFmpeg filter option value."""
    return str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def _ffmpeg_text_color(value: str, fallback: str) -> str:
    color = value or fallback
    if re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
        return color
    if re.fullmatch(r"0x[0-9A-Fa-f]{8}", color):
        return "#" + color[2:8] + "@" + str(int(color[8:10], 16) / 255.0)
    if color.lower() in {"white", "black", "red", "green", "blue", "yellow"}:
        return color.lower()
    raise MltRenderError(f"Unsupported text colour {color!r}.")


def _parse_text_colour(value: Any, fallback: str = "#FFFFFF") -> tuple[int, int, int, float]:
    """Return RGB and normalized opacity for supported editor colour values."""
    colour = str(value or fallback).strip()
    named = {
        "white": (255, 255, 255), "black": (0, 0, 0),
        "red": (255, 0, 0), "green": (0, 128, 0),
        "blue": (0, 0, 255), "yellow": (255, 255, 0),
    }
    if colour.lower() in named:
        return (*named[colour.lower()], 1.0)
    raw = colour[1:] if colour.startswith("#") else colour[2:] if colour.lower().startswith("0x") else ""
    if len(raw) not in {6, 8} or not re.fullmatch(r"[0-9A-Fa-f]+", raw):
        raise MltRenderError(f"Unsupported text colour {colour!r}.")
    red, green, blue = (int(raw[index:index + 2], 16) for index in (0, 2, 4))
    alpha = int(raw[6:8], 16) / 255.0 if len(raw) == 8 else 1.0
    return red, green, blue, alpha


def _ass_colour(value: Any, opacity: float = 1.0, fallback: str = "#FFFFFF") -> tuple[str, str]:
    red, green, blue, embedded_alpha = _parse_text_colour(value, fallback)
    effective_alpha = max(0.0, min(1.0, embedded_alpha * float(opacity)))
    alpha_byte = round((1.0 - effective_alpha) * 255)
    rgb = f"{blue:02X}{green:02X}{red:02X}"
    return f"&H{rgb}&", f"&H{alpha_byte:02X}&"


def _ass_escape_text(value: str) -> str:
    return value.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def _requires_ass_text_renderer(text_spec: dict[str, Any]) -> bool:
    return (
        int(text_spec.get("weight", 400)) != 400
        or bool(text_spec.get("background_fill", False))
        or float(text_spec.get("shadow_x", 0)) != 0
        or float(text_spec.get("shadow_y", 0)) != 0
        or float(text_spec.get("shadow_blur", 0)) > 0
        or float(text_spec.get("letter_spacing_px", 0)) != 0
        or int(text_spec.get("line_spacing_px", 0)) != 0
        or float(text_spec.get("opacity", 1)) != 1
        or text_spec.get("style", "normal") == "italic"
        or bool(text_spec.get("underline", False))
        or bool(text_spec.get("strikethrough", False))
    )


def _make_ass_text_overlay_image(
    text_spec: dict[str, Any],
    width: int,
    height: int,
    output_path: Path,
    text_directory: Path,
) -> Path:
    """Render advanced typography through libass onto a transparent RGBA frame."""
    text_directory.mkdir(parents=True, exist_ok=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    content = str(text_spec.get("content", ""))
    lines = content.splitlines() or [""]
    family = re.sub(r"[^A-Za-z0-9 _-]", "", str(text_spec.get("family", "Sans")))[:80] or "Sans"
    size = int(text_spec.get("size", 48))
    weight = max(100, min(900, int(round(int(text_spec.get("weight", 400)) / 100) * 100)))
    opacity = float(text_spec.get("opacity", 1.0))
    foreground, foreground_alpha = _ass_colour(text_spec.get("fgcolour", "#FFFFFF"), opacity)
    outline_colour, outline_alpha = _ass_colour(text_spec.get("olcolour", "#000000"), opacity)
    shadow_colour, shadow_alpha = _ass_colour(
        text_spec.get("shadow_color", "#000000"),
        float(text_spec.get("shadow_opacity", 0.7)),
    )
    outline = int(text_spec.get("outline", 0))
    shadow_x = int(text_spec.get("shadow_x", 0))
    shadow_y = int(text_spec.get("shadow_y", 0))
    shadow_blur = float(text_spec.get("shadow_blur", 0))
    spacing = float(text_spec.get("letter_spacing_px", 0))
    line_spacing = int(text_spec.get("line_spacing_px", 0))
    line_height = max(1, round(size * 1.2 + line_spacing))
    box_x = round(float(text_spec.get("x_percent", 5)) * width / 100)
    box_y = round(float(text_spec.get("y_percent", 68)) * height / 100)
    box_width = round(float(text_spec.get("width_percent", 90)) * width / 100)
    box_height = round(float(text_spec.get("height_percent", 25)) * height / 100)
    horizontal = text_spec.get("halign", text_spec.get("align", "center"))
    vertical = text_spec.get("valign", "middle")
    anchor = {"left": 7, "center": 8, "right": 9}.get(horizontal, 8)
    x = box_x if horizontal == "left" else box_x + box_width // 2 if horizontal == "center" else box_x + box_width
    text_height = line_height * len(lines)
    y = box_y if vertical == "top" else box_y + (box_height - text_height) // 2 if vertical == "middle" else box_y + box_height - text_height

    ass_colour_script = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{family},{size},&H00FFFFFF&,&H000000FF&,&H00000000&,&HFF000000&,0,0,0,0,100,100,{spacing:.2f},0,1,{outline},0,5,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    event_lines = []
    for index, line in enumerate(lines):
        y_position = y + index * line_height
        base_tags = (
            f"\\an{anchor}\\pos({x},{y_position})\\fn{family}\\fs{size}"
            f"\\b{weight}\\fsp{spacing:.2f}"
        )
        style_tags = ""
        if text_spec.get("style") == "italic":
            style_tags += "\\i1"
        if text_spec.get("underline"):
            style_tags += "\\u1"
        if text_spec.get("strikethrough"):
            style_tags += "\\s1"
        if shadow_blur > 0:
            # Render the blurred shadow on its own transparent ASS layer so
            # libass blur never softens the foreground glyphs or outline.
            shadow_tags = (
                f"{base_tags}\\1a&HFF&\\3a&HFF&"
                f"\\xshad{shadow_x}\\yshad{shadow_y}"
                f"\\4c{shadow_colour}\\4a{shadow_alpha}\\blur{shadow_blur:.2f}"
                f"{style_tags}"
            )
            text_tags = (
                f"{base_tags}\\1c{foreground}\\1a{foreground_alpha}"
                f"\\bord{outline}\\3c{outline_colour}\\3a{outline_alpha}"
                f"\\xshad0\\yshad0\\4a&HFF&{style_tags}"
            )
            event_lines.append(
                f"Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,{{{shadow_tags}}}{_ass_escape_text(line)}"
            )
            event_lines.append(
                f"Dialogue: 1,0:00:00.00,0:00:01.00,Default,,0,0,0,,{{{text_tags}}}{_ass_escape_text(line)}"
            )
        else:
            tags = (
                f"{base_tags}\\1c{foreground}\\1a{foreground_alpha}"
                f"\\bord{outline}\\3c{outline_colour}\\3a{outline_alpha}"
                f"\\xshad{shadow_x}\\yshad{shadow_y}\\4c{shadow_colour}\\4a{shadow_alpha}"
                f"{style_tags}"
            )
            event_lines.append(
                f"Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,{{{tags}}}{_ass_escape_text(line)}"
            )
    ass_path = text_directory / f"{output_path.stem}.ass"
    ass_path.write_text(ass_colour_script + "\n".join(event_lines) + "\n", encoding="utf-8")

    ass_file = str(ass_path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
    canvas_source = f"color=c=black@0.0:s={width}x{height}:r=1:d=1,format=rgba"
    if text_spec.get("background_fill"):
        red, green, blue, bg_alpha = _parse_text_colour(text_spec.get("bgcolour", "#000000"), "#000000")
        bg_alpha *= float(text_spec.get("bgopacity", 0.5))
        pad = int(text_spec.get("pad", 8))
        rect_x = max(0, box_x - pad)
        rect_y = max(0, box_y - pad)
        rect_width = min(width - rect_x, box_width + 2 * pad)
        rect_height = min(height - rect_y, box_height + 2 * pad)
        background_filter = (
            f"drawbox=x={rect_x}:y={rect_y}:w={rect_width}:h={rect_height}:"
            f"color=0x{red:02X}{green:02X}{blue:02X}@{max(0.0, min(1.0, bg_alpha)):.4f}:t=fill:replace=1"
        )
        filter_complex = (
            f"[0:v]{background_filter}[background];"
            f"[1:v]ass=filename='{ass_file}':alpha=1[text];"
            "[background][text]overlay=x=0:y=0:format=auto:shortest=1,format=rgba[out]"
        )
        command = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", canvas_source,
            "-f", "lavfi", "-i", canvas_source,
            "-filter_complex", filter_complex, "-map", "[out]",
            "-frames:v", "1", "-c:v", "png", "-pix_fmt", "rgba", str(output_path),
        ]
    else:
        command = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", canvas_source,
            "-vf", f"ass=filename='{ass_file}':alpha=1",
            "-frames:v", "1", "-c:v", "png", "-pix_fmt", "rgba", str(output_path),
        ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=60)
    if result.returncode != 0 or not output_path.is_file():
        raise MltRenderError(
            "Advanced text rendering failed: " + (result.stderr or "FFmpeg did not create the overlay.")[-600:]
        )
    return output_path


def _ass_timestamp_from_us(value_us: int) -> str:
    total_centiseconds = max(0, int(round(int(value_us) / 10_000)))
    hours, remainder = divmod(total_centiseconds, 360_000)
    minutes, remainder = divmod(remainder, 6_000)
    seconds, centiseconds = divmod(remainder, 100)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{centiseconds:02d}"


def _ass_style_colour(value: str, opacity: float) -> str:
    colour, alpha = _ass_colour(value, opacity)
    return f"&H{alpha[2:4]}{colour[2:-1]}&"


def _make_karaoke_text_overlay_video(
    text_spec: dict[str, Any],
    word_timings: list[dict[str, Any]],
    width: int,
    height: int,
    fps_num: int,
    fps_den: int,
    duration_frames: int,
    duration_us: int,
    output_path: Path,
    text_directory: Path,
) -> Path:
    """Render one editable timed-word caption as a transparent ASS karaoke stream."""
    text_directory.mkdir(parents=True, exist_ok=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    family = re.sub(r"[^A-Za-z0-9 _-]", "", str(text_spec.get("family", "Sans")))[:80] or "Sans"
    size = int(text_spec.get("size", 48))
    weight = int(text_spec.get("weight", 700))
    opacity = float(text_spec.get("opacity", 1.0))
    foreground = _ass_style_colour(text_spec.get("fgcolour", "#FFFFFF"), opacity)
    highlight = _ass_style_colour(text_spec.get("highlight_colour", "#FFD700"), opacity)
    outline_colour = _ass_style_colour(text_spec.get("olcolour", "#000000"), opacity)
    background_opacity = float(text_spec.get("bgopacity", 0.45))
    background = _ass_style_colour(
        text_spec.get("bgcolour", "#000000"),
        background_opacity if text_spec.get("background_fill") else 0.0,
    )
    outline = int(text_spec.get("outline", 0))
    spacing = float(text_spec.get("letter_spacing_px", 0))
    box_x = round(float(text_spec.get("x_percent", 5)) * width / 100)
    box_y = round(float(text_spec.get("y_percent", 68)) * height / 100)
    box_width = round(float(text_spec.get("width_percent", 90)) * width / 100)
    box_height = round(float(text_spec.get("height_percent", 25)) * height / 100)
    horizontal = text_spec.get("halign", text_spec.get("align", "center"))
    vertical = text_spec.get("valign", "middle")
    anchor = {"left": 7, "center": 8, "right": 9}.get(horizontal, 8)
    x = box_x if horizontal == "left" else box_x + box_width // 2 if horizontal == "center" else box_x + box_width
    y = box_y if vertical == "top" else box_y + box_height // 2 if vertical == "middle" else box_y + box_height
    bold = 1 if weight >= 600 else 0
    italic = 1 if text_spec.get("style") == "italic" else 0
    underline = 1 if text_spec.get("underline") else 0
    strike = 1 if text_spec.get("strikethrough") else 0
    border_style = 3 if text_spec.get("background_fill") else 1
    border_width = int(text_spec.get("pad", 12)) if border_style == 3 else outline
    shadow = max(abs(int(text_spec.get("shadow_x", 0))), abs(int(text_spec.get("shadow_y", 0))))

    script = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{family},{size},{highlight},{foreground},{outline_colour},{background},{bold},{italic},{underline},{strike},100,100,{spacing:.2f},0,{border_style},{border_width},{shadow},{anchor},0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    event_parts = [
        f"{{\\an{anchor}\\pos({x},{y})\\fn{family}\\fs{size}"
        f"\\b{bold}\\i{italic}\\u{underline}\\s{strike}\\fsp{spacing:.2f}"
        f"\\bord{outline}\\3c{outline_colour}\\xshad{int(text_spec.get('shadow_x', 0))}"
        f"\\yshad{int(text_spec.get('shadow_y', 0))}}}"
    ]
    cursor_centiseconds = 0
    for word in word_timings:
        start_centiseconds = int(round(int(word["start_us"]) / 10_000))
        end_centiseconds = int(round(int(word["end_us"]) / 10_000))
        gap_centiseconds = max(0, start_centiseconds - cursor_centiseconds)
        if gap_centiseconds:
            event_parts.append(f"{{\\k{gap_centiseconds}}} ")
        word_centiseconds = max(1, end_centiseconds - start_centiseconds)
        event_parts.append(
            f"{{\\kf{word_centiseconds}}}{_ass_escape_text(str(word['text']))}"
        )
        event_parts.append(" ")
        cursor_centiseconds = max(cursor_centiseconds, end_centiseconds)
    event_end_centiseconds = max(1, int(round(int(duration_us) / 10_000)))
    if event_end_centiseconds > cursor_centiseconds:
        event_parts.append(f"{{\\k{event_end_centiseconds - cursor_centiseconds}}} ")
    event_text = "".join(event_parts)
    dialogue = (
        f"Dialogue: 0,0:00:00.00,{_ass_timestamp_from_us(duration_us)},"
        f"Default,,0,0,0,,{event_text}"
    )
    ass_path = text_directory / f"{output_path.stem}.ass"
    ass_path.write_text(script + dialogue + "\n", encoding="utf-8")
    ass_file = str(ass_path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
    duration_seconds = duration_frames * fps_den / fps_num
    canvas_source = (
        f"color=c=black@0.0:s={width}x{height}:"
        f"r={fps_num}/{fps_den}:d={duration_seconds:.9f},format=rgba"
    )
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", canvas_source,
        "-vf", f"ass=filename='{ass_file}':alpha=1",
        "-frames:v", str(duration_frames),
        "-an", "-c:v", "qtrle", "-pix_fmt", "argb", str(output_path),
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=60)
    if result.returncode != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
        raise MltRenderError(
            "FFmpeg could not render the timed karaoke overlay. Check that the worker's FFmpeg build includes libass."
        )
    return output_path


def _make_text_overlay_image(
    text_spec: dict[str, Any],
    width: int,
    height: int,
    output_path: Path,
    text_directory: Path,
) -> Path:
    """Create a real RGBA PNG title for the post-render overlay pass.

    Pango/QText producers on the tested headless runner have been returning an
    opaque black frame despite an alpha-zero bgcolour. FFmpeg drawtext renders
    onto a transparent RGBA canvas, so the alpha channel is explicit and
    testable before MLT composites the image.
    """
    if _requires_ass_text_renderer(text_spec):
        return _make_ass_text_overlay_image(text_spec, width, height, output_path, text_directory)

    text_file = text_directory / (output_path.stem + ".txt")
    text_file.write_text(text_spec["content"], encoding="utf-8")

    family = str(text_spec.get("family", "Sans")).strip() or "Sans"
    # FFmpeg drawtext's fontconfig matching is version-sensitive; use the
    # requested family without appending unsupported filter-option syntax.
    font_description = family

    font_size = int(text_spec.get("size", 48))
    foreground = _ffmpeg_text_color(text_spec.get("fgcolour", "#FFFFFF"), "#FFFFFF")
    outline_color = _ffmpeg_text_color(text_spec.get("olcolour", "#000000"), "#000000")
    outline = int(text_spec.get("outline", 0))
    x_percent = float(text_spec.get("x_percent", 5))
    y_percent = float(text_spec.get("y_percent", 68))
    width_percent = float(text_spec.get("width_percent", 90))
    height_percent = float(text_spec.get("height_percent", 25))
    halign = text_spec.get("halign", text_spec.get("align", "center"))
    valign = text_spec.get("valign", "middle")
    if halign == "left":
        x_expression = f"w*{x_percent / 100.0:.8f}"
    elif halign == "right":
        x_expression = (
            f"w*{x_percent / 100.0:.8f}+w*{width_percent / 100.0:.8f}-text_w"
        )
    else:
        x_expression = (
            f"w*{x_percent / 100.0:.8f}+"
            f"(w*{width_percent / 100.0:.8f}-text_w)/2"
        )
    if valign == "top":
        y_expression = f"h*{y_percent / 100.0:.8f}"
    elif valign == "bottom":
        y_expression = (
            f"h*{y_percent / 100.0:.8f}+h*{height_percent / 100.0:.8f}-text_h"
        )
    else:
        y_expression = (
            f"h*{y_percent / 100.0:.8f}+"
            f"(h*{height_percent / 100.0:.8f}-text_h)/2"
        )

    drawtext = (
        "drawtext="
        f"font='{font_description}':"
        f"textfile='{_escape_filter_path(text_file)}':"
        "expansion=none:"
        f"fontcolor={foreground}:"
        f"fontsize={font_size}:"
        f"borderw={outline}:"
        f"bordercolor={outline_color}:"
        f"x='{x_expression}':"
        f"y='{y_expression}'"
    )
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i",
        f"color=c=black@0.0:s={width}x{height}:r=1:d=1,format=rgba",
        "-vf", drawtext,
        "-frames:v", "1",
        "-c:v", "png", "-pix_fmt", "rgba",
        str(output_path),
    ]
    try:
        result = subprocess.run(command, check=True, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise MltRenderError("FFmpeg is required to render transparent title overlays.") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc)).strip()
        raise MltRenderError(f"FFmpeg could not render the title overlay: {detail[-1200:]}") from exc

    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise MltRenderError("FFmpeg returned without creating a transparent title image.")

    # Confirm the source PNG really has alpha at a pixel outside the text box.
    alpha_probe = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-i", str(output_path),
            "-vf", "crop=1:1:8:8,format=rgba",
            "-frames:v", "1", "-f", "rawvideo", "-",
        ],
        check=True, capture_output=True,
    )
    if len(alpha_probe.stdout) != 4 or alpha_probe.stdout[3] != 0:
        alpha = alpha_probe.stdout[3] if len(alpha_probe.stdout) == 4 else None
        raise MltRenderError(
            f"Generated title PNG is not transparent outside its glyphs (alpha={alpha})."
        )

    return output_path


def _log_visual_overlay_diagnostics(
    overlay: dict[str, Any],
    fps_num: int,
    fps_den: int,
    opacity_filters: list[str],
) -> None:
    """Emit opt-in, privacy-safe metadata about a prepared visual overlay."""
    if not logger.isEnabledFor(logging.DEBUG):
        return
    start_frame = int(overlay["start_frame"])
    duration_frames = int(overlay["duration_frames"])
    timeline_start = start_frame * fps_den / fps_num
    timeline_end = (start_frame + duration_frames) * fps_den / fps_num
    logger.debug(
        "visual_overlay_prepared",
        extra={
            "overlay_kind": str(overlay.get("kind", "unknown")),
            "overlay_start_frame": start_frame,
            "overlay_duration_frames": duration_frames,
            "overlay_timeline_start_seconds": round(timeline_start, 6),
            "overlay_timeline_end_seconds": round(timeline_end, 6),
            "overlay_has_opacity_animation": bool(opacity_filters),
            "overlay_opacity_filter_count": len(opacity_filters),
        },
    )


def _ffmpeg_text_opacity_filters(
    keyframes: list[dict[str, Any]], fps_num: int, fps_den: int
) -> list[str]:
    """Compile the supported two-point text opacity fade to FFmpeg's alpha fade filter."""
    entries = sorted(
        (item for item in keyframes if item["property"] == "opacity"),
        key=lambda item: int(item["time_us"]),
    )
    if not entries:
        return []
    if len(entries) != 2:
        raise MltRenderError("Text opacity animation currently requires exactly two keyframes.")
    if any(item.get("interpolation", "linear") != "linear" for item in entries):
        raise MltRenderError("Text opacity animation currently supports linear interpolation only.")

    start_frame = _frame_at_us(int(entries[0]["time_us"]), fps_num, fps_den)
    end_frame = _frame_at_us(int(entries[1]["time_us"]), fps_num, fps_den)
    frame_count = end_frame - start_frame
    if frame_count < 1:
        raise MltRenderError("Text opacity keyframes must map to increasing output frames.")

    start_value = float(entries[0]["value"])
    end_value = float(entries[1]["value"])
    if math.isclose(start_value, 0.0, abs_tol=1e-9) and math.isclose(
        end_value, 1.0, abs_tol=1e-9
    ):
        if start_frame != 0:
            raise MltRenderError("A text fade-in must begin at the first frame of its clip.")
        return [f"fade=t=in:s=0:n={frame_count}:alpha=1"]
    if math.isclose(start_value, 1.0, abs_tol=1e-9) and math.isclose(
        end_value, 0.0, abs_tol=1e-9
    ):
        return [f"fade=t=out:s={start_frame}:n={frame_count}:alpha=1"]
    raise MltRenderError(
        "Text opacity animation currently supports 0-to-1 fade-in or 1-to-0 fade-out."
    )


def _ffmpeg_expression_for_keyframes(
    keyframes: list[dict[str, Any]],
    property_name: str,
    default_value: float,
    local_time: str = "t",
) -> str:
    """Build a bounded FFmpeg expression from validated clip-local keyframes."""
    entries = sorted(
        (item for item in keyframes if item["property"] == property_name),
        key=lambda item: int(item["time_us"]),
    )
    if not entries:
        return f"{default_value:.6f}"
    expression = f"{float(entries[-1]['value']):.6f}"
    for left, right in reversed(list(zip(entries, entries[1:]))):
        start = int(left["time_us"]) / 1_000_000
        end = int(right["time_us"]) / 1_000_000
        span = end - start
        if span <= 0:
            raise MltRenderError("Text keyframe times must increase.")
        ratio = f"clip(({local_time}-{start:.9f})/{span:.9f}\\,0\\,1)"
        mode = left.get("interpolation", "linear")
        if mode == "hold":
            eased = "0"
        elif mode == "linear":
            eased = ratio
        elif mode in {"ease_in", "ease_in_cubic"}:
            eased = f"pow({ratio}\\,3)"
        elif mode in {"ease_out", "ease_out_cubic"}:
            eased = f"(1-pow(1-{ratio}\\,3))"
        elif mode in {"ease_in_out", "ease_in_out_cubic"}:
            eased = f"if(lt({ratio}\\,0.5)\\,4*pow({ratio}\\,3)\\,1-pow(-2*{ratio}+2\\,3)/2)"
        elif mode == "ease_in_quad":
            eased = f"pow({ratio}\\,2)"
        elif mode == "ease_out_quad":
            eased = f"(1-pow(1-{ratio}\\,2))"
        elif mode == "ease_in_out_quad":
            eased = f"if(lt({ratio}\\,0.5)\\,2*pow({ratio}\\,2)\\,1-pow(-2*{ratio}+2\\,2)/2)"
        elif mode == "ease_in_quart":
            eased = f"pow({ratio}\\,4)"
        elif mode == "ease_out_quart":
            eased = f"(1-pow(1-{ratio}\\,4))"
        elif mode == "ease_in_out_quart":
            eased = f"if(lt({ratio}\\,0.5)\\,8*pow({ratio}\\,4)\\,1-pow(-2*{ratio}+2\\,4)/2)"
        elif mode == "smoothstep":
            eased = f"({ratio}*{ratio}*(3-2*{ratio}))"
        else:
            raise MltRenderError(
                f"Text transform interpolation {mode!r} is not supported."
            )
        first_value = float(left["value"])
        delta = float(right["value"]) - first_value
        segment = f"({first_value:.6f}+{delta:.6f}*({eased}))"
        expression = f"if(lt({local_time}\\,{end:.9f})\\,{segment}\\,{expression})"
    first_time = int(entries[0]["time_us"]) / 1_000_000
    first_value = float(entries[0]["value"])
    expression = (
        f"if(lt({local_time}\\,{first_time:.9f})\\,"
        f"{default_value:.6f}\\,{expression})"
    )
    if len(entries) == 1:
        expression = (
            f"if(lt({local_time}\\,{first_time:.9f})\\,"
            f"{default_value:.6f}\\,{float(entries[0]['value']):.6f})"
        )
    return expression


def _ffmpeg_text_transform_filters(
    keyframes: list[dict[str, Any]],
    fps_num: int,
    fps_den: int,
    clip_start_seconds: float,
    width: int,
    height: int,
) -> tuple[list[str], str, str]:
    """Compile text position/scale/rotation keyframes for the FFmpeg overlay pass."""
    local_time = f"(t-{float(clip_start_seconds):.9f})"
    filters: list[str] = []
    has_scale = any(item["property"] in {"scale_x", "scale_y"} for item in keyframes)
    if has_scale:
        scale_x_values = [1.0] + [
            float(item["value"]) for item in keyframes if item["property"] == "scale_x"
        ]
        scale_y_values = [1.0] + [
            float(item["value"]) for item in keyframes if item["property"] == "scale_y"
        ]
        maximum_width = width * max(scale_x_values)
        maximum_height = height * max(scale_y_values)
        if maximum_width > 8192 or maximum_height > 8192:
            raise MltRenderError("Animated text scale would exceed the 8192-pixel render safety limit.")
        scale_x = _ffmpeg_expression_for_keyframes(keyframes, "scale_x", 1.0, local_time)
        scale_y = _ffmpeg_expression_for_keyframes(keyframes, "scale_y", 1.0, local_time)
        filters.append(
            f"scale=w='max(1,iw*({scale_x}))':h='max(1,ih*({scale_y}))':eval=frame"
        )
    if any(item["property"] == "rotation_deg" for item in keyframes):
        rotation = _ffmpeg_expression_for_keyframes(
            keyframes, "rotation_deg", 0.0, local_time
        )
        maximum_width = width * max(
            [1.0] + [float(item["value"]) for item in keyframes if item["property"] == "scale_x"]
        )
        maximum_height = height * max(
            [1.0] + [float(item["value"]) for item in keyframes if item["property"] == "scale_y"]
        )
        if math.hypot(maximum_width, maximum_height) > 8192:
            raise MltRenderError("Animated text rotation would exceed the 8192-pixel render safety limit.")
        # rotate evaluates output dimensions only once, so use the full diagonal
        # to avoid clipping at intermediate angles.
        filters.append(
            f"rotate=angle='({rotation})*PI/180':"
            "ow='hypot(iw,ih)':oh='hypot(iw,ih)':c=black@0"
        )
    position_x = _ffmpeg_expression_for_keyframes(
        keyframes, "position_x", 0.0, local_time
    )
    position_y = _ffmpeg_expression_for_keyframes(
        keyframes, "position_y", 0.0, local_time
    )
    return filters, f"(W-w)/2+({position_x})", f"(H-h)/2+({position_y})"


def _apply_text_overlay_images_ffmpeg(
    base_output: Path,
    destination: Path,
    overlays: list[dict[str, Any]],
    plan: dict[str, Any],
) -> None:
    """Composite timed still-image and transparent title overlays over the MLT render."""
    fps_num = int(plan["fps_num"])
    fps_den = int(plan["fps_den"])
    inputs = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(base_output)]
    filters: list[str] = []
    previous = "[0:v]"

    for index, overlay in enumerate(overlays, start=1):
        if overlay.get("kind") == "karaoke":
            inputs.extend(["-i", str(overlay["path"])])
        else:
            inputs.extend([
                "-loop", "1", "-framerate", f"{fps_num}/{fps_den}",
                "-i", str(overlay["path"]),
            ])
        start = overlay["start_frame"] * fps_den / fps_num
        end = (overlay["start_frame"] + overlay["duration_frames"]) * fps_den / fps_num
        # Escape commas inside the enable expression for the filtergraph parser.
        enabled = f"gte(t\\,{start:.6f})*lt(t\\,{end:.6f})"
        label = f"[title{index}]"
        prepared = f"[prepared{index}]"
        keyframes = overlay.get("keyframes", [])
        opacity_filters = (
            _ffmpeg_text_opacity_filters(keyframes, fps_num, fps_den)
            if keyframes else []
        )
        transform_filters, overlay_x, overlay_y = (
            _ffmpeg_text_transform_filters(
                keyframes, fps_num, fps_den, start,
                int(plan["width"]), int(plan["height"]),
            )
            if overlay.get("kind") in {"text", "karaoke"} and keyframes
            else ([], "0", "0")
        )
        is_karaoke_video = overlay.get("kind") == "karaoke"
        if opacity_filters or transform_filters or is_karaoke_video or (
            overlay.get("kind") == "text"
            and any(item["property"] in {"position_x", "position_y"} for item in keyframes)
        ):
            input_pts = (
                f"PTS-STARTPTS+{start:.9f}/TB"
                if is_karaoke_video
                else f"N*{fps_den}/({fps_num}*TB)+{start:.9f}/TB"
            )
            chain = f"[{index}:v]setpts={input_pts},format=yuva444p"
            if opacity_filters:
                chain += "," + ",".join(opacity_filters)
            chain += f",format=rgba,scale={int(plan['width'])}:{int(plan['height'])},format=rgba"
            if transform_filters:
                chain += "," + ",".join(transform_filters)
            filters.append(chain + prepared)
        else:
            filters.append(
                f"[{index}:v]scale={int(plan['width'])}:{int(plan['height'])},"
                f"format=rgba{prepared}"
            )
        _log_visual_overlay_diagnostics(
            overlay, fps_num, fps_den, opacity_filters
        )
        filters.append(
            f"{previous}{prepared}"
            f"overlay=x='{overlay_x}':y='{overlay_y}':format=auto:eof_action=pass:"
            f"enable='{enabled}'{label}"
        )
        previous = label

    duration = int(plan["total_frames"]) * fps_den / fps_num
    command = inputs + [
        "-filter_complex", ";".join(filters),
        "-map", previous,
        "-map", "0:a?",
        "-c:v", "mpeg4", "-q:v", str({"renderer_default": 3, "draft": 7, "standard": 3, "high": 1}[plan.get("quality", "renderer_default")]), "-pix_fmt", "yuv420p",
        "-c:a", "copy",
        "-t", f"{duration:.9f}",
        "-movflags", "+faststart",
        str(destination),
    ]
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise MltRenderError("FFmpeg is required to composite still-image and title overlays.") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc)).strip()
        raise MltRenderError(f"FFmpeg could not composite visual overlays: {detail[-1600:]}") from exc




def _ffprobe_has_audio_stream(path: Path) -> bool:
    """Return whether a media file has a first audio stream."""
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "a:0",
                "-show_entries", "stream=index", "-of", "csv=p=0", str(path),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except FileNotFoundError as exc:
        raise MltRenderError("FFprobe is required for speed-edited audio rendering.") from exc
    except subprocess.TimeoutExpired as exc:
        raise MltRenderError(f"FFprobe timed out while inspecting {path.name!r}.") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc)).strip()
        raise MltRenderError(f"FFprobe could not inspect {path.name!r}: {detail[-800:]}") from exc
    return bool(result.stdout.strip())


def _ffmpeg_tempo_filters(rate: float, preserve_pitch: bool) -> list[str]:
    """Build FFmpeg filters for one speed segment without relying on MLT audio timewarp."""
    if not math.isfinite(rate) or not 0.05 <= rate <= 16.0:
        raise MltRenderError("FFmpeg audio speed must be between 0.05x and 16x.")
    if math.isclose(rate, 1.0, abs_tol=1e-9):
        return []
    if not preserve_pitch:
        shifted_rate = max(1, round(48000 * rate))
        return [
            "aresample=48000",
            f"asetrate={shifted_rate}",
            "aresample=48000",
        ]

    # Keep every atempo stage in the 0.5–2.0 range. Chaining avoids
    # FFmpeg's sample-skipping behaviour at high tempo factors and keeps
    # pitch-preserved constant-speed and curve segments on one audio path.
    remaining = rate
    filters: list[str] = []
    while remaining > 2.0 + 1e-9:
        filters.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5 - 1e-9:
        filters.append("atempo=0.5")
        remaining /= 0.5
    if not math.isclose(remaining, 1.0, abs_tol=1e-9):
        filters.append(f"atempo={remaining:.9f}")
    return filters


def _render_speed_audio_mix(
    base_video: Path,
    speed_clips: list[dict[str, Any]],
    plan: dict[str, Any],
    destination: Path,
) -> bool:
    """Replace MLT timewarped audio with FFmpeg-processed, frame-aligned clip audio."""
    if not speed_clips:
        return False
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise MltRenderError("FFmpeg is required to render speed-edited audio.")
    fps_num = int(plan["fps_num"])
    fps_den = int(plan["fps_den"])
    total_duration = int(plan["total_frames"]) * fps_den / fps_num
    if total_duration <= 0:
        raise MltRenderError("The project audio duration must be positive.")

    base_has_audio = _ffprobe_has_audio_stream(base_video)
    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(base_video)]
    next_input = 1
    if base_has_audio:
        base_audio_label = "[0:a:0]"
    else:
        command.extend([
            "-f", "lavfi", "-t", f"{total_duration:.9f}",
            "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
        ])
        base_audio_label = f"[{next_input}:a:0]"
        next_input += 1

    usable_clips: list[tuple[dict[str, Any], int]] = []
    for clip in speed_clips:
        has_audio = _ffprobe_has_audio_stream(Path(clip["path"]))
        if not has_audio:
            if clip.get("kind") == "audio":
                raise MltRenderError(
                    f"Audio clip {clip['id']} has no readable audio stream."
                )
            # Video clips are allowed to be silent; they still render normally.
            continue
        command.extend(["-i", str(clip["path"])])
        usable_clips.append((clip, next_input))
        next_input += 1

    if not usable_clips:
        return False

    filters: list[str] = [
        f"{base_audio_label}aresample=48000,"
        "aformat=sample_fmts=fltp:channel_layouts=stereo,"
        f"asetpts=PTS-STARTPTS,apad=whole_dur={total_duration:.9f}[baseaudio]"
    ]
    mix_labels = ["[baseaudio]"]

    for clip_index, (clip, input_index) in enumerate(usable_clips):
        segment_labels: list[str] = []
        source_cursor_us = int(clip.get("source_in_us", 0))
        preserve_pitch = bool(clip.get("preserve_pitch", True))
        for segment_index, segment in enumerate(clip["speed_segments"]):
            rate = float(segment["playback_rate"])
            output_duration = (
                int(segment["duration_frames"]) * fps_den / fps_num
            )
            source_duration = output_duration * rate
            source_start = source_cursor_us / 1_000_000
            source_end = source_start + source_duration
            operations = [
                f"atrim=start={source_start:.9f}:end={source_end:.9f}",
                "asetpts=PTS-STARTPTS",
            ]
            operations.extend(_ffmpeg_tempo_filters(rate, preserve_pitch))
            operations.extend([
                "aresample=48000",
                "aformat=sample_fmts=fltp:channel_layouts=stereo",
                f"apad=whole_dur={output_duration:.9f}",
                f"atrim=duration={output_duration:.9f}",
                "asetpts=PTS-STARTPTS",
            ])
            label = f"[speed{clip_index}seg{segment_index}]"
            filters.append(
                f"[{input_index}:a:0]{','.join(operations)}{label}"
            )
            segment_labels.append(label)
            source_cursor_us += round(source_duration * 1_000_000)

        if len(segment_labels) == 1:
            clip_audio_label = segment_labels[0]
        else:
            clip_audio_label = f"[speedclip{clip_index}joined]"
            filters.append(
                "".join(segment_labels)
                + f"concat=n={len(segment_labels)}:v=0:a=1{clip_audio_label}"
            )

        post_filters: list[str] = []
        for effect in clip.get("effects", []):
            service = effect.get("type")
            if service == "avfilter.volume":
                post_filters.append(f"volume={float(effect['volume']):.9f}")
            elif service == "avfilter.afade":
                post_filters.append(
                    f"afade=t={effect['direction']}:"
                    f"st={float(effect['start_time']):.9f}:"
                    f"d={float(effect['duration']):.9f}:curve={effect['curve']}"
                )

        gain_db = float(clip.get("track_audio_gain_db", 0.0))
        if not math.isclose(gain_db, 0.0, abs_tol=1e-9):
            post_filters.append(f"volume={10.0 ** (gain_db / 20.0):.9f}")

        volume_keyframes = clip.get("audio_volume_keyframes", [])
        if volume_keyframes:
            expression = _ffmpeg_expression_for_keyframes(
                volume_keyframes, "volume_db", 0.0, "t"
            )
            post_filters.append(
                f"volume='pow(10\\,({expression})/20)':eval=frame"
            )

        pan = float(clip.get("track_audio_pan", 0.0))
        if not math.isclose(pan, 0.0, abs_tol=1e-9):
            left_gain = 1.0 - max(0.0, pan)
            right_gain = 1.0 + min(0.0, pan)
            post_filters.append(
                f"pan=stereo|c0=c0*{left_gain:.9f}|c1=c1*{right_gain:.9f}"
            )

        clip_duration = (
            int(clip["duration_frames"]) * fps_den / fps_num
        )
        post_filters.extend([
            "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo",
            "asetpts=PTS-STARTPTS",
            f"apad=whole_dur={clip_duration:.9f}",
            f"atrim=duration={clip_duration:.9f}",
            f"asetpts=PTS-STARTPTS+"
            f"{int(clip['start_frame']) * fps_den / fps_num:.9f}/TB",
        ])
        stem_label = f"[speedclip{clip_index}mix]"
        filters.append(
            clip_audio_label
            + ",".join(post_filters)
            + stem_label
        )
        mix_labels.append(stem_label)

    mix_output = "".join(mix_labels)
    filters.append(
        mix_output
        + f"amix=inputs={len(mix_labels)}:duration=longest:"
        "dropout_transition=0:normalize=0,"
        f"apad,atrim=duration={total_duration:.9f}[aout]"
    )
    command.extend([
        "-filter_complex", ";".join(filters),
        "-map", "0:v:0",
        "-map", "[aout]",
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "48000",
        "-t", f"{total_duration:.9f}",
        "-movflags", "+faststart",
        str(destination),
    ])
    timeout = max(120, min(7200, int(total_duration * 4 + 60)))
    try:
        subprocess.run(
            command, check=True, capture_output=True, text=True, timeout=timeout
        )
    except FileNotFoundError as exc:
        raise MltRenderError("FFmpeg is required to finish the speed-edited audio mix.") from exc
    except subprocess.TimeoutExpired as exc:
        destination.unlink(missing_ok=True)
        raise MltRenderError("FFmpeg timed out while rendering speed-edited audio.") from exc
    except subprocess.CalledProcessError as exc:
        destination.unlink(missing_ok=True)
        detail = (exc.stderr or exc.stdout or str(exc)).strip()
        raise MltRenderError(
            f"FFmpeg could not render the speed-edited audio mix: {detail[-1800:]}"
        ) from exc

    if not destination.is_file() or destination.stat().st_size == 0:
        destination.unlink(missing_ok=True)
        raise MltRenderError("FFmpeg finished without producing a non-empty audio mix.")
    return True






def _make_graphic_overlay_image(graphic: dict[str, Any], width: int, height: int, destination: Path) -> None:
    """Rasterize validated native graphics to PNG using only Python's standard library."""
    import math
    import struct
    import zlib

    if width < 1 or height < 1 or width * height > 40_000_000:
        raise MltRenderError("Graphic overlay raster size exceeds the 40-megapixel safety limit.")
    pixels = bytearray(width * height * 4)
    opacity = round(float(graphic["opacity"]) * 255)
    fill = bytes.fromhex(graphic["fill"].lstrip("#")) + bytes((opacity,))
    stroke = bytes.fromhex(graphic["stroke"].lstrip("#")) + bytes((opacity,))
    kind = graphic["type"]
    left = float(graphic["x"]) * width
    top = float(graphic["y"]) * height
    right = (float(graphic["x"]) + float(graphic["width"])) * width
    bottom = (float(graphic["y"]) + float(graphic["height"])) * height
    cx, cy = (left + right) / 2, (top + bottom) / 2
    rx, ry = (right - left) / 2, (bottom - top) / 2
    angle = math.radians(float(graphic.get("rotation_deg", 0)))
    cosine, sine = math.cos(angle), math.sin(angle)
    stroke_width = float(graphic["stroke_width"])

    if kind == "arrow":
        arrow = graphic["arrow"]
        points = [(float(arrow["x1"]) * width, float(arrow["y1"]) * height),
                  (float(arrow["x2"]) * width, float(arrow["y2"]) * height)]
        points = [(cx + (x-cx)*cosine - (y-cy)*sine,
                   cy + (x-cx)*sine + (y-cy)*cosine) for x, y in points]
        (x1, y1), (x2, y2) = points
        margin = max(12, stroke_width * 5)
        min_x = max(0, int(min(x1, x2) - margin)); max_x = min(width, int(max(x1, x2) + margin + 1))
        min_y = max(0, int(min(y1, y2) - margin)); max_y = min(height, int(max(y1, y2) + margin + 1))
        dx, dy = x2-x1, y2-y1
        length_sq = max(1e-12, dx*dx + dy*dy)
        head_len = max(10.0, stroke_width * 4.0)
        head_w = head_len * 0.58
        ux, uy = dx / math.sqrt(length_sq), dy / math.sqrt(length_sq)
        base_x, base_y = x2 - ux*head_len, y2 - uy*head_len
        for py in range(min_y, max_y):
            for px in range(min_x, max_x):
                t = max(0.0, min(1.0, ((px+0.5-x1)*dx + (py+0.5-y1)*dy) / length_sq))
                dist = math.hypot(px+0.5-(x1+t*dx), py+0.5-(y1+t*dy))
                side = abs((px+0.5-base_x)*(-uy) + (py+0.5-base_y)*ux)
                along = (px+0.5-base_x)*ux + (py+0.5-base_y)*uy
                in_head = 0 <= along <= head_len and side <= head_w*(1-along/head_len)
                if dist <= max(1.0, stroke_width) / 2 or in_head:
                    offset = (py*width+px)*4
                    pixels[offset:offset+4] = stroke
    else:
        # Rasterize only the rotated bounding box; inverse rotation keeps edges crisp.
        corners = []
        for x, y in ((left,top),(right,top),(right,bottom),(left,bottom)):
            corners.append((cx+(x-cx)*cosine-(y-cy)*sine, cy+(x-cx)*sine+(y-cy)*cosine))
        margin = max(1.0, stroke_width) + 1
        min_x = max(0, int(min(p[0] for p in corners)-margin))
        max_x = min(width, int(max(p[0] for p in corners)+margin+1))
        min_y = max(0, int(min(p[1] for p in corners)-margin))
        max_y = min(height, int(max(p[1] for p in corners)+margin+1))
        for py in range(min_y, max_y):
            for px in range(min_x, max_x):
                dx, dy = px+0.5-cx, py+0.5-cy
                lx = dx*cosine + dy*sine + cx
                ly = -dx*sine + dy*cosine + cy
                if kind == "ellipse":
                    nx = (lx-cx)/max(rx, 1e-9); ny = (ly-cy)/max(ry, 1e-9)
                    radius = math.sqrt(nx*nx + ny*ny)
                    inside = radius <= 1
                    edge = stroke_width > 0 and radius >= max(0, 1 - stroke_width/max(1, min(rx,ry)))
                else:
                    inside = left <= lx <= right and top <= ly <= bottom
                    edge = stroke_width > 0 and inside and (
                        min(lx-left, right-lx, ly-top, bottom-ly) <= stroke_width
                    )
                if inside:
                    colour = stroke if edge or kind == "frame" else fill
                    if kind == "frame" and not edge:
                        continue
                    offset = (py*width+px)*4
                    pixels[offset:offset+4] = colour

    def chunk(kind_bytes: bytes, payload: bytes) -> bytes:
        body = kind_bytes + payload
        return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xffffffff)

    raw = bytearray()
    stride = width * 4
    for row in range(height):
        raw.append(0)
        raw.extend(pixels[row*stride:(row+1)*stride])
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">2I5B", width, height, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
           + chunk(b"IEND", b""))
    destination.write_bytes(png)


def _playlist_hide_flags(track_plan: dict[str, Any]) -> int:
    """Return MLT playlist hide bits: 1=video, 2=audio, 3=both."""
    hide = 1 if track_plan.get("type") == "audio" else (
        0 if track_plan.get("visible", True) else 1
    )
    if track_plan.get("muted", False):
        hide |= 2
    return hide


def render_project(
    project_document: Any,
    asset_root: str | Path,
    destination: str | Path,
    *,
    timeout_seconds: int = 120,
    output_settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Render the supported project subset through the LGPL MLT Python API."""
    plan = compile_render_plan(project_document, asset_root, output_settings)
    target = Path(destination).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise MltRenderError("Refusing to overwrite an existing render output.")

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        import mlt7 as mlt
    except ImportError as exc:
        raise MltRenderError(
            "The MLT Python binding (mlt7) is unavailable in this worker interpreter."
        ) from exc

    factory = mlt.Factory()
    factory.init(None)
    profile = mlt.Profile()
    profile.set_width(plan["width"])
    profile.set_height(plan["height"])
    profile.set_frame_rate(plan["fps_num"], plan["fps_den"])
    profile.set_progressive(1)
    profile.set_explicit(1)
    speed_audio_clips: list[dict[str, Any]] = []

    playlists: list[Any] = []
    visual_track_indexes: list[int] = []
    visual_track_end_frames: dict[int, int] = {}
    audio_track_indexes: list[int] = []
    text_track_clips: list[dict[str, Any]] = []
    image_overlays: list[dict[str, Any]] = []
    graphic_overlays: list[dict[str, Any]] = []

    visible_visual_tracks = [
        track for track in plan["tracks"]
        if track["type"] in {"video", "overlay"} and not track["muted"]
    ]
    top_visual_track_id = (
        max(visible_visual_tracks, key=lambda item: item["order"])["id"]
        if visible_visual_tracks else None
    )

    for track_plan in plan["tracks"]:
        if track_plan["type"] == "text":
            text_track_clips.extend(
                {**clip, "track_order": track_plan["order"]}
                for clip in track_plan["clips"]
            )
            continue

        render_clips = list(track_plan["clips"])
        for graphic_clip in [item for item in render_clips if item["kind"] == "graphic"]:
            graphic_overlays.append({**graphic_clip, "track_order": track_plan["order"]})
        render_clips = [item for item in render_clips if item["kind"] != "graphic"]
        if track_plan["type"] == "overlay" and track_plan["id"] == top_visual_track_id:
            transition_clip_ids = {
                clip_id
                for transition in track_plan["transitions"]
                for clip_id in (transition["from_clip_id"], transition["to_clip_id"])
            }
            remaining_clips = []
            for clip in render_clips:
                simple_image = (
                    clip["kind"] == "image"
                    and not clip.get("effects")
                    and not clip.get("transform")
                    and not clip.get("framing")
                    and not clip.get("keyframes")
                    and clip["id"] not in transition_clip_ids
                )
                if simple_image:
                    image_overlays.append({
                        "path": clip["path"],
                        "kind": "image",
                        "start_frame": clip["start_frame"],
                        "duration_frames": clip["duration_frames"],
                        "track_order": track_plan["order"],
                    })
                else:
                    remaining_clips.append(clip)
            render_clips = remaining_clips

        # A topmost still-image-only overlay track is composited after the base
        # render, avoiding MLT's opaque EOF frame on short image playlists.
        if not render_clips:
            continue

        playlist_track_index = len(playlists)
        playlist = mlt.Playlist(profile)
        playlist.set("hide", _playlist_hide_flags(track_plan))
        if track_plan["type"] == "audio":
            audio_track_indexes.append(playlist_track_index)
        else:
            visual_track_indexes.append(playlist_track_index)
            if not track_plan["muted"]:
                # An invisible video track can still contribute its source audio.
                audio_track_indexes.append(playlist_track_index)

        cursor_frame = 0
        clip_playlist_indexes: dict[str, int] = {}
        for clip in render_clips:
            has_speed_change = any(
                not math.isclose(float(segment["playback_rate"]), 1.0, abs_tol=1e-9)
                for segment in clip["speed_segments"]
            )
            # FFmpeg reprocesses only speed-edited audio; MLT keeps the visual render.
            external_speed_audio = (
                has_speed_change
                and not track_plan["muted"]
                and clip.get("kind") in {"video", "audio"}
            )
            if external_speed_audio:
                if (
                    clip.get("audio_keyframes") is not None
                    and len(clip["speed_segments"]) > 1
                ):
                    raise MltRenderError(
                        "Audio volume keyframes cannot yet be combined with speed ramps."
                    )
                speed_audio_clips.append({
                    **clip,
                    "track_audio_gain_db": track_plan["audio_gain_db"],
                    "track_audio_pan": track_plan["audio_pan"],
                })
            gap = clip["start_frame"] - cursor_frame
            if gap > 0:
                playlist.blank(gap - 1)

            expected_output_start = 0
            for segment in clip["speed_segments"]:
                if segment["output_start_frame"] != expected_output_start:
                    raise MltRenderError(
                        f"Clip {clip['id']} speed segments are not contiguous."
                    )
                rate = float(segment["playback_rate"])
                if not math.isclose(rate, 1.0, abs_tol=1e-9):
                    producer = mlt.Producer(
                        profile, "timewarp", f"{rate:.9f}:{clip['path']}"
                    )
                    if not producer.is_valid():
                        raise MltRenderError(
                            f"MLT timewarp could not open source clip {clip['id']}."
                        )
                    # MLT is the video time-remapper. Its audio is disabled below
                    # and reconstructed by FFmpeg from these same speed segments.
                else:
                    producer = mlt.Producer(profile, str(clip["path"]))
                    if not producer.is_valid():
                        raise MltRenderError(f"MLT could not open source clip {clip['id']}.")
                if external_speed_audio:
                    # The MLT timewarp producer remains responsible for video only.
                    # Its audio stream is replaced by the matching FFmpeg stem below.
                    producer.set("audio_index", -1)
                if clip["kind"] == "image":
                    producer.set("eof", "loop")
                    producer.set("length", clip["duration_frames"])
                if not (external_speed_audio and clip["kind"] == "audio"):
                    _apply_clip_effects(mlt, profile, producer, clip["effects"])
                if clip["kind"] in {"video", "audio"} and not external_speed_audio:
                    _apply_track_audio_routing(
                        mlt, profile, producer,
                        gain_db=track_plan["audio_gain_db"],
                        pan=track_plan["audio_pan"],
                    )
                # Static transforms are safe to attach to every speed segment.
                # Animated transforms are rejected when a speed curve is active because
                # their local keyframe clocks need a combined time-remapping pass.
                _apply_clip_transform(mlt, profile, producer, clip.get("transform"))
                if clip.get("audio_keyframes") is not None and not external_speed_audio:
                    if len(clip["speed_segments"]) > 1:
                        raise MltRenderError(
                            "Audio volume keyframes cannot yet be combined with speed ramps."
                        )
                    audio_filter = mlt.Filter(profile, "avfilter.volume")
                    if not audio_filter.is_valid():
                        raise MltRenderError(
                            "The required LGPL FFmpeg volume filter is not installed."
                        )
                    audio_filter.set("av.volume", clip["audio_keyframes"])
                    audio_filter.set("av.precision", "double")
                    producer.attach(audio_filter)
                append_result = playlist.append(
                    producer, segment["render_in_frame"], segment["render_out_frame"]
                )
                if append_result not in (None, 0):
                    raise MltRenderError(
                        f"MLT could not append clip {clip['id']} speed segment to its track."
                    )
                expected_output_start += segment["duration_frames"]
            if expected_output_start != clip["duration_frames"]:
                raise MltRenderError(
                    f"Clip {clip['id']} speed segments do not fill the clip duration."
                )
            # Playlist.mix operates on the final segment of the outgoing clip.
            clip_playlist_indexes[clip["id"]] = playlist.count() - 1
            cursor_frame = clip["start_frame"] + clip["duration_frames"]

        # Playlist.mix creates overlaps for adjacent clips on this one track.
        for transition_plan in sorted(
            track_plan["transitions"],
            key=lambda item: clip_playlist_indexes[item["from_clip_id"]],
            reverse=True,
        ):
            luma = mlt.Transition(profile, "luma")
            if not luma.is_valid():
                raise MltRenderError("The MLT LGPL luma transition is not installed.")
            luma.set("progressive", 1)
            if transition_plan["type"] == "wipe":
                map_name = (
                    "wipe-horizontal.pgm"
                    if transition_plan["parameters"]["direction"] == "left_to_right"
                    else "wipe-horizontal-reverse.pgm"
                )
                wipe_map = Path(__file__).resolve().parent / "resources" / map_name
                if not wipe_map.is_file():
                    raise MltRenderError(f"The packaged horizontal wipe map {map_name!r} is missing.")
                luma.set("resource", str(wipe_map))
                luma.set("softness", transition_plan["parameters"]["softness"])
            mix_result = playlist.mix(
                clip_playlist_indexes[transition_plan["from_clip_id"]],
                transition_plan["duration_frames"],
                luma,
            )
            if mix_result not in (None, 0):
                raise MltRenderError("MLT could not create the requested clip transition.")

        playlists.append(playlist)
        if track_plan["type"] in {"video", "overlay"}:
            visual_track_end_frames[playlist_track_index] = cursor_frame

    # Plain still images on the topmost visual track and all text/title clips
    # are composited after the MLT base render. Their explicit timeline enables
    # avoid relying on MLT's opaque EOF frame for short overlay playlists.
    text_temp = tempfile.TemporaryDirectory(prefix="mlt-visual-overlays-", dir=target.parent)
    text_directory = Path(text_temp.name)
    visual_overlays: list[dict[str, Any]] = list(image_overlays)
    if text_track_clips and not visual_track_indexes:
        raise MltRenderError("Text/caption clips require an enabled visual track underneath.")
    for index, text_clip in enumerate(
        sorted(text_track_clips, key=lambda item: (item["track_order"], item["start_frame"]))
    ):
        if text_clip.get("word_timings"):
            karaoke_video = text_directory / f"karaoke-{index:04d}.mov"
            _make_karaoke_text_overlay_video(
                text_clip["text"], text_clip["word_timings"],
                plan["width"], plan["height"],
                plan["fps_num"], plan["fps_den"],
                text_clip["duration_frames"], text_clip["duration_us"],
                karaoke_video, text_directory,
            )
            visual_overlays.append({
                "path": karaoke_video,
                "kind": "karaoke",
                "start_frame": text_clip["start_frame"],
                "duration_frames": text_clip["duration_frames"],
                "track_order": text_clip["track_order"],
                "keyframes": text_clip.get("keyframes", []),
            })
            continue
        title_image = text_directory / f"title-{index:04d}.png"
        _make_text_overlay_image(
            text_clip["text"],
            plan["width"],
            plan["height"],
            title_image,
            text_directory,
        )
        visual_overlays.append({
            "path": title_image,
            "kind": "text",
            "start_frame": text_clip["start_frame"],
            "duration_frames": text_clip["duration_frames"],
            "track_order": text_clip["track_order"],
            "keyframes": text_clip.get("keyframes", []),
        })
    for index, graphic_clip in enumerate(graphic_overlays):
        graphic_image = text_directory / f"graphic-{index:04d}.png"
        _make_graphic_overlay_image(
            graphic_clip["graphic"], plan["width"], plan["height"], graphic_image
        )
        visual_overlays.append({
            "path": graphic_image,
            "kind": "graphic",
            "start_frame": graphic_clip["start_frame"],
            "duration_frames": graphic_clip["duration_frames"],
            "track_order": graphic_clip["track_order"],
        })
    visual_overlays.sort(key=lambda item: (item["track_order"], item["start_frame"]))

    tractor = mlt.Tractor()
    for index, playlist in enumerate(playlists):
        tractor.set_track(playlist, index)

    # Composite video tracks only; audio is handled by explicit mix transitions below.
    for position, index in enumerate(visual_track_indexes[1:], start=1):
        lower_index = visual_track_indexes[position - 1]
        transition = mlt.Transition(profile, "qtblend")
        if not transition.is_valid():
            # The installed Ubuntu MLT build falls back to its LGPL Qt compositor.
            # That service requires an X11 display; headless workers must provide
            # Xvfb rather than silently exporting uncomposited foreground tracks.
            transition = mlt.Transition(profile, "composite")
            if transition.is_valid():
                if not os.environ.get("DISPLAY"):
                    raise MltRenderError(
                        "The installed MLT composite fallback requires X11. "
                        "Run the render worker under Xvfb or install a headless qtblend-capable MLT build."
                    )
                transition.set("fill", 1)
        if not transition.is_valid():
            raise MltRenderError(
                "Neither the MLT qtblend nor composite video transition is installed."
            )
        blend_modes = {"normal": 0, "multiply": 13, "screen": 14, "overlay": 15,
                       "darken": 16, "lighten": 17, "difference": 22}
        selected_blend = plan["tracks"][index]["blend_mode"]
        if selected_blend != "normal":
            if transition.get("mlt_service") != "qtblend":
                raise MltRenderError("Non-normal track blend modes require the MLT qtblend compositor.")
            transition.set("compositing", blend_modes[selected_blend])
        transition.set("progressive", 1)
        transition.set("in", 0)
        # Stop compositing when the upper track's final clip ends. An MLT
        # playlist that reaches EOF can emit black frames; leaving its composite
        # active for the full project would cover lower tracks after that point.
        transition.set("out", max(0, visual_track_end_frames.get(index, 1) - 1))
        tractor.plant_transition(transition, lower_index, index)

    # Mix every audible track with the first audible track at unity gain.
    # No GPL-only volume filter is used here.
    if len(audio_track_indexes) > 1:
        base_audio_index = audio_track_indexes[0]
        for index in audio_track_indexes[1:]:
            mix = mlt.Transition(profile, "mix")
            if not mix.is_valid():
                raise MltRenderError("The MLT core audio mix transition is not installed.")
            mix.set("start", 1.0)
            mix.set("end", 1.0)
            tractor.plant_transition(mix, base_audio_index, index)

    tractor.refresh()
    tractor.set_in_and_out(0, plan["total_frames"] - 1)
    base_output = (
        Path(text_directory) / "mlt-base-render.mp4"
        if visual_overlays else target
    )
    consumer = mlt.Consumer(profile, "avformat", str(base_output))
    if not consumer.is_valid():
        raise MltRenderError("The MLT avformat output consumer is not installed.")
    consumer.set("vcodec", "mpeg4")
    # FFmpeg chromakey is YUV-only in MLT's avfilter adapter: its adapter
    # negotiates a non-alpha YUV format and copies only Y/U/V planes back.
    # RGB colorkey supports RGBA, so request RGBA from the tractor only when
    # an advanced chroma effect needs its alpha channel preserved to the
    # multi-track compositor. The encoded file remains yuv420p below.
    requires_rgba = any(
        effect.get("type") in {"avfilter.colorkey", "avfilter.geq"}
        for track in plan["tracks"]
        for clip in track["clips"]
        for effect in clip.get("effects", [])
    )
    if requires_rgba:
        consumer.set("mlt_image_format", "rgba")
    quality_scale = {"draft": 7, "standard": 3, "high": 1}.get(plan["quality"])
    if quality_scale is not None:
        consumer.set("qscale", quality_scale)
    consumer.set("pix_fmt", "yuv420p")
    consumer.set("acodec", "aac")
    consumer.set("ab", "128k")
    # Set MLT's requested audio rate as well as FFmpeg's encoder rate.
    # `ar` configures the encoded stream; `frequency` controls the rate
    # requested from the MLT tractor, which matters for timewarp audio.
    consumer.set("frequency", 48000)
    consumer.set("ar", 48000)
    consumer.set("channels", 2)
    consumer.set("real_time", -1)

    connect_result = consumer.connect(tractor)
    if connect_result not in (None, 0):
        raise MltRenderError(f"MLT consumer could not connect to project: {connect_result}")
    start_result = consumer.start()
    if start_result not in (None, 0):
        raise MltRenderError(f"MLT consumer could not start: {start_result}")

    deadline = time.monotonic() + timeout_seconds
    while not consumer.is_stopped():
        if time.monotonic() >= deadline:
            consumer.stop()
            target.unlink(missing_ok=True)
            raise MltRenderError(
                f"MLT render exceeded its {timeout_seconds}-second limit."
            )
        time.sleep(0.05)
    consumer.stop()

    if not base_output.is_file() or base_output.stat().st_size == 0:
        base_output.unlink(missing_ok=True)
        target.unlink(missing_ok=True)
        raise MltRenderError("MLT finished without producing a non-empty output file.")

    if visual_overlays:
        _apply_text_overlay_images_ffmpeg(
            base_output, target, visual_overlays, plan
        )
        base_output.unlink(missing_ok=True)

    speed_audio_rendered = False
    if speed_audio_clips:
        mixed_output = text_directory / "ffmpeg-speed-audio-mix.mp4"
        speed_audio_rendered = _render_speed_audio_mix(
            target, speed_audio_clips, plan, mixed_output
        )
        if speed_audio_rendered:
            os.replace(mixed_output, target)

    if not target.is_file() or target.stat().st_size == 0:
        target.unlink(missing_ok=True)
        raise MltRenderError("The final video with text overlays is empty.")

    text_temp.cleanup()
    return {
        "ok": True,
        "backend": "MLT Python API",
        "project_id": plan["project_id"],
        "revision": plan["revision"],
        "output": str(target),
        "width": plan["width"],
        "height": plan["height"],
        "fps": f"{plan['fps_num']}/{plan['fps_den']}",
        "quality": plan["quality"],
        "frames": plan["total_frames"],
        "tracks": len(plan["tracks"]),
        "audio_tracks": len(audio_track_indexes),
        "bytes": target.stat().st_size,
        "audio": "mixed" if audio_track_indexes or speed_audio_rendered else "none",
        "audio_backend": "FFmpeg speed processing" if speed_audio_rendered else "MLT",
    }
