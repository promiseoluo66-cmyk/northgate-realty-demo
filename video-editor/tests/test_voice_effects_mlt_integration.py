"""Real MLT renders for non-destructive voice effects.

These tests decode the rendered MP4 audio and measure the resulting signal;
they do not treat a compiled filter string as proof of an audible effect.
"""
from __future__ import annotations

import importlib.util
import math
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from mlt_engine.renderer import render_project


@unittest.skipUnless(
    importlib.util.find_spec("mlt7") is not None
    and shutil.which("ffmpeg")
    and shutil.which("ffprobe"),
    "The real MLT/FFmpeg runtime is not installed.",
)
class VoiceEffectsMltRenderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = {
            "schema_version": 1,
            "id": "voice-effects-render",
            "name": "Voice effects render test",
            "revision": 1,
            "timeline_timebase": "microseconds",
            "video_profile": {
                "width": 320, "height": 240,
                "frame_rate": {"numerator": 25, "denominator": 1},
            },
            "assets": [],
            "tracks": [],
            "transitions": [],
        }
        self._make_sources()

    def tearDown(self):
        self.temp.cleanup()

    def _run(self, args):
        return subprocess.run(
            args, check=True, capture_output=True, text=False, timeout=120
        )

    def _make_sources(self):
        video = self.root / "picture.mp4"
        audio = self.root / "voice.wav"
        self._run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=25:d=2",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video),
        ])
        self._run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "sine=frequency=100:duration=2:sample_rate=48000",
            "-f", "lavfi", "-i", "sine=frequency=1000:duration=2:sample_rate=48000",
            "-filter_complex",
            "[0:a]volume=0.8[low];[1:a]volume=0.8[high];[low][high]amix=inputs=2:normalize=0",
            "-ac", "2", "-c:a", "pcm_s16le", str(audio),
        ])
        self.project["assets"] = [
            {"id": "picture", "media_type": "video", "file_name": video.name,
             "storage_key": video.name, "size_bytes": video.stat().st_size,
             "duration_us": 2_000_000},
            {"id": "voice", "media_type": "audio", "file_name": audio.name,
             "storage_key": audio.name, "size_bytes": audio.stat().st_size,
             "duration_us": 2_000_000},
        ]
        self.project["tracks"] = [
            {"id": "video-track", "type": "video", "name": "Video",
             "order": 0, "clips": [{
                 "id": "picture-clip", "kind": "video", "media_id": "picture",
                 "start_us": 0, "duration_us": 2_000_000,
                 "source_in_us": 0, "source_out_us": 2_000_000,
                 "playback_rate": 1.0, "effects": [], "keyframes": [],
             }]},
            {"id": "audio-track", "type": "audio", "name": "Voice",
             "order": 1, "clips": [{
                 "id": "voice-clip", "kind": "audio", "media_id": "voice",
                 "start_us": 0, "duration_us": 2_000_000,
                 "source_in_us": 0, "source_out_us": 2_000_000,
                 "playback_rate": 1.0, "effects": [], "keyframes": [],
             }]},
        ]

    def _render_and_decode(self, effect, filename):
        clip = self.project["tracks"][1]["clips"][0]
        clip["effects"] = [] if effect is None else [{
            "id": "voice-effect", "type": effect[0], "enabled": True,
            "parameters": effect[1],
        }]
        output = self.root / filename
        receipt = render_project(self.project, self.root, output, timeout_seconds=120)
        self.assertTrue(receipt["ok"], receipt)
        decoded = self._run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(output),
            "-vn", "-ac", "1", "-ar", "48000", "-f", "f32le", "-",
        ])
        samples = struct.unpack("<" + "f" * (len(decoded.stdout) // 4), decoded.stdout)
        self.assertGreater(len(samples), 48000)
        return samples

    @staticmethod
    def _tone_amplitude(samples, frequency, start=0.5, end=1.5):
        first, last = int(start * 48000), min(len(samples), int(end * 48000))
        values = samples[first:last]
        count = len(values)
        cosine = sum(value * math.cos(2 * math.pi * frequency * i / 48000)
                     for i, value in enumerate(values))
        sine = sum(value * math.sin(2 * math.pi * frequency * i / 48000)
                   for i, value in enumerate(values))
        return 2.0 * math.hypot(cosine, sine) / count

    def test_highpass_reduces_low_frequency_while_retaining_voice_band(self):
        baseline = self._render_and_decode(None, "voice-baseline.mp4")
        filtered = self._render_and_decode(
            ("voice_highpass", {"frequency_hz": 300, "poles": 2}),
            "voice-highpass.mp4",
        )
        base_low = self._tone_amplitude(baseline, 100)
        filtered_low = self._tone_amplitude(filtered, 100)
        base_voice = self._tone_amplitude(baseline, 1000)
        filtered_voice = self._tone_amplitude(filtered, 1000)
        self.assertGreater(base_low, 0.001)
        self.assertLess(filtered_low, base_low * 0.35,
                        "A 300 Hz high-pass should measurably reduce the 100 Hz component.")
        self.assertGreater(filtered_voice, base_voice * 0.55,
                           "The 1 kHz voice-band component should remain audible.")

    def test_compressor_changes_decoded_audio_without_changing_source_asset(self):
        original_bytes = (self.root / "voice.wav").read_bytes()
        baseline = self._render_and_decode(None, "voice-baseline-compressor.mp4")
        compressed = self._render_and_decode(
            ("voice_compressor", {
                "threshold_db": -24, "ratio": 8, "attack_ms": 2, "release_ms": 100,
            }),
            "voice-compressed.mp4",
        )
        self.assertNotEqual(baseline, compressed,
                            "The compressor must change decoded rendered audio.")
        self.assertEqual((self.root / "voice.wav").read_bytes(), original_bytes,
                         "Voice effects must not modify the original source asset.")


if __name__ == "__main__":
    unittest.main()
