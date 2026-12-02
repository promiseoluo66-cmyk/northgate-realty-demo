"""Real-render acceptance test for pitch-preserving clip speed changes."""
from __future__ import annotations

import array
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mlt_engine.renderer import render_project
from project_tool_executor import ProjectToolExecutor


def _make_test_media(video_path: Path, audio_path: Path) -> None:
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=160x144:r=10:d=3",
            "-an", "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p", str(video_path),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=4",
            "-c:a", "pcm_s16le", str(audio_path),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )


def _tone_project(video_path: Path, audio_path: Path) -> dict:
    assets = [
        {
            "id": "base-video",
            "media_type": "video",
            "file_name": video_path.name,
            "storage_key": video_path.name,
            "size_bytes": video_path.stat().st_size,
            "duration_us": 3_000_000,
        },
        {
            "id": "tone-audio",
            "media_type": "audio",
            "file_name": audio_path.name,
            "storage_key": audio_path.name,
            "size_bytes": audio_path.stat().st_size,
            "duration_us": 4_000_000,
        },
    ]
    base_clip = {
        "id": "base-clip",
        "kind": "video",
        "media_id": "base-video",
        "start_us": 0,
        "duration_us": 2_000_000,
        "source_in_us": 0,
        "source_out_us": 2_000_000,
        "playback_rate": 1.0,
        "effects": [],
        "keyframes": [],
    }
    tone_clip = {
        "id": "speed-clip",
        "kind": "audio",
        "media_id": "tone-audio",
        "start_us": 0,
        "duration_us": 2_000_000,
        "source_in_us": 0,
        "source_out_us": 4_000_000,
        "playback_rate": 2.0,
        "effects": [],
        "keyframes": [],
    }
    return {
        "schema_version": 1,
        "id": "pitch-speed-integration",
        "name": "Pitch-preserving speed integration",
        "revision": 1,
        "timeline_timebase": "microseconds",
        "video_profile": {
            "width": 160,
            "height": 144,
            "frame_rate": {"numerator": 10, "denominator": 1},
        },
        "assets": assets,
        "tracks": [
            {
                "id": "main-video",
                "type": "video",
                "name": "Video",
                "order": 0,
                "locked": False,
                "muted": True,
                "clips": [base_clip],
            },
            {
                "id": "main-audio",
                "type": "audio",
                "name": "440 Hz tone (2x)",
                "order": 1,
                "locked": False,
                "clips": [tone_clip],
            },
        ],
        "transitions": [],
    }


def _measure_tone_hz(rendered_video: Path) -> float:
    pcm = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-ss", "0.5", "-t", "1.0", "-i", str(rendered_video),
            "-vn", "-ac", "1", "-ar", "11025", "-f", "s16le", "pipe:1",
        ],
        check=True,
        capture_output=True,
        timeout=60,
    ).stdout
    samples = array.array("h")
    samples.frombytes(pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    if len(samples) < 10_000:
        raise AssertionError("Expected at least 10,000 decoded audio samples.")

    # Autocorrelation is more tolerant than raw zero-crossing counts of AAC
    # harmonics and phase changes introduced by pitch/time processing.
    stable = samples[1000:9000]
    minimum_lag = 11025 // 1000
    maximum_lag = 11025 // 120
    correlations = []
    for lag in range(minimum_lag, maximum_lag + 1):
        correlation = sum(
            stable[index] * stable[index + lag]
            for index in range(len(stable) - lag)
        )
        correlations.append((correlation, lag))
    _, best_lag = max(correlations)
    return 11025.0 / best_lag


class PitchPreservingSpeedIntegrationTests(unittest.TestCase):
    def test_linked_video_and_audio_speed_curve_stays_synchronized(self):
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.fail("The linked speed-curve integration test requires FFmpeg and FFprobe.")

        with tempfile.TemporaryDirectory(prefix="linked-speed-curve-mlt-test-") as directory:
            root = Path(directory)
            video = root / "blue-video.mp4"
            audio = root / "tone-source.wav"
            output = root / "linked-speed-curve.mp4"
            _make_test_media(video, audio)

            executor = ProjectToolExecutor(
                _tone_project(video, audio),
                asset_root=root,
            )
            executor.execute("timeline.group_clips", {
                "clip_ids": ["base-clip", "speed-clip"],
            })
            for time_us, value in ((0, 1.0), (1_999_999, 2.0)):
                executor.execute("animation.set_keyframe", {
                    "clip_id": "base-clip",
                    "property": "playback_rate",
                    "time_us": time_us,
                    "value": value,
                    "sync_linked": True,
                })

            project = executor.get_project()
            video_clip = project["tracks"][0]["clips"][0]
            audio_clip = project["tracks"][1]["clips"][0]
            self.assertEqual(video_clip["keyframes"], audio_clip["keyframes"])
            self.assertEqual(video_clip["source_out_us"], 3_000_000)
            self.assertEqual(audio_clip["source_out_us"], 3_000_000)
            self.assertEqual(video_clip["playback_rate"], audio_clip["playback_rate"])

            result = render_project(project, root, output)
            self.assertEqual(result["backend"], "MLT Python API")
            self.assertEqual(result["audio_tracks"], 1, "The silent video fixture must not enter the audio mix.")
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 0)
            measured_hz = _measure_tone_hz(output)
            print(f"LINKED_PITCH_ACCEPTANCE rendered={measured_hz:.1f}Hz")
            self.assertGreater(measured_hz, 390.0)
            self.assertLess(measured_hz, 490.0)

    def test_double_speed_keeps_a_440_hz_source_tone_near_440_hz(self):
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.fail("The pitch-preserving integration test requires FFmpeg and FFprobe.")

        with tempfile.TemporaryDirectory(prefix="pitch-speed-mlt-test-") as directory:
            root = Path(directory)
            video = root / "blue-video.mp4"
            audio = root / "tone-source.wav"
            output = root / "double-speed-render.mp4"
            _make_test_media(video, audio)

            source_hz = _measure_tone_hz(audio)
            self.assertGreater(
                source_hz, 430.0,
                f"The generated WAV test tone should be 440 Hz, measured {source_hz:.1f} Hz.",
            )
            self.assertLess(
                source_hz, 450.0,
                f"The generated WAV test tone should be 440 Hz, measured {source_hz:.1f} Hz.",
            )

            executor = ProjectToolExecutor(
                _tone_project(video, audio),
                asset_root=root,
            )
            executor.execute("clip.set_speed", {
                "clip_id": "speed-clip",
                "playback_rate": 2.0,
            })
            project = executor.get_project()
            self.assertEqual(project["tracks"][1]["clips"][0]["playback_rate"], 2.0)
            self.assertTrue(project["tracks"][1]["clips"][0]["preserve_pitch"])

            result = render_project(project, root, output)
            self.assertEqual(result["backend"], "MLT Python API")
            self.assertEqual(result["audio_tracks"], 1, "The silent video fixture must not enter the audio mix.")
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 0)

            measured_hz = _measure_tone_hz(output)
            print(
                "PITCH_ACCEPTANCE "
                f"source={source_hz:.1f}Hz preserved={measured_hz:.1f}Hz"
            )
            self.assertGreater(
                measured_hz, 390.0,
                f"Pitch preservation failed: measured {measured_hz:.1f} Hz.",
            )
            self.assertLess(
                measured_hz, 490.0,
                f"Pitch preservation failed: measured {measured_hz:.1f} Hz.",
            )

            shifted_output = root / "double-speed-pitch-shifted.mp4"
            executor.execute("clip.set_speed", {
                "clip_id": "speed-clip",
                "playback_rate": 2.0,
                "preserve_pitch": False,
            })
            shifted_project = executor.get_project()
            self.assertFalse(shifted_project["tracks"][1]["clips"][0]["preserve_pitch"])
            shifted_result = render_project(shifted_project, root, shifted_output)
            self.assertEqual(shifted_result["backend"], "MLT Python API")
            shifted_hz = _measure_tone_hz(shifted_output)
            print(f"PITCH_SHIFT_ACCEPTANCE source={source_hz:.1f}Hz rendered={shifted_hz:.1f}Hz")
            self.assertGreater(shifted_hz, 800.0)
            self.assertLess(shifted_hz, 960.0)


if __name__ == "__main__":
    unittest.main()
