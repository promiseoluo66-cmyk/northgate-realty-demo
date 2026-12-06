"""Bounded local audio-envelope alignment for audio/video sync suggestions."""
from __future__ import annotations

import math
from typing import Sequence


def estimate_sync_offset(
    video_samples: Sequence[float],
    external_samples: Sequence[float],
    *,
    sample_rate: int = 1000,
    max_offset_ms: int = 5000,
) -> dict[str, float | str | bool]:
    """Estimate the external track's timeline correction from two mono PCM signals.

    Positive measured lag means the external recording's matching content occurs
    later than the embedded video audio; the returned offset is therefore negative.
    """
    if sample_rate != 1000:
        raise ValueError("Sync analysis expects 1 kHz decoded audio.")
    if not 500 <= max_offset_ms <= 10000:
        raise ValueError("Maximum sync offset must be between 500 and 10000 ms.")
    if len(video_samples) < 2000 or len(external_samples) < 2000:
        raise ValueError("At least two seconds of audio are required.")

    window = 20  # 20 ms envelope bins, keeping the search bounded.
    def envelope(samples: Sequence[float]) -> list[float]:
        result = []
        for start in range(0, len(samples) - window + 1, window):
            values = samples[start:start + window]
            if any(not math.isfinite(float(value)) for value in values):
                raise ValueError("Audio samples must be finite.")
            result.append(sum(abs(float(value)) for value in values) / window)
        return result

    video = envelope(video_samples)
    external = envelope(external_samples)
    max_lag = min(max_offset_ms // window, max(len(video), len(external)) // 2)
    candidates: list[tuple[float, int]] = []
    for lag in range(-max_lag, max_lag + 1):
        if lag >= 0:
            left, right = video[:min(len(video), len(external) - lag)], external[lag:lag + min(len(video), len(external) - lag)]
        else:
            shift = -lag
            count = min(len(video) - shift, len(external))
            left, right = video[shift:shift + count], external[:count]
        count = min(len(left), len(right))
        if count < 100:
            continue
        left, right = left[:count], right[:count]
        mean_left = sum(left) / count
        mean_right = sum(right) / count
        centered_left = [value - mean_left for value in left]
        centered_right = [value - mean_right for value in right]
        energy_left = sum(value * value for value in centered_left)
        energy_right = sum(value * value for value in centered_right)
        if energy_left <= 1e-12 or energy_right <= 1e-12:
            continue
        score = sum(a * b for a, b in zip(centered_left, centered_right)) / math.sqrt(energy_left * energy_right)
        candidates.append((score, lag))
    if not candidates:
        raise ValueError("Audio is silent or too short for reliable alignment.")

    candidates.sort(reverse=True)
    best_score, best_lag = candidates[0]
    second_score = max(
        (score for score, lag in candidates if abs(lag - best_lag) > 10),
        default=-1.0,
    )
    margin = best_score - second_score
    if best_score < 0.35 or margin < 0.015:
        confidence = "low"
    elif best_score >= 0.65 and margin >= 0.06:
        confidence = "high"
    else:
        confidence = "medium"
    lag_ms = best_lag * window
    return {
        "measured_external_lag_ms": float(lag_ms),
        "suggested_offset_ms": float(-lag_ms),
        "suggested_offset_us": int(-lag_ms * 1000),
        "correlation": round(float(best_score), 4),
        "peak_margin": round(float(margin), 4),
        "confidence": confidence,
        "can_apply": confidence in {"medium", "high"},
    }
