"""Real-render acceptance test for pitch-preserving clip speed changes."""
from __future__ import annotations

import array
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mlt_engine.renderer import MltRenderError, _ffmpeg_tempo_filters, render_project
from project_tool_executor import ProjectToolExecutionError, ProjectToolExecutor


def _make_test_media(
    video_path: Path,
    audio_path: Path,
    audio_sample_rate: int = 44100,
    video_audio_hz: int | None = None,
) -> None:
    video_command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "color=c=blue:s=160x144:r=10:d=3",
    ]
    if video_audio_hz is None:
        video_command.extend(["-an"])
    else:
        video_command.extend([
            "-f", "lavfi", "-i",
            f"sine=frequency={video_audio_hz}:sample_rate=44100:duration=3",
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:a", "pcm_s16le",
        ])
    video_command.extend([
        "-c:v", "libx264", "-preset", "ultrafast",
        "-pix_fmt", "yuv420p", str(video_path),
    ])
    subprocess.run(
        video_command,
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate={audio_sample_rate}:duration=4",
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


def _dominant_frequency_hz(samples: array.array, sample_rate: int) -> float:
    """Estimate the strongest tone with a Hann-windowed radix-2 FFT."""
    sample_count = 8192
    if len(samples) < sample_count:
        raise AssertionError(f"Expected at least {sample_count} samples for frequency analysis.")

    mean = sum(samples[:sample_count]) / sample_count
    data = [
        complex(
            (float(samples[index]) - mean)
            * (0.5 - 0.5 * math.cos(2.0 * math.pi * index / (sample_count - 1))),
            0.0,
        )
        for index in range(sample_count)
    ]

    # Iterative Cooley-Tukey FFT.
    bit_reversed = 0
    for index in range(1, sample_count):
        bit = sample_count >> 1
        while bit_reversed & bit:
            bit_reversed ^= bit
            bit >>= 1
        bit_reversed ^= bit
        if index < bit_reversed:
            data[index], data[bit_reversed] = data[bit_reversed], data[index]

    block_size = 2
    while block_size <= sample_count:
        half_block = block_size // 2
        angle = -2.0 * math.pi / block_size
        step = complex(math.cos(angle), math.sin(angle))
        for block_start in range(0, sample_count, block_size):
            twiddle = 1.0 + 0.0j
            for offset in range(half_block):
                even = data[block_start + offset]
                odd = data[block_start + offset + half_block] * twiddle
                data[block_start + offset] = even + odd
                data[block_start + offset + half_block] = even - odd
                twiddle *= step
        block_size *= 2

    minimum_bin = max(1, math.ceil(120.0 * sample_count / sample_rate))
    maximum_bin = min(sample_count // 2 - 1, math.floor(1_000.0 * sample_count / sample_rate))
    powers = [
        data[index].real * data[index].real + data[index].imag * data[index].imag
        for index in range(minimum_bin - 1, maximum_bin + 2)
    ]
    peak_offset = max(range(1, len(powers) - 1), key=lambda index: powers[index])
    peak_bin = minimum_bin - 1 + peak_offset
    left = math.log(max(powers[peak_offset - 1], 1e-12))
    center = math.log(max(powers[peak_offset], 1e-12))
    right = math.log(max(powers[peak_offset + 1], 1e-12))
    denominator = left - 2.0 * center + right
    fraction = 0.0 if abs(denominator) < 1e-12 else 0.5 * (left - right) / denominator
    fraction = max(-0.5, min(0.5, fraction))
    return (peak_bin + fraction) * sample_rate / sample_count


def _measure_tone_hz(
    rendered_video: Path,
    frequency_band: tuple[float, float] | None = None,
) -> float:
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-ss", "0.5", "-t", "1.0", "-i", str(rendered_video),
    ]
    if frequency_band is not None:
        low_hz, high_hz = frequency_band
        command.extend([
            "-af", f"highpass=f={low_hz:.3f},lowpass=f={high_hz:.3f}"
        ])
    command.extend([
        "-vn", "-ac", "1", "-ar", "11025", "-f", "s16le", "pipe:1"
    ])
    pcm = subprocess.run(
        command,
        check=True,
        capture_output=True,
        timeout=60,
    ).stdout
    samples = array.array("h")
    samples.frombytes(pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    return _dominant_frequency_hz(samples, 11025)


class ToneAnalysisTests(unittest.TestCase):
    def test_fft_estimator_recovers_a_440_hz_tone(self):
        samples = array.array(
            "h",
            (
                int(14_000 * math.sin(2.0 * math.pi * 440.0 * index / 11_025))
                for index in range(8_192)
            ),
        )
        self.assertAlmostEqual(_dominant_frequency_hz(samples, 11_025), 440.0, delta=1.0)

    def test_fft_estimator_distinguishes_a_pitch_shifted_880_hz_tone(self):
        samples = array.array(
            "h",
            (
                int(14_000 * math.sin(2.0 * math.pi * 880.0 * index / 11_025))
                for index in range(8_192)
            ),
        )
        self.assertAlmostEqual(_dominant_frequency_hz(samples, 11_025), 880.0, delta=1.0)

    def test_ffmpeg_pitch_preserving_tempo_chains_stay_in_quality_range(self):
        self.assertEqual(
            _ffmpeg_tempo_filters(4.0, True),
            ["atempo=2.0", "atempo=2.000000000"],
        )
        self.assertEqual(
            _ffmpeg_tempo_filters(0.25, True),
            ["atempo=0.5", "atempo=0.500000000"],
        )

    def test_ffmpeg_natural_pitch_mode_uses_asetrate(self):
        self.assertEqual(
            _ffmpeg_tempo_filters(2.0, False),
            ["aresample=48000", "asetrate=96000", "aresample=48000"],
        )

class PitchPreservingSpeedIntegrationTests(unittest.TestCase):
    def test_1_normal_speed_render_keeps_440_hz_source_tone(self):
        """Baseline: normal-speed MLT rendering must not alter source pitch."""
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.fail("The normal-speed baseline requires FFmpeg and FFprobe.")

        with tempfile.TemporaryDirectory(prefix="normal-speed-mlt-baseline-") as directory:
            root = Path(directory)
            video = root / "blue-video.mp4"
            audio = root / "tone-source.wav"
            output = root / "normal-speed-baseline.mp4"
            _make_test_media(video, audio)

            project = _tone_project(video, audio)
            tone_clip = project["tracks"][1]["clips"][0]
            tone_clip["duration_us"] = 2_000_000
            tone_clip["source_out_us"] = 2_000_000
            tone_clip["playback_rate"] = 1.0
            tone_clip["preserve_pitch"] = False

            result = render_project(project, root, output)
            self.assertEqual(result["backend"], "MLT Python API")
            self.assertEqual(result["audio_backend"], "MLT")
            self.assertEqual(result["audio_tracks"], 1)
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 0)

            measured_hz = _measure_tone_hz(output)
            print(f"TEST_1_NORMAL_SPEED_BASELINE measured={measured_hz:.1f}Hz")
            self.assertGreater(
                measured_hz, 430.0,
                f"Normal-speed baseline unexpectedly lowered pitch to {measured_hz:.1f} Hz.",
            )
            self.assertLess(
                measured_hz, 450.0,
                f"Normal-speed baseline unexpectedly raised pitch to {measured_hz:.1f} Hz.",
            )

    def test_linked_video_and_audio_speed_curve_stays_synchronized(self):
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.fail("The linked speed-curve integration test requires FFmpeg and FFprobe.")

        with tempfile.TemporaryDirectory(prefix="linked-speed-curve-mlt-test-") as directory:
            root = Path(directory)
            video = root / "blue-video.mp4"
            audio = root / "tone-source.wav"
            output = root / "linked-speed-curve.mp4"
            _make_test_media(video, audio, video_audio_hz=660)
            linked_project = _tone_project(video, audio)
            linked_project["tracks"][0]["muted"] = False

            executor = ProjectToolExecutor(
                linked_project,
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
            self.assertEqual(result["audio_backend"], "FFmpeg speed processing")
            self.assertEqual(result["audio_tracks"], 2, "Both linked AV tracks should be included.")
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 0)
            separate_audio_hz = _measure_tone_hz(output, (415.0, 465.0))
            embedded_video_audio_hz = _measure_tone_hz(output, (635.0, 685.0))
            self.assertGreater(separate_audio_hz, 390.0)
            self.assertLess(separate_audio_hz, 490.0)
            self.assertGreater(embedded_video_audio_hz, 610.0)
            self.assertLess(embedded_video_audio_hz, 710.0)

            probe = subprocess.run(
                [
                    "ffprobe", "-v", "error",
                    "-show_entries", "stream=codec_type,duration",
                    "-of", "json", str(output),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
            streams = json.loads(probe.stdout)["streams"]
            video_duration = next(
                float(item["duration"]) for item in streams
                if item["codec_type"] == "video" and item.get("duration")
            )
            audio_duration = next(
                float(item["duration"]) for item in streams
                if item["codec_type"] == "audio" and item.get("duration")
            )
            print(
                "LINKED_AV_SYNC "
                f"video={video_duration:.3f}s audio={audio_duration:.3f}s "
                f"separate_audio={separate_audio_hz:.1f}Hz "
                f"embedded_video_audio={embedded_video_audio_hz:.1f}Hz"
            )
            self.assertAlmostEqual(video_duration, 2.0, delta=0.12)
            self.assertAlmostEqual(audio_duration, 2.0, delta=0.12)
            self.assertAlmostEqual(video_duration, audio_duration, delta=0.04)


    def test_speed_curve_with_volume_automation_remains_rejected(self):
        """Keep speed ramps and volume automation gated until dedicated QA exists."""
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.fail("The speed/volume guard test requires FFmpeg and FFprobe.")

        with tempfile.TemporaryDirectory(prefix="speed-volume-guard-") as directory:
            root = Path(directory)
            video = root / "blue-video.mp4"
            audio = root / "tone-source.wav"
            output = root / "unsupported-speed-volume.mp4"
            _make_test_media(video, audio)
            executor = ProjectToolExecutor(_tone_project(video, audio), asset_root=root)
            for time_us, value in ((0, 1.0), (1_999_999, 2.0)):
                executor.execute("animation.set_keyframe", {
                    "clip_id": "speed-clip",
                    "property": "playback_rate",
                    "time_us": time_us,
                    "value": value,
                })
            before_volume_guard = executor.get_project()
            with self.assertRaisesRegex(
                ProjectToolExecutionError,
                "Audio volume automation cannot yet be combined with speed curves",
            ):
                executor.execute("animation.set_keyframe", {
                    "clip_id": "speed-clip",
                    "property": "volume_db",
                    "time_us": 0,
                    "value": -6.0,
                })
            self.assertEqual(executor.get_project(), before_volume_guard)
            self.assertFalse(output.exists())


    def test_2_double_speed_without_pitch_preservation_shifts_440_hz_to_880_hz(self):
        """Control: 2x playback without compensation should double the tone frequency."""
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.fail("The pitch-shift control test requires FFmpeg and FFprobe.")

        with tempfile.TemporaryDirectory(prefix="pitch-shift-control-mlt-test-") as directory:
            root = Path(directory)
            video = root / "blue-video.mp4"
            audio = root / "tone-source.wav"
            output = root / "double-speed-pitch-shifted.mp4"
            _make_test_media(video, audio)

            source_hz = _measure_tone_hz(audio)
            self.assertAlmostEqual(source_hz, 440.0, delta=10.0)

            executor = ProjectToolExecutor(
                _tone_project(video, audio),
                asset_root=root,
            )
            executor.execute("clip.set_speed", {
                "clip_id": "speed-clip",
                "playback_rate": 2.0,
                "preserve_pitch": False,
            })
            project = executor.get_project()
            tone_clip = project["tracks"][1]["clips"][0]
            self.assertEqual(tone_clip["playback_rate"], 2.0)
            self.assertFalse(tone_clip["preserve_pitch"])

            result = render_project(project, root, output)
            self.assertEqual(result["backend"], "MLT Python API")
            self.assertEqual(result["audio_backend"], "FFmpeg speed processing")
            self.assertEqual(result["audio_tracks"], 1)
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 0)

            measured_hz = _measure_tone_hz(output)
            print(
                "TEST_2_UNCOMPENSATED_DOUBLE_SPEED "
                f"source={source_hz:.1f}Hz rendered={measured_hz:.1f}Hz"
            )
            self.assertGreater(
                measured_hz, 800.0,
                f"Expected a natural pitch shift toward 880 Hz; measured {measured_hz:.1f} Hz.",
            )
            self.assertLess(
                measured_hz, 960.0,
                f"Expected a natural pitch shift toward 880 Hz; measured {measured_hz:.1f} Hz.",
            )


    def test_48khz_source_double_speed_uses_ffmpeg_audio_path(self):
        """A 48 kHz source must double pitch when pitch preservation is disabled."""
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.fail("The 48 kHz speed-audio test requires FFmpeg and FFprobe.")

        with tempfile.TemporaryDirectory(prefix="pitch-speed-48khz-ffmpeg-") as directory:
            root = Path(directory)
            video = root / "blue-video.mp4"
            audio = root / "tone-source-48khz.wav"
            output = root / "double-speed-48khz.mp4"
            _make_test_media(video, audio, audio_sample_rate=48000)
            executor = ProjectToolExecutor(_tone_project(video, audio), asset_root=root)
            executor.execute("clip.set_speed", {
                "clip_id": "speed-clip",
                "playback_rate": 2.0,
                "preserve_pitch": False,
            })
            result = render_project(executor.get_project(), root, output)
            self.assertEqual(result["audio_backend"], "FFmpeg speed processing")
            measured_hz = _measure_tone_hz(output)
            print(f"FFMPEG_SPEED_AUDIO_48KHZ rendered={measured_hz:.1f}Hz")
            self.assertGreater(measured_hz, 800.0)
            self.assertLess(measured_hz, 960.0)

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
            self.assertEqual(result["audio_backend"], "FFmpeg speed processing")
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
            self.assertEqual(shifted_result["audio_backend"], "FFmpeg speed processing")
            shifted_hz = _measure_tone_hz(shifted_output)
            print(f"PITCH_SHIFT_ACCEPTANCE source={source_hz:.1f}Hz rendered={shifted_hz:.1f}Hz")
            self.assertGreater(shifted_hz, 800.0)
            self.assertLess(shifted_hz, 960.0)


if __name__ == "__main__":
    unittest.main()
