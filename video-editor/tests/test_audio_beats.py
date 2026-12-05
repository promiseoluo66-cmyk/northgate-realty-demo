import math
import unittest
import json
import tempfile
from array import array
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from project_tool_executor import ProjectToolExecutor
from tool_registry import validate_tool_call

from audio_beats import detect_beat_candidates


class AudioBeatDetectionTests(unittest.TestCase):
    def test_detects_regular_transient_candidates_and_estimates_tempo(self):
        sample_rate = 100
        samples = [0.01] * (sample_rate * 12)
        for second in range(1, 11):
            samples[second * sample_rate] = 1.0

        result = detect_beat_candidates(samples, sample_rate)

        self.assertEqual(result["measurement_status"], "measured")
        self.assertGreaterEqual(result["candidate_count"], 8)
        self.assertLessEqual(result["candidate_count"], 10)
        self.assertAlmostEqual(result["estimated_bpm"], 60.0, delta=1.0)
        self.assertTrue(all(item["confidence"] == "heuristic" for item in result["candidates"]))

    def test_silence_returns_no_candidates(self):
        result = detect_beat_candidates([0.0] * 500, 100)
        self.assertEqual(result["measurement_status"], "silent")
        self.assertEqual(result["candidate_count"], 0)
        self.assertIsNone(result["estimated_bpm"])

    def test_empty_and_invalid_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            detect_beat_candidates([], 100)
        with self.assertRaises(ValueError):
            detect_beat_candidates([0.1], 0)
        with self.assertRaises(ValueError):
            detect_beat_candidates([0.1], 100, frame_seconds=0)
        with self.assertRaises(ValueError):
            detect_beat_candidates([float("nan")], 100)

    def test_candidate_count_is_bounded(self):
        samples = [0.0] * 3000
        for index in range(0, len(samples), 30):
            samples[index] = 1.0
        result = detect_beat_candidates(samples, 100, max_candidates=12)
        self.assertLessEqual(result["candidate_count"], 12)
        self.assertEqual(len(result["candidates"]), result["candidate_count"])

    def test_nearby_transients_respect_minimum_spacing(self):
        samples = [0.0] * 500
        for index in (100, 110, 120, 200, 300):
            samples[index] = 1.0
        result = detect_beat_candidates(samples, 100, min_interval_seconds=0.25)
        times = [item["time_seconds"] for item in result["candidates"]]
        self.assertTrue(all(b - a >= 0.25 for a, b in zip(times, times[1:])))


    def test_registered_operation_is_read_only_and_bounded(self):
        args = validate_tool_call(
            "audio.detect_beats",
            {"media_id": "source-audio", "analysis_seconds": 20},
        )
        self.assertEqual(args["analysis_seconds"], 20)
        with self.assertRaises(ValueError):
            validate_tool_call(
                "audio.detect_beats",
                {"media_id": "source-audio", "analysis_seconds": 601},
            )

    def test_executor_decodes_local_audio_and_does_not_mutate_project(self):
        project = {
            "schema_version": 1, "id": "beat-project", "name": "Beat test",
            "revision": 3, "timeline_timebase": "microseconds",
            "video_profile": {"width": 1080, "height": 1920,
                              "frame_rate": {"numerator": 30, "denominator": 1}},
            "assets": [{"id": "source-audio", "media_type": "audio",
                        "file_name": "source.wav", "storage_key": "source.wav",
                        "size_bytes": 128, "duration_us": 10_000_000}],
            "tracks": [], "transitions": [],
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "source.wav").write_bytes(b"fixture")
            executor = ProjectToolExecutor(project, asset_root=root)
            pcm = array("f", [0.01] * 10_000)
            for second in range(1, 10):
                pcm[second * 1000] = 1.0
            probe = SimpleNamespace(stdout=json.dumps({
                "format": {"duration": "10.0"},
                "streams": [{"codec_type": "audio"}],
            }))
            decoded = SimpleNamespace(stdout=pcm.tobytes())
            with patch("project_tool_executor.subprocess.run", side_effect=[probe, decoded]) as run:
                response = executor.execute(
                    "audio.detect_beats",
                    {"media_id": "source-audio", "analysis_seconds": 10},
                )
            report = response["results"][0]["result"]
            self.assertEqual(report["measurement_status"], "measured")
            self.assertGreaterEqual(report["candidate_count"], 7)
            self.assertAlmostEqual(report["estimated_bpm"], 60.0, delta=1.0)
            self.assertEqual(executor.revision, 3)
            self.assertEqual(run.call_count, 2)
            self.assertIn("pipe:1", run.call_args.args[0])

    def test_executor_reports_media_without_audio_stream(self):
        project = {
            "schema_version": 1, "id": "beat-project", "name": "Beat test",
            "revision": 1, "timeline_timebase": "microseconds",
            "video_profile": {"width": 1080, "height": 1920,
                              "frame_rate": {"numerator": 30, "denominator": 1}},
            "assets": [{"id": "source-video", "media_type": "video",
                        "file_name": "source.mp4", "storage_key": "source.mp4",
                        "size_bytes": 128, "duration_us": 10_000_000}],
            "tracks": [], "transitions": [],
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "source.mp4").write_bytes(b"fixture")
            executor = ProjectToolExecutor(project, asset_root=root)
            probe = SimpleNamespace(stdout=json.dumps({
                "format": {"duration": "10.0"},
                "streams": [{"codec_type": "video"}],
            }))
            with patch("project_tool_executor.subprocess.run", return_value=probe):
                response = executor.execute(
                    "audio.detect_beats", {"media_id": "source-video"}
                )
            report = response["results"][0]["result"]
            self.assertEqual(report["measurement_status"], "no_audio_stream")
            self.assertEqual(report["candidate_count"], 0)
            self.assertEqual(executor.revision, 1)


if __name__ == "__main__":
    unittest.main()
