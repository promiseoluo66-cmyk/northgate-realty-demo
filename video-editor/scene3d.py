"""Validated, bounded 3D scene rendering through Blender's headless Python API."""
from __future__ import annotations

import hashlib
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any


class Scene3DValidationError(ValueError):
    """Raised when a 3D scene document is unsafe or outside supported limits."""


MAX_OBJECTS = 20
MAX_CAMERA_POINTS = 16
MAX_FRAMES = 300
MAX_DIMENSION = 1280
MAX_OUTPUT_BYTES = 300 * 1024 * 1024
MAX_RENDER_SECONDS = 600
_ALLOWED_OBJECTS = {"cube", "sphere", "plane"}
_SCENE_KEYS = {"schema_version", "name", "units", "coordinate_system", "width", "height", "fps", "duration_frames", "objects", "camera_path"}
_OBJECT_KEYS = {"id", "type", "position", "scale", "color"}
_CAMERA_KEYS = {"frame", "position", "target", "up", "fov_deg"}


def _finite_number(value: Any, label: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise Scene3DValidationError(f"{label} must be a finite number.")
    result = float(value)
    if result < low or result > high:
        raise Scene3DValidationError(f"{label} must be between {low} and {high}.")
    return result


def _vector(value: Any, label: str, low: float, high: float) -> list[float]:
    if not isinstance(value, list) or len(value) != 3:
        raise Scene3DValidationError(f"{label} must contain exactly three coordinates.")
    return [_finite_number(item, f"{label}[{index}]", low, high) for index, item in enumerate(value)]


def validate_scene3d(document: Any) -> dict[str, Any]:
    if not isinstance(document, dict) or set(document) != _SCENE_KEYS:
        raise Scene3DValidationError("3D scene must contain only the supported version 1 fields.")
    if document["schema_version"] != 1:
        raise Scene3DValidationError("Only 3D scene schema version 1 is supported.")
    if document["units"] != "meters" or document["coordinate_system"] != "right_handed_z_up":
        raise Scene3DValidationError("Scene coordinates must use meters and a right-handed Z-up coordinate system.")
    name = document["name"]
    if not isinstance(name, str) or not name.strip() or len(name) > 100:
        raise Scene3DValidationError("Scene name must contain 1 to 100 characters.")
    width, height = document["width"], document["height"]
    if any(isinstance(v, bool) or not isinstance(v, int) or v < 144 or v > MAX_DIMENSION for v in (width, height)):
        raise Scene3DValidationError(f"Scene dimensions must be whole numbers from 144 to {MAX_DIMENSION}.")
    fps = document["fps"]
    if isinstance(fps, bool) or not isinstance(fps, int) or not 1 <= fps <= 30:
        raise Scene3DValidationError("Scene frame rate must be a whole number from 1 to 30.")
    frames = document["duration_frames"]
    if isinstance(frames, bool) or not isinstance(frames, int) or not 2 <= frames <= MAX_FRAMES:
        raise Scene3DValidationError(f"Scene duration must contain 2 to {MAX_FRAMES} frames.")

    objects = document["objects"]
    if not isinstance(objects, list) or not 1 <= len(objects) <= MAX_OBJECTS:
        raise Scene3DValidationError(f"Scene must contain 1 to {MAX_OBJECTS} objects.")
    object_ids = set()
    normalized_objects = []
    for index, item in enumerate(objects):
        label = f"objects[{index}]"
        if not isinstance(item, dict) or set(item) != _OBJECT_KEYS:
            raise Scene3DValidationError(f"{label} contains unsupported fields.")
        identifier = item["id"]
        if not isinstance(identifier, str) or not identifier or len(identifier) > 64 or not identifier.replace("-", "").replace("_", "").isalnum():
            raise Scene3DValidationError(f"{label}.id is invalid.")
        if identifier in object_ids:
            raise Scene3DValidationError(f"{label}.id is duplicated.")
        object_ids.add(identifier)
        kind = item["type"]
        if kind not in _ALLOWED_OBJECTS:
            raise Scene3DValidationError(f"{label}.type is not an allowlisted 3D primitive.")
        position = _vector(item["position"], f"{label}.position", -100, 100)
        scale = _vector(item["scale"], f"{label}.scale", 0.05, 20)
        color = item["color"]
        if not isinstance(color, list) or len(color) != 4:
            raise Scene3DValidationError(f"{label}.color must be RGBA.")
        color = [_finite_number(c, f"{label}.color[{i}]", 0, 1) for i, c in enumerate(color)]
        normalized_objects.append({"id": identifier, "type": kind, "position": position, "scale": scale, "color": color})

    path = document["camera_path"]
    if not isinstance(path, list) or not 2 <= len(path) <= MAX_CAMERA_POINTS:
        raise Scene3DValidationError(f"Camera path must contain 2 to {MAX_CAMERA_POINTS} points.")
    normalized_path = []
    previous_frame = 0
    for index, point in enumerate(path):
        label = f"camera_path[{index}]"
        if not isinstance(point, dict) or set(point) != _CAMERA_KEYS:
            raise Scene3DValidationError(f"{label} contains unsupported fields.")
        frame = point["frame"]
        if isinstance(frame, bool) or not isinstance(frame, int) or not previous_frame < frame <= frames:
            raise Scene3DValidationError(f"{label}.frame must increase within the scene duration.")
        position = _vector(point["position"], f"{label}.position", -100, 100)
        target = _vector(point["target"], f"{label}.target", -100, 100)
        up = _vector(point["up"], f"{label}.up", -1, 1)
        direction = [target[i] - position[i] for i in range(3)]
        if sum(value * value for value in direction) < 1e-8:
            raise Scene3DValidationError(f"{label} camera position and target must be different.")
        cross = [direction[1] * up[2] - direction[2] * up[1], direction[2] * up[0] - direction[0] * up[2], direction[0] * up[1] - direction[1] * up[0]]
        if sum(value * value for value in up) < 1e-8 or sum(value * value for value in cross) < 1e-8:
            raise Scene3DValidationError(f"{label}.up must be non-zero and not parallel to the camera look direction.")
        fov = _finite_number(point["fov_deg"], f"{label}.fov_deg", 15, 100)
        normalized_path.append({"frame": frame, "position": position, "target": target, "up": up, "fov_deg": fov})
        previous_frame = frame
    if normalized_path[0]["frame"] != 1:
        raise Scene3DValidationError("Camera path must begin at frame 1.")
    if normalized_path[-1]["frame"] != frames:
        raise Scene3DValidationError("Camera path must end at the final scene frame.")

    return {
        "schema_version": 1, "name": name.strip(), "units": "meters",
        "coordinate_system": "right_handed_z_up", "width": width, "height": height,
        "fps": fps, "duration_frames": frames, "objects": normalized_objects,
        "camera_path": normalized_path,
    }


def render_scene3d(
    document: Any,
    output_path: str | Path,
    *,
    blender_binary: str = "blender",
    ffmpeg_binary: str = "ffmpeg",
    ffprobe_binary: str = "ffprobe",
    timeout_seconds: int = MAX_RENDER_SECONDS,
) -> dict[str, Any]:
    scene = validate_scene3d(document)
    blender = shutil.which(blender_binary)
    ffmpeg = shutil.which(ffmpeg_binary)
    ffprobe = shutil.which(ffprobe_binary)
    if not blender or not ffmpeg or not ffprobe:
        raise RuntimeError("3D rendering requires Blender, FFmpeg and FFprobe. Install the free system packages and retry.")
    if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int) or not 1 <= timeout_seconds <= MAX_RENDER_SECONDS:
        raise ValueError(f"3D render timeout must be between 1 and {MAX_RENDER_SECONDS} seconds.")

    destination = Path(output_path).resolve()
    if destination.suffix.lower() != ".mp4":
        raise ValueError("3D scene output must use the .mp4 extension.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    script = Path(__file__).with_name("blender_scene_renderer.py")
    if not script.is_file():
        raise RuntimeError("The trusted Blender scene renderer script is missing.")

    with tempfile.TemporaryDirectory(prefix="editor-3d-") as temporary:
        root = Path(temporary)
        scene_file = root / "scene.json"
        frames_dir = root / "frames"
        frames_dir.mkdir()
        scene_file.write_text(json.dumps(scene, allow_nan=False), encoding="utf-8")
        command = [
            blender, "--background", "--factory-startup", "--disable-autoexec",
            "--python-exit-code", "17", "--python", str(script), "--",
            "--scene-json", str(scene_file), "--output-dir", str(frames_dir),
        ]
        subprocess.run(command, check=True, capture_output=True, text=True, timeout=timeout_seconds)
        frame_paths = sorted(frames_dir.glob("frame_*.png"))
        if len(frame_paths) != scene["duration_frames"]:
            raise RuntimeError("Blender did not produce every expected 3D frame.")
        hashes = [hashlib.sha256(path.read_bytes()).hexdigest() for path in frame_paths]
        if len(set(hashes)) < 2:
            raise RuntimeError("3D camera path produced identical frames; camera animation was not verified.")
        encoded = root / "rendered.mp4"
        ffmpeg_command = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-threads", "2",
            "-framerate", str(scene["fps"]), "-start_number", "1",
            "-i", str(frames_dir / "frame_%04d.png"), "-frames:v", str(scene["duration_frames"]),
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(encoded),
        ]
        subprocess.run(ffmpeg_command, check=True, capture_output=True, text=True, timeout=timeout_seconds)
        if not encoded.is_file() or encoded.stat().st_size < 1000 or encoded.stat().st_size > MAX_OUTPUT_BYTES:
            raise RuntimeError("Rendered 3D MP4 is missing, empty or exceeds the 300 MB output limit.")
        probe = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height,avg_frame_rate", "-of", "json", str(encoded)],
            check=True, capture_output=True, text=True, timeout=60,
        )
        metadata = json.loads(probe.stdout)
        video = next((item for item in metadata.get("streams", []) if item.get("codec_type") == "video"), None)
        if not video or int(video.get("width") or 0) != scene["width"] or int(video.get("height") or 0) != scene["height"]:
            raise RuntimeError("Rendered 3D MP4 failed its video-stream or resolution verification.")
        try:
            rate_num, rate_den = (int(value) for value in str(video["avg_frame_rate"]).split("/", 1))
            duration_seconds = float(metadata.get("format", {}).get("duration") or 0)
        except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
            raise RuntimeError("Rendered 3D MP4 has invalid frame-rate or duration metadata.") from exc
        if rate_num <= 0 or rate_den <= 0 or abs(rate_num / rate_den - scene["fps"]) > 0.01:
            raise RuntimeError("Rendered 3D MP4 frame rate does not match the scene settings.")
        expected_duration = scene["duration_frames"] / scene["fps"]
        if duration_seconds <= 0 or abs(duration_seconds - expected_duration) > (1 / scene["fps"] + 0.05):
            raise RuntimeError("Rendered 3D MP4 duration does not match the requested scene duration.")
        destination.write_bytes(encoded.read_bytes())

    return {
        "renderer": "blender", "frame_count": scene["duration_frames"],
        "width": scene["width"], "height": scene["height"], "fps": scene["fps"],
        "duration_seconds": duration_seconds,
        "frame_sha256": hashes, "output_size_bytes": destination.stat().st_size,
    }
