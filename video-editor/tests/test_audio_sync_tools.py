import json
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from project_tool_executor import (
    ProjectRevisionConflict,
    ProjectToolExecutor,
    ToolConfirmationRequired,
)


def make_project(root):
    video = root / "video.mp4"
    audio = root / "voice.wav"
    video.write_bytes(b"video")
    audio.write_bytes(b"audio")
    return {
        "schema_version": 1, "id": "sync-project", "name": "Sync project",
        "revision": 4, "timeline_timebase": "microseconds",
        "video_profile": {
            "width": 320, "height": 240,
            "frame_rate": {"numerator": 25, "denominator": 1},
        },
        "assets": [
            {"id": "video-asset", "media_type": "video", "file_name": video.name,
             "storage_key": video.name, "size_bytes": video.stat().st_size,
             "duration_us": 4_000_000},
            {"id": "audio-asset", "media_type": "audio", "file_name": audio.name,
             "storage_key": audio.name, "size_bytes": audio.stat().st_size,
             "duration_us": 4_000_000},
        ],
        "tracks": [
            {"id": "video-track", "type": "video", "name": "Video", "order": 0,
             "clips": [{
                 "id": "video-clip", "kind": "video", "media_id": "video-asset",
                 "start_us": 0, "duration_us": 4_000_000,
                 "source_in_us": 0, "source_out_us": 4_000_000,
                 "playback_rate": 1.0, "effects": [], "keyframes": [],
             }]},
            {"id": "audio-track", "type": "audio", "name": "Voice", "order": 1,
             "clips": [{
                 "id": "audio-clip", "kind": "audio", "media_id": "audio-asset",
                 "start_us": 500_000, "duration_us": 4_000_000,
                 "source_in_us": 0, "source_out_us": 4_000_000,
                 "playback_rate": 1.0, "effects": [], "keyframes": [],
             }]},
        ],
        "transitions": [],
    }


class AudioSyncToolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.executor = ProjectToolExecutor(
            make_project(self.root), asset_root=self.root
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_preview_is_read_only_and_reports_proposed_timeline_position(self):
        samples = struct.pack("<" + "f" * 3000, *([0.1] * 3000))
        probe = SimpleNamespace(stdout=json.dumps({
            "streams": [{"codec_type": "audio"}],
        }))
        decoded = SimpleNamespace(stdout=samples)
        with patch("project_tool_executor.subprocess.run",
                   side_effect=[probe, decoded, decoded]), \
             patch("project_tool_executor.estimate_sync_offset", return_value={
                 "measured_external_lag_ms": 320.0,
                 "suggested_offset_ms": -320.0,
                 "suggested_offset_us": -320000,
                 "correlation": 0.91, "peak_margin": 0.2,
                 "confidence": "high", "can_apply": True,
             }):
            result = self.executor.execute_batch([{
                "name": "audio.suggest_sync",
                "arguments": {
                    "video_clip_id": "video-clip",
                    "audio_clip_id": "audio-clip",
                    "analysis_seconds": 3,
                    "max_offset_ms": 5000,
                },
            }])
        preview = result["results"][0]["result"]
        self.assertTrue(preview["preview_only"])
        self.assertEqual(preview["suggested_audio_start_us"], 180000)
        self.assertEqual(self.executor.revision, 4)
        self.assertEqual(
            self.executor.get_project()["tracks"][1]["clips"][0]["start_us"],
            500000,
        )

    def test_apply_requires_confirmation_is_undoable_and_checks_revision(self):
        call = {
            "name": "audio.apply_sync",
            "arguments": {
                "video_clip_id": "video-clip",
                "audio_clip_id": "audio-clip",
                "offset_us": -320000,
            },
        }
        with self.assertRaises(ToolConfirmationRequired):
            self.executor.execute_batch([call], expected_revision=4)
        with self.assertRaises(ProjectRevisionConflict):
            self.executor.execute_batch(
                [call], expected_revision=3,
                confirmed_tools={"audio.apply_sync"},
            )
        applied = self.executor.execute_batch(
            [call], expected_revision=4,
            confirmed_tools={"audio.apply_sync"},
        )
        self.assertEqual(applied["revision"], 5)
        self.assertEqual(
            self.executor.get_project()["tracks"][1]["clips"][0]["start_us"],
            180000,
        )
        self.executor.execute_batch([{"name": "history.undo", "arguments": {}}])
        self.assertEqual(
            self.executor.get_project()["tracks"][1]["clips"][0]["start_us"],
            500000,
        )

    def test_apply_rejects_negative_timeline_position_without_mutation(self):
        before = self.executor.get_project()
        with self.assertRaisesRegex(Exception, "before timeline zero"):
            self.executor.execute_batch([{
                "name": "audio.apply_sync",
                "arguments": {
                    "video_clip_id": "video-clip",
                    "audio_clip_id": "audio-clip",
                    "offset_us": -900000,
                },
            }], expected_revision=4, confirmed_tools={"audio.apply_sync"})
        self.assertEqual(self.executor.get_project(), before)


if __name__ == "__main__":
    unittest.main()
