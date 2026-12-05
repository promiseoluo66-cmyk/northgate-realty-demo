"""Bounded, local-only beat candidate analysis helpers.

The output is deliberately heuristic: it suggests transient timestamps and never
claims to understand musical structure or automatically edits a project.
"""
from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from typing import Any


def detect_beat_candidates(
    samples: Sequence[float],
    sample_rate: int,
    *,
    frame_seconds: float = 0.05,
    min_interval_seconds: float = 0.25,
    max_candidates: int = 200,
) -> dict[str, Any]:
    """Detect energy transients in mono PCM and return bounded time candidates."""
    if not isinstance(sample_rate, int) or isinstance(sample_rate, bool) or not 1 <= sample_rate <= 192000:
        raise ValueError("Sample rate must be an integer from 1 to 192000 Hz.")
    if not isinstance(samples, Sequence) or not samples:
        raise ValueError("Beat analysis requires non-empty PCM samples.")
    if (
        isinstance(frame_seconds, bool)
        or not isinstance(frame_seconds, (int, float))
        or not math.isfinite(float(frame_seconds))
        or not 0.01 <= float(frame_seconds) <= 0.25
    ):
        raise ValueError("Frame duration must be between 0.01 and 0.25 seconds.")
    if (
        isinstance(min_interval_seconds, bool)
        or not isinstance(min_interval_seconds, (int, float))
        or not math.isfinite(float(min_interval_seconds))
        or not 0.1 <= float(min_interval_seconds) <= 2.0
    ):
        raise ValueError("Minimum candidate spacing must be between 0.1 and 2 seconds.")
    if not isinstance(max_candidates, int) or isinstance(max_candidates, bool) or not 1 <= max_candidates <= 200:
        raise ValueError("Maximum candidates must be an integer from 1 to 200.")

    frame_size = max(1, round(sample_rate * float(frame_seconds)))
    energies: list[float] = []
    for start in range(0, len(samples), frame_size):
        frame = samples[start:start + frame_size]
        squares = []
        for sample in frame:
            if isinstance(sample, bool) or not isinstance(sample, (int, float)) or not math.isfinite(float(sample)):
                raise ValueError("PCM samples must be finite numbers.")
            squares.append(float(sample) * float(sample))
        energies.append(math.sqrt(sum(squares) / len(squares)))

    peak = max(energies, default=0.0)
    if peak <= 1e-8:
        return {
            "measurement_status": "silent",
            "frame_seconds": float(frame_seconds),
            "candidate_count": 0,
            "candidates": [],
            "estimated_bpm": None,
            "confidence": "none",
        }

    median_energy = statistics.median(energies)
    deviations = [abs(value - median_energy) for value in energies]
    mad = statistics.median(deviations)
    threshold = median_energy + max(3.0 * mad, peak * 0.08)

    frame_step = frame_size / sample_rate
    minimum_frames = max(1, math.ceil(float(min_interval_seconds) / frame_step))
    accepted: list[int] = []
    for index in range(1, len(energies) - 1):
        value = energies[index]
        if value < threshold or value < energies[index - 1] or value <= energies[index + 1]:
            continue
        if accepted and index - accepted[-1] < minimum_frames:
            if value > energies[accepted[-1]]:
                accepted[-1] = index
            continue
        accepted.append(index)
        if len(accepted) >= max_candidates:
            break

    timestamps = [round(index * frame_step, 3) for index in accepted]
    intervals = [right - left for left, right in zip(timestamps, timestamps[1:])]
    estimated_bpm = None
    if intervals:
        median_interval = statistics.median(intervals)
        bpm = 60.0 / median_interval if median_interval > 0 else 0.0
        if 30.0 <= bpm <= 240.0:
            estimated_bpm = round(bpm, 1)

    return {
        "measurement_status": "measured",
        "frame_seconds": round(frame_step, 4),
        "candidate_count": len(timestamps),
        "candidates": [
            {"time_seconds": timestamp, "confidence": "heuristic"}
            for timestamp in timestamps
        ],
        "estimated_bpm": estimated_bpm,
        "confidence": "heuristic" if timestamps else "none",
    }
