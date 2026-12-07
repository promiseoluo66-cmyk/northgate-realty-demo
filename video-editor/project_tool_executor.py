"""Safe, revision-aware execution for registered AI editing tools.

Every batch is applied to a private copy of the canonical project, validated,
and committed as one undoable transaction. No shell or arbitrary code execution
is available to the AI.
"""
from __future__ import annotations

from copy import deepcopy
import json
import math
import re
import subprocess
import unicodedata
from pathlib import Path
from typing import Any
from uuid import uuid4

from project_model import ProjectValidationError, validate_project
from audio_beats import detect_beat_candidates
from audio_sync import estimate_sync_offset
from array import array
import sys
from scene3d import Scene3DValidationError, render_scene3d, validate_scene3d
from tool_registry import (
    ToolValidationError,
    get_tool_definition,
    validate_tool_call,
)


class ProjectToolExecutionError(RuntimeError):
    """Raised when an approved project operation cannot be applied safely."""


class ProjectRevisionConflict(ProjectToolExecutionError):
    """Raised when a caller attempts to edit a stale project revision."""


class ToolConfirmationRequired(ProjectToolExecutionError):
    """Raised before any mutation when one or more calls need user approval."""

    def __init__(self, tool_names: list[str]):
        self.tool_names = list(tool_names)
        super().__init__(
            "User confirmation is required for: " + ", ".join(self.tool_names)
        )


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:12]}"


def _transcript_terms(value: str, *, case_sensitive: bool = False) -> list[str]:
    normalized = unicodedata.normalize("NFKC", value)
    if not case_sensitive:
        normalized = normalized.casefold()
    return re.findall(r"[^\W_]+(?:['’][^\W_]+)*", normalized, flags=re.UNICODE)


def _map_source_range_to_timeline(
    project: dict[str, Any], media_id: str, start_us: int, end_us: int
) -> list[dict[str, Any]]:
    locations: list[dict[str, Any]] = []
    for track in project["tracks"]:
        for clip in track["clips"]:
            if clip.get("media_id") != media_id or clip.get("kind") not in {"video", "audio"}:
                continue
            source_in = int(clip.get("source_in_us", 0))
            rate = float(clip.get("playback_rate", 1.0))
            source_out = int(clip.get("source_out_us", source_in + round(
                int(clip["duration_us"]) * rate
            )))
            overlap_start = max(start_us, source_in)
            overlap_end = min(end_us, source_out)
            if overlap_end <= overlap_start:
                continue
            common = {
                "clip_id": clip["id"],
                "track_id": track["id"],
                "partial_source_match": overlap_start != start_us or overlap_end != end_us,
            }
            if any(frame.get("property") == "playback_rate" for frame in clip.get("keyframes", [])):
                locations.append({**common, "mapping_supported": False, "reason": "animated_speed_curve"})
                continue
            clip_start = int(clip["start_us"])
            clip_end = clip_start + int(clip["duration_us"])
            timeline_start = clip_start + round((overlap_start - source_in) / rate)
            timeline_end = clip_start + round((overlap_end - source_in) / rate)
            timeline_start = min(max(timeline_start, clip_start), clip_end)
            timeline_end = min(max(timeline_end, clip_start), clip_end)
            if timeline_end > timeline_start:
                locations.append({
                    **common,
                    "mapping_supported": True,
                    "timeline_start_us": timeline_start,
                    "timeline_end_us": timeline_end,
                })
    return locations

def _build_transcript_cut_plan(project: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    transcript = next(
        (item for item in project.get("transcripts", []) if item["id"] == args["transcript_id"]),
        None,
    )
    if transcript is None:
        raise ProjectToolExecutionError("The selected transcript does not exist.")
    words = transcript["words"]
    first_index = int(args["word_start_index"])
    last_index = int(args["word_end_index"])
    if first_index > last_index or last_index >= len(words):
        raise ProjectToolExecutionError("Select a valid inclusive transcript word range.")
    source_start = int(words[first_index]["start_us"])
    source_end = int(words[last_index]["end_us"])
    if source_end <= source_start:
        raise ProjectToolExecutionError("The selected transcript range has no positive duration.")
    selected = None
    selected_track = None
    for track in project["tracks"]:
        for clip in track["clips"]:
            if clip["id"] == args["clip_id"]:
                selected, selected_track = clip, track
                break
        if selected is not None:
            break
    if selected is None or selected_track is None:
        raise ProjectToolExecutionError("The selected timeline clip does not exist.")
    if selected.get("kind") not in {"video", "audio"} or selected.get("media_id") != transcript["source_media_id"]:
        raise ProjectToolExecutionError("The selected clip must use the transcript source video or audio asset.")
    source_in = int(selected.get("source_in_us", 0))
    rate = float(selected.get("playback_rate", 1.0))
    source_out = int(selected.get("source_out_us", source_in + round(int(selected["duration_us"]) * rate)))
    start_us = int(selected["start_us"])
    duration_us = int(selected["duration_us"])
    blockers: list[str] = []
    if source_start < source_in or source_end > source_out:
        blockers.append("selected_range_outside_clip_source")
    if selected_track.get("locked", False):
        blockers.append("selected_track_locked")
    if selected.get("keyframes"):
        blockers.append("clip_has_keyframes")
    if selected.get("group_id"):
        blockers.append("clip_belongs_to_linked_group")
    if any(selected["id"] in (item["from_clip_id"], item["to_clip_id"]) for item in project.get("transitions", [])):
        blockers.append("clip_has_transition")
    start_offset = 0
    end_offset = 0
    timeline_cut_start = start_us
    timeline_cut_end = start_us
    if "selected_range_outside_clip_source" not in blockers:
        start_offset = round((source_start - source_in) / rate)
        end_offset = round((source_end - source_in) / rate)
        if start_offset < 0 or end_offset > duration_us or end_offset <= start_offset:
            blockers.append("selected_range_cannot_map_to_positive_timeline_duration")
        else:
            timeline_cut_start = start_us + start_offset
            timeline_cut_end = start_us + end_offset
            for other in selected_track["clips"]:
                if other["id"] == selected["id"]:
                    continue
                other_start = int(other["start_us"])
                other_end = other_start + int(other["duration_us"])
                if other_start < timeline_cut_end and other_end > timeline_cut_start:
                    blockers.append("another_clip_overlaps_cut_range_on_selected_track")
                    break
    before = None
    after = None
    if start_offset > 0:
        before = {"source_in_us": source_in, "source_out_us": source_start, "timeline_duration_us": start_offset}
    if end_offset < duration_us:
        after = {
            "source_in_us": source_end, "source_out_us": source_out,
            "timeline_start_after_cut_us": start_us + start_offset,
            "timeline_duration_us": duration_us - end_offset,
        }
    return {
        "transcript_id": transcript["id"], "source_media_id": transcript["source_media_id"],
        "clip_id": selected["id"], "track_id": selected_track["id"],
        "word_start_index": first_index, "word_end_index": last_index,
        "selected_text": " ".join(word["text"] for word in words[first_index:last_index + 1]),
        "source_start_us": source_start, "source_end_us": source_end,
        "timeline_cut_start_us": timeline_cut_start, "timeline_cut_end_us": timeline_cut_end,
        "removed_duration_us": max(0, end_offset - start_offset),
        "before_segment": before, "after_segment": after,
        "can_apply": not blockers, "blockers": blockers,
        "scope": "selected_clip_and_later_clips_on_same_track_only",
    }

def _build_source_range_cut_plan(
    project: dict[str, Any], transcript_id: str, clip_id: str,
    source_start_us: int, source_end_us: int,
) -> dict[str, Any]:
    """Validate a source-time cut without changing the project."""
    transcript = next(
        (item for item in project.get("transcripts", []) if item["id"] == transcript_id),
        None,
    )
    if transcript is None:
        raise ProjectToolExecutionError("The selected transcript does not exist.")
    if source_start_us < 0 or source_end_us <= source_start_us:
        raise ProjectToolExecutionError("The measured silence range must have positive duration.")
    selected = None
    selected_track = None
    for track in project["tracks"]:
        for clip in track["clips"]:
            if clip["id"] == clip_id:
                selected, selected_track = clip, track
                break
        if selected is not None:
            break
    if selected is None or selected_track is None:
        raise ProjectToolExecutionError("The selected timeline clip does not exist.")
    if selected.get("kind") not in {"video", "audio"} or selected.get("media_id") != transcript["source_media_id"]:
        raise ProjectToolExecutionError("The selected clip must use the transcript source video or audio asset.")

    words = transcript["words"]
    previous = next(
        (word for word in reversed(words) if int(word["end_us"]) <= source_start_us),
        None,
    )
    following = next(
        (word for word in words if int(word["start_us"]) >= source_end_us),
        None,
    )
    blockers: list[str] = []
    if previous is None or following is None:
        blockers.append("range_not_between_adjacent_transcript_words")
    if any(
        int(word["start_us"]) < source_end_us and int(word["end_us"]) > source_start_us
        for word in words
    ):
        blockers.append("silence_range_overlaps_transcript_word")

    source_in = int(selected.get("source_in_us", 0))
    rate = float(selected.get("playback_rate", 1.0))
    source_out = int(selected.get("source_out_us", source_in + round(
        int(selected["duration_us"]) * rate
    )))
    start_us = int(selected["start_us"])
    duration_us = int(selected["duration_us"])
    if source_start_us < source_in or source_end_us > source_out:
        blockers.append("selected_range_outside_clip_source")
    if selected_track.get("locked", False):
        blockers.append("selected_track_locked")
    if selected.get("keyframes"):
        blockers.append("clip_has_keyframes")
    if selected.get("group_id"):
        blockers.append("clip_belongs_to_linked_group")
    if any(selected["id"] in (item["from_clip_id"], item["to_clip_id"])
           for item in project.get("transitions", [])):
        blockers.append("clip_has_transition")

    start_offset = 0
    end_offset = 0
    timeline_cut_start = start_us
    timeline_cut_end = start_us
    if "selected_range_outside_clip_source" not in blockers:
        start_offset = round((source_start_us - source_in) / rate)
        end_offset = round((source_end_us - source_in) / rate)
        if start_offset < 0 or end_offset > duration_us or end_offset <= start_offset:
            blockers.append("selected_range_cannot_map_to_positive_timeline_duration")
        else:
            timeline_cut_start = start_us + start_offset
            timeline_cut_end = start_us + end_offset
            for other in selected_track["clips"]:
                if other["id"] == selected["id"]:
                    continue
                other_start = int(other["start_us"])
                other_end = other_start + int(other["duration_us"])
                if other_start < timeline_cut_end and other_end > timeline_cut_start:
                    blockers.append("another_clip_overlaps_cut_range_on_selected_track")
                    break
    before = None
    after = None
    if start_offset > 0:
        before = {
            "source_in_us": source_in, "source_out_us": source_start_us,
            "timeline_duration_us": start_offset,
        }
    if end_offset < duration_us:
        after = {
            "source_in_us": source_end_us, "source_out_us": source_out,
            "timeline_start_after_cut_us": start_us + start_offset,
            "timeline_duration_us": duration_us - end_offset,
        }
    return {
        "transcript_id": transcript["id"],
        "source_media_id": transcript["source_media_id"],
        "clip_id": selected["id"], "track_id": selected_track["id"],
        "source_start_us": source_start_us, "source_end_us": source_end_us,
        "timeline_cut_start_us": timeline_cut_start,
        "timeline_cut_end_us": timeline_cut_end,
        "removed_duration_us": max(0, end_offset - start_offset),
        "adjacent_words": {
            "before": previous["text"] if previous else None,
            "after": following["text"] if following else None,
        },
        "before_segment": before, "after_segment": after,
        "can_apply": not blockers, "blockers": blockers,
        "scope": "selected_clip_and_later_clips_on_same_track_only",
    }


def _prune_clip_groups(project: dict[str, Any], removed_clip_ids: set[str]) -> None:
    """Keep linked-group metadata consistent after clips or tracks are removed."""
    groups = project.get("clip_groups", [])
    for group in list(groups):
        group["clip_ids"] = [clip_id for clip_id in group["clip_ids"] if clip_id not in removed_clip_ids]
        if len(group["clip_ids"]) < 2:
            remaining = set(group["clip_ids"])
            for track in project["tracks"]:
                for clip in track["clips"]:
                    if clip["id"] in remaining:
                        clip.pop("group_id", None)
            groups.remove(group)


def _refresh_speed_source_range(project: dict[str, Any], clip: dict[str, Any]) -> None:
    """Keep the source out-point consistent with the clip's current speed curve."""
    from mlt_engine.renderer import _compile_speed_segments, _frame_at_us

    frame_rate = project["video_profile"]["frame_rate"]
    fps_num = int(frame_rate["numerator"])
    fps_den = int(frame_rate["denominator"])
    start_frame = _frame_at_us(int(clip["start_us"]), fps_num, fps_den)
    end_frame = _frame_at_us(
        int(clip["start_us"]) + int(clip["duration_us"]), fps_num, fps_den
    )
    source_in = int(clip.get("source_in_us", 0))
    source_in_frame = _frame_at_us(source_in, fps_num, fps_den)
    speed_frames = [
        frame for frame in clip.get("keyframes", [])
        if frame.get("property") == "playback_rate"
    ]
    if speed_frames:
        _, source_frames = _compile_speed_segments(
            clip, end_frame - start_frame, fps_num, fps_den, source_in_frame
        )
    else:
        source_frames = (end_frame - start_frame) * float(clip.get("playback_rate", 1.0))
    # Source consumption is rendered in whole project frames. Round the
    # accumulated fractional frame count once, then convert that frame boundary
    # to microseconds; converting the float directly can exceed an asset by a
    # few microseconds (for example, a 1x-to-2x ramp ending at 1,999,999us).
    source_out_frame = source_in_frame + round(source_frames)
    source_out = round(source_out_frame * 1_000_000 * fps_den / fps_num)
    asset = next((entry for entry in project["assets"]
                  if entry["id"] == clip["media_id"]), None)
    if asset is None:
        raise ProjectToolExecutionError("The speed-curve source asset no longer exists.")
    asset_duration = asset.get("duration_us")
    if asset_duration is not None and source_out > int(asset_duration):
        raise ProjectToolExecutionError(
            "The speed curve needs more source media than this asset contains."
        )
    clip["source_out_us"] = source_out


def _frame_aligned_speed_duration(
    project: dict[str, Any], source_in_us: int, source_out_us: int, requested_rate: float
) -> tuple[int, float]:
    """Choose a frame-aligned duration and the closest representable speed."""
    from mlt_engine.renderer import _frame_at_us

    frame_rate = project["video_profile"]["frame_rate"]
    fps_num = int(frame_rate["numerator"])
    fps_den = int(frame_rate["denominator"])
    source_frames = (
        _frame_at_us(source_out_us, fps_num, fps_den)
        - _frame_at_us(source_in_us, fps_num, fps_den)
    )
    if source_frames <= 0:
        raise ProjectToolExecutionError("The selected source range is shorter than one project frame.")
    ideal_duration_frames = source_frames / requested_rate
    lower = max(1, int(ideal_duration_frames))
    upper = max(1, lower + (0 if abs(ideal_duration_frames - lower) < 1e-9 else 1))
    candidates = []
    for duration_frames in {lower, upper}:
        actual_rate = source_frames / duration_frames
        if 0.05 <= actual_rate <= 16.0:
            candidates.append((abs(actual_rate - requested_rate), duration_frames, actual_rate))
    if not candidates:
        raise ProjectToolExecutionError(
            "The requested speed cannot be represented at this frame rate for such a short source range."
        )
    _, duration_frames, actual_rate = min(candidates, key=lambda item: item[0])
    if actual_rate < requested_rate * 0.5 or actual_rate > requested_rate * 1.5:
        raise ProjectToolExecutionError(
            "The requested speed is too far from a frame-representable speed for this source range."
        )
    duration_us = round(duration_frames * 1_000_000 * fps_den / fps_num)
    return duration_us, actual_rate


class ProjectToolExecutor:
    """Execute only the registered project tools against one in-memory project.

    The host application is responsible for persisting get_project() after a
    successful transaction. This class supplies optimistic revision checks,
    atomic batches, and undo/redo snapshots.
    """

    def __init__(
        self,
        project: dict[str, Any],
        *,
        asset_root: str | Path | None = None,
        output_dir: str | Path | None = None,
        render_timeout_seconds: int = 300,
        history_state: dict[str, Any] | None = None,
    ):
        self._project = validate_project(project)
        self._asset_root = Path(asset_root).resolve() if asset_root is not None else None
        self._output_dir = Path(output_dir).resolve() if output_dir is not None else None
        self._render_timeout_seconds = max(1, int(render_timeout_seconds))
        history_state = history_state if isinstance(history_state, dict) else {}
        undo = history_state.get("undo", [])
        redo = history_state.get("redo", [])
        if not isinstance(undo, list) or not isinstance(redo, list):
            raise ProjectToolExecutionError("Saved project history is invalid.")
        # Bounded validated snapshots keep D1 history small and reject corrupt data.
        self._undo_stack = [validate_project(item) for item in undo[-10:]]
        self._redo_stack = [validate_project(item) for item in redo[-10:]]

    @property
    def revision(self) -> int:
        return int(self._project.get("revision", 1))

    def get_project(self) -> dict[str, Any]:
        return deepcopy(self._project)

    def get_history_state(self) -> dict[str, Any]:
        """Return bounded JSON-safe snapshots for durable undo/redo persistence."""
        return {
            "undo": deepcopy(self._undo_stack[-10:]),
            "redo": deepcopy(self._redo_stack[-10:]),
        }

    def inspect(self) -> dict[str, Any]:
        project = self._project
        duration = max(
            (
                int(clip["start_us"]) + int(clip["duration_us"])
                for track in project["tracks"]
                for clip in track["clips"]
            ),
            default=0,
        )
        return {
            "id": project["id"],
            "name": project["name"],
            "revision": self.revision,
            "profile": deepcopy(project["video_profile"]),
            "duration_us": duration,
            "asset_count": len(project["assets"]),
            "track_count": len(project["tracks"]),
            "clip_count": sum(len(track["clips"]) for track in project["tracks"]),
            "tracks": [
                {
                    "id": track["id"],
                    "name": track["name"],
                    "type": track["type"],
                    "order": track["order"],
                    "enabled": track.get("enabled", True),
                    "muted": track.get("muted", False),
                    "solo": track.get("solo", False),
                    "visible": track.get("visible", True),
                    "locked": track.get("locked", False),
                    "clips": [
                        {
                            "id": clip["id"],
                            "kind": clip["kind"],
                            "media_id": clip.get("media_id"),
                            "start_us": clip["start_us"],
                            "duration_us": clip["duration_us"],
                            "source_in_us": clip.get("source_in_us"),
                            "source_out_us": clip.get("source_out_us"),
                            "playback_rate": clip.get("playback_rate", 1.0),
                            "transform": deepcopy(clip.get("transform")),
                            "keyframes": deepcopy(clip.get("keyframes", [])),
                            "effects": deepcopy(clip.get("effects", [])),
                            "text": deepcopy(clip.get("text")),
                        }
                        for clip in track["clips"]
                    ],
                }
                for track in sorted(project["tracks"], key=lambda item: item["order"])
            ],
        }

    def _find_track(self, project: dict[str, Any], track_id: str) -> dict[str, Any]:
        for track in project["tracks"]:
            if track["id"] == track_id:
                return track
        raise ProjectToolExecutionError(f"Track {track_id!r} does not exist.")

    def _find_clip(
        self, project: dict[str, Any], clip_id: str
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        for track in project["tracks"]:
            for clip in track["clips"]:
                if clip["id"] == clip_id:
                    if track.get("locked", False):
                        raise ProjectToolExecutionError(
                            f"Track {track['id']!r} is locked."
                        )
                    return track, clip
        raise ProjectToolExecutionError(f"Clip {clip_id!r} does not exist.")

    @staticmethod
    def _ensure_track_compatibility(track: dict[str, Any], kind: str) -> None:
        allowed = {
            "video": {"video"},
            "overlay": {"video", "image"},
            "text": {"text"},
            "audio": {"audio"},
        }
        if kind not in allowed[track["type"]]:
            raise ProjectToolExecutionError(
                f"A {kind} clip cannot be placed on a {track['type']} track."
            )

    @staticmethod
    def _asset(project: dict[str, Any], media_id: str) -> dict[str, Any]:
        for asset in project["assets"]:
            if asset["id"] == media_id:
                return asset
        raise ProjectToolExecutionError(f"Media asset {media_id!r} does not exist.")

    def _inspect_media_quality(
        self, project: dict[str, Any], media_id: str, analysis_seconds: int
    ) -> dict[str, Any]:
        """Return bounded FFprobe/FFmpeg measurements without changing the project."""
        if self._asset_root is None:
            raise ProjectToolExecutionError(
                "Media quality inspection requires a configured asset directory."
            )
        asset = self._asset(project, media_id)
        if asset.get("media_type") != "video":
            raise ProjectToolExecutionError("quality.inspect_media requires a video asset.")
        storage_key = asset.get("storage_key")
        if not isinstance(storage_key, str) or not storage_key.strip():
            raise ProjectToolExecutionError("The selected video has no local storage reference.")
        root = self._asset_root.resolve()
        media_path = (root / storage_key).resolve()
        try:
            media_path.relative_to(root)
        except ValueError as exc:
            raise ProjectToolExecutionError("The media storage reference escapes the asset directory.") from exc
        if not media_path.is_file():
            raise ProjectToolExecutionError("The selected video file is not available to the renderer.")

        probe = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries",
                "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate,sample_rate,channels",
                "-of", "json", str(media_path),
            ],
            check=True, capture_output=True, text=True, timeout=60,
        )
        try:
            metadata = json.loads(probe.stdout)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ProjectToolExecutionError("FFprobe returned invalid media metadata.") from exc
        streams = metadata.get("streams", [])
        if not isinstance(streams, list):
            raise ProjectToolExecutionError("FFprobe returned an invalid stream list.")
        video_streams = [item for item in streams if isinstance(item, dict) and item.get("codec_type") == "video"]
        if not video_streams:
            raise ProjectToolExecutionError("The selected asset contains no video stream.")
        audio_streams = [item for item in streams if isinstance(item, dict) and item.get("codec_type") == "audio"]
        try:
            duration = float(metadata.get("format", {}).get("duration", 0))
        except (TypeError, ValueError):
            duration = 0.0
        if duration <= 0:
            raise ProjectToolExecutionError("FFprobe could not determine a positive video duration.")
        scan_seconds = min(duration, float(analysis_seconds))
        filters = ["-vf", "blackdetect=d=0.10:pix_th=0.10"]
        if audio_streams:
            filters.extend(["-af", "silencedetect=n=-50dB:d=0.20"])
        else:
            filters.append("-an")
        measured = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-nostats", "-i", str(media_path),
                "-t", f"{scan_seconds:.3f}", *filters, "-f", "null", "-",
            ],
            check=True, capture_output=True, text=True, timeout=240,
        )
        diagnostics = measured.stderr or ""
        black = [
            {"start_seconds": float(start), "end_seconds": float(end), "duration_seconds": float(length)}
            for start, end, length in re.findall(
                r"black_start:([0-9.]+)\s+black_end:([0-9.]+)\s+black_duration:([0-9.]+)",
                diagnostics,
            )
        ]
        silence_starts = re.findall(r"silence_start:\s*([0-9.]+)", diagnostics)
        silence_ends = re.findall(
            r"silence_end:\s*([0-9.]+)\s*\|\s*silence_duration:\s*([0-9.]+)",
            diagnostics,
        )
        silence = [
            {"start_seconds": float(start), "end_seconds": float(end), "duration_seconds": float(length)}
            for start, (end, length) in zip(silence_starts, silence_ends)
        ]
        stream = video_streams[0]
        return {
            "media_id": media_id,
            "duration_seconds": round(duration, 3),
            "analysis_coverage_seconds": round(scan_seconds, 3),
            "full_duration_scanned": scan_seconds >= duration,
            "video": {
                "codec": stream.get("codec_name"),
                "width": stream.get("width"),
                "height": stream.get("height"),
                "frame_rate": stream.get("avg_frame_rate"),
            },
            "audio": [
                {
                    "codec": item.get("codec_name"),
                    "sample_rate": item.get("sample_rate"),
                    "channels": item.get("channels"),
                }
                for item in audio_streams
            ],
            "black_intervals": black,
            "silence_intervals": silence,
            "measurement_status": "measured",
            "semantic_visual_assessment": "not_evaluated",
            "limitations": [
                "Black and silence intervals are signal-level heuristics, not judgments about story or artistic intent.",
                "A scan shorter than the source duration is partial.",
                "No semantic visual quality verdict was produced.",
            ],
        }

    def _analyze_audio_media(
        self, project: dict[str, Any], media_id: str,
        analysis_seconds: int, silence_threshold_db: float,
        minimum_silence_seconds: float = 0.2,
    ) -> dict[str, Any]:
        """Measure audio metadata, silence and loudness without project mutation."""
        if self._asset_root is None:
            raise ProjectToolExecutionError(
                "Audio analysis requires a configured asset directory."
            )
        if (
            isinstance(minimum_silence_seconds, bool)
            or not isinstance(minimum_silence_seconds, (int, float))
            or not math.isfinite(float(minimum_silence_seconds))
            or not 0.02 <= float(minimum_silence_seconds) <= 10.0
        ):
            raise ProjectToolExecutionError("Minimum silence duration must be 0.02–10 seconds.")
        asset = self._asset(project, media_id)
        if asset.get("media_type") not in {"video", "audio"}:
            raise ProjectToolExecutionError(
                "audio.analyze_media requires a video or audio asset."
            )
        storage_key = asset.get("storage_key")
        if not isinstance(storage_key, str) or not storage_key.strip():
            raise ProjectToolExecutionError("The selected asset has no local storage reference.")
        root = self._asset_root.resolve()
        media_path = (root / storage_key).resolve()
        try:
            media_path.relative_to(root)
        except ValueError as exc:
            raise ProjectToolExecutionError(
                "The media storage reference escapes the asset directory."
            ) from exc
        if not media_path.is_file():
            raise ProjectToolExecutionError("The selected media file is not available.")

        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,codec_name,sample_rate,channels,channel_layout",
             "-of", "json", str(media_path)],
            check=True, capture_output=True, text=True, timeout=60,
        )
        try:
            metadata = json.loads(probe.stdout)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ProjectToolExecutionError("FFprobe returned invalid audio metadata.") from exc
        streams = metadata.get("streams", [])
        if not isinstance(streams, list):
            raise ProjectToolExecutionError("FFprobe returned an invalid stream list.")
        audio_streams = [
            item for item in streams
            if isinstance(item, dict) and item.get("codec_type") == "audio"
        ]
        try:
            duration = float(metadata.get("format", {}).get("duration", 0))
        except (TypeError, ValueError):
            duration = 0.0
        if duration <= 0:
            duration = float(asset.get("duration_us") or 0) / 1_000_000
        if duration <= 0:
            raise ProjectToolExecutionError("FFprobe could not determine a positive media duration.")
        scan_seconds = min(duration, float(analysis_seconds))
        base = {
            "media_id": media_id,
            "duration_seconds": round(duration, 3),
            "analysis_coverage_seconds": round(scan_seconds, 3),
            "full_duration_scanned": scan_seconds >= duration,
            "audio_streams": [
                {
                    "codec": item.get("codec_name"),
                    "sample_rate": item.get("sample_rate"),
                    "channels": item.get("channels"),
                    "channel_layout": item.get("channel_layout"),
                }
                for item in audio_streams
            ],
            "silence_intervals": [],
            "loudness": None,
            "measurement_status": "no_audio_stream" if not audio_streams else "measured",
            "semantic_audio_assessment": "not_evaluated",
        }
        if not audio_streams:
            base["limitations"] = [
                "The selected media contains no audio stream.",
                "Speech, music, beat and emotional context were not evaluated.",
            ]
            return base

        filter_chain = (
            f"silencedetect=n={silence_threshold_db:.2f}dB:d={float(minimum_silence_seconds):.3f},"
            "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json"
        )
        measured = subprocess.run(
            ["ffmpeg", "-hide_banner", "-nostats", "-i", str(media_path),
             "-t", f"{scan_seconds:.3f}", "-vn", "-af", filter_chain,
             "-f", "null", "-"],
            check=True, capture_output=True, text=True, timeout=240,
        )
        diagnostics = measured.stderr or ""
        silence_starts = re.findall(r"silence_start:\s*([0-9.]+)", diagnostics)
        silence_ends = re.findall(
            r"silence_end:\s*([0-9.]+)\s*\|\s*silence_duration:\s*([0-9.]+)",
            diagnostics,
        )
        base["silence_intervals"] = [
            {"start_seconds": float(start), "end_seconds": float(end),
             "duration_seconds": float(length)}
            for start, (end, length) in zip(silence_starts, silence_ends)
        ]
        loudness_blocks = re.findall(r"\{[^{}]*\}", diagnostics, flags=re.DOTALL)
        if loudness_blocks:
            try:
                values = json.loads(loudness_blocks[-1])
                keys = (
                    "input_i", "input_tp", "input_lra", "input_thresh",
                    "target_offset", "output_i", "output_tp", "output_lra",
                )
                base["loudness"] = {
                    key: (float(values[key]) if values.get(key) not in (None, " -inf", "-inf") else None)
                    for key in keys if key in values
                }
            except (TypeError, ValueError, json.JSONDecodeError):
                base["loudness"] = None
        base["limitations"] = [
            "Silence and loudness are signal measurements, not speech or music recognition.",
            "A scan shorter than the source duration is partial.",
            "Speech transcription, beat positions and semantic audio context are not evaluated.",
            "Loudness values are included only when FFmpeg returns valid measurement data.",
        ]
        return base

    def _detect_audio_beats(
        self, project: dict[str, Any], media_id: str, analysis_seconds: int,
    ) -> dict[str, Any]:
        """Decode a bounded mono signal locally and return heuristic beat candidates."""
        if self._asset_root is None:
            raise ProjectToolExecutionError(
                "Beat analysis requires a configured asset directory."
            )
        asset = self._asset(project, media_id)
        if asset.get("media_type") not in {"audio", "video"}:
            raise ProjectToolExecutionError("audio.detect_beats requires an audio or video asset.")
        storage_key = asset.get("storage_key")
        if not isinstance(storage_key, str) or not storage_key.strip():
            raise ProjectToolExecutionError("The selected asset has no local storage reference.")
        root = self._asset_root.resolve()
        media_path = (root / storage_key).resolve()
        try:
            media_path.relative_to(root)
        except ValueError as exc:
            raise ProjectToolExecutionError(
                "The media storage reference escapes the asset directory."
            ) from exc
        if not media_path.is_file():
            raise ProjectToolExecutionError("The selected media file is not available.")

        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "format=duration:stream=codec_type", "-of", "json", str(media_path)],
            check=True, capture_output=True, text=True, timeout=60,
        )
        try:
            metadata = json.loads(probe.stdout)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ProjectToolExecutionError("FFprobe returned invalid audio metadata.") from exc
        streams = metadata.get("streams", [])
        if not isinstance(streams, list):
            raise ProjectToolExecutionError("FFprobe returned an invalid stream list.")
        if not any(isinstance(item, dict) and item.get("codec_type") == "audio" for item in streams):
            return {
                "media_id": media_id, "measurement_status": "no_audio_stream",
                "analysis_coverage_seconds": 0, "candidate_count": 0,
                "candidates": [], "estimated_bpm": None, "confidence": "none",
            }
        try:
            duration = float(metadata.get("format", {}).get("duration", 0))
        except (TypeError, ValueError):
            duration = 0.0
        if duration <= 0:
            duration = float(asset.get("duration_us") or 0) / 1_000_000
        if duration <= 0:
            raise ProjectToolExecutionError("FFprobe could not determine a positive media duration.")
        scan_seconds = min(duration, float(analysis_seconds))
        decoded = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(media_path), "-t",
             f"{scan_seconds:.3f}", "-map", "0:a:0", "-vn", "-ac", "1",
             "-ar", "1000", "-f", "f32le", "pipe:1"],
            check=True, capture_output=True, timeout=240,
        )
        raw = decoded.stdout or b""
        if len(raw) % 4:
            raise ProjectToolExecutionError("FFmpeg returned incomplete PCM audio samples.")
        samples = array("f")
        samples.frombytes(raw)
        if sys.byteorder != "little":
            samples.byteswap()
        if not samples:
            raise ProjectToolExecutionError("FFmpeg decoded no audio samples for beat analysis.")
        try:
            result = detect_beat_candidates(samples, 1000)
        except ValueError as exc:
            raise ProjectToolExecutionError("The decoded audio signal could not be analysed safely.") from exc
        return {
            "media_id": media_id,
            "analysis_coverage_seconds": round(scan_seconds, 3),
            "full_duration_scanned": scan_seconds >= duration,
            **result,
            "limitations": [
                "Beat positions are heuristic transient candidates, not confirmed musical beats.",
                "Candidates are suggestions only; no timeline markers were created.",
                "The analysis uses a bounded local mono decode and no external audio service.",
            ],
        }


    def _suggest_audio_sync(
        self, project: dict[str, Any], video_clip_id: str, audio_clip_id: str,
        analysis_seconds: int, max_offset_ms: int,
    ) -> dict[str, Any]:
        """Return a read-only alignment preview for one video/audio clip pair."""
        video_track, video_clip = self._find_clip(project, video_clip_id)
        audio_track, audio_clip = self._find_clip(project, audio_clip_id)
        if video_clip.get("kind") != "video" or video_track.get("type") != "video":
            raise ProjectToolExecutionError("Select a video clip on a video track.")
        if audio_clip.get("kind") != "audio" or audio_track.get("type") != "audio":
            raise ProjectToolExecutionError("Select an audio clip on an audio track.")
        if video_clip.get("group_id") or audio_clip.get("group_id"):
            raise ProjectToolExecutionError("Sync suggestions do not support linked clip groups.")
        _, video_path = self._local_asset_path(project, video_clip["media_id"], "video")
        _, audio_path = self._local_asset_path(project, audio_clip["media_id"], "audio")

        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type",
             "-of", "json", str(video_path)],
            check=True, capture_output=True, text=True, timeout=60,
        )
        try:
            streams = json.loads(probe.stdout).get("streams", [])
        except (TypeError, json.JSONDecodeError) as exc:
            raise ProjectToolExecutionError("FFprobe returned invalid video stream metadata.") from exc
        if not any(isinstance(item, dict) and item.get("codec_type") == "audio" for item in streams):
            raise ProjectToolExecutionError("The selected video has no embedded audio to synchronise against.")

        def decode(path: Path, source_in_us: int) -> array:
            result = subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error",
                 "-ss", f"{max(0, int(source_in_us)) / 1_000_000:.6f}",
                 "-i", str(path), "-t", str(analysis_seconds),
                 "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "1000",
                 "-f", "f32le", "pipe:1"],
                check=True, capture_output=True, timeout=180,
            )
            raw = result.stdout or b""
            if len(raw) % 4:
                raise ProjectToolExecutionError("FFmpeg returned incomplete audio samples.")
            values = array("f")
            values.frombytes(raw)
            if sys.byteorder != "little":
                values.byteswap()
            return values

        try:
            video_samples = decode(video_path, int(video_clip.get("source_in_us", 0)))
            external_samples = decode(audio_path, int(audio_clip.get("source_in_us", 0)))
            estimate = estimate_sync_offset(
                video_samples, external_samples,
                max_offset_ms=max_offset_ms,
            )
        except (ValueError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            raise ProjectToolExecutionError("Audio sync analysis could not produce a reliable estimate: " + str(exc)[:180]) from exc

        offset_us = int(estimate["suggested_offset_us"])
        current_start = int(audio_clip["start_us"])
        suggested_start = current_start + offset_us
        can_apply = bool(estimate["can_apply"]) and suggested_start >= 0
        return {
            "video_clip_id": video_clip_id,
            "audio_clip_id": audio_clip_id,
            "measurement_status": "estimated" if can_apply else "uncertain",
            **estimate,
            "current_audio_start_us": current_start,
            "suggested_audio_start_us": max(0, suggested_start),
            "can_apply": can_apply,
            "preview_only": True,
            "project_revision": int(project.get("revision", 1)),
            "limitations": [
                "Alignment uses local audio-envelope correlation, not speech recognition.",
                "Repeated music, silence, noise or unrelated recordings can produce ambiguous matches.",
                "The preview does not move clips; applying it is a separate confirmation-gated action.",
            ],
        }

    def set_persisted_asset_id(self, media_id: str, release_asset_id: int) -> None:
        """Attach private Release storage metadata without creating a new edit revision."""
        if isinstance(release_asset_id, bool) or not isinstance(release_asset_id, int) or release_asset_id < 1:
            raise ProjectToolExecutionError("The private media storage returned an invalid asset ID.")
        found = False
        for document in [self._project, *self._undo_stack, *self._redo_stack]:
            for asset in document.get("assets", []):
                if asset.get("id") == media_id:
                    asset["release_asset_id"] = release_asset_id
                    found = True
        if not found:
            raise ProjectToolExecutionError("The generated project asset no longer exists.")
        self._project = validate_project(self._project)
        self._undo_stack = [validate_project(item) for item in self._undo_stack]
        self._redo_stack = [validate_project(item) for item in self._redo_stack]

    def _local_asset_path(self, project: dict[str, Any], media_id: str, expected_type: str) -> tuple[dict[str, Any], Path]:
        if self._asset_root is None:
            raise ProjectToolExecutionError("Media generation requires a configured asset directory.")
        asset = self._asset(project, media_id)
        if asset.get("media_type") != expected_type:
            raise ProjectToolExecutionError(f"This operation requires a {expected_type} asset.")
        storage_key = asset.get("storage_key")
        if not isinstance(storage_key, str) or not storage_key.strip():
            raise ProjectToolExecutionError("The selected media has no local storage reference.")
        root = self._asset_root.resolve()
        path = (root / storage_key).resolve()
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise ProjectToolExecutionError("The media storage reference escapes the asset directory.") from exc
        if not path.is_file():
            raise ProjectToolExecutionError("The selected media file is not available to the renderer.")
        return asset, path

    def _extract_audio_asset(self, project: dict[str, Any], media_id: str, output_format: str) -> dict[str, Any]:
        source_asset, source_path = self._local_asset_path(project, media_id, "video")
        if self._asset_root is None:
            raise ProjectToolExecutionError("Audio extraction requires a configured asset directory.")
        extension = output_format if output_format in {"m4a", "mp3", "wav"} else "m4a"
        media_id_new = _new_id("audio")
        filename = f"{media_id_new}.{extension}"
        output_path = self._asset_root / filename
        if output_path.exists():
            raise ProjectToolExecutionError("The generated audio filename already exists.")
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
             "-of", "json", str(source_path)],
            check=True, capture_output=True, text=True, timeout=60,
        )
        metadata = json.loads(probe.stdout)
        if not any(item.get("codec_type") == "audio" for item in metadata.get("streams", []) if isinstance(item, dict)):
            raise ProjectToolExecutionError("The selected video contains no audio stream to extract.")
        codec_args = {
            "m4a": ["-c:a", "aac", "-b:a", "192k"],
            "mp3": ["-c:a", "libmp3lame", "-q:a", "2"],
            "wav": ["-c:a", "pcm_s16le"],
        }[extension]
        try:
            subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-n", "-i", str(source_path),
                 "-map", "0:a:0", "-vn", *codec_args, str(output_path)],
                check=True, capture_output=True, text=True, timeout=300,
            )
            if not output_path.is_file() or output_path.stat().st_size <= 0:
                raise ProjectToolExecutionError("FFmpeg produced an empty audio file.")
            output_probe = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
                 "-of", "json", str(output_path)],
                check=True, capture_output=True, text=True, timeout=60,
            )
            output_data = json.loads(output_probe.stdout)
            duration = float(output_data.get("format", {}).get("duration") or 0)
            if duration <= 0 or not any(item.get("codec_type") == "audio" for item in output_data.get("streams", []) if isinstance(item, dict)):
                raise ProjectToolExecutionError("The extracted file failed audio-stream or duration verification.")
        except Exception as exc:
            output_path.unlink(missing_ok=True)
            if isinstance(exc, ProjectToolExecutionError):
                raise
            raise ProjectToolExecutionError("Audio extraction failed: " + str(exc)[:240]) from exc
        asset = {
            "id": media_id_new, "media_type": "audio", "file_name": filename,
            "storage_key": filename, "size_bytes": output_path.stat().st_size,
            "duration_us": max(1, int(round(duration * 1_000_000))),
            "generated": True, "generated_from_media_id": source_asset["id"],
        }
        project["assets"].append(asset)
        return {"media_id": media_id_new, "file_name": filename,
                "duration_us": asset["duration_us"], "size_bytes": asset["size_bytes"],
                "storage_status": "pending_private_upload"}

    def _create_proxy_asset(self, project: dict[str, Any], media_id: str) -> dict[str, Any]:
        source_asset, source_path = self._local_asset_path(project, media_id, "video")
        if self._asset_root is None:
            raise ProjectToolExecutionError("Proxy generation requires a configured asset directory.")
        if any(item.get("proxy_for_media_id") == media_id for item in project["assets"]):
            raise ProjectToolExecutionError("A proxy already exists for this video asset.")
        if len(project["assets"]) >= 100:
            raise ProjectToolExecutionError("This project has reached the 100-asset limit.")
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,width,height",
             "-of", "json", str(source_path)],
            check=True, capture_output=True, text=True, timeout=60,
        )
        metadata = json.loads(probe.stdout)
        video = next(
            (item for item in metadata.get("streams", [])
             if isinstance(item, dict) and item.get("codec_type") == "video"),
            None,
        )
        duration = float(metadata.get("format", {}).get("duration") or 0)
        if video is None or duration <= 0 or duration > 1800:
            raise ProjectToolExecutionError(
                "Proxy source must contain readable video with a duration up to 30 minutes."
            )
        proxy_id = _new_id("proxy")
        filename = proxy_id + ".mp4"
        output_path = self._asset_root / filename
        if output_path.exists():
            raise ProjectToolExecutionError("The generated proxy filename already exists.")
        try:
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-n",
                    "-i", str(source_path), "-map", "0:v:0", "-map", "0:a?",
                    "-vf",
                    "scale=w='min(640,iw)':h='min(360,ih)':"
                    "force_original_aspect_ratio=decrease:force_divisible_by=2",
                    "-c:v", "libx264", "-preset", "ultrafast",
                    "-b:v", "150k", "-maxrate", "200k", "-bufsize", "400k",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "48k",
                    "-ac", "2", "-movflags", "+faststart", str(output_path),
                ],
                check=True, capture_output=True, text=True, timeout=600,
            )
            if not output_path.is_file() or output_path.stat().st_size <= 0:
                raise ProjectToolExecutionError("FFmpeg produced an empty proxy file.")
            if output_path.stat().st_size > 50 * 1024 * 1024:
                raise ProjectToolExecutionError("The generated proxy exceeds the 50 MB per-file storage limit.")
            proxy_probe = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries",
                 "format=duration:stream=codec_type,width,height",
                 "-of", "json", str(output_path)],
                check=True, capture_output=True, text=True, timeout=60,
            )
            proxy_metadata = json.loads(proxy_probe.stdout)
            proxy_video = next(
                (item for item in proxy_metadata.get("streams", [])
                 if isinstance(item, dict) and item.get("codec_type") == "video"),
                None,
            )
            proxy_duration = float(proxy_metadata.get("format", {}).get("duration") or 0)
            if (
                proxy_video is None
                or int(proxy_video.get("width") or 0) < 1
                or int(proxy_video.get("height") or 0) < 1
                or int(proxy_video.get("width") or 0) > 640
                or int(proxy_video.get("height") or 0) > 360
                or proxy_duration <= 0
                or abs(proxy_duration - duration) > max(0.25, duration * 0.02)
            ):
                raise ProjectToolExecutionError("The generated proxy failed video, dimension or duration verification.")
        except Exception as exc:
            output_path.unlink(missing_ok=True)
            if isinstance(exc, ProjectToolExecutionError):
                raise
            raise ProjectToolExecutionError("Proxy generation failed: " + str(exc)[:240]) from exc

        asset = {
            "id": proxy_id,
            "media_type": "video",
            "file_name": filename,
            "storage_key": filename,
            "size_bytes": output_path.stat().st_size,
            "duration_us": max(1, int(round(proxy_duration * 1_000_000))),
            "generated": True,
            "generated_from_media_id": source_asset["id"],
            "proxy_for_media_id": source_asset["id"],
            "proxy_profile": {"max_width": 640, "max_height": 360, "video_bitrate": 150000},
        }
        project["assets"].append(asset)
        return {
            "proxy_media_id": proxy_id,
            "source_media_id": source_asset["id"],
            "file_name": filename,
            "duration_us": asset["duration_us"],
            "width": int(proxy_video["width"]),
            "height": int(proxy_video["height"]),
            "size_bytes": asset["size_bytes"],
            "storage_status": "pending_private_upload",
        }

    def _create_freeze_frame(self, project: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
        track = self._find_track(project, args["track_id"])
        if track.get("locked", False) or track.get("type") != "overlay":
            raise ProjectToolExecutionError("A freeze-frame hold must be placed on an unlocked overlay track.")
        timestamp_us = int(args["timestamp_us"])
        start_us = int(args["start_us"])
        duration_us = int(args["duration_us"])
        if start_us < 0:
            raise ProjectToolExecutionError("Freeze-frame timeline start cannot be negative.")
        if duration_us <= 0 or duration_us > 600_000_000:
            raise ProjectToolExecutionError("Freeze-frame hold duration must be between 1 microsecond and 10 minutes.")
        proposed_end = start_us + duration_us
        for existing in track["clips"]:
            existing_start = int(existing["start_us"])
            existing_end = existing_start + int(existing["duration_us"])
            if start_us < existing_end and existing_start < proposed_end:
                raise ProjectToolExecutionError("The freeze-frame hold would overlap another clip on the overlay track.")
        source_asset, source_path = self._local_asset_path(project, args["media_id"], "video")
        if timestamp_us < 0:
            raise ProjectToolExecutionError("Freeze-frame timestamp cannot be negative.")
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
             "-of", "json", str(source_path)],
            check=True, capture_output=True, text=True, timeout=60,
        )
        metadata = json.loads(probe.stdout)
        video = next((item for item in metadata.get("streams", []) if isinstance(item, dict) and item.get("codec_type") == "video"), None)
        source_duration = float(metadata.get("format", {}).get("duration") or 0)
        if video is None or source_duration <= 0:
            raise ProjectToolExecutionError("The selected source does not contain readable video.")
        if timestamp_us >= int(source_duration * 1_000_000):
            raise ProjectToolExecutionError("Freeze-frame timestamp must be inside the source video duration.")
        if self._asset_root is None:
            raise ProjectToolExecutionError("Freeze-frame generation requires a configured asset directory.")
        image_id = _new_id("frame")
        filename = image_id + ".png"
        output_path = self._asset_root / filename
        if output_path.exists():
            raise ProjectToolExecutionError("The generated freeze-frame filename already exists.")
        timestamp = timestamp_us / 1_000_000
        try:
            subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-n", "-i", str(source_path),
                 "-ss", f"{timestamp:.6f}", "-frames:v", "1", "-an", str(output_path)],
                check=True, capture_output=True, text=True, timeout=120,
            )
            if not output_path.is_file() or output_path.stat().st_size <= 0:
                raise ProjectToolExecutionError("FFmpeg did not produce a readable freeze-frame image.")
            image_probe = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                 "stream=width,height", "-of", "json", str(output_path)],
                check=True, capture_output=True, text=True, timeout=60,
            )
            image_stream = json.loads(image_probe.stdout).get("streams", [])
            if not image_stream or int(image_stream[0].get("width") or 0) < 1 or int(image_stream[0].get("height") or 0) < 1:
                raise ProjectToolExecutionError("The generated freeze-frame image failed verification.")
        except Exception as exc:
            output_path.unlink(missing_ok=True)
            if isinstance(exc, ProjectToolExecutionError):
                raise
            raise ProjectToolExecutionError("Freeze-frame generation failed: " + str(exc)[:240]) from exc
        asset = {
            "id": image_id, "media_type": "image", "file_name": filename,
            "storage_key": filename, "size_bytes": output_path.stat().st_size,
            "generated": True, "generated_from_media_id": source_asset["id"],
        }
        project["assets"].append(asset)
        clip = {
            "id": _new_id("clip"), "kind": "image", "media_id": image_id,
            "start_us": start_us, "duration_us": duration_us,
            "source_in_us": 0, "playback_rate": 1.0, "effects": [], "keyframes": [],
        }
        track["clips"].append(clip)
        return {"media_id": image_id, "clip_id": clip["id"], "track_id": track["id"],
                "timestamp_us": timestamp_us, "start_us": clip["start_us"],
                "duration_us": duration_us, "width": int(image_stream[0]["width"]),
                "height": int(image_stream[0]["height"]),
                "storage_status": "pending_private_upload"}


    def _apply_source_range_cut(
        self, project: dict[str, Any], plan: dict[str, Any]
    ) -> dict[str, Any]:
        """Split around one validated source interval and ripple-delete only that segment."""
        clip_id = plan["clip_id"]
        clip = next(
            item for track in project["tracks"] for item in track["clips"]
            if item["id"] == clip_id
        )
        source_in = int(clip.get("source_in_us", 0))
        rate = float(clip.get("playback_rate", 1.0))
        start_offset = round((plan["source_start_us"] - source_in) / rate)
        end_offset = round((plan["source_end_us"] - source_in) / rate)
        duration_us = int(clip["duration_us"])
        split_clip_ids: list[str] = []
        after_clip_id = None
        if start_offset == 0 and end_offset == duration_us:
            removed_id = clip_id
        elif start_offset == 0:
            split_result, _ = self._apply(
                project, "timeline.split_clip",
                {"clip_id": clip_id, "at_us": end_offset},
            )
            split_clip_ids.append(split_result["right_clip_id"])
            after_clip_id = split_result["right_clip_id"]
            removed_id = clip_id
        elif end_offset == duration_us:
            split_result, _ = self._apply(
                project, "timeline.split_clip",
                {"clip_id": clip_id, "at_us": start_offset},
            )
            split_clip_ids.append(split_result["right_clip_id"])
            removed_id = split_result["right_clip_id"]
        else:
            end_split, _ = self._apply(
                project, "timeline.split_clip",
                {"clip_id": clip_id, "at_us": end_offset},
            )
            split_clip_ids.append(end_split["right_clip_id"])
            after_clip_id = end_split["right_clip_id"]
            start_split, _ = self._apply(
                project, "timeline.split_clip",
                {"clip_id": clip_id, "at_us": start_offset},
            )
            split_clip_ids.append(start_split["right_clip_id"])
            removed_id = start_split["right_clip_id"]
        ripple_result, _ = self._apply(
            project, "timeline.ripple_delete_clip", {"clip_id": removed_id}
        )
        return {
            "applied": True, "plan": plan,
            "source_start_us": plan["source_start_us"],
            "source_end_us": plan["source_end_us"],
            "removed_segment_clip_id": removed_id,
            "split_clip_ids": split_clip_ids,
            "after_clip_id": after_clip_id,
            "ripple_result": ripple_result,
            "source_transcript_preserved": True,
        }

    def _apply(
        self, project: dict[str, Any], name: str, args: dict[str, Any]
    ) -> tuple[Any, bool]:
        if name == "title_templates.list":
            from title_templates import list_title_templates
            return {"schema_version": 1, "templates": list_title_templates()}, False

        if name == "project.inspect":
            # This reports the candidate document, including earlier calls in
            # the same batch, without exposing server filesystem paths.
            return self._inspect_document(project), False

        if name == "transcript.search":
            transcript = next(
                (item for item in project.get("transcripts", [])
                 if item["id"] == args["transcript_id"]),
                None,
            )
            if transcript is None:
                raise ProjectToolExecutionError("The selected transcript does not exist.")
            case_sensitive = bool(args.get("case_sensitive", False))
            query_terms = _transcript_terms(args["query"], case_sensitive=case_sensitive)
            if not query_terms:
                raise ProjectToolExecutionError("Enter a search term containing at least one letter or number.")
            if len(query_terms) > 10:
                raise ProjectToolExecutionError("Search up to 10 words or phrase terms at a time.")
            indexed_terms: list[tuple[str, int]] = []
            for word_index, word in enumerate(transcript["words"]):
                indexed_terms.extend(
                    (term, word_index)
                    for term in _transcript_terms(word["text"], case_sensitive=case_sensitive)
                )
            matches = []
            final_offset = len(indexed_terms) - len(query_terms)
            for offset in range(max(0, final_offset + 1)):
                actual = [item[0] for item in indexed_terms[offset:offset + len(query_terms)]]
                if actual != query_terms:
                    continue
                first_index = indexed_terms[offset][1]
                last_index = indexed_terms[offset + len(query_terms) - 1][1]
                first_word = transcript["words"][first_index]
                last_word = transcript["words"][last_index]
                start_us = int(first_word["start_us"])
                end_us = int(last_word["end_us"])
                matches.append({
                    "word_start_index": first_index,
                    "word_end_index": last_index,
                    "text": " ".join(
                        item["text"] for item in transcript["words"][first_index:last_index + 1]
                    ),
                    "start_us": start_us,
                    "end_us": end_us,
                    "timeline_locations": _map_source_range_to_timeline(
                        project, transcript["source_media_id"], start_us, end_us
                    ),
                })
            limit = int(args.get("limit", 25))
            return {
                "transcript_id": transcript["id"],
                "source_media_id": transcript["source_media_id"],
                "query": args["query"],
                "match_count": len(matches),
                "matches": matches[:limit],
                "truncated": len(matches) > limit,
            }, False
        if name == "transcript.review_silence":
            transcript = next(
                (item for item in project.get("transcripts", [])
                 if item["id"] == args["transcript_id"]),
                None,
            )
            if transcript is None:
                raise ProjectToolExecutionError("The selected transcript does not exist.")
            analysis = self._analyze_audio_media(
                project, transcript["source_media_id"],
                int(args["analysis_seconds"]), float(args["silence_threshold_db"]),
                int(args["minimum_silence_us"]) / 1_000_000,
            )
            coverage_us = round(float(analysis.get("analysis_coverage_seconds", 0)) * 1_000_000)
            minimum_silence_us = int(args["minimum_silence_us"])
            candidates = []
            if analysis.get("measurement_status") == "measured":
                words = transcript["words"]
                for interval in analysis.get("silence_intervals", []):
                    start_us = round(float(interval["start_seconds"]) * 1_000_000)
                    end_us = round(float(interval["end_seconds"]) * 1_000_000)
                    if start_us < 0 or end_us <= start_us or end_us > coverage_us:
                        continue
                    if end_us - start_us < minimum_silence_us:
                        continue
                    for index in range(len(words) - 1):
                        previous, following = words[index], words[index + 1]
                        if int(previous["end_us"]) > start_us or int(following["start_us"]) < end_us:
                            continue
                        if int(following["start_us"]) <= int(previous["end_us"]):
                            continue
                        plan = _build_source_range_cut_plan(
                            project, transcript["id"], args["clip_id"], start_us, end_us,
                        )
                        candidates.append({
                            "candidate_id": (
                                f"{transcript['id']}:{args['clip_id']}:{start_us}:{end_us}"
                            ),
                            "source_start_us": start_us,
                            "source_end_us": end_us,
                            "measured_duration_us": end_us - start_us,
                            "gap_start_us": int(previous["end_us"]),
                            "gap_end_us": int(following["start_us"]),
                            "adjacent_words": {
                                "before": previous["text"], "after": following["text"],
                            },
                            "timeline_cut_start_us": plan["timeline_cut_start_us"],
                            "timeline_cut_end_us": plan["timeline_cut_end_us"],
                            "can_apply": plan["can_apply"],
                            "blockers": plan["blockers"],
                            "measurement": "ffmpeg_silencedetect",
                            "semantic_assessment": "not_evaluated",
                        })
                        break
            return {
                "transcript_id": transcript["id"],
                "source_media_id": transcript["source_media_id"],
                "clip_id": args["clip_id"],
                "analysis_seconds": int(args["analysis_seconds"]),
                "silence_threshold_db": float(args["silence_threshold_db"]),
                "minimum_silence_us": minimum_silence_us,
                "analysis_coverage_seconds": analysis.get("analysis_coverage_seconds", 0),
                "full_duration_scanned": bool(analysis.get("full_duration_scanned", False)),
                "duration_seconds": analysis.get("duration_seconds"),
                "measurement_status": analysis.get("measurement_status", "unavailable"),
                "candidates": candidates,
                "candidate_count": len(candidates),
                "limitations": list(analysis.get("limitations", [])) + [
                    "Silence is a signal measurement, not a filler-word or unwanted-content verdict.",
                    "Only measured silence wholly between adjacent transcript words is proposed.",
                ],
            }, False

        if name == "transcript.apply_silence_cut":
            transcript = next(
                (item for item in project.get("transcripts", [])
                 if item["id"] == args["transcript_id"]),
                None,
            )
            if transcript is None:
                raise ProjectToolExecutionError("The selected transcript does not exist.")
            source_start = int(args["source_start_us"])
            source_end = int(args["source_end_us"])
            minimum_silence_us = int(args.get("minimum_silence_us", 100_000))
            if source_end - source_start < minimum_silence_us:
                raise ProjectToolExecutionError("The selected silence is shorter than the minimum review duration.")
            analysis = self._analyze_audio_media(
                project, transcript["source_media_id"],
                int(args.get("analysis_seconds", 600)),
                float(args.get("silence_threshold_db", -50)),
                minimum_silence_us / 1_000_000,
            )
            if analysis.get("measurement_status") != "measured":
                raise ProjectToolExecutionError("Fresh audio analysis did not confirm an audio stream.")
            coverage_us = round(float(analysis.get("analysis_coverage_seconds", 0)) * 1_000_000)
            if source_end > coverage_us:
                raise ProjectToolExecutionError("The selected interval is outside the freshly scanned audio coverage.")
            confirmed_silence = any(
                round(float(interval["start_seconds"]) * 1_000_000) <= source_start
                and round(float(interval["end_seconds"]) * 1_000_000) >= source_end
                for interval in analysis.get("silence_intervals", [])
            )
            if not confirmed_silence:
                raise ProjectToolExecutionError("Fresh audio analysis no longer confirms the selected silence interval.")
            plan = _build_source_range_cut_plan(
                project, transcript["id"], args["clip_id"], source_start, source_end,
            )
            if not plan["can_apply"]:
                raise ProjectToolExecutionError(
                    "The silence cut is blocked: " + ", ".join(plan["blockers"])
                )
            return self._apply_source_range_cut(project, plan), True

        if name == "transcript.propose_cut":
            return _build_transcript_cut_plan(project, args), False

        if name == "transcript.apply_cut":
            plan = _build_transcript_cut_plan(project, args)
            if not plan["can_apply"]:
                raise ProjectToolExecutionError("The transcript cut is blocked: " + ", ".join(plan["blockers"]))
            clip_id = plan["clip_id"]
            clip = next(item for track in project["tracks"] for item in track["clips"] if item["id"] == clip_id)
            source_in = int(clip.get("source_in_us", 0))
            rate = float(clip.get("playback_rate", 1.0))
            start_offset = round((plan["source_start_us"] - source_in) / rate)
            end_offset = round((plan["source_end_us"] - source_in) / rate)
            duration_us = int(clip["duration_us"])
            split_clip_ids: list[str] = []
            after_clip_id = None
            if start_offset == 0 and end_offset == duration_us:
                removed_id = clip_id
            elif start_offset == 0:
                split_result, _ = self._apply(project, "timeline.split_clip", {"clip_id": clip_id, "at_us": end_offset})
                split_clip_ids.append(split_result["right_clip_id"])
                after_clip_id = split_result["right_clip_id"]
                removed_id = clip_id
            elif end_offset == duration_us:
                split_result, _ = self._apply(project, "timeline.split_clip", {"clip_id": clip_id, "at_us": start_offset})
                split_clip_ids.append(split_result["right_clip_id"])
                removed_id = split_result["right_clip_id"]
            else:
                end_split, _ = self._apply(project, "timeline.split_clip", {"clip_id": clip_id, "at_us": end_offset})
                split_clip_ids.append(end_split["right_clip_id"])
                after_clip_id = end_split["right_clip_id"]
                start_split, _ = self._apply(project, "timeline.split_clip", {"clip_id": clip_id, "at_us": start_offset})
                split_clip_ids.append(start_split["right_clip_id"])
                removed_id = start_split["right_clip_id"]
            ripple_result, _ = self._apply(project, "timeline.ripple_delete_clip", {"clip_id": removed_id})
            return {
                "applied": True, "plan": plan, "removed_segment_clip_id": removed_id,
                "split_clip_ids": split_clip_ids, "after_clip_id": after_clip_id,
                "ripple_result": ripple_result, "source_transcript_preserved": True,
            }, True
        if name == "media.list":
            media_type = args.get("media_type")
            folder = args.get("folder")
            items = [
                {
                    key: value
                    for key, value in asset.items()
                    if key not in {"storage_key"}
                }
                for asset in project["assets"]
                if (media_type is None or asset["media_type"] == media_type)
                and (folder is None or asset.get("folder", "Unsorted") == folder)
            ]
            return items, False

        if name == "media.organize_asset":
            asset = self._asset(project, args["media_id"])
            folder = args["folder"].strip()
            tags = args.get("tags", asset.get("tags", []))
            if not folder:
                raise ProjectToolExecutionError("Enter a non-empty media folder name.")
            asset["folder"] = folder
            asset["tags"] = list(tags)
            return {
                "media_id": asset["id"],
                "folder": asset["folder"],
                "tags": deepcopy(asset["tags"]),
            }, True

        if name == "quality.inspect_media":
            return self._inspect_media_quality(
                project, args["media_id"], int(args.get("analysis_seconds", 600))
            ), False

        if name == "audio.analyze_media":
            return self._analyze_audio_media(
                project, args["media_id"],
                int(args.get("analysis_seconds", 600)),
                float(args.get("silence_threshold_db", -50)),
            ), False

        if name == "audio.detect_beats":
            return self._detect_audio_beats(
                project, args["media_id"], int(args.get("analysis_seconds", 600))
            ), False


        if name == "audio.suggest_sync":
            return self._suggest_audio_sync(
                project, args["video_clip_id"], args["audio_clip_id"],
                int(args.get("analysis_seconds", 30)),
                int(args.get("max_offset_ms", 5000)),
            ), False

        if name == "audio.apply_sync":
            video_track, video_clip = self._find_clip(project, args["video_clip_id"])
            audio_track, audio_clip = self._find_clip(project, args["audio_clip_id"])
            if video_clip.get("kind") != "video" or video_track.get("type") != "video":
                raise ProjectToolExecutionError("The sync reference must be a video clip.")
            if audio_clip.get("kind") != "audio" or audio_track.get("type") != "audio":
                raise ProjectToolExecutionError("Only an audio clip can receive a sync offset.")
            if video_clip.get("group_id") or audio_clip.get("group_id"):
                raise ProjectToolExecutionError("Sync apply does not support linked clip groups.")
            offset_us = args["offset_us"]
            new_start = int(audio_clip["start_us"]) + offset_us
            if new_start < 0:
                raise ProjectToolExecutionError("The sync offset would move the audio clip before timeline zero.")
            previous_start = int(audio_clip["start_us"])
            audio_clip["start_us"] = new_start
            return {
                "video_clip_id": video_clip["id"],
                "audio_clip_id": audio_clip["id"],
                "previous_start_us": previous_start,
                "new_start_us": new_start,
                "applied_offset_us": offset_us,
                "undoable": True,
            }, True

        if name == "media.create_proxy":
            return self._create_proxy_asset(project, args["media_id"]), True

        if name == "media.extract_audio":
            return self._extract_audio_asset(
                project, args["media_id"], args.get("format", "m4a")
            ), True

        if name == "timeline.create_freeze_frame":
            return self._create_freeze_frame(project, args), True

        if name == "media.detect_scenes":
            if self._asset_root is None:
                raise ProjectToolExecutionError(
                    "Scene detection requires a configured asset directory."
                )
            asset = self._asset(project, args["media_id"])
            if asset.get("media_type") != "video":
                raise ProjectToolExecutionError("media.detect_scenes requires a video asset.")
            storage_key = asset.get("storage_key")
            if not isinstance(storage_key, str) or not storage_key.strip():
                raise ProjectToolExecutionError("The selected video has no local storage reference.")
            root = self._asset_root.resolve()
            media_path = (root / storage_key).resolve()
            try:
                media_path.relative_to(root)
            except ValueError as exc:
                raise ProjectToolExecutionError(
                    "The media storage reference escapes the asset directory."
                ) from exc
            if not media_path.is_file():
                raise ProjectToolExecutionError("The selected video file is not available to the renderer.")
            duration = float(asset.get("duration_us") or 0) / 1_000_000
            if duration <= 0:
                probe = subprocess.run(
                    ["ffprobe", "-v", "error", "-show_entries", "format=duration",
                     "-of", "default=noprint_wrappers=1:nokey=1", str(media_path)],
                    check=True, capture_output=True, text=True, timeout=60,
                )
                try:
                    duration = float(probe.stdout.strip())
                except (TypeError, ValueError) as exc:
                    raise ProjectToolExecutionError("FFprobe could not determine video duration.") from exc
            if duration <= 0:
                raise ProjectToolExecutionError("The video duration must be positive.")
            scan_seconds = min(duration, float(args.get("analysis_seconds", 600)))
            threshold = float(args.get("threshold", 0.35))
            filter_expression = f"select='gt(scene,{threshold:.3f})',showinfo"
            detected = subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "info", "-i", str(media_path),
                 "-t", f"{scan_seconds:.3f}", "-vf", filter_expression, "-an",
                 "-f", "null", "-"],
                check=True, capture_output=True, text=True, timeout=240,
            )
            timestamps = sorted({
                round(float(value), 3)
                for value in re.findall(r"pts_time:([0-9]+(?:\.[0-9]+)?)", detected.stderr or "")
                if 0 <= float(value) <= scan_seconds
            })
            return {
                "media_id": args["media_id"],
                "threshold": threshold,
                "analysis_coverage_seconds": round(scan_seconds, 3),
                "full_duration_scanned": scan_seconds >= duration,
                "candidate_scene_changes": [
                    {"time_seconds": value, "confidence": "heuristic"}
                    for value in timestamps[:200]
                ],
                "candidate_count": min(len(timestamps), 200),
                "semantic_scene_labels": "not_evaluated",
                "limitations": [
                    "FFmpeg scene scores identify visual-change candidates, not confirmed story or shot boundaries.",
                    "A scan shorter than the source duration is partial.",
                    "No objects, actions or narrative meaning were classified.",
                ],
            }, False

        if name == "project.set_profile":
            project["video_profile"] = {
                "width": args["width"],
                "height": args["height"],
                "frame_rate": {
                    "numerator": args["fps_numerator"],
                    "denominator": args["fps_denominator"],
                },
            }
            return {"updated": "video_profile"}, True

        if name == "timeline.add_track":
            order = args.get(
                "order",
                max((int(track["order"]) for track in project["tracks"]), default=-1) + 1,
            )
            if any(track["order"] == order for track in project["tracks"]):
                raise ProjectToolExecutionError(
                    f"Track order {order} is already in use."
                )
            track = {
                "id": _new_id("track"),
                "type": args["track_type"],
                "name": args["name"],
                "order": order,
                "enabled": True,
                "locked": False,
                "muted": False,
                "solo": False,
                "visible": True,
                "clips": [],
            }
            if "language" in args:
                if args["track_type"] != "text":
                    raise ProjectToolExecutionError("Language tags can only be assigned to text tracks.")
                track["language"] = args["language"]
            project["tracks"].append(track)
            return {"track_id": track["id"], "order": order, "language": track.get("language")}, True

        if name == "timeline.remove_track":
            track = self._find_track(project, args["track_id"])
            if track.get("locked", False):
                raise ProjectToolExecutionError("The selected track is locked.")
            clip_ids = {clip["id"] for clip in track["clips"]}
            project["tracks"].remove(track)
            _prune_clip_groups(project, clip_ids)
            project["transitions"] = [
                item for item in project.get("transitions", [])
                if item["from_clip_id"] not in clip_ids
                and item["to_clip_id"] not in clip_ids
            ]
            return {"removed_track_id": args["track_id"], "removed_clips": len(clip_ids)}, True

        if name == "timeline.replace_clip_media":
            track, clip = self._find_clip(project, args["clip_id"])
            if track.get("locked", False):
                raise ProjectToolExecutionError("The selected track is locked.")
            asset = self._asset(project, args["media_id"])
            if asset.get("media_type") != clip["kind"]:
                raise ProjectToolExecutionError(
                    f"Replace requires a {clip['kind']} asset; selected asset is {asset.get('media_type')!r}."
                )
            if any(item["property"] == "playback_rate" for item in clip.get("keyframes", [])):
                raise ProjectToolExecutionError(
                    "Replacing a clip with an animated speed curve is not supported yet."
                )
            rate = float(clip.get("playback_rate", 1.0))
            if clip["kind"] == "image" and rate != 1.0:
                raise ProjectToolExecutionError("Still-image clips must use normal speed.")
            old_source_in = int(clip.get("source_in_us", 0))
            if "source_out_us" in clip:
                required_source_duration = int(clip["source_out_us"]) - old_source_in
            else:
                required_source_duration = round(int(clip["duration_us"]) * rate)
            if required_source_duration < 1:
                raise ProjectToolExecutionError("The selected clip has an invalid source range.")
            known_duration = asset.get("duration_us")
            if (
                clip["kind"] != "image"
                and known_duration is not None
                and required_source_duration > int(known_duration)
            ):
                raise ProjectToolExecutionError(
                    "The replacement asset is too short for the selected clip's current duration and speed."
                )
            clip["media_id"] = asset["id"]
            clip["source_in_us"] = 0
            if clip["kind"] == "image":
                clip.pop("source_out_us", None)
            else:
                clip["source_out_us"] = required_source_duration
            return {
                "clip_id": clip["id"],
                "track_id": track["id"],
                "media_id": asset["id"],
                "file_name": asset.get("file_name"),
                "preserved_start_us": clip["start_us"],
                "preserved_duration_us": clip["duration_us"],
                "preserved_playback_rate": rate,
            }, True

        if name == "timeline.ripple_overwrite_clip":
            track, clip = self._find_clip(project, args["clip_id"])
            if track.get("locked", False):
                raise ProjectToolExecutionError("The selected track is locked.")
            asset = self._asset(project, args["media_id"])
            if asset.get("media_type") != clip["kind"]:
                raise ProjectToolExecutionError(
                    f"Ripple overwrite requires a {clip['kind']} asset; selected asset is {asset.get('media_type')!r}."
                )
            if any(item["property"] == "playback_rate" for item in clip.get("keyframes", [])):
                raise ProjectToolExecutionError("Ripple overwrite does not support animated speed curves.")
            old_start = int(clip["start_us"])
            old_duration = int(clip["duration_us"])
            old_end = old_start + old_duration
            rate = float(clip.get("playback_rate", 1.0))
            new_duration = int(args.get("duration_us") or asset.get("duration_us") or old_duration)
            if new_duration < 1 or old_start + new_duration > 2**53 - 1:
                raise ProjectToolExecutionError("The replacement duration is outside safe timeline limits.")
            required_source = round(new_duration * rate)
            known_duration = asset.get("duration_us")
            if clip["kind"] != "image" and known_duration is not None and required_source > int(known_duration):
                raise ProjectToolExecutionError("The replacement media is too short for the selected duration and speed.")
            for other in track["clips"]:
                if other["id"] == clip["id"]:
                    continue
                other_start = int(other["start_us"])
                other_end = other_start + int(other["duration_us"])
                if other_start < old_end and other_end > old_start:
                    raise ProjectToolExecutionError("Ripple overwrite requires non-overlapping clips on the target track.")
            delta = new_duration - old_duration
            for other in track["clips"]:
                if other["id"] != clip["id"] and int(other["start_us"]) >= old_end:
                    next_start = int(other["start_us"]) + delta
                    if next_start < old_start + new_duration or next_start < 0 or next_start > 2**53 - 1:
                        raise ProjectToolExecutionError("Ripple overwrite would cause a clip overlap or unsafe time.")
            clip["media_id"] = asset["id"]
            clip["duration_us"] = new_duration
            clip["source_in_us"] = 0
            if clip["kind"] == "image":
                clip.pop("source_out_us", None)
            else:
                clip["source_out_us"] = required_source
            shifted_ids = []
            for other in track["clips"]:
                if other["id"] != clip["id"] and int(other["start_us"]) >= old_end:
                    other["start_us"] = int(other["start_us"]) + delta
                    shifted_ids.append(other["id"])
            return {
                "clip_id": clip["id"], "media_id": asset["id"],
                "old_duration_us": old_duration, "new_duration_us": new_duration,
                "shifted_clip_ids": shifted_ids,
            }, True

        if name == "timeline.ripple_insert_clip":
            track = self._find_track(project, args["track_id"])
            kind = args["kind"]
            if track.get("locked", False):
                raise ProjectToolExecutionError("The selected track is locked.")
            self._ensure_track_compatibility(track, kind)
            asset = self._asset(project, args["media_id"])
            expected_type = {"video": "video", "image": "image", "audio": "audio"}[kind]
            if asset.get("media_type") != expected_type:
                raise ProjectToolExecutionError(
                    f"Asset type {asset.get('media_type')!r} cannot be inserted as {kind}."
                )
            rate = float(args.get("playback_rate", 1.0))
            if kind == "image" and rate != 1.0:
                raise ProjectToolExecutionError("Still images use normal playback speed.")
            insert_at = int(args["start_us"])
            duration = int(args["duration_us"])
            if duration < 1 or insert_at + duration > 2**53 - 1:
                raise ProjectToolExecutionError("Inserted clip duration is outside safe timeline limits.")
            requested_ids = args.get("ripple_track_ids") or [track["id"]]
            if len(requested_ids) != len(set(requested_ids)):
                raise ProjectToolExecutionError("Ripple track IDs must be unique.")
            if track["id"] not in requested_ids:
                raise ProjectToolExecutionError("The insertion track must be included in ripple_track_ids.")
            ripple_tracks = [self._find_track(project, track_id) for track_id in requested_ids]
            for affected in ripple_tracks:
                if affected.get("locked", False):
                    raise ProjectToolExecutionError(f"Ripple insertion cannot shift locked track {affected['id']!r}.")
                for existing in affected["clips"]:
                    existing_start = int(existing["start_us"])
                    existing_end = existing_start + int(existing["duration_us"])
                    if existing_start < insert_at < existing_end:
                        raise ProjectToolExecutionError(
                            f"Ripple insert cannot split through an existing clip {existing['id']!r} on track {affected['id']!r}; split it first."
                        )
            affected_clip_ids = {
                clip["id"] for affected in ripple_tracks for clip in affected["clips"]
            }
            clip_by_id = {
                clip["id"]: clip for affected in ripple_tracks for clip in affected["clips"]
            }
            for transition in project.get("transitions", []):
                from_id, to_id = transition["from_clip_id"], transition["to_clip_id"]
                if from_id not in affected_clip_ids or to_id not in affected_clip_ids:
                    continue
                from_start = int(clip_by_id[from_id]["start_us"])
                to_start = int(clip_by_id[to_id]["start_us"])
                if (from_start < insert_at <= to_start) or (to_start < insert_at <= from_start):
                    raise ProjectToolExecutionError("Ripple insert cannot split through an existing transition.")
            shifted_ids = []
            for affected in ripple_tracks:
                for existing in affected["clips"]:
                    if int(existing["start_us"]) >= insert_at:
                        existing["start_us"] = int(existing["start_us"]) + duration
                        shifted_ids.append(existing["id"])
            clip = {
                "id": _new_id("clip"), "kind": kind, "media_id": args["media_id"],
                "start_us": insert_at, "duration_us": duration,
                "source_in_us": int(args.get("source_in_us", 0)),
                "playback_rate": rate, "effects": [], "keyframes": [],
            }
            if kind != "image" and "source_out_us" in args:
                clip["source_out_us"] = int(args["source_out_us"])
            track["clips"].append(clip)
            return {
                "clip_id": clip["id"], "track_id": track["id"],
                "ripple_track_ids": [item["id"] for item in ripple_tracks],
                "inserted_start_us": insert_at, "inserted_duration_us": duration,
                "shifted_clip_ids": sorted(shifted_ids),
            }, True

        if name == "timeline.add_clip":
            track = self._find_track(project, args["track_id"])
            if track.get("locked", False):
                raise ProjectToolExecutionError("The selected track is locked.")
            kind = args["kind"]
            self._ensure_track_compatibility(track, kind)
            asset = self._asset(project, args["media_id"])
            expected_media_type = {"video": "video", "image": "image", "audio": "audio"}[kind]
            if asset["media_type"] != expected_media_type:
                raise ProjectToolExecutionError(
                    f"Asset type {asset['media_type']!r} cannot be used as {kind}."
                )
            rate = float(args.get("playback_rate", 1.0))
            if kind == "image" and rate != 1.0:
                raise ProjectToolExecutionError("Still images use normal playback speed.")
            clip = {
                "id": _new_id("clip"),
                "kind": kind,
                "media_id": args["media_id"],
                "start_us": args["start_us"],
                "duration_us": args["duration_us"],
                "source_in_us": args.get("source_in_us", 0),
                "playback_rate": rate,
                "effects": [],
                "keyframes": [],
            }
            if "source_out_us" in args:
                clip["source_out_us"] = args["source_out_us"]
            track["clips"].append(clip)
            return {"clip_id": clip["id"], "track_id": track["id"]}, True

        if name == "graphics.update_clip":
            track, clip = self._find_clip(project, args["clip_id"])
            if track.get("locked", False) or track["type"] != "overlay":
                raise ProjectToolExecutionError("Native graphics can only be updated on an unlocked overlay track.")
            if clip.get("kind") != "graphic":
                raise ProjectToolExecutionError("graphics.update_clip requires a native graphic clip.")
            from graphics import GraphicValidationError, validate_graphic
            try:
                clip["graphic"] = validate_graphic(args["graphic"])
            except GraphicValidationError as exc:
                raise ProjectToolExecutionError(str(exc)) from exc
            if "duration_us" in args:
                clip["duration_us"] = int(args["duration_us"])
            return {
                "clip_id": clip["id"],
                "graphic": deepcopy(clip["graphic"]),
                "duration_us": clip["duration_us"],
            }, True

        if name == "graphics.add_clip":
            track = self._find_track(project, args["track_id"])
            if track.get("locked", False) or track["type"] != "overlay":
                raise ProjectToolExecutionError(
                    "Native graphics must be placed on an unlocked overlay track."
                )
            from graphics import GraphicValidationError, validate_graphic
            try:
                graphic = validate_graphic(args["graphic"])
            except GraphicValidationError as exc:
                raise ProjectToolExecutionError(str(exc)) from exc
            clip = {
                "id": _new_id("graphic"),
                "kind": "graphic",
                "start_us": int(args["start_us"]),
                "duration_us": int(args["duration_us"]),
                "graphic": graphic,
                "effects": [],
                "keyframes": [],
            }
            track["clips"].append(clip)
            return {"clip_id": clip["id"], "track_id": track["id"], "graphic": deepcopy(graphic)}, True

        if name == "timeline.add_text_clip":
            track = self._find_track(project, args["track_id"])
            if track.get("locked", False) or track["type"] != "text":
                raise ProjectToolExecutionError(
                    "A text clip must be placed on an unlocked text track."
                )
            text = {
                "content": args["content"],
                "size": 48,
                "weight": 700,
                "fgcolour": "#FFFFFF",
                "outline": 0,
                "halign": "center",
                "valign": "middle",
                "x_percent": 5,
                "y_percent": 68,
                "width_percent": 90,
                "height_percent": 25,
            }
            keyframes = []
            template_id = args.get("template_id")
            if template_id is not None:
                try:
                    from title_templates import resolve_title_template
                    template_style, keyframes = resolve_title_template(
                        template_id, args["duration_us"]
                    )
                except (TypeError, ValueError) as exc:
                    raise ProjectToolExecutionError(str(exc)) from exc
                text.update(template_style)
            text.update(args.get("text_style", {}))
            clip = {
                "id": _new_id("text"),
                "kind": "text",
                "start_us": args["start_us"],
                "duration_us": args["duration_us"],
                "text": text,
                "effects": [],
                "keyframes": keyframes,
            }
            track["clips"].append(clip)
            return {"clip_id": clip["id"], "track_id": track["id"], "template_id": template_id}, True

        if name == "transcript.update_words":
            transcript = next(
                (item for item in project.get("transcripts", [])
                 if item["id"] == args["transcript_id"]),
                None,
            )
            if transcript is None:
                raise ProjectToolExecutionError("The selected transcript does not exist.")
            first = int(args["word_start_index"])
            last = int(args["word_end_index"])
            words = transcript["words"]
            if first < 0 or last < first or last >= len(words):
                raise ProjectToolExecutionError("Select a valid inclusive transcript word range.")
            replacements = str(args["text"]).split()
            selected_count = last - first + 1
            if len(replacements) != selected_count:
                raise ProjectToolExecutionError("Correction text must contain exactly one word for each selected transcript word.")
            if any(
                not replacement or len(replacement) > 100 or not _transcript_terms(replacement)
                for replacement in replacements
            ):
                raise ProjectToolExecutionError("Each corrected word must contain a letter or number and be no longer than 100 characters.")
            previous_text = [word["text"] for word in words[first:last + 1]]
            for word, replacement in zip(words[first:last + 1], replacements):
                word["text"] = replacement
            return {
                "transcript_id": transcript["id"],
                "word_start_index": first,
                "word_end_index": last,
                "previous_text": previous_text,
                "text": replacements,
                "word_count": selected_count,
                "timing_preserved": True,
                "metadata_preserved": True,
            }, True

        if name == "transcript.import_words":
            asset = self._asset(project, args["media_id"])
            if asset.get("media_type") not in {"video", "audio"}:
                raise ProjectToolExecutionError("Timed transcripts require a video or audio source asset.")
            transcripts = project.setdefault("transcripts", [])
            if len(transcripts) >= 100:
                raise ProjectToolExecutionError("This project has reached its 100-transcript limit.")
            transcript_name = (args.get("name") or asset.get("file_name") or "Transcript").strip()
            transcript = {
                "id": _new_id("transcript"),
                "name": transcript_name[:120],
                "source_media_id": asset["id"],
                "language": args.get("language", "und"),
                "words": deepcopy(args["words"]),
            }
            transcripts.append(transcript)
            return {
                "transcript_id": transcript["id"],
                "source_media_id": asset["id"],
                "language": transcript["language"],
                "word_count": len(transcript["words"]),
                "transcription_performed": False,
            }, True
        if name == "captions.add_word_timed":
            track = self._find_track(project, args["track_id"])
            if track.get("locked", False) or track["type"] != "text":
                raise ProjectToolExecutionError(
                    "Word-timed captions require an unlocked text track."
                )
            words = args["words"]
            previous_end = -1
            for index, word in enumerate(words):
                start_us = word["start_us"]
                end_us = word["end_us"]
                if end_us <= start_us:
                    raise ProjectToolExecutionError(
                        f"Caption word {index} must end after it starts."
                    )
                if start_us < previous_end:
                    raise ProjectToolExecutionError(
                        "Word timestamps must be chronological and must not overlap."
                    )
                previous_end = end_us
            style = {
                "size": 48,
                "weight": 700,
                "fgcolour": "#FFFFFF",
                "outline": 0,
                "halign": "center",
                "valign": "middle",
                "x_percent": 5,
                "y_percent": 68,
                "width_percent": 90,
                "height_percent": 25,
            }
            style.update(args.get("text_style", {}))
            mode = args.get("mode", "sequential")
            if mode == "karaoke":
                for index, word in enumerate(words):
                    token = str(word["text"])
                    if not token.strip() or any(character.isspace() for character in token):
                        raise ProjectToolExecutionError(
                            f"Karaoke word {index} must be one non-empty word."
                        )
                    if word["end_us"] - word["start_us"] < 10_000:
                        raise ProjectToolExecutionError(
                            f"Karaoke word {index} must have at least 10 milliseconds of timing."
                        )
                first_start = int(words[0]["start_us"])
                last_end = int(words[-1]["end_us"])
                style.setdefault("highlight_colour", "#FFD700")
                clip = {
                    "id": _new_id("caption"),
                    "kind": "text",
                    "start_us": first_start,
                    "duration_us": last_end - first_start,
                    "text": {"content": " ".join(word["text"] for word in words), **deepcopy(style)},
                    "word_timings": [
                        {
                            "text": word["text"],
                            "start_us": int(word["start_us"]) - first_start,
                            "end_us": int(word["end_us"]) - first_start,
                        }
                        for word in words
                    ],
                    "effects": [],
                    "keyframes": [],
                }
                track["clips"].append(clip)
                return {
                    "track_id": track["id"],
                    "mode": "karaoke",
                    "word_clip_count": 1,
                    "word_count": len(words),
                    "caption_clips": [{
                        "clip_id": clip["id"],
                        "text": clip["text"]["content"],
                        "start_us": first_start,
                        "end_us": last_end,
                    }],
                    "transcription_performed": False,
                }, True
            created = []
            for word in words:
                clip = {
                    "id": _new_id("caption"),
                    "kind": "text",
                    "start_us": word["start_us"],
                    "duration_us": word["end_us"] - word["start_us"],
                    "text": {"content": word["text"], **deepcopy(style)},
                    "effects": [],
                    "keyframes": [],
                }
                track["clips"].append(clip)
                created.append({
                    "clip_id": clip["id"],
                    "text": word["text"],
                    "start_us": word["start_us"],
                    "end_us": word["end_us"],
                })
            return {
                "track_id": track["id"],
                "word_clip_count": len(created),
                "caption_clips": created,
                "transcription_performed": False,
            }, True

        if name == "captions.import_subtitles":
            track = self._find_track(project, args["track_id"])
            if track.get("locked", False) or track["type"] != "text":
                raise ProjectToolExecutionError("Subtitle import requires an unlocked text track.")
            cues = args["cues"]
            previous_end = -1
            total_text = 0
            for index, cue in enumerate(cues):
                start_us, end_us = int(cue["start_us"]), int(cue["end_us"])
                text_value = str(cue["text"]).strip()
                if not text_value or end_us <= start_us:
                    raise ProjectToolExecutionError(f"Subtitle cue {index} has invalid text or timing.")
                if start_us < previous_end:
                    raise ProjectToolExecutionError("Subtitle cues must be chronological and must not overlap.")
                previous_end = end_us
                total_text += len(text_value)
            if total_text > 100000:
                raise ProjectToolExecutionError("Imported subtitle text exceeds the 100,000-character project limit.")
            style = {
                "size": 42, "weight": 700, "fgcolour": "#FFFFFF", "outline": 1,
                "halign": "center", "valign": "middle",
                "x_percent": 5, "y_percent": 70, "width_percent": 90, "height_percent": 22,
            }
            style.update(deepcopy(args.get("text_style", {})))
            created = []
            for cue in cues:
                caption_text = str(cue["text"]).strip()
                caption = {
                    "id": _new_id("caption"), "kind": "text",
                    "start_us": int(cue["start_us"]),
                    "duration_us": int(cue["end_us"]) - int(cue["start_us"]),
                    "text": {"content": caption_text, **deepcopy(style)},
                    "effects": [], "keyframes": [],
                }
                track["clips"].append(caption)
                created.append(caption["id"])
            return {
                "track_id": track["id"], "cue_count": len(created),
                "created_clip_ids": created, "transcription_performed": False,
            }, True

        if name == "text.update_clip":
            _, clip = self._find_clip(project, args["clip_id"])
            if clip["kind"] != "text":
                raise ProjectToolExecutionError("text.update_clip requires a text/title clip.")
            text_spec = clip.get("text")
            if not isinstance(text_spec, dict):
                raise ProjectToolExecutionError("The selected text clip has no valid text specification.")
            if "content" in args:
                new_content = args["content"]
                if clip.get("word_timings"):
                    updated_words = str(new_content).split()
                    if len(updated_words) != len(clip["word_timings"]):
                        raise ProjectToolExecutionError(
                            "Editing karaoke text must keep the same number of words so supplied timings remain valid."
                        )
                    new_content = " ".join(updated_words)
                    for timing, word_text in zip(clip["word_timings"], updated_words):
                        timing["text"] = word_text
                text_spec["content"] = new_content
            if "text_style" in args:
                text_spec.update(deepcopy(args["text_style"]))
            return {"clip_id": clip["id"], "text": deepcopy(text_spec)}, True

        if name == "timeline.move_clip":
            source_track, clip = self._find_clip(project, args["clip_id"])
            target_track = self._find_track(project, args.get("track_id", source_track["id"]))
            if target_track.get("locked", False):
                raise ProjectToolExecutionError("The destination track is locked.")
            self._ensure_track_compatibility(target_track, clip["kind"])
            new_start = int(args["start_us"])
            delta = new_start - int(clip["start_us"])
            group = next((item for item in project.get("clip_groups", [])
                          if item.get("id") == clip.get("group_id")), None)
            member_ids = set(group["clip_ids"]) if group else {clip["id"]}
            members = []
            for member_track in project["tracks"]:
                for member_clip in member_track["clips"]:
                    if member_clip["id"] not in member_ids:
                        continue
                    if member_track.get("locked", False):
                        raise ProjectToolExecutionError("A linked clip is on a locked track.")
                    destination = target_track if member_clip["id"] == clip["id"] else member_track
                    if destination["id"] == target_track["id"]:
                        self._ensure_track_compatibility(destination, member_clip["kind"])
                    proposed = new_start if member_clip["id"] == clip["id"] else int(member_clip["start_us"]) + delta
                    proposed_end = proposed + int(member_clip["duration_us"])
                    for other in destination["clips"]:
                        if other["id"] in member_ids:
                            continue
                        other_start = int(other["start_us"])
                        other_end = other_start + int(other["duration_us"])
                        if proposed < other_end and proposed_end > other_start:
                            raise ProjectToolExecutionError("Moving this clip or linked group would overlap another clip.")
                    members.append((member_track, destination, member_clip, proposed))
            if len(members) != len(member_ids):
                raise ProjectToolExecutionError("The linked group references a missing clip.")
            # All validation completes before any member is moved.
            for old_track, destination, member_clip, proposed in members:
                if old_track is not destination:
                    old_track["clips"].remove(member_clip)
                    destination["clips"].append(member_clip)
                member_clip["start_us"] = proposed
            return {
                "clip_id": clip["id"], "from_track_id": source_track["id"],
                "to_track_id": target_track["id"], "start_us": clip["start_us"],
                "moved_clip_ids": sorted(member_ids),
            }, True

        if name == "timeline.group_clips":
            member_ids = args["clip_ids"]
            if len(member_ids) != len(set(member_ids)):
                raise ProjectToolExecutionError("A linked group cannot contain duplicate clip IDs.")
            members = []
            for clip_id in member_ids:
                member_track, member_clip = self._find_clip(project, clip_id)
                if member_track.get("locked", False):
                    raise ProjectToolExecutionError("Clips on locked tracks cannot be grouped.")
                if member_clip.get("group_id"):
                    raise ProjectToolExecutionError("A selected clip already belongs to a linked group.")
                members.append(member_clip)
            group_id = _new_id("group")
            group = {
                "id": group_id,
                "name": str(args.get("name") or "Linked group").strip()[:80] or "Linked group",
                "clip_ids": list(member_ids),
            }
            for member in members:
                member["group_id"] = group_id
            project.setdefault("clip_groups", []).append(group)
            return {"group_id": group_id, "clip_ids": list(member_ids), "name": group["name"]}, True

        if name == "timeline.ungroup_clips":
            requested = set(args["clip_ids"])
            groups = project.setdefault("clip_groups", [])
            affected = []
            for group in list(groups):
                removed = requested.intersection(group["clip_ids"])
                if not removed:
                    continue
                affected.extend(sorted(removed))
                group["clip_ids"] = [item for item in group["clip_ids"] if item not in removed]
                for track_item in project["tracks"]:
                    for member in track_item["clips"]:
                        if member["id"] in removed:
                            member.pop("group_id", None)
                if len(group["clip_ids"]) < 2:
                    for track_item in project["tracks"]:
                        for member in track_item["clips"]:
                            if member["id"] in group["clip_ids"]:
                                member.pop("group_id", None)
                    groups.remove(group)
            if not affected:
                raise ProjectToolExecutionError("None of the selected clips belongs to a linked group.")
            return {"ungrouped_clip_ids": affected}, True

        if name == "timeline.add_marker":
            marker = {
                "id": _new_id("marker"),
                "time_us": int(args["time_us"]),
                "label": args["label"].strip(),
                "colour": args.get("colour", "#F5C542"),
            }
            if not marker["label"]:
                raise ProjectToolExecutionError("Enter a marker label.")
            return_value = deepcopy(marker)
            project.setdefault("markers", []).append(marker)
            return return_value, True

        if name == "timeline.move_marker":
            marker = next((item for item in project.get("markers", [])
                           if item["id"] == args["marker_id"]), None)
            if marker is None:
                raise ProjectToolExecutionError("The selected marker does not exist.")
            marker["time_us"] = int(args["time_us"])
            if "label" in args:
                marker["label"] = args["label"].strip()
                if not marker["label"]:
                    raise ProjectToolExecutionError("Enter a marker label.")
            return deepcopy(marker), True

        if name == "timeline.remove_marker":
            markers = project.setdefault("markers", [])
            marker = next((item for item in markers if item["id"] == args["marker_id"]), None)
            if marker is None:
                raise ProjectToolExecutionError("The selected marker does not exist.")
            markers.remove(marker)
            return {"removed_marker_id": args["marker_id"]}, True

        if name == "timeline.duplicate_clip":
            source_track, source_clip = self._find_clip(project, args["clip_id"])
            target_track = self._find_track(
                project, args.get("track_id", source_track["id"])
            )
            if target_track.get("locked", False):
                raise ProjectToolExecutionError("The destination track is locked.")
            self._ensure_track_compatibility(target_track, source_clip["kind"])
            duplicate = deepcopy(source_clip)
            duplicate["id"] = _new_id("clip")
            # A duplicate is independent until the user explicitly links it.
            duplicate.pop("group_id", None)
            duplicate["start_us"] = args["start_us"]
            end_us = int(duplicate["start_us"]) + int(duplicate["duration_us"])
            for existing in target_track["clips"]:
                existing_start = int(existing["start_us"])
                existing_end = existing_start + int(existing["duration_us"])
                if duplicate["start_us"] < existing_end and end_us > existing_start:
                    raise ProjectToolExecutionError(
                        "The duplicate would overlap another clip on the destination track."
                    )
            target_track["clips"].append(duplicate)
            return {
                "source_clip_id": source_clip["id"],
                "new_clip_id": duplicate["id"],
                "track_id": target_track["id"],
                "start_us": duplicate["start_us"],
            }, True

        if name == "timeline.slip_clip":
            track, clip = self._find_clip(project, args["clip_id"])
            if track.get("locked", False):
                raise ProjectToolExecutionError("The selected track is locked.")
            if clip["kind"] not in {"video", "audio"}:
                raise ProjectToolExecutionError("Slip editing is currently available for video/audio clips only.")
            if any(item["property"] == "playback_rate" for item in clip.get("keyframes", [])):
                raise ProjectToolExecutionError(
                    "Slip editing for animated speed curves is not supported yet."
                )
            delta = int(args["delta_us"])
            if delta == 0:
                raise ProjectToolExecutionError("Slip offset must be non-zero.")
            source_in = int(clip.get("source_in_us", 0))
            rate = float(clip.get("playback_rate", 1.0))
            if "source_out_us" in clip:
                source_out = int(clip["source_out_us"])
            else:
                source_out = source_in + round(int(clip["duration_us"]) * rate)
            next_in = source_in + delta
            next_out = source_out + delta
            if next_in < 0:
                raise ProjectToolExecutionError("Slip would move the source in-point before the beginning of the asset.")
            asset = self._asset(project, clip["media_id"])
            known_duration = asset.get("duration_us")
            if known_duration is not None and next_out > int(known_duration):
                raise ProjectToolExecutionError("Slip would move the source out-point beyond the media asset duration.")
            if next_out <= next_in:
                raise ProjectToolExecutionError("Slip would create an empty source range.")
            clip["source_in_us"] = next_in
            clip["source_out_us"] = next_out
            return {
                "clip_id": clip["id"],
                "source_in_us": next_in,
                "source_out_us": next_out,
                "preserved_start_us": clip["start_us"],
                "preserved_duration_us": clip["duration_us"],
            }, True

        if name == "timeline.trim_clip":
            _, clip = self._find_clip(project, args["clip_id"])
            if clip["kind"] == "text":
                raise ProjectToolExecutionError("Text clips do not have source in/out points.")
            if any(item["property"] == "playback_rate" for item in clip.get("keyframes", [])):
                raise ProjectToolExecutionError(
                    "Trim a speed-ramped clip only after the speed curve has been simplified."
                )
            source_in = args["source_in_us"]
            source_out = args["source_out_us"]
            if source_out <= source_in:
                raise ProjectToolExecutionError("Source out must be after source in.")
            rate = float(clip.get("playback_rate", 1.0))
            new_duration = round((source_out - source_in) / rate)
            if new_duration < 1:
                raise ProjectToolExecutionError("The selected source range is too short.")
            if any(item["time_us"] > new_duration for item in clip.get("keyframes", [])):
                raise ProjectToolExecutionError(
                    "The trim would remove existing keyframes; move or remove them first."
                )
            clip["source_in_us"] = source_in
            clip["source_out_us"] = source_out
            clip["duration_us"] = new_duration
            return {
                "clip_id": clip["id"],
                "source_in_us": source_in,
                "source_out_us": source_out,
                "duration_us": new_duration,
            }, True

        if name == "timeline.split_clip":
            track, clip = self._find_clip(project, args["clip_id"])
            if args["at_us"] >= clip["duration_us"]:
                raise ProjectToolExecutionError("Split position must be inside the clip.")
            if clip.get("keyframes"):
                raise ProjectToolExecutionError(
                    "This split handler preserves static clip settings only; "
                    "remove or bake keyframes before splitting."
                )
            offset = args["at_us"]
            left = clip
            right = deepcopy(clip)
            right["id"] = _new_id("clip")
            right["start_us"] = int(clip["start_us"]) + offset
            right["duration_us"] = int(clip["duration_us"]) - offset
            left["duration_us"] = offset
            if clip.get("word_timings"):
                crossing_words = [
                    word for word in clip["word_timings"]
                    if int(word["start_us"]) < offset < int(word["end_us"])
                ]
                if crossing_words:
                    raise ProjectToolExecutionError(
                        "A karaoke caption can only be split between timed words."
                    )
                left_words = [
                    deepcopy(word) for word in clip["word_timings"]
                    if int(word["end_us"]) <= offset
                ]
                right_words = [
                    deepcopy(word) for word in clip["word_timings"]
                    if int(word["start_us"]) >= offset
                ]
                if not left_words or not right_words:
                    raise ProjectToolExecutionError(
                        "A karaoke caption split must leave at least one timed word on each side."
                    )
                left["word_timings"] = left_words
                left["text"]["content"] = " ".join(word["text"] for word in left_words)
                right["word_timings"] = [
                    {
                        **word,
                        "start_us": int(word["start_us"]) - offset,
                        "end_us": int(word["end_us"]) - offset,
                    }
                    for word in right_words
                ]
                right["text"]["content"] = " ".join(word["text"] for word in right_words)
            if clip["kind"] != "text":
                rate = float(clip.get("playback_rate", 1.0))
                source_in = int(clip.get("source_in_us", 0))
                source_split = source_in + round(offset * rate)
                old_source_out = clip.get("source_out_us")
                if old_source_out is None:
                    old_source_out = source_in + round(
                        int(clip["duration_us"]) * rate
                    )
                if source_split >= old_source_out:
                    raise ProjectToolExecutionError(
                        "The split falls outside the selected source range."
                    )
                left["source_out_us"] = source_split
                right["source_in_us"] = source_split
                right["source_out_us"] = old_source_out
            track["clips"].append(right)
            if right.get("group_id"):
                group = next((item for item in project.get("clip_groups", [])
                              if item["id"] == right["group_id"]), None)
                if group is None:
                    raise ProjectToolExecutionError("The split clip references a missing linked group.")
                group["clip_ids"].append(right["id"])
            return {
                "left_clip_id": left["id"],
                "right_clip_id": right["id"],
                "split_at_us": offset,
            }, True

        if name == "timeline.delete_clip":
            track, clip = self._find_clip(project, args["clip_id"])
            track["clips"].remove(clip)
            _prune_clip_groups(project, {clip["id"]})
            project["transitions"] = [
                item for item in project.get("transitions", [])
                if item["from_clip_id"] != clip["id"]
                and item["to_clip_id"] != clip["id"]
            ]
            return {"deleted_clip_id": clip["id"]}, True

        if name == "timeline.ripple_delete_clip":
            track, clip = self._find_clip(project, args["clip_id"])
            deleted_start = int(clip["start_us"])
            deleted_end = deleted_start + int(clip["duration_us"])
            deleted_duration = int(clip["duration_us"])
            # Refuse ambiguous overlaps rather than silently changing other edits.
            for other in track["clips"]:
                if other["id"] == clip["id"]:
                    continue
                other_start = int(other["start_us"])
                other_end = other_start + int(other["duration_us"])
                if other_start < deleted_end and other_end > deleted_start:
                    raise ProjectToolExecutionError(
                        "Ripple delete requires non-overlapping clips on the target track."
                    )
            track["clips"].remove(clip)
            _prune_clip_groups(project, {clip["id"]})
            shifted = []
            for other in track["clips"]:
                if int(other["start_us"]) >= deleted_end:
                    other["start_us"] = int(other["start_us"]) - deleted_duration
                    shifted.append(other["id"])
            project["transitions"] = [
                item for item in project.get("transitions", [])
                if item["from_clip_id"] != clip["id"]
                and item["to_clip_id"] != clip["id"]
            ]
            return {
                "deleted_clip_id": clip["id"],
                "removed_duration_us": deleted_duration,
                "shifted_clip_ids": shifted,
                "track_id": track["id"],
            }, True

        if name == "track.set_state":
            track = self._find_track(project, args["track_id"])
            if "enabled" in args:
                track["enabled"] = args["enabled"]
            if "muted" in args:
                track["muted"] = args["muted"]
            if "solo" in args:
                if track["type"] == "text":
                    raise ProjectToolExecutionError("Text tracks do not support solo mode.")
                track["solo"] = args["solo"]
            if "visible" in args:
                if track["type"] == "audio":
                    raise ProjectToolExecutionError("Audio tracks do not support visual visibility.")
                track["visible"] = args["visible"]
            if "blend_mode" in args:
                if track["type"] not in {"video", "overlay"}:
                    raise ProjectToolExecutionError("Blend modes are only available on visual tracks.")
                track["blend_mode"] = args["blend_mode"]
            if "audio_gain_db" in args or "audio_pan" in args:
                if track["type"] == "text":
                    raise ProjectToolExecutionError("Text tracks do not carry an audio signal.")
                if "audio_gain_db" in args:
                    track["audio_gain_db"] = float(args["audio_gain_db"])
                if "audio_pan" in args:
                    track["audio_pan"] = float(args["audio_pan"])
            if not any(key in args for key in ("enabled", "muted", "solo", "visible", "audio_gain_db", "audio_pan", "blend_mode")):
                raise ProjectToolExecutionError("Specify a track state or audio mix setting.")
            return {
                "track_id": track["id"],
                "enabled": track.get("enabled", True),
                "muted": track.get("muted", False),
                "solo": track.get("solo", False),
                "visible": track.get("visible", True),
                "audio_gain_db": track.get("audio_gain_db", 0),
                "audio_pan": track.get("audio_pan", 0),
                "blend_mode": track.get("blend_mode", "normal"),
            }, True

        if name == "track.rename":
            track = self._find_track(project, args["track_id"])
            track["name"] = args["name"]
            if "language" in args:
                if track["type"] != "text":
                    raise ProjectToolExecutionError("Language tags can only be assigned to text tracks.")
                track["language"] = args["language"]
            result = {"track_id": track["id"], "name": track["name"]}
            if "language" in args:
                result["language"] = track["language"]
            return result, True

        if name == "track.reorder":
            track = self._find_track(project, args["track_id"])
            tracks = sorted(project["tracks"], key=lambda item: int(item["order"]))
            requested_order = min(int(args["order"]), len(tracks) - 1)
            tracks.remove(track)
            tracks.insert(requested_order, track)
            for index, item in enumerate(tracks):
                item["order"] = index
            return {
                "track_id": track["id"],
                "order": track["order"],
                "track_order": [item["id"] for item in tracks],
            }, True

        if name == "track.set_locked":
            track = self._find_track(project, args["track_id"])
            track["locked"] = args["locked"]
            return {"track_id": track["id"], "locked": track["locked"]}, True

        if name == "clip.set_speed":
            selected_track, clip = self._find_clip(project, args["clip_id"])
            if clip["kind"] not in {"video", "audio"}:
                raise ProjectToolExecutionError("Constant playback speed requires a video or audio clip.")
            rate = float(args["playback_rate"])
            preserve_pitch = bool(args.get("preserve_pitch", clip.get("preserve_pitch", True)))
            has_speed_curve = any(item["property"] == "playback_rate" for item in clip.get("keyframes", []))
            if has_speed_curve:
                current_rate = float(clip.get("playback_rate", 1.0))
                if abs(rate - current_rate) > 1e-9:
                    raise ProjectToolExecutionError("Remove the existing speed curve before changing constant speed.")
                targets = [(selected_track, clip)]
                if args.get("sync_linked") and clip.get("group_id"):
                    group = next((item for item in project.get("clip_groups", [])
                                  if item.get("id") == clip["group_id"]), None)
                    if group is None:
                        raise ProjectToolExecutionError("The selected linked group no longer exists.")
                    targets = []
                    for member_id in group["clip_ids"]:
                        member_track, member = self._find_clip(project, member_id)
                        if member["kind"] not in {"video", "audio"}:
                            raise ProjectToolExecutionError("Linked speed sync only supports video/audio clips.")
                        if int(member["start_us"]) != int(clip["start_us"]) or int(member["duration_us"]) != int(clip["duration_us"]):
                            raise ProjectToolExecutionError("Linked audio/video clips must share the same timeline start and duration.")
                        targets.append((member_track, member))
                curve = [deepcopy(frame) for frame in clip.get("keyframes", [])
                         if frame["property"] == "playback_rate"]
                if preserve_pitch and any(float(frame["value"]) < 0.1 for frame in curve):
                    raise ProjectToolExecutionError("MLT pitch compensation is supported from 0.1x speed upward.")
                updated_ids = []
                for _, member in targets:
                    member["playback_rate"] = rate
                    if member["id"] != clip["id"]:
                        forbidden = {
                            "volume_db", "position_x", "position_y", "scale_x",
                            "scale_y", "rotation_deg", "opacity", "crop_x",
                            "crop_y", "crop_width", "crop_height",
                        }
                        if member.get("effects") or any(
                            frame["property"] in forbidden for frame in member.get("keyframes", [])
                        ):
                            raise ProjectToolExecutionError("Linked speed curves cannot be combined with effects or conflicting keyframes.")
                        member["keyframes"] = [
                            frame for frame in member.get("keyframes", [])
                            if frame["property"] != "playback_rate"
                        ] + deepcopy(curve)
                        member["keyframes"].sort(key=lambda frame: (frame["property"], frame["time_us"]))
                        _refresh_speed_source_range(project, member)
                    member["preserve_pitch"] = preserve_pitch
                    updated_ids.append(member["id"])
                return {
                    "clip_id": clip["id"], "clip_ids": sorted(updated_ids),
                    "playback_rate": rate, "preserve_pitch": preserve_pitch,
                    "speed_curve_preserved": True,
                }, True

            targets = [(selected_track, clip)]
            if args.get("sync_linked") and clip.get("group_id"):
                group = next((item for item in project.get("clip_groups", [])
                              if item.get("id") == clip["group_id"]), None)
                if group is None:
                    raise ProjectToolExecutionError("The selected linked group no longer exists.")
                targets = []
                for member_id in group["clip_ids"]:
                    member_track, member = self._find_clip(project, member_id)
                    if member["kind"] not in {"video", "audio"}:
                        raise ProjectToolExecutionError(
                            "Linked speed sync only supports groups containing video/audio clips."
                        )
                    if any(item["property"] == "playback_rate" for item in member.get("keyframes", [])):
                        raise ProjectToolExecutionError("Remove linked speed curves before setting constant speed.")
                    if int(member["start_us"]) != int(clip["start_us"]) or int(member["duration_us"]) != int(clip["duration_us"]):
                        raise ProjectToolExecutionError("Linked audio/video clips must share the same timeline start and duration.")
                    targets.append((member_track, member))

            target_ids = {member["id"] for _, member in targets}
            proposed = []
            for member_track, member in targets:
                source_in = int(member.get("source_in_us", 0))
                current_rate = float(member.get("playback_rate", 1.0))
                source_out = member.get("source_out_us")
                if source_out is None:
                    source_out = source_in + round(int(member["duration_us"]) * current_rate)
                source_out = int(source_out)
                if source_out <= source_in:
                    raise ProjectToolExecutionError("The selected source range must have a positive duration.")
                new_duration, actual_rate = _frame_aligned_speed_duration(
                    project, source_in, source_out, rate
                )
                proposed.append((member_track, member, source_in, source_out, new_duration, actual_rate))

            if len({item[4] for item in proposed}) != 1 or len({round(item[5], 9) for item in proposed}) != 1:
                raise ProjectToolExecutionError("Linked audio/video source ranges must produce the same frame-aligned speed and timeline duration.")
            new_duration = proposed[0][4]
            actual_rate = proposed[0][5]
            for member_track, member, _, _, _, _ in proposed:
                new_end = int(member["start_us"]) + new_duration
                for other in member_track["clips"]:
                    if other["id"] in target_ids:
                        continue
                    other_start = int(other["start_us"])
                    other_end = other_start + int(other["duration_us"])
                    if int(member["start_us"]) < other_end and other_start < new_end:
                        raise ProjectToolExecutionError("The new speed would overlap another clip on the same track.")

            if preserve_pitch and actual_rate < 0.1:
                raise ProjectToolExecutionError("MLT pitch compensation is supported from 0.1x speed upward.")
            for _, member, source_in, source_out, duration, effective_rate in proposed:
                member["playback_rate"] = effective_rate
                member["source_in_us"] = source_in
                member["source_out_us"] = source_out
                member["duration_us"] = duration
                member["preserve_pitch"] = preserve_pitch
            return {
                "clip_id": clip["id"],
                "clip_ids": sorted(target_ids),
                "requested_playback_rate": rate,
                "playback_rate": actual_rate,
                "duration_us": new_duration,
                "preserve_pitch": preserve_pitch,
            }, True

        if name == "clip.set_transform":
            _, clip = self._find_clip(project, args["clip_id"])
            if clip["kind"] not in {"video", "image"}:
                raise ProjectToolExecutionError("Only video/image clips support visual transforms.")
            transform = deepcopy(clip.get("transform") or {
                "position": {"x": 0.0, "y": 0.0},
                "scale": {"x": 1.0, "y": 1.0},
                "rotation_deg": 0.0,
                "opacity": 1.0,
                "anchor_x": 0.5,
                "anchor_y": 0.5,
                "flip_horizontal": False,
                "flip_vertical": False,
            })
            if "position_x" in args:
                transform["position"]["x"] = args["position_x"]
            if "position_y" in args:
                transform["position"]["y"] = args["position_y"]
            if "scale_x" in args:
                transform["scale"]["x"] = args["scale_x"]
            if "scale_y" in args:
                transform["scale"]["y"] = args["scale_y"]
            if "rotation_deg" in args:
                transform["rotation_deg"] = args["rotation_deg"]
            if "opacity" in args:
                transform["opacity"] = args["opacity"]
            if "anchor_x" in args:
                transform["anchor_x"] = args["anchor_x"]
            if "anchor_y" in args:
                transform["anchor_y"] = args["anchor_y"]
            if "flip_horizontal" in args:
                transform["flip_horizontal"] = args["flip_horizontal"]
            if "flip_vertical" in args:
                transform["flip_vertical"] = args["flip_vertical"]
            clip["transform"] = transform
            return {"clip_id": clip["id"], "transform": transform}, True

        if name == "clip.set_framing":
            _, clip = self._find_clip(project, args["clip_id"])
            if clip["kind"] not in {"video", "image"}:
                raise ProjectToolExecutionError("Only video/image clips support framing.")
            mode = args["mode"]
            if mode == "none":
                clip.pop("framing", None)
                return {"clip_id": clip["id"], "mode": "none"}, True
            previous = clip.get("framing") or {}
            framing = {
                "mode": mode,
                "horizontal_alignment": args.get(
                    "horizontal_alignment",
                    previous.get("horizontal_alignment", "center"),
                ),
                "vertical_alignment": args.get(
                    "vertical_alignment",
                    previous.get("vertical_alignment", "middle"),
                ),
            }
            clip["framing"] = framing
            return {"clip_id": clip["id"], "framing": framing}, True

        if name == "clip.set_crop":
            _, clip = self._find_clip(project, args["clip_id"])
            if clip["kind"] not in {"video", "image"}:
                raise ProjectToolExecutionError("Only video/image clips support manual crop.")
            mode = args["mode"]
            if mode == "none":
                removed = clip.pop("crop", None) is not None
                return {"clip_id": clip["id"], "mode": "none", "changed": removed}, removed
            if clip.get("framing"):
                raise ProjectToolExecutionError(
                    "Clear automatic framing before applying a manual crop."
                )
            required = ("x", "y", "width", "height")
            if any(key not in args for key in required):
                raise ProjectToolExecutionError(
                    "A custom crop requires x, y, width and height fractions."
                )
            crop = {key: float(args[key]) for key in required}
            if crop["x"] + crop["width"] > 1.000000001 or crop["y"] + crop["height"] > 1.000000001:
                raise ProjectToolExecutionError("The manual crop rectangle must stay inside the source frame.")
            if crop["width"] <= 0 or crop["height"] <= 0:
                raise ProjectToolExecutionError("The manual crop width and height must be greater than zero.")
            clip["crop"] = crop
            return {"clip_id": clip["id"], "crop": crop}, True

        if name == "animation.set_keyframe":
            track, clip = self._find_clip(project, args["clip_id"])
            prop = args["property"]
            if prop == "volume_db":
                if clip["kind"] != "audio":
                    raise ProjectToolExecutionError("volume_db keyframes require an audio clip.")
                if any(frame["property"] == "playback_rate" for frame in clip.get("keyframes", [])):
                    raise ProjectToolExecutionError("Audio volume automation cannot yet be combined with speed curves.")
            elif prop in {"crop_x", "crop_y", "crop_width", "crop_height"}:
                if clip["kind"] not in {"video", "image"}:
                    raise ProjectToolExecutionError("Animated crop requires a video or image clip.")
                if clip.get("framing"):
                    raise ProjectToolExecutionError("Clear automatic framing before animating the crop.")
                if any(item["property"] == "playback_rate" for item in clip.get("keyframes", [])):
                    raise ProjectToolExecutionError("Animated crop cannot be combined with speed ramps.")
            elif prop == "playback_rate":
                if clip["kind"] not in {"video", "audio"}:
                    raise ProjectToolExecutionError("Playback-speed curves require video or audio clips.")
            else:
                if clip["kind"] == "text":
                    if prop not in {
                        "position_x", "position_y", "scale_x", "scale_y",
                        "rotation_deg", "opacity",
                    }:
                        raise ProjectToolExecutionError(
                            "Text clips support position, scale, rotation and opacity keyframes only."
                        )
                    interpolation = args.get("interpolation", "linear")
                    if prop == "opacity" and interpolation != "linear":
                        raise ProjectToolExecutionError(
                            "Text opacity keyframes currently support linear interpolation only."
                        )
                    if prop != "opacity" and interpolation == "bezier":
                        raise ProjectToolExecutionError(
                            "Bezier interpolation is not supported for text transforms."
                        )
                elif clip["kind"] not in {"video", "image"}:
                    raise ProjectToolExecutionError("Visual keyframes require a video/image clip.")
                if clip["kind"] != "text" and any(
                    item["property"] == "playback_rate" for item in clip.get("keyframes", [])
                ):
                    raise ProjectToolExecutionError(
                        "Animated transforms cannot yet be combined with speed ramps."
                    )

            item = {
                "property": prop,
                "time_us": args["time_us"],
                "value": args["value"],
                "interpolation": args.get("interpolation", "linear"),
            }
            if "bezier" in args:
                item["bezier"] = deepcopy(args["bezier"])
            if item["time_us"] > clip["duration_us"]:
                raise ProjectToolExecutionError("Keyframe time is outside the clip.")

            if prop != "playback_rate":
                keyframes = clip.setdefault("keyframes", [])
                keyframes[:] = [
                    existing for existing in keyframes
                    if not (
                        existing["property"] == prop
                        and existing["time_us"] == item["time_us"]
                    )
                ]
                keyframes.append(item)
                keyframes.sort(key=lambda entry: (entry["property"], entry["time_us"]))
                return {"clip_id": clip["id"], "keyframe": item}, True

            targets = [(track, clip)]
            if args.get("sync_linked") and clip.get("group_id"):
                group = next((entry for entry in project.get("clip_groups", [])
                              if entry.get("id") == clip["group_id"]), None)
                if group is None:
                    raise ProjectToolExecutionError("The selected linked group no longer exists.")
                targets = []
                for member_id in group["clip_ids"]:
                    member_track, member = self._find_clip(project, member_id)
                    if member["kind"] not in {"video", "audio"}:
                        raise ProjectToolExecutionError(
                            "Linked speed sync only supports groups containing video/audio clips."
                        )
                    if int(member["start_us"]) != int(clip["start_us"]) or int(member["duration_us"]) != int(clip["duration_us"]):
                        raise ProjectToolExecutionError("Linked audio/video clips must share the same timeline start and duration.")
                    targets.append((member_track, member))

            updated = []
            sync_linked = bool(args.get("sync_linked") and clip.get("group_id"))
            preserve_pitch = bool(args.get("preserve_pitch", clip.get("preserve_pitch", True)))
            resulting_speed_values = [
                float(frame["value"]) for frame in clip.get("keyframes", [])
                if frame["property"] == "playback_rate" and int(frame["time_us"]) != int(item["time_us"])
            ] + [float(item["value"])]
            if preserve_pitch and any(value < 0.1 for value in resulting_speed_values):
                raise ProjectToolExecutionError("MLT pitch compensation is supported from 0.1x speed upward.")
            for _, member in targets:
                if sync_linked:
                    member["playback_rate"] = float(clip.get("playback_rate", 1.0))
                if member["kind"] not in {"video", "audio"}:
                    raise ProjectToolExecutionError("Playback-speed curves require video/audio clips.")
                if member.get("effects"):
                    raise ProjectToolExecutionError("Speed curves cannot be combined with clip effects.")
                forbidden = {"position_x", "position_y", "scale_x", "scale_y",
                             "rotation_deg", "opacity", "crop_x", "crop_y",
                             "crop_width", "crop_height", "volume_db"}
                if any(frame["property"] in forbidden for frame in member.get("keyframes", [])):
                    raise ProjectToolExecutionError(
                        "Speed curves cannot yet be combined with visual animation or audio volume automation."
                    )
                keyframes = member.setdefault("keyframes", [])
                keyframes[:] = [
                    existing for existing in keyframes
                    if not (
                        existing["property"] == "playback_rate"
                        and existing["time_us"] == item["time_us"]
                    )
                ]
                keyframes.append(deepcopy(item))
                keyframes.sort(key=lambda entry: (entry["property"], entry["time_us"]))
                member["preserve_pitch"] = preserve_pitch
                _refresh_speed_source_range(project, member)
                updated.append(member["id"])
            return {
                "clip_id": clip["id"],
                "clip_ids": sorted(updated),
                "keyframe": item,
            }, True

        if name == "animation.clear_keyframes":
            _, clip = self._find_clip(project, args["clip_id"])
            property_name = args.get("property")
            targets = [clip]
            if property_name == "playback_rate" and args.get("sync_linked") and clip.get("group_id"):
                group = next((entry for entry in project.get("clip_groups", [])
                              if entry.get("id") == clip["group_id"]), None)
                if group is None:
                    raise ProjectToolExecutionError("The selected linked group no longer exists.")
                targets = []
                for member_id in group["clip_ids"]:
                    _, member = self._find_clip(project, member_id)
                    if member["kind"] not in {"video", "audio"}:
                        raise ProjectToolExecutionError("Linked speed sync only supports video/audio clips.")
                    targets.append(member)
            removed = 0
            sync_linked = property_name == "playback_rate" and bool(args.get("sync_linked") and clip.get("group_id"))
            for member in targets:
                if sync_linked:
                    member["playback_rate"] = float(clip.get("playback_rate", 1.0))
                before = member.get("keyframes", [])
                if property_name is None:
                    count = len(before)
                    member["keyframes"] = []
                else:
                    member["keyframes"] = [
                        item for item in before if item["property"] != property_name
                    ]
                    count = len(before) - len(member["keyframes"])
                removed += count
                if property_name == "playback_rate":
                    _refresh_speed_source_range(project, member)
            return {
                "clip_id": clip["id"],
                "clip_ids": sorted(member["id"] for member in targets),
                "property": property_name,
                "removed": removed,
            }, bool(removed)

        if name == "animation.remove_keyframe":
            _, clip = self._find_clip(project, args["clip_id"])
            prop = args["property"]
            at = args["time_us"]
            targets = [clip]
            if prop == "playback_rate" and args.get("sync_linked") and clip.get("group_id"):
                group = next((entry for entry in project.get("clip_groups", [])
                              if entry.get("id") == clip["group_id"]), None)
                if group is None:
                    raise ProjectToolExecutionError("The selected linked group no longer exists.")
                targets = []
                for member_id in group["clip_ids"]:
                    _, member = self._find_clip(project, member_id)
                    if member["kind"] not in {"video", "audio"}:
                        raise ProjectToolExecutionError("Linked speed sync only supports video/audio clips.")
                    targets.append(member)
            matching_counts = []
            for member in targets:
                matches = [
                    item for item in member.get("keyframes", [])
                    if item["property"] == prop and int(item["time_us"]) == at
                ]
                if not matches:
                    raise ProjectToolExecutionError(
                        "No keyframe exists on the selected clip or one of its linked clips."
                    )
                matching_counts.append(len(matches))
            sync_linked = prop == "playback_rate" and bool(args.get("sync_linked") and clip.get("group_id"))
            for member in targets:
                if sync_linked:
                    member["playback_rate"] = float(clip.get("playback_rate", 1.0))
                member["keyframes"] = [
                    item for item in member.get("keyframes", [])
                    if not (item["property"] == prop and int(item["time_us"]) == at)
                ]
                if prop == "playback_rate":
                    _refresh_speed_source_range(project, member)
            return {"clip_id": clip["id"],
                    "clip_ids": sorted(member["id"] for member in targets),
                    "removed": sum(matching_counts),
                    "property": prop, "time_us": at}, True

        if name == "effect.add":
            _, clip = self._find_clip(project, args["clip_id"])
            if any(frame["property"] == "playback_rate" for frame in clip.get("keyframes", [])):
                raise ProjectToolExecutionError("Clip effects cannot yet be combined with speed curves.")
            effect_type = args["effect_type"]
            parameters = deepcopy(args["parameters"])
            visual_effects = {
                "brightness", "contrast", "saturation", "exposure",
                "temperature", "hue", "color_balance", "curves", "vibrance", "hsl_range",
                "lut3d", "film_grain", "vignette", "sharpen", "chroma",
            }
            audio_effects = {"gain", "fade", "voice_highpass", "voice_compressor"}
            if clip["kind"] == "audio":
                if effect_type not in audio_effects:
                    raise ProjectToolExecutionError(
                        "Audio clips support gain and fade effects in this renderer."
                    )
            elif clip["kind"] in {"video", "image"}:
                if effect_type not in visual_effects:
                    raise ProjectToolExecutionError(
                        "Visual clips support the registered correction, colour and chroma-key effects."
                    )
                if any(item["property"] == "playback_rate" for item in clip.get("keyframes", [])):
                    raise ProjectToolExecutionError(
                        "Clip effects cannot yet be combined with animated speed curves."
                    )
            else:
                raise ProjectToolExecutionError("This clip kind does not support effects.")
            if effect_type == "lut3d":
                lut_asset_id = parameters.get("asset_id")
                registered_lut = next(
                    (asset for asset in project.get("assets", [])
                     if asset.get("id") == lut_asset_id and asset.get("media_type") == "lut"),
                    None,
                )
                if registered_lut is None:
                    raise ProjectToolExecutionError("LUT effects must reference a registered project LUT asset.")
            self._validate_effect_parameters(effect_type, parameters, clip["duration_us"])
            effect = {
                "id": _new_id("effect"),
                "type": effect_type,
                "enabled": True,
                "parameters": parameters,
            }
            clip.setdefault("effects", []).append(effect)
            return {"clip_id": clip["id"], "effect": effect}, True

        if name == "effect.remove":
            _, clip = self._find_clip(project, args["clip_id"])
            existing = len(clip.get("effects", []))
            clip["effects"] = [
                item for item in clip.get("effects", [])
                if item["id"] != args["effect_id"]
            ]
            if len(clip["effects"]) == existing:
                raise ProjectToolExecutionError("The selected effect ID does not exist on this clip.")
            return {"clip_id": clip["id"], "removed_effect_id": args["effect_id"]}, True

        if name == "effect.set_enabled":
            _, clip = self._find_clip(project, args["clip_id"])
            effect = next(
                (item for item in clip.get("effects", [])
                 if item["id"] == args["effect_id"]),
                None,
            )
            if effect is None:
                raise ProjectToolExecutionError(
                    "The selected effect ID does not exist on this clip."
                )
            effect["enabled"] = args["enabled"]
            return {
                "clip_id": clip["id"],
                "effect_id": effect["id"],
                "enabled": effect["enabled"],
            }, True

        if name == "timeline.add_transition":
            from_track, from_clip = self._find_clip(project, args["from_clip_id"])
            to_track, to_clip = self._find_clip(project, args["to_clip_id"])
            if from_track["id"] != to_track["id"] or from_track["type"] not in {"video", "overlay"}:
                raise ProjectToolExecutionError("Transitions require clips on the same visual track.")
            ordered = sorted(from_track["clips"], key=lambda item: (item["start_us"], item["id"]))
            positions = {item["id"]: index for index, item in enumerate(ordered)}
            if positions[to_clip["id"]] != positions[from_clip["id"]] + 1:
                raise ProjectToolExecutionError("A transition must connect adjacent clips.")
            overlap = (
                int(from_clip["start_us"]) + int(from_clip["duration_us"])
                - int(to_clip["start_us"])
            )
            if overlap != args["duration_us"]:
                raise ProjectToolExecutionError(
                    "Transition duration must exactly match the clips' timeline overlap."
                )
            used = {
                clip_id
                for transition in project.get("transitions", [])
                for clip_id in (transition["from_clip_id"], transition["to_clip_id"])
            }
            if from_clip["id"] in used or to_clip["id"] in used:
                raise ProjectToolExecutionError("A clip can belong to only one transition in this engine.")
            parameters = deepcopy(args.get("parameters", {}))
            if args["transition_type"] == "wipe":
                direction = parameters.get("direction", "left_to_right")
                softness = parameters.get("softness", 0.08)
                if direction not in {"left_to_right", "right_to_left"}:
                    raise ProjectToolExecutionError("Wipe direction is not supported.")
                if isinstance(softness, bool) or not isinstance(softness, (int, float)) or not 0 <= softness <= 1:
                    raise ProjectToolExecutionError("Wipe softness must be between 0 and 1.")
                parameters = {"direction": direction, "softness": float(softness)}
            elif parameters:
                raise ProjectToolExecutionError("Dissolve transitions do not accept parameters.")
            transition = {
                "id": _new_id("transition"),
                "type": args["transition_type"],
                "from_clip_id": from_clip["id"],
                "to_clip_id": to_clip["id"],
                "duration_us": args["duration_us"],
                "parameters": parameters,
            }
            project.setdefault("transitions", []).append(transition)
            return {"transition": transition}, True

        if name == "timeline.update_transition":
            transition = next(
                (item for item in project.get("transitions", [])
                 if item.get("id") == args["transition_id"]),
                None,
            )
            if transition is None:
                raise ProjectToolExecutionError("The selected transition ID does not exist.")
            transition_type = args["transition_type"]
            parameters = deepcopy(args.get("parameters", {}))
            if transition_type == "wipe":
                direction = parameters.get("direction", "left_to_right")
                softness = parameters.get("softness", 0.08)
                if direction not in {"left_to_right", "right_to_left"}:
                    raise ProjectToolExecutionError("Wipe direction is not supported.")
                if isinstance(softness, bool) or not isinstance(softness, (int, float)) or not math.isfinite(float(softness)) or not 0 <= float(softness) <= 1:
                    raise ProjectToolExecutionError("Wipe softness must be between 0 and 1.")
                parameters = {"direction": direction, "softness": float(softness)}
            elif transition_type == "dissolve":
                if parameters:
                    raise ProjectToolExecutionError("Dissolve transitions do not accept parameters.")
                parameters = {}
            else:
                raise ProjectToolExecutionError("Transition type is not supported.")
            transition["type"] = transition_type
            transition["parameters"] = parameters
            return {"transition": deepcopy(transition)}, True

        if name == "timeline.remove_transition":
            transition_id = args["transition_id"]
            transitions = project.setdefault("transitions", [])
            index = next(
                (i for i, item in enumerate(transitions) if item.get("id") == transition_id),
                None,
            )
            if index is None:
                raise ProjectToolExecutionError("The selected transition ID does not exist.")
            transitions.pop(index)
            return {"removed_transition_id": transition_id}, True

        if name == "audio.set_gain":
            _, clip = self._find_clip(project, args["clip_id"])
            if clip["kind"] != "audio":
                raise ProjectToolExecutionError("Audio gain requires an audio clip.")
            self._replace_effect(
                clip, "gain", {"gain_db": args["gain_db"]}
            )
            return {"clip_id": clip["id"], "gain_db": args["gain_db"]}, True

        if name == "audio.set_fade":
            _, clip = self._find_clip(project, args["clip_id"])
            if clip["kind"] != "audio":
                raise ProjectToolExecutionError("Audio fades require an audio clip.")
            parameters = {
                "fade_in_us": args.get("fade_in_us", 0),
                "fade_out_us": args.get("fade_out_us", 0),
            }
            self._validate_effect_parameters("fade", parameters, clip["duration_us"])
            self._replace_effect(clip, "fade", parameters)
            return {"clip_id": clip["id"], **parameters}, True

        if name == "scene3d.create_clip":
            if self._asset_root is None or self._output_dir is None:
                raise ProjectToolExecutionError("3D scene rendering is not configured for this executor.")
            try:
                scene_document = validate_scene3d(json.loads(args["scene_json"]))
            except (json.JSONDecodeError, Scene3DValidationError) as exc:
                raise ProjectToolExecutionError("The 3D scene is invalid: " + str(exc)[:240]) from exc
            track = next((item for item in project["tracks"] if item["id"] == args["track_id"]), None)
            if track is None or track.get("type") not in {"video", "overlay"}:
                raise ProjectToolExecutionError("Choose an existing video or overlay track for the 3D scene.")
            if track.get("locked", False):
                raise ProjectToolExecutionError("Unlock the selected timeline track before adding a 3D scene.")
            if len(project.get("assets", [])) >= 100:
                raise ProjectToolExecutionError("This project has reached the 100-asset limit.")
            current_bytes = sum(int(item.get("size_bytes") or 0) for item in project["assets"])
            if current_bytes >= 200 * 1024 * 1024:
                raise ProjectToolExecutionError("Project media storage is limited to 200 MB total.")
            media_id = _new_id("scene3d")
            filename = media_id + ".mp4"
            output_path = self._asset_root / filename
            if output_path.exists():
                raise ProjectToolExecutionError("Refusing to overwrite an existing 3D scene render.")
            try:
                report = render_scene3d(scene_document, output_path)
                size = output_path.stat().st_size
                if size <= 0 or size > 50 * 1024 * 1024 or current_bytes + size > 200 * 1024 * 1024:
                    raise ProjectToolExecutionError("3D scene output exceeds the 50 MB per-asset or 200 MB project limit.")
            except Exception as exc:
                output_path.unlink(missing_ok=True)
                if isinstance(exc, ProjectToolExecutionError):
                    raise
                raise ProjectToolExecutionError("3D scene rendering failed: " + str(exc)[:240]) from exc
            duration_us = round(scene_document["duration_frames"] * 1_000_000 / scene_document["fps"])
            project["assets"].append({
                "id": media_id, "media_type": "video", "file_name": filename,
                "storage_key": filename, "size_bytes": size, "duration_us": duration_us,
                "generated": True,
            })
            clip = {
                "id": _new_id("clip"), "kind": "video", "media_id": media_id,
                "start_us": args["start_us"], "duration_us": duration_us,
                "source_in_us": 0, "source_out_us": duration_us,
                "playback_rate": 1.0, "effects": [], "keyframes": [],
            }
            track.setdefault("clips", []).append(clip)
            track["clips"].sort(key=lambda item: (int(item["start_us"]), item["id"]))
            return {
                "media_id": media_id, "clip_id": clip["id"], "track_id": track["id"],
                "start_us": clip["start_us"], "duration_us": duration_us,
                "renderer": report["renderer"], "frame_count": report["frame_count"],
                "storage_status": "pending_private_upload",
            }, True

        if name == "render.export":
            if self._asset_root is None or self._output_dir is None:
                raise ProjectToolExecutionError(
                    "Rendering is not configured for this executor instance."
                )
            filename = args["output_filename"]
            if (
                Path(filename).name != filename
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,94}\.mp4", filename)
            ):
                raise ProjectToolExecutionError("Output filename must be a safe MP4 basename.")
            self._output_dir.mkdir(parents=True, exist_ok=True)
            destination = self._output_dir / filename
            if destination.exists():
                raise ProjectToolExecutionError("Refusing to overwrite an existing export.")
            output_settings = {
                key: args[key]
                for key in ("width", "height", "fps_numerator", "fps_denominator", "quality")
                if key in args
            }
            if ("width" in output_settings) != ("height" in output_settings):
                raise ProjectToolExecutionError("Video export width and height must be supplied together.")
            if "width" in output_settings:
                width, height = output_settings["width"], output_settings["height"]
                if (isinstance(width, bool) or isinstance(height, bool) or
                    not isinstance(width, int) or not isinstance(height, int) or
                    width < 144 or height < 144 or width > 1920 or height > 1920 or
                    width % 2 or height % 2):
                    raise ProjectToolExecutionError("Video export dimensions must be even whole numbers from 144 to 1920.")
            if ("fps_numerator" in output_settings) != ("fps_denominator" in output_settings):
                raise ProjectToolExecutionError("Video export frame rate needs both numerator and denominator.")
            if "fps_numerator" in output_settings:
                rate = (output_settings["fps_numerator"], output_settings["fps_denominator"])
                if rate not in {(24, 1), (25, 1), (30, 1), (50, 1), (60, 1), (30000, 1001), (60000, 1001)}:
                    raise ProjectToolExecutionError("Video export frame rate must be 24, 25, 30, 50, 60, 29.97 or 59.94 fps.")
            quality = output_settings.get("quality", "renderer_default")
            if quality not in {"renderer_default", "draft", "standard", "high"}:
                raise ProjectToolExecutionError("Video export quality is unsupported.")
            from mlt_engine.renderer import render_project

            report = render_project(
                project, self._asset_root, destination,
                timeout_seconds=self._render_timeout_seconds,
                output_settings=output_settings or None,
            )
            return {"render": report, "output_path": str(destination)}, False

        raise ProjectToolExecutionError(f"No execution handler exists for tool {name!r}.")

    @staticmethod
    def _inspect_document(project: dict[str, Any]) -> dict[str, Any]:
        duration = max(
            (
                int(clip["start_us"]) + int(clip["duration_us"])
                for track in project["tracks"]
                for clip in track["clips"]
            ),
            default=0,
        )
        return {
            "id": project["id"],
            "name": project["name"],
            "revision": project.get("revision", 1),
            "profile": deepcopy(project["video_profile"]),
            "duration_us": duration,
            "asset_count": len(project["assets"]),
            "track_count": len(project["tracks"]),
            "clip_count": sum(len(track["clips"]) for track in project["tracks"]),
            "tracks": [
                {
                    "id": track["id"],
                    "name": track["name"],
                    "type": track["type"],
                    "order": track["order"],
                    "clips": [
                        {"id": clip["id"], "kind": clip["kind"],
                         "start_us": clip["start_us"], "duration_us": clip["duration_us"]}
                        for clip in track["clips"]
                    ],
                }
                for track in sorted(project["tracks"], key=lambda item: item["order"])
            ],
        }

    @staticmethod
    def _validate_effect_parameters(
        effect_type: str, parameters: dict[str, Any], duration_us: int
    ) -> None:
        if effect_type == "brightness":
            value = parameters.get("level", 1.0)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 15:
                raise ProjectToolExecutionError("Brightness level must be between 0 and 15.")
        elif effect_type == "exposure":
            allowed = {"exposure", "black"}
            if set(parameters) - allowed:
                raise ProjectToolExecutionError("Exposure contains unsupported parameters.")
            for name, default, minimum, maximum in (
                ("exposure", 0.0, -3.0, 3.0), ("black", 0.0, -1.0, 1.0),
            ):
                value = parameters.get(name, default)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not minimum <= float(value) <= maximum:
                    raise ProjectToolExecutionError(f"Exposure {name} must be between {minimum:g} and {maximum:g}.")
        elif effect_type == "temperature":
            allowed = {"temperature", "mix", "preserve_lightness"}
            if set(parameters) - allowed:
                raise ProjectToolExecutionError("Temperature contains unsupported parameters.")
            temperature = parameters.get("temperature", 6500)
            mix = parameters.get("mix", 1.0)
            preserve = parameters.get("preserve_lightness", True)
            if isinstance(temperature, bool) or not isinstance(temperature, (int, float)) or not math.isfinite(float(temperature)) or not 1000 <= float(temperature) <= 40000:
                raise ProjectToolExecutionError("Colour temperature must be between 1000 and 40000 K.")
            if isinstance(mix, bool) or not isinstance(mix, (int, float)) or not math.isfinite(float(mix)) or not 0 <= float(mix) <= 1:
                raise ProjectToolExecutionError("Temperature mix must be between 0 and 1.")
            if not isinstance(preserve, bool):
                raise ProjectToolExecutionError("preserve_lightness must be true or false.")
        elif effect_type == "hue":
            allowed = {"hue_degrees", "saturation", "brightness"}
            if set(parameters) - allowed:
                raise ProjectToolExecutionError("Hue contains unsupported parameters.")
            for name, default, minimum, maximum in (
                ("hue_degrees", 0.0, -180.0, 180.0),
                ("saturation", 1.0, 0.0, 3.0),
                ("brightness", 0.0, -1.0, 1.0),
            ):
                value = parameters.get(name, default)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not minimum <= float(value) <= maximum:
                    raise ProjectToolExecutionError(f"Hue {name} must be between {minimum:g} and {maximum:g}.")
        elif effect_type == "color_balance":
            channels = {
                "red_shadows", "green_shadows", "blue_shadows",
                "red_midtones", "green_midtones", "blue_midtones",
                "red_highlights", "green_highlights", "blue_highlights",
            }
            allowed = channels | {"preserve_lightness"}
            if set(parameters) - allowed:
                raise ProjectToolExecutionError("Colour balance contains unsupported parameters.")
            for name in channels:
                value = parameters.get(name, 0.0)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not -1 <= float(value) <= 1:
                    raise ProjectToolExecutionError(f"Colour balance {name} must be between -1 and 1.")
            preserve = parameters.get("preserve_lightness", True)
            if not isinstance(preserve, bool):
                raise ProjectToolExecutionError("preserve_lightness must be true or false.")
        elif effect_type == "curves":
            if not parameters or set(parameters) - {"master", "red", "green", "blue"}:
                raise ProjectToolExecutionError("Curves require supported master/red/green/blue channels.")
            for channel, curve in parameters.items():
                if not isinstance(curve, str) or len(curve) > 128:
                    raise ProjectToolExecutionError(f"Curves {channel} must be a point string.")
                try:
                    points = [tuple(float(part) for part in point.split("/")) for point in curve.split()]
                except (TypeError, ValueError):
                    raise ProjectToolExecutionError(f"Curves {channel} contains invalid x/y points.") from None
                if not 2 <= len(points) <= 8 or any(len(p) != 2 or not all(math.isfinite(v) and 0 <= v <= 1 for v in p) for p in points):
                    raise ProjectToolExecutionError(f"Curves {channel} points must be between 0 and 1.")
                if points[0][0] != 0 or points[-1][0] != 1 or any(a[0] >= b[0] for a,b in zip(points, points[1:])):
                    raise ProjectToolExecutionError(f"Curves {channel} x coordinates must increase from 0 to 1.")
        elif effect_type == "lut3d":
            if set(parameters) - {"asset_id", "interpolation"}:
                raise ProjectToolExecutionError("LUT parameters contain unsupported fields.")
            asset_id = parameters.get("asset_id")
            if not isinstance(asset_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", asset_id):
                raise ProjectToolExecutionError("LUT asset_id must be a registered project asset ID.")
            if parameters.get("interpolation", "tetrahedral") not in {"nearest", "trilinear", "tetrahedral", "pyramid", "prism"}:
                raise ProjectToolExecutionError("LUT interpolation is unsupported.")
        elif effect_type == "film_grain":
            strength, seed = parameters.get("strength", 0), parameters.get("seed", -1)
            if set(parameters) - {"strength", "seed"} or isinstance(strength, bool) or not isinstance(strength, int) or not 0 <= strength <= 100:
                raise ProjectToolExecutionError("Film grain strength must be an integer from 0 to 100.")
            if isinstance(seed, bool) or not isinstance(seed, int) or not -1 <= seed <= 2147483647:
                raise ProjectToolExecutionError("Film grain seed must be between -1 and 2147483647.")
        elif effect_type == "vignette":
            angle = parameters.get("angle", 0.0)
            if set(parameters) - {"angle"} or isinstance(angle, bool) or not isinstance(angle, (int, float)) or not math.isfinite(float(angle)) or not 0 <= angle <= 1.5:
                raise ProjectToolExecutionError("Vignette angle must be between 0 and 1.5 radians.")
        elif effect_type == "sharpen":
            amount, size = parameters.get("amount", 0.0), parameters.get("size", 5)
            if set(parameters) - {"amount", "size"} or isinstance(amount, bool) or not isinstance(amount, (int, float)) or not math.isfinite(float(amount)) or not -2 <= amount <= 5:
                raise ProjectToolExecutionError("Sharpen amount must be between -2 and 5.")
            if isinstance(size, bool) or not isinstance(size, int) or not 3 <= size <= 23 or size % 2 == 0:
                raise ProjectToolExecutionError("Sharpen size must be an odd integer from 3 to 23.")
        elif effect_type == "vibrance":
            value = parameters.get("intensity", 0.0)
            if set(parameters) - {"intensity"} or isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not -2 <= float(value) <= 2:
                raise ProjectToolExecutionError("Vibrance intensity must be between -2 and 2.")
        elif effect_type == "hsl_range":
            ranges = {"red", "yellow", "green", "cyan", "blue", "magenta"}
            allowed = {"color_range", "hue_degrees", "range_saturation", "range_intensity"}
            if set(parameters) != allowed or parameters.get("color_range") not in ranges:
                raise ProjectToolExecutionError("Colour range requires a valid range, hue, saturation and intensity.")
            for name, minimum, maximum in (("hue_degrees", -180, 180), ("range_saturation", -1, 1), ("range_intensity", -1, 1)):
                value = parameters[name]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not minimum <= float(value) <= maximum:
                    raise ProjectToolExecutionError(f"Colour range {name} must be between {minimum} and {maximum}.")
        elif effect_type in {"contrast", "saturation"}:
            value = parameters.get("value", 1.0)
            maximum = 4.0 if effect_type == "contrast" else 3.0
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= maximum:
                raise ProjectToolExecutionError(
                    f"{effect_type} value must be between 0 and {maximum:g}."
                )
        elif effect_type == "chroma":
            key = parameters.get("key", "#00ff00")
            variance = parameters.get("variance", 0.15)
            if not isinstance(key, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", key):
                raise ProjectToolExecutionError("Chroma key must use #RRGGBB.")
            if isinstance(variance, bool) or not isinstance(variance, (int, float)) or not math.isfinite(float(variance)) or not 0 <= variance <= 1:
                raise ProjectToolExecutionError("Chroma variance must be between 0 and 1.")
            for name, minimum, maximum in (("similarity", 0.00001, 1.0), ("blend", 0.0, 1.0)):
                if name in parameters:
                    value = parameters[name]
                    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not minimum <= float(value) <= maximum:
                        raise ProjectToolExecutionError(f"Chroma {name} must be between {minimum:g} and {maximum:g}.")
        elif effect_type == "voice_highpass":
            if set(parameters) - {"frequency_hz", "poles"}:
                raise ProjectToolExecutionError("Voice high-pass contains unsupported parameters.")
            frequency = parameters.get("frequency_hz", 80.0)
            poles = parameters.get("poles", 2)
            if isinstance(frequency, bool) or not isinstance(frequency, (int, float)) or not math.isfinite(float(frequency)) or not 20 <= float(frequency) <= 1000:
                raise ProjectToolExecutionError("Voice high-pass frequency must be between 20 and 1000 Hz.")
            if isinstance(poles, bool) or not isinstance(poles, int) or not 1 <= poles <= 2:
                raise ProjectToolExecutionError("Voice high-pass poles must be an integer from 1 to 2.")
        elif effect_type == "voice_compressor":
            allowed = {"threshold_db", "ratio", "attack_ms", "release_ms"}
            if set(parameters) - allowed:
                raise ProjectToolExecutionError("Voice compressor contains unsupported parameters.")
            for name, default, minimum, maximum in (
                ("threshold_db", -18.0, -60.0, 0.0),
                ("ratio", 3.0, 1.0, 20.0),
                ("attack_ms", 10.0, 0.1, 200.0),
                ("release_ms", 120.0, 10.0, 1000.0),
            ):
                value = parameters.get(name, default)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not minimum <= float(value) <= maximum:
                    raise ProjectToolExecutionError(f"Voice compressor {name} must be between {minimum:g} and {maximum:g}.")
        elif effect_type == "gain":
            value = parameters.get("gain_db", 0.0)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not -96 <= value <= 24:
                raise ProjectToolExecutionError("Audio gain must be between -96 and 24 dB.")
        elif effect_type == "fade":
            fade_in = parameters.get("fade_in_us", 0)
            fade_out = parameters.get("fade_out_us", 0)
            for value in (fade_in, fade_out):
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise ProjectToolExecutionError("Audio fade durations must be non-negative integers.")
            if fade_in + fade_out > duration_us or fade_in + fade_out == 0:
                raise ProjectToolExecutionError("Audio fade durations must fit within the clip and not both be zero.")
        else:
            raise ProjectToolExecutionError(f"Effect {effect_type!r} is not supported.")

    @staticmethod
    def _replace_effect(clip: dict[str, Any], effect_type: str, parameters: dict[str, Any]) -> None:
        effects = clip.setdefault("effects", [])
        existing = next((item for item in effects if item["type"] == effect_type), None)
        if existing:
            existing["parameters"] = deepcopy(parameters)
            existing["enabled"] = True
        else:
            effects.append({
                "id": _new_id("effect"),
                "type": effect_type,
                "enabled": True,
                "parameters": deepcopy(parameters),
            })

    def execute_batch(
        self,
        calls: list[dict[str, Any]],
        *,
        expected_revision: int | None = None,
        confirmed_tools: set[str] | None = None,
    ) -> dict[str, Any]:
        """Execute a whole AI plan atomically as one undoable transaction."""
        if not isinstance(calls, list) or not calls or len(calls) > 40:
            raise ProjectToolExecutionError("A tool batch must contain between 1 and 40 calls.")
        if expected_revision is not None and expected_revision != self.revision:
            raise ProjectRevisionConflict(
                f"Project revision changed: expected {expected_revision}, current {self.revision}."
            )

        normalized: list[tuple[str, dict[str, Any]]] = []
        pending: list[str] = []
        approvals = confirmed_tools or set()
        for call in calls:
            if not isinstance(call, dict) or set(call) - {"name", "arguments"}:
                raise ProjectToolExecutionError("Each tool call must contain only name and arguments.")
            name = call.get("name")
            if not isinstance(name, str):
                raise ProjectToolExecutionError("Tool call name must be text.")
            try:
                args = validate_tool_call(name, call.get("arguments", {}))
            except ToolValidationError as exc:
                if name == "transcript.update_words":
                    raise ProjectToolExecutionError(str(exc)) from exc
                raise
            definition = get_tool_definition(name)
            if definition.requires_confirmation and name not in approvals:
                pending.append(name)
            normalized.append((name, args))

        if pending:
            raise ToolConfirmationRequired(sorted(set(pending)))

        export_positions = [i for i, (name, _) in enumerate(normalized) if name == "render.export"]
        if export_positions and export_positions != [len(normalized) - 1]:
            raise ProjectToolExecutionError("Render export must be the final call in a tool batch.")

        if any(name in {"history.undo", "history.redo"} for name, _ in normalized):
            if len(normalized) != 1:
                raise ProjectToolExecutionError("Undo/redo must be requested as a separate transaction.")
            return self._history_action(normalized[0][0], expected_revision)

        before = deepcopy(self._project)
        candidate = deepcopy(self._project)
        results: list[dict[str, Any]] = []
        changed = False
        try:
            for name, args in normalized:
                result, did_change = self._apply(candidate, name, args)
                results.append({"name": name, "result": result})
                changed = changed or did_change
            candidate = validate_project(candidate)
        except (ProjectValidationError, ToolValidationError):
            raise
        except Exception:
            # No partially applied candidate is assigned to self._project.
            raise

        if changed:
            candidate["revision"] = self.revision + 1
            candidate = validate_project(candidate)
            self._undo_stack.append(before)
            self._undo_stack = self._undo_stack[-10:]
            self._redo_stack.clear()
            self._project = candidate

        return {
            "ok": True,
            "revision": self.revision,
            "changed": changed,
            "results": results,
            "project": self.get_project(),
        }

    def _history_action(
        self, name: str, expected_revision: int | None
    ) -> dict[str, Any]:
        if name == "history.undo":
            if not self._undo_stack:
                raise ProjectToolExecutionError("There is no edit transaction to undo.")
            previous = self._undo_stack.pop()
            self._redo_stack.append(deepcopy(self._project))
            self._redo_stack = self._redo_stack[-10:]
            previous["revision"] = self.revision + 1
            self._project = validate_project(previous)
        else:
            if not self._redo_stack:
                raise ProjectToolExecutionError("There is no edit transaction to redo.")
            following = self._redo_stack.pop()
            self._undo_stack.append(deepcopy(self._project))
            self._undo_stack = self._undo_stack[-10:]
            following["revision"] = self.revision + 1
            self._project = validate_project(following)
        return {
            "ok": True,
            "revision": self.revision,
            "changed": True,
            "results": [{"name": name, "result": {"revision": self.revision}}],
            "project": self.get_project(),
        }

    def execute(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        expected_revision: int | None = None,
        confirmed: bool = False,
    ) -> dict[str, Any]:
        approvals = {name} if confirmed else set()
        return self.execute_batch(
            [{"name": name, "arguments": arguments}],
            expected_revision=expected_revision,
            confirmed_tools=approvals,
        )
