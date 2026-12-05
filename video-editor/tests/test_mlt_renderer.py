"""Unit tests for the safe MLT adapter compiler (no MLT runtime required)."""
from __future__ import annotations

import importlib.util
import logging
import shutil
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from project_model import ProjectValidationError

from mlt_engine.renderer import (
    MltRenderError,
    _apply_clip_transform,
    _compile_pitchscale_animation,
    _frame_at_us,
    compile_render_plan,
    _validate_effects,
)


def make_project(asset_root: Path) -> dict:
    source = asset_root / "source.mp4"
    source.write_bytes(b"generated-placeholder-for-plan-tests")
    return {
        "schema_version": 1,
        "id": "mlt-test-project",
        "name": "MLT adapter test",
        "revision": 3,
        "timeline_timebase": "microseconds",
        "video_profile": {
            "width": 320,
            "height": 240,
            "frame_rate": {"numerator": 25, "denominator": 1},
        },
        "assets": [{
            "id": "asset-video",
            "media_type": "video",
            "file_name": "source.mp4",
            "storage_key": "source.mp4",
            "size_bytes": source.stat().st_size,
            "duration_us": 4_000_000,
        }],
        "tracks": [{
            "id": "track-main",
            "type": "video",
            "name": "Main",
            "order": 0,
            "clips": [{
                "id": "clip-main",
                "kind": "video",
                "media_id": "asset-video",
                "start_us": 0,
                "duration_us": 2_000_000,
                "source_in_us": 0,
                "source_out_us": 2_000_000,
                "playback_rate": 1,
                "effects": [],
                "keyframes": [],
            }],
        }],
        "transitions": [],
    }


class PitchScaleAnimationTests(unittest.TestCase):
    def test_constant_pitch_preservation_becomes_a_track_level_step(self):
        clip = {
            "id": "voice", "kind": "audio", "start_frame": 10,
            "duration_frames": 20, "preserve_pitch": True,
            "speed_segments": [{
                "output_start_frame": 0, "duration_frames": 20,
                "playback_rate": 2.0,
            }],
        }
        self.assertEqual(
            _compile_pitchscale_animation([clip]),
            "0|=1.000000000;10|=0.500000000;30|=1.000000000",
        )

    def test_speed_curve_emits_frame_rates_and_restores_neutral_pitch(self):
        clip = {
            "id": "voice", "kind": "audio", "start_frame": 0,
            "duration_frames": 15, "preserve_pitch": True,
            "speed_segments": [
                {"output_start_frame": 0, "duration_frames": 5, "playback_rate": 1.0},
                {"output_start_frame": 5, "duration_frames": 5, "playback_rate": 1.5},
                {"output_start_frame": 10, "duration_frames": 5, "playback_rate": 2.0},
            ],
        }
        self.assertEqual(
            _compile_pitchscale_animation([clip]),
            "0|=1.000000000;5|=0.666666667;10|=0.500000000;15|=1.000000000",
        )

    def test_pitch_shift_opt_out_does_not_attach_track_compensation(self):
        clip = {
            "id": "voice", "kind": "audio", "start_frame": 0,
            "duration_frames": 20, "preserve_pitch": False,
            "speed_segments": [{
                "output_start_frame": 0, "duration_frames": 20,
                "playback_rate": 2.0,
            }],
        }
        self.assertIsNone(_compile_pitchscale_animation([clip]))

    def test_pitch_preservation_rejects_overlapping_av_sources(self):
        clips = [
            {
                "id": "voice", "kind": "audio", "start_frame": 0,
                "duration_frames": 20, "preserve_pitch": True,
                "speed_segments": [{
                    "output_start_frame": 0, "duration_frames": 20,
                    "playback_rate": 2.0,
                }],
            },
            {
                "id": "music", "kind": "audio", "start_frame": 10,
                "duration_frames": 20, "preserve_pitch": False,
                "speed_segments": [{
                    "output_start_frame": 0, "duration_frames": 20,
                    "playback_rate": 1.0,
                }],
            },
        ]
        with self.assertRaisesRegex(MltRenderError, "cannot overlap another AV clip"):
            _compile_pitchscale_animation(clips)


class FrameConversionTests(unittest.TestCase):
    def test_exact_frame_boundary(self):
        self.assertEqual(_frame_at_us(400_000, 25, 1), 10)

    def test_half_frame_rounds_up(self):
        self.assertEqual(_frame_at_us(20_000, 25, 1), 1)

    def test_fractional_frame_rate(self):
        # At 30000/1001 fps, one second is approximately 29.97 frames.
        self.assertEqual(_frame_at_us(1_000_000, 30_000, 1_001), 30)


class CompilePlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def compile(self):
        return compile_render_plan(self.project, self.root)


    def test_compiles_native_graphic_overlay_clip(self):
        self.project["tracks"].append({
            "id": "graphics", "type": "overlay", "name": "Graphics", "order": 1,
            "clips": [{
                "id": "shape-one", "kind": "graphic", "start_us": 500_000,
                "duration_us": 1_000_000,
                "graphic": {
                    "type": "rectangle", "x": 0.25, "y": 0.25,
                    "width": 0.5, "height": 0.5, "rotation_deg": 0,
                    "opacity": 0.5, "fill": "#FF0000", "stroke": "#FFFFFF",
                    "stroke_width": 0,
                },
                "effects": [], "keyframes": [],
            }],
        })
        plan = self.compile()
        graphic_clip = plan["tracks"][1]["clips"][0]
        self.assertEqual(graphic_clip["kind"], "graphic")
        self.assertEqual(graphic_clip["graphic"]["fill"], "#FF0000")
        self.assertIsNone(graphic_clip["path"])

    def test_compiles_basic_video_project(self):
        plan = self.compile()
        self.assertEqual(plan["project_id"], "mlt-test-project")
        self.assertEqual(plan["revision"], 3)
        self.assertEqual(plan["total_frames"], 50)
        self.assertEqual(len(plan["tracks"]), 1)
        self.assertEqual(plan["tracks"][0]["clips"][0]["duration_frames"], 50)

    def test_compiles_text_caption_track(self):
        self.project["tracks"].append({
            "id": "captions", "type": "text", "name": "Captions", "order": 1,
            "clips": [{
                "id": "caption-one", "kind": "text", "start_us": 400_000,
                "duration_us": 800_000,
                "text": {
                    "content": "AI EDITED TITLE", "size": 42, "weight": 700,
                    "fgcolour": "#FFFF00", "x_percent": 5, "y_percent": 35,
                    "width_percent": 90, "height_percent": 30,
                },
                "effects": [], "keyframes": [],
            }],
        })
        plan = self.compile()
        text_track = plan["tracks"][1]
        self.assertEqual(text_track["type"], "text")
        self.assertEqual(text_track["clips"][0]["kind"], "text")
        self.assertIsNone(text_track["clips"][0]["path"])
        self.assertEqual(text_track["clips"][0]["text"]["content"], "AI EDITED TITLE")
        self.assertEqual(plan["total_frames"], 50)

    def test_compiles_text_opacity_keyframes_for_overlay_rendering(self):
        self.project["tracks"].append({
            "id": "captions", "type": "text", "name": "Captions", "order": 1,
            "clips": [{
                "id": "animated-caption", "kind": "text", "start_us": 400_000,
                "duration_us": 800_000, "text": {"content": "Fade me"},
                "effects": [], "keyframes": [
                    {"property": "opacity", "time_us": 0, "value": 0.0,
                     "interpolation": "linear"},
                    {"property": "opacity", "time_us": 400_000, "value": 1.0,
                     "interpolation": "linear"},
                    {"property": "position_x", "time_us": 0, "value": -80,
                     "interpolation": "ease_in_out"},
                    {"property": "position_x", "time_us": 400_000, "value": 0,
                     "interpolation": "ease_in_out"},
                    {"property": "scale_x", "time_us": 0, "value": 0.5,
                     "interpolation": "ease_in_out"},
                    {"property": "scale_x", "time_us": 400_000, "value": 1.0,
                     "interpolation": "ease_in_out"},
                    {"property": "scale_y", "time_us": 0, "value": 0.5,
                     "interpolation": "ease_in_out"},
                    {"property": "scale_y", "time_us": 400_000, "value": 1.0,
                     "interpolation": "ease_in_out"},
                    {"property": "rotation_deg", "time_us": 0, "value": -8,
                     "interpolation": "ease_in_out"},
                    {"property": "rotation_deg", "time_us": 400_000, "value": 0,
                     "interpolation": "ease_in_out"},
                ],
            }],
        })
        plan = self.compile()
        text_clip = plan["tracks"][1]["clips"][0]
        self.assertEqual(text_clip["keyframes"], self.project["tracks"][1]["clips"][0]["keyframes"])

    def test_unsupported_legacy_text_transform_falls_back_to_static_overlay(self):
        self.project["tracks"].append({
            "id": "captions", "type": "text", "name": "Captions", "order": 1,
            "clips": [{
                "id": "legacy-transformed-caption", "kind": "text",
                "start_us": 400_000, "duration_us": 800_000,
                "text": {"content": "Static fallback"},
                "transform": {
                    "position": {"x": 40, "y": 20},
                    "scale": {"x": 1.2, "y": 1.2},
                    "rotation_deg": 12, "opacity": 0.8,
                },
                "effects": [], "keyframes": [],
            }],
        })
        plan = self.compile()
        self.assertEqual(
            plan["tracks"][1]["clips"][0]["text"]["content"], "Static fallback"
        )

    def test_compiles_text_visual_transform_keyframes(self):
        self.project["tracks"].append({
            "id": "captions", "type": "text", "name": "Captions", "order": 1,
            "clips": [{
                "id": "animated-caption", "kind": "text", "start_us": 400_000,
                "duration_us": 800_000, "text": {"content": "Animated transform"},
                "effects": [], "keyframes": [
                    {"property": "position_x", "time_us": 0, "value": -40,
                     "interpolation": "ease_in_out"},
                    {"property": "position_x", "time_us": 400_000, "value": 40,
                     "interpolation": "ease_in_out"},
                    {"property": "scale_x", "time_us": 0, "value": 0.8},
                    {"property": "scale_x", "time_us": 400_000, "value": 1.0},
                    {"property": "scale_y", "time_us": 0, "value": 0.8},
                    {"property": "scale_y", "time_us": 400_000, "value": 1.0},
                    {"property": "rotation_deg", "time_us": 0, "value": -8},
                    {"property": "rotation_deg", "time_us": 400_000, "value": 0},
                ],
            }],
        })
        plan = self.compile()
        text_clip = plan["tracks"][1]["clips"][0]
        self.assertEqual(text_clip["keyframes"], self.project["tracks"][1]["clips"][0]["keyframes"])

    def test_compiles_still_image_overlay(self):
        image = self.root / "overlay.png"
        image.write_bytes(b"generated-image-placeholder")
        self.project["assets"].append({
            "id": "asset-image", "media_type": "image",
            "file_name": image.name, "storage_key": image.name,
            "size_bytes": image.stat().st_size, "duration_us": 2_000_000,
        })
        self.project["tracks"].append({
            "id": "track-overlay", "type": "overlay", "name": "Image overlay",
            "order": 1, "clips": [{
                "id": "image-overlay", "kind": "image", "media_id": "asset-image",
                "start_us": 400_000, "duration_us": 800_000,
                "source_in_us": 0, "source_out_us": 800_000,
                "playback_rate": 1, "effects": [], "keyframes": [],
            }],
        })
        plan = self.compile()
        image_clip = plan["tracks"][1]["clips"][0]
        self.assertEqual(image_clip["kind"], "image")
        self.assertEqual(image_clip["path"], image.resolve())

    def test_rejects_text_outside_canvas(self):
        self.project["tracks"].append({
            "id": "captions", "type": "text", "name": "Captions", "order": 1,
            "clips": [{
                "id": "caption-invalid", "kind": "text", "start_us": 0,
                "duration_us": 500_000,
                "text": {"content": "BAD", "x_percent": 90, "width_percent": 20},
                "effects": [], "keyframes": [],
            }],
        })
        with self.assertRaisesRegex(ValueError, "geometry must stay inside"):
            self.compile()

    def test_track_order_is_sorted(self):
        overlay = dict(self.project["tracks"][0])
        overlay.update({"id": "track-overlay", "type": "overlay",
                        "name": "Overlay", "order": 5})
        overlay["clips"] = [dict(self.project["tracks"][0]["clips"][0],
                                  id="clip-overlay", start_us=2_000_000)]
        overlay["clips"][0]["source_in_us"] = 0
        overlay["clips"][0]["source_out_us"] = 2_000_000
        self.project["tracks"].append(overlay)
        self.project["tracks"][0]["order"] = 10
        plan = self.compile()
        self.assertEqual([track["id"] for track in plan["tracks"]],
                         ["track-overlay", "track-main"])

    def test_compiles_brightness_and_chroma_allowlisted_effects(self):
        self.project["tracks"][0]["clips"][0]["effects"] = [
            {"id": "bright-1", "type": "brightness",
             "parameters": {"level": 1.2}},
            {"id": "key-1", "type": "chroma",
             "parameters": {"key": "#00ff00", "variance": 0.2}},
        ]
        effects = self.compile()["tracks"][0]["clips"][0]["effects"]
        self.assertEqual([effect["type"] for effect in effects],
                         ["brightness", "chroma"])

    def test_compiles_advanced_chroma_with_ffmpeg_similarity_and_blend(self):
        self.project["tracks"][0]["clips"][0]["effects"] = [{
            "id": "key-advanced", "type": "chroma",
            "parameters": {"key": "#00ff00", "similarity": 0.18, "blend": 0.07},
        }]
        effect = self.compile()["tracks"][0]["clips"][0]["effects"][0]
        self.assertEqual(effect, {
            "type": "avfilter.colorkey", "color": "#00ff00",
            "similarity": 0.18, "blend": 0.07,
        })

    def test_chroma_advanced_parameters_reject_out_of_range(self):
        for parameters in (
            {"similarity": 1.2}, {"blend": -0.1},
        ):
            self.project["tracks"][0]["clips"][0]["effects"] = [{
                "id": "key-invalid", "type": "chroma", "parameters": parameters,
            }]
            with self.subTest(parameters=parameters), self.assertRaises((MltRenderError, ProjectValidationError)):
                self.compile()

    def test_compiles_contrast_and_saturation_allowlisted_effects(self):
        self.project["tracks"][0]["clips"][0]["effects"] = [
            {"id": "contrast-1", "type": "contrast", "parameters": {"value": 1.5}},
            {"id": "saturation-1", "type": "saturation", "parameters": {"value": 1.8}},
        ]
        effects = self.compile()["tracks"][0]["clips"][0]["effects"]
        self.assertEqual([item["type"] for item in effects], ["avfilter.eq", "avfilter.eq"])
        self.assertEqual(effects[0]["contrast"], 1.5)
        self.assertEqual(effects[0]["saturation"], 1.0)
        self.assertEqual(effects[1]["contrast"], 1.0)
        self.assertEqual(effects[1]["saturation"], 1.8)

    def test_rejects_out_of_range_contrast_and_saturation(self):
        for effect_type, value in (("contrast", 5.0), ("saturation", 4.0)):
            with self.subTest(effect_type=effect_type):
                self.project["tracks"][0]["clips"][0]["effects"] = [
                    {"id": "bad-effect", "type": effect_type, "parameters": {"value": value}},
                ]
                with self.assertRaisesRegex(MltRenderError, "must be between"):
                    self.compile()

    def test_disabled_effect_is_not_rendered(self):
        self.project["tracks"][0]["clips"][0]["effects"] = [
            {"id": "bright-1", "type": "brightness", "enabled": False,
             "parameters": {"level": 1.2}},
        ]
        self.assertEqual(self.compile()["tracks"][0]["clips"][0]["effects"], [])

    def test_rejects_non_allowlisted_effect(self):
        self.project["tracks"][0]["clips"][0]["effects"] = [
            {"id": "volume-1", "type": "volume",
             "parameters": {"level": 0.5}},
        ]
        with self.assertRaisesRegex(MltRenderError, "allowlist"):
            self.compile()

    def test_rejects_invalid_brightness_value(self):
        self.project["tracks"][0]["clips"][0]["effects"] = [
            {"id": "bright-1", "type": "brightness",
             "parameters": {"level": 99}},
        ]
        with self.assertRaisesRegex(MltRenderError, "between 0 and 15"):
            self.compile()

    def test_compiles_static_transform_to_affine_rectangle(self):
        self.project["tracks"][0]["clips"][0]["transform"] = {
            "position": {"x": 10, "y": -5},
            "scale": {"x": 0.5, "y": 0.5},
            "rotation_deg": 15,
            "opacity": 0.75,
        }
        transform = self.compile()["tracks"][0]["clips"][0]["transform"]
        self.assertEqual(transform["rect"], "90.000/55.000:160.000x120.000:1.000")
        self.assertEqual(transform["opacity_alpha"], "0.750")
        self.assertTrue(transform["opacity_enabled"])
        self.assertEqual(transform["rotation"], 15.0)
        self.assertFalse(transform["animated"])

    def test_compiles_linear_zoom_keyframes(self):
        self.project["tracks"][0]["clips"][0]["keyframes"] = [
            {"property": "scale_x", "time_us": 0, "value": 0.5},
            {"property": "scale_y", "time_us": 0, "value": 0.5},
            {"property": "scale_x", "time_us": 1_600_000, "value": 1.0},
            {"property": "scale_y", "time_us": 1_600_000, "value": 1.0},
        ]
        transform = self.compile()["tracks"][0]["clips"][0]["transform"]
        self.assertTrue(transform["animated"])
        self.assertIn("40=0.000/0.000:320.000x240.000:1.000", transform["rect"])
        self.assertTrue(transform["rect"].startswith("0=80.000/60.000:160.000x120.000:1.000"))

    def test_compiles_position_rotation_and_opacity_keyframes(self):
        self.project["tracks"][0]["clips"][0]["keyframes"] = [
            {"property": "position_x", "time_us": 0, "value": -80},
            {"property": "position_x", "time_us": 1_600_000, "value": 80},
            {"property": "rotation_deg", "time_us": 0, "value": 0},
            {"property": "rotation_deg", "time_us": 1_600_000, "value": 45},
            {"property": "opacity", "time_us": 0, "value": 1},
            {"property": "opacity", "time_us": 1_600_000, "value": 0.2},
        ]
        transform = self.compile()["tracks"][0]["clips"][0]["transform"]
        self.assertTrue(transform["animated"])
        self.assertTrue(transform["rect"].startswith("0=-80.000/0.000:320.000x240.000:1.000"))
        self.assertIn("40=80.000/0.000:320.000x240.000:1.000", transform["rect"])
        self.assertTrue(transform["opacity_alpha"].startswith("0=1.000;"))
        self.assertIn("40=0.200", transform["opacity_alpha"])
        self.assertTrue(transform["opacity_enabled"])
        self.assertIn("0=0.000000", transform["rotation"])
        self.assertIn("40=45.000000", transform["rotation"])
        self.assertTrue(transform["rotation_animated"])

    def test_compiles_static_opacity_as_normalized_mlt_mix(self):
        self.project["tracks"][0]["clips"][0]["transform"] = {
            "position": {"x": 0, "y": 0},
            "scale": {"x": 1, "y": 1},
            "rotation_deg": 0,
            "opacity": 0.25,
        }
        transform = self.compile()["tracks"][0]["clips"][0]["transform"]
        self.assertTrue(transform["rect"].endswith(":1.000"))
        self.assertEqual(transform["opacity_alpha"], "0.250")
        self.assertTrue(transform["opacity_enabled"])

    def test_compiles_eased_keyframes(self):
        self.project["tracks"][0]["clips"][0]["keyframes"] = [
            {"property": "scale_x", "time_us": 0, "value": 0.5,
             "interpolation": "ease_in"},
            {"property": "scale_x", "time_us": 1_600_000, "value": 1.0},
        ]
        transform = self.compile()["tracks"][0]["clips"][0]["transform"]
        # At half time, cubic ease-in is 0.125 progress, not linear 0.5.
        self.assertIn("20=70.000/0.000:180.000x240.000:1.000", transform["rect"])

    def test_compiles_custom_bezier_keyframes(self):
        self.project["tracks"][0]["clips"][0]["keyframes"] = [
            {"property": "scale_x", "time_us": 0, "value": 0.5,
             "interpolation": "bezier",
             "bezier": {"x1": 0.42, "y1": 0.0, "x2": 0.58, "y2": 1.0}},
            {"property": "scale_x", "time_us": 1_600_000, "value": 1.0},
        ]
        transform = self.compile()["tracks"][0]["clips"][0]["transform"]
        self.assertTrue(transform["animated"])
        self.assertIn("20=", transform["rect"])


    def test_compiles_audio_volume_keyframes(self):
        self.add_audio_track()
        self.project["tracks"][-1]["clips"][0]["keyframes"] = [
            {"property": "volume_db", "time_us": 0, "value": 0.0},
            {"property": "volume_db", "time_us": 1_000_000, "value": -24.0},
        ]
        planned = self.compile()["tracks"][1]["clips"][0]
        self.assertTrue(planned["audio_keyframes"].startswith("0=1.000000000;"))
        self.assertIn("25=0.063095734", planned["audio_keyframes"])
        self.assertTrue(planned["audio_keyframes"].endswith("49=0.063095734"))

    def test_rejects_visual_keyframes_on_audio_track(self):
        self.add_audio_track()
        self.project["tracks"][-1]["clips"][0]["keyframes"] = [
            {"property": "position_x", "time_us": 0, "value": 10.0}
        ]
        with self.assertRaisesRegex(MltRenderError, "volume_db and playback_rate keyframes only"):
            self.compile()


    def test_compiles_audio_speed_curve_and_preserve_pitch_setting(self):
        self.add_audio_track()
        self.project["assets"][-1]["duration_us"] = 3_000_000
        clip = self.project["tracks"][-1]["clips"][0]
        clip["source_out_us"] = 3_000_000
        clip["preserve_pitch"] = True
        clip["keyframes"] = [
            {"property": "playback_rate", "time_us": 0, "value": 1.0},
            {"property": "playback_rate", "time_us": 1_999_999, "value": 2.0},
        ]
        plan = self.compile()
        audio = next(track for track in plan["tracks"] if track["type"] == "audio")
        planned = audio["clips"][0]
        self.assertEqual(len(planned["speed_segments"]), 50)
        self.assertTrue(planned["preserve_pitch"])

    def test_compiles_constant_double_speed_clip(self):
        clip = self.project["tracks"][0]["clips"][0]
        clip["playback_rate"] = 2.0
        clip["source_out_us"] = 4_000_000
        planned = self.compile()["tracks"][0]["clips"][0]
        self.assertEqual(planned["playback_rate"], 2.0)
        self.assertEqual(planned["source_in_frame"], 0)
        self.assertEqual(planned["source_out_frame"], 99)
        self.assertEqual(planned["render_in_frame"], 0)
        self.assertEqual(planned["render_out_frame"], 49)

    def test_compiles_constant_half_speed_clip(self):
        clip = self.project["tracks"][0]["clips"][0]
        clip["playback_rate"] = 0.5
        clip["source_out_us"] = 1_000_000
        planned = self.compile()["tracks"][0]["clips"][0]
        self.assertEqual(planned["playback_rate"], 0.5)
        self.assertEqual(planned["render_in_frame"], 0)
        self.assertEqual(planned["render_out_frame"], 49)

    def test_compiles_keyframed_speed_curve_into_contiguous_segments(self):
        clip = self.project["tracks"][0]["clips"][0]
        clip["source_out_us"] = 3_000_000
        clip["keyframes"] = [
            {"property": "playback_rate", "time_us": 0, "value": 1.0},
            {"property": "playback_rate", "time_us": 1_999_999, "value": 2.0},
        ]
        planned = self.compile()["tracks"][0]["clips"][0]
        segments = planned["speed_segments"]
        self.assertEqual(len(segments), 50)
        self.assertEqual(sum(item["duration_frames"] for item in segments), 50)
        self.assertAlmostEqual(
            sum(item["playback_rate"] * item["duration_frames"] for item in segments),
            75.0,
            delta=0.1,
        )
        self.assertAlmostEqual(segments[0]["playback_rate"], 1.01, delta=0.02)
        self.assertGreater(segments[-1]["playback_rate"], 1.98)
        self.assertEqual(segments[0]["output_start_frame"], 0)
        self.assertEqual(segments[-1]["output_start_frame"], 49)

    def test_rejects_speed_curve_combined_with_animated_visual_transform(self):
        clip = self.project["tracks"][0]["clips"][0]
        clip["keyframes"] = [
            {"property": "playback_rate", "time_us": 0, "value": 1.0},
            {"property": "playback_rate", "time_us": 1_000_000, "value": 2.0},
            {"property": "scale_x", "time_us": 0, "value": 1.0},
            {"property": "scale_x", "time_us": 1_000_000, "value": 1.5},
        ]
        clip["source_out_us"] = 3_000_000
        with self.assertRaisesRegex(MltRenderError, "cannot yet be combined"):
            self.compile()

    def test_rejects_invalid_source_range_for_playback_speed(self):
        clip = self.project["tracks"][0]["clips"][0]
        clip["playback_rate"] = 2.0
        clip["source_out_us"] = 2_000_000
        with self.assertRaisesRegex(MltRenderError, "does not match the integrated playback speed curve"):
            self.compile()

    def test_rejects_overlapping_clips_on_same_track(self):
        second = dict(self.project["tracks"][0]["clips"][0])
        second["id"] = "clip-overlap"
        second["start_us"] = 1_000_000
        self.project["tracks"][0]["clips"].append(second)
        with self.assertRaisesRegex(MltRenderError, "overlap"):
            self.compile()

    def add_audio_track(self, *, muted=False, solo=False):
        self.project["assets"].append({
            "id": "asset-audio", "media_type": "audio", "file_name": "music.wav",
            "storage_key": "music.wav", "size_bytes": 8, "duration_us": 2_000_000,
        })
        (self.root / "music.wav").write_bytes(b"12345678")
        self.project["tracks"].append({
            "id": "track-audio", "type": "audio", "name": "Music", "order": 1,
            "muted": muted,
            "solo": solo,
            "clips": [{
                "id": "clip-audio", "kind": "audio", "media_id": "asset-audio",
                "start_us": 0, "duration_us": 2_000_000, "source_in_us": 0,
                "source_out_us": 2_000_000, "playback_rate": 1, "effects": [],
                "keyframes": [],
            }],
        })

    def test_compiles_an_independent_audio_track(self):
        self.add_audio_track()
        plan = self.compile()
        audio = [track for track in plan["tracks"] if track["type"] == "audio"]
        self.assertEqual(len(audio), 1)
        self.assertEqual(audio[0]["clips"][0]["duration_frames"], 50)

    def test_muted_audio_track_is_skipped(self):
        self.add_audio_track(muted=True)
        plan = self.compile()
        self.assertEqual([track["type"] for track in plan["tracks"]], ["video"])

    def test_muted_video_track_remains_visible_but_is_marked_muted(self):
        self.project["tracks"][0]["muted"] = True
        plan = self.compile()
        self.assertTrue(plan["tracks"][0]["muted"])

    def test_solo_audio_track_keeps_picture_and_suppresses_other_audio(self):
        self.add_audio_track(solo=True)
        plan = self.compile()
        video = next(track for track in plan["tracks"] if track["type"] == "video")
        audio = next(track for track in plan["tracks"] if track["type"] == "audio")
        self.assertTrue(video["muted"])
        self.assertTrue(audio["solo"])
        self.assertEqual([track["id"] for track in plan["tracks"]],
                         ["track-main", "track-audio"])

    def test_solo_visual_track_hides_other_visuals_but_keeps_music(self):
        self.add_audio_track()
        overlay = {
            "id": "track-overlay", "type": "overlay", "name": "Overlay",
            "order": 2, "solo": False,
            "clips": [{
                "id": "clip-overlay", "kind": "video", "media_id": "asset-video",
                "start_us": 0, "duration_us": 1_000_000,
                "source_in_us": 0, "source_out_us": 1_000_000,
                "playback_rate": 1, "effects": [], "keyframes": [],
            }],
        }
        self.project["tracks"].append(overlay)
        self.project["tracks"][0]["solo"] = True
        plan = self.compile()
        self.assertEqual(
            [track["id"] for track in plan["tracks"]],
            ["track-main", "track-audio"],
        )
        self.assertFalse(next(track for track in plan["tracks"]
                              if track["type"] == "video")["muted"])

    def test_solo_disabled_audio_track_does_not_activate_audio_solo(self):
        self.add_audio_track(solo=True)
        self.project["tracks"][1]["enabled"] = False
        plan = self.compile()
        self.assertEqual([track["id"] for track in plan["tracks"]], ["track-main"])
        self.assertFalse(plan["tracks"][0]["muted"])

    def test_compiles_audio_gain_and_fade_allowlisted_effects(self):
        self.add_audio_track()
        self.project["tracks"][1]["clips"][0]["effects"] = [
            {"id": "gain-1", "type": "gain", "parameters": {"gain_db": -6}},
            {"id": "fade-1", "type": "fade", "parameters": {
                "fade_in_us": 300_000, "fade_out_us": 400_000,
            }},
        ]
        plan = self.compile()
        effects = plan["tracks"][1]["clips"][0]["effects"]
        self.assertEqual(effects, [
            {"type": "avfilter.volume", "volume": "0.501187234"},
            {"type": "avfilter.afade", "direction": "in", "start_time": "0.000000",
             "duration": "0.300000", "curve": "qsin"},
            {"type": "avfilter.afade", "direction": "out", "start_time": "1.600000",
             "duration": "0.400000", "curve": "qsin"},
        ])

    def test_rejects_audio_gain_outside_safe_range(self):
        self.add_audio_track()
        self.project["tracks"][1]["clips"][0]["effects"] = [{
            "id": "gain-1", "type": "gain", "parameters": {"gain_db": 30},
        }]
        with self.assertRaisesRegex(MltRenderError, "between -96 and 24"):
            self.compile()

    def test_rejects_audio_fades_longer_than_clip(self):
        self.add_audio_track()
        self.project["tracks"][1]["clips"][0]["effects"] = [{
            "id": "fade-1", "type": "fade", "parameters": {
                "fade_in_us": 1_500_000, "fade_out_us": 600_000,
            },
        }]
        with self.assertRaisesRegex(MltRenderError, "cannot exceed"):
            self.compile()

    def add_dissolve_pair(self):
        second = dict(self.project["tracks"][0]["clips"][0])
        second.update({
            "id": "clip-next", "start_us": 1_600_000,
            "duration_us": 1_200_000, "source_in_us": 2_000_000,
            "source_out_us": 3_200_000,
        })
        self.project["tracks"][0]["clips"].append(second)
        self.project["transitions"] = [{
            "id": "transition-1", "type": "dissolve",
            "from_clip_id": "clip-main", "to_clip_id": "clip-next",
            "duration_us": 400_000, "parameters": {},
        }]

    def test_compiles_adjacent_clip_dissolve(self):
        self.add_dissolve_pair()
        plan = self.compile()
        transition = plan["tracks"][0]["transitions"][0]
        self.assertEqual(transition["from_clip_id"], "clip-main")
        self.assertEqual(transition["to_clip_id"], "clip-next")
        self.assertEqual(transition["duration_frames"], 10)
        self.assertEqual(plan["total_frames"], 70)

    def test_compiles_horizontal_wipe(self):
        self.add_dissolve_pair()
        self.project["transitions"][0]["type"] = "wipe"
        self.project["transitions"][0]["parameters"] = {"direction": "left_to_right", "softness": 0.12}
        transition = self.compile()["tracks"][0]["transitions"][0]
        self.assertEqual(transition["type"], "wipe")
        self.assertEqual(transition["parameters"], {"direction": "left_to_right", "softness": 0.12})

    def test_compiles_left_to_right_wipe_parameters(self):
        self.add_dissolve_pair()
        self.project["transitions"][0]["type"] = "wipe"
        self.project["transitions"][0]["parameters"] = {
            "direction": "left_to_right", "softness": 0.12
        }
        parameters = self.compile()["tracks"][0]["transitions"][0]["parameters"]
        self.assertEqual(parameters, {"direction": "left_to_right", "softness": 0.12})

    def test_compiles_reverse_horizontal_wipe_defaults(self):
        self.add_dissolve_pair()
        self.project["transitions"][0]["type"] = "wipe"
        self.project["transitions"][0]["parameters"] = {"direction": "right_to_left"}
        parameters = self.compile()["tracks"][0]["transitions"][0]["parameters"]
        self.assertEqual(parameters["direction"], "right_to_left")
        self.assertEqual(parameters["softness"], 0.08)

    def test_rejects_invalid_wipe_direction(self):
        self.add_dissolve_pair()
        self.project["transitions"][0]["type"] = "wipe"
        self.project["transitions"][0]["parameters"] = {"direction": "diagonal"}
        with self.assertRaisesRegex(MltRenderError, "wipe.direction"):
            self.compile()

    def test_rejects_invalid_wipe_softness(self):
        self.add_dissolve_pair()
        self.project["transitions"][0]["type"] = "wipe"
        self.project["transitions"][0]["parameters"] = {"softness": 1.5}
        with self.assertRaisesRegex(MltRenderError, "wipe.softness"):
            self.compile()

    def test_rejects_unknown_wipe_parameter(self):
        self.add_dissolve_pair()
        self.project["transitions"][0]["type"] = "wipe"
        self.project["transitions"][0]["parameters"] = {"custom_resource": "/tmp/other.pgm"}
        with self.assertRaisesRegex(MltRenderError, "Unsupported wipe parameter"):
            self.compile()

    def test_rejects_unsupported_transition_type(self):
        self.add_dissolve_pair()
        self.project["transitions"][0]["type"] = "fade"
        with self.assertRaisesRegex(MltRenderError, "Only dissolve and wipe"):
            self.compile()

    def test_rejects_dissolve_duration_that_does_not_match_overlap(self):
        self.add_dissolve_pair()
        self.project["transitions"][0]["duration_us"] = 200_000
        with self.assertRaisesRegex(MltRenderError, "exactly match"):
            self.compile()

    def test_rejects_cross_track_dissolve(self):
        second = dict(self.project["tracks"][0]["clips"][0])
        second.update({
            "id": "clip-other", "start_us": 1_600_000,
            "duration_us": 1_200_000, "source_in_us": 2_000_000,
            "source_out_us": 3_200_000,
        })
        self.project["tracks"].append({
            "id": "track-overlay", "type": "overlay", "name": "Overlay",
            "order": 1, "clips": [second],
        })
        self.project["transitions"] = [{
            "id": "transition-1", "type": "dissolve",
            "from_clip_id": "clip-main", "to_clip_id": "clip-other",
            "duration_us": 400_000, "parameters": {},
        }]
        with self.assertRaisesRegex(MltRenderError, "same visual track"):
            self.compile()


    def test_rejects_missing_asset_file(self):
        (self.root / "source.mp4").unlink()
        with self.assertRaises((FileNotFoundError, MltRenderError)):
            self.compile()

    def test_rejects_absolute_storage_path(self):
        self.project["assets"][0]["storage_key"] = "/etc/passwd"
        with self.assertRaises(Exception):
            self.compile()

if __name__ == "__main__":
    unittest.main()



class FramingRenderPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_compiles_framing_without_a_manual_transform(self):
        self.project["tracks"][0]["clips"][0]["framing"] = {
            "mode": "fit",
            "horizontal_alignment": "right",
            "vertical_alignment": "top",
        }
        from unittest.mock import patch

        with patch("mlt_engine.renderer._probe_media_dimensions", return_value=(320, 240)):
            transform = compile_render_plan(self.project, self.root)["tracks"][0]["clips"][0]["transform"]
        self.assertIsNotNone(transform)
        self.assertEqual(transform["framing"], {
            "mode": "fit",
            "horizontal_alignment": "right",
            "vertical_alignment": "top",
        })

    def test_fill_framing_computes_cover_rectangle_from_source_dimensions(self):
        from mlt_engine.renderer import _compile_clip_transform

        clip = {
            "framing": {
                "mode": "fill",
                "horizontal_alignment": "center",
                "vertical_alignment": "middle",
            },
            "keyframes": [],
        }
        transform = _compile_clip_transform(
            clip, 320, 180, 25, 1, 25,
            source_dimensions=(320, 240),
        )
        self.assertEqual(transform["rect"], "0.000/-30.000:320.000x240.000:1.000")

    def test_fit_framing_computes_contain_rectangle_from_source_dimensions(self):
        from mlt_engine.renderer import _compile_clip_transform

        transform = _compile_clip_transform(
            {
                "framing": {
                    "mode": "fit",
                    "horizontal_alignment": "center",
                    "vertical_alignment": "middle",
                },
                "keyframes": [],
            },
            320, 180, 25, 1, 25,
            source_dimensions=(320, 240),
        )
        self.assertEqual(transform["rect"], "40.000/0.000:240.000x180.000:1.000")

    def test_fit_framing_fails_closed_without_source_dimensions(self):
        from mlt_engine.renderer import _compile_clip_transform

        with self.assertRaisesRegex(MltRenderError, "Fit framing requires readable source"):
            _compile_clip_transform(
                {"framing": {"mode": "fit"}, "keyframes": []},
                320, 180, 25, 1, 25,
            )

    def test_fill_framing_fails_closed_without_source_dimensions(self):
        from mlt_engine.renderer import _compile_clip_transform

        with self.assertRaisesRegex(MltRenderError, "source width and height"):
            _compile_clip_transform(
                {"framing": {"mode": "fill"}, "keyframes": []},
                320, 180, 25, 1, 25,
            )

    def test_project_model_rejects_malformed_framing_alignment(self):
        for key, value in (("horizontal_alignment", []), ("vertical_alignment", {})):
            with self.subTest(key=key):
                self.project["tracks"][0]["clips"][0]["framing"] = {
                    "mode": "fit", key: value,
                }
                with self.assertRaisesRegex(ValueError, f"framing.{key}"):
                    compile_render_plan(self.project, self.root)

    def test_project_model_rejects_unknown_framing_mode(self):
        self.project["tracks"][0]["clips"][0]["framing"] = {"mode": "smart_crop"}
        with self.assertRaisesRegex(ValueError, "framing.mode is unsupported"):
            compile_render_plan(self.project, self.root)


class FramingFilterTests(unittest.TestCase):
    class RecordingFilter:
        def __init__(self):
            self.settings = {}

        def is_valid(self):
            return True

        def set(self, name, value):
            self.settings[name] = value

    class RecordingMlt:
        def __init__(self):
            self.filter = FramingFilterTests.RecordingFilter()

        def Filter(self, profile, service):
            if service != "affine":
                raise AssertionError(f"Unexpected filter service: {service}")
            return self.filter

    class RecordingProducer:
        def __init__(self):
            self.filters = []

        def attach(self, filter_instance):
            self.filters.append(filter_instance)

    def test_fit_fill_and_stretch_compile_to_documented_affine_flags(self):
        expected = {
            "fit": (1, 0),
            "fill": (1, 0),
            "stretch": (1, 1),
        }
        for mode, (fill, distort) in expected.items():
            with self.subTest(mode=mode):
                mlt = self.RecordingMlt()
                producer = self.RecordingProducer()
                _apply_clip_transform(
                    mlt, object(), producer, {
                        "rect": "0.000/0.000:320.000x180.000:1.000",
                        "rotation": 0.0,
                        "opacity_enabled": False,
                        "framing": {
                            "mode": mode,
                            "horizontal_alignment": "center",
                            "vertical_alignment": "middle",
                        },
                    },
                )
                settings = mlt.filter.settings
                self.assertEqual(settings["transition.fill"], fill)
                self.assertEqual(settings["transition.distort"], distort)
                self.assertEqual(settings["transition.halign"], "center")
                self.assertEqual(settings["transition.valign"], "middle")


class ManualCropRenderPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_compiles_normalized_manual_crop_to_source_space_affine_rect(self):
        from unittest.mock import patch

        self.project["tracks"][0]["clips"][0]["crop"] = {
            "x": 0.25, "y": 0.25, "width": 0.5, "height": 0.5,
        }
        with patch("mlt_engine.renderer._probe_media_dimensions", return_value=(320, 240)):
            clip = compile_render_plan(self.project, self.root)["tracks"][0]["clips"][0]
        self.assertEqual(clip["transform"]["rect"], "-160.000/-120.000:640.000x480.000:1.000")
        self.assertEqual(clip["transform"]["crop"], {
            "x": 0.25, "y": 0.25, "width": 0.5, "height": 0.5,
        })

    def test_manual_crop_fails_closed_without_readable_source_dimensions(self):
        from mlt_engine.renderer import _compile_clip_transform

        with self.assertRaisesRegex(MltRenderError, "Manual crop requires readable source"):
            _compile_clip_transform(
                {
                    "crop": {"x": 0.1, "y": 0.1, "width": 0.8, "height": 0.8},
                    "keyframes": [],
                },
                320, 240, 25, 1, 50,
            )

    def test_manual_crop_compiles_to_centered_cover_affine_filter(self):
        mlt = FramingFilterTests.RecordingMlt()
        producer = FramingFilterTests.RecordingProducer()
        _apply_clip_transform(
            mlt, object(), producer, {
                "rect": "-160.000/-120.000:640.000x480.000:1.000",
                "rotation": 0.0,
                "opacity_enabled": False,
                "crop": {"x": 0.25, "y": 0.25, "width": 0.5, "height": 0.5},
            },
        )
        settings = mlt.filter.settings
        self.assertEqual(settings["transition.fill"], 1)
        self.assertEqual(settings["transition.distort"], 0)
        self.assertEqual(settings["transition.halign"], "center")
        self.assertEqual(settings["transition.valign"], "middle")


class TransformFlipTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_render_plan_retains_horizontal_and_vertical_flip_flags(self):
        self.project["tracks"][0]["clips"][0]["transform"] = {
            "position": {"x": 0, "y": 0},
            "scale": {"x": 1, "y": 1},
            "rotation_deg": 0,
            "opacity": 1,
            "flip_horizontal": True,
            "flip_vertical": True,
        }
        transform = compile_render_plan(self.project, self.root)["tracks"][0]["clips"][0]["transform"]
        self.assertTrue(transform["flip_horizontal"])
        self.assertTrue(transform["flip_vertical"])

    def test_horizontal_flip_preserves_the_original_manual_crop_selection(self):
        from unittest.mock import patch

        clip = self.project["tracks"][0]["clips"][0]
        clip["crop"] = {"x": 0.1, "y": 0.1, "width": 0.2, "height": 0.8}
        clip["transform"] = {
            "position": {"x": 0, "y": 0},
            "scale": {"x": 1, "y": 1},
            "rotation_deg": 0,
            "opacity": 1,
            "flip_horizontal": True,
            "flip_vertical": False,
        }
        with patch("mlt_engine.renderer._probe_media_dimensions", return_value=(320, 240)):
            transform = compile_render_plan(self.project, self.root)["tracks"][0]["clips"][0]["transform"]
        self.assertEqual(transform["rect"], "-1120.000/-480.000:1600.000x1200.000:1.000")
        self.assertTrue(transform["flip_horizontal"])

    def test_mlt_flip_filters_are_attached_before_the_affine_transform(self):
        class Filter:
            def __init__(self, service):
                self.service = service
                self.settings = {}

            def is_valid(self):
                return True

            def set(self, key, value):
                self.settings[key] = value

        class Mlt:
            def __init__(self):
                self.filters = []

            def Filter(self, profile, service):
                item = Filter(service)
                self.filters.append(item)
                return item

        class Producer:
            def __init__(self):
                self.filters = []

            def attach(self, item):
                self.filters.append(item)

        mlt = Mlt()
        producer = Producer()
        _apply_clip_transform(mlt, object(), producer, {
            "rect": "0.000/0.000:320.000x240.000:1.000",
            "rotation": 0.0,
            "opacity_enabled": False,
            "flip_horizontal": True,
            "flip_vertical": True,
        })
        self.assertEqual(
            [item.service for item in producer.filters],
            ["avfilter.hflip", "avfilter.vflip", "affine"],
        )

    def test_missing_mlt_flip_filter_is_rejected(self):
        class Filter:
            def __init__(self, service):
                self.service = service

            def is_valid(self):
                return self.service != "avfilter.hflip"

        class Mlt:
            def Filter(self, profile, service):
                return Filter(service)

        class Producer:
            def attach(self, item):
                raise AssertionError("Invalid filter must not be attached.")

        with self.assertRaisesRegex(MltRenderError, "avfilter.hflip"):
            _apply_clip_transform(mlt=Mlt(), profile=object(), producer=Producer(), transform={
                "rect": "0.000/0.000:320.000x240.000:1.000",
                "rotation": 0.0,
                "opacity_enabled": False,
                "flip_horizontal": True,
                "flip_vertical": False,
            })


class RotationPivotRenderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_non_centre_pivot_compensates_affine_rect_before_rotation(self):
        self.project["tracks"][0]["clips"][0]["transform"] = {
            "position": {"x": 0, "y": 0},
            "scale": {"x": 1, "y": 1},
            "rotation_deg": 90,
            "opacity": 1,
            "anchor_x": 0,
            "anchor_y": 0.5,
        }
        transform = compile_render_plan(self.project, self.root)["tracks"][0]["clips"][0]["transform"]
        self.assertEqual(transform["rect"], "-160.000/160.000:320.000x240.000:1.000")

    def test_default_centre_pivot_keeps_existing_rotation_geometry(self):
        self.project["tracks"][0]["clips"][0]["transform"] = {
            "position": {"x": 0, "y": 0},
            "scale": {"x": 1, "y": 1},
            "rotation_deg": 90,
            "opacity": 1,
            "anchor_x": 0.5,
            "anchor_y": 0.5,
        }
        transform = compile_render_plan(self.project, self.root)["tracks"][0]["clips"][0]["transform"]
        self.assertEqual(transform["rect"], "0.000/0.000:320.000x240.000:1.000")


class RippleInsertRenderPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_ripple_inserted_clip_renders_before_shifted_clips_on_its_track(self):
        track = self.project["tracks"][0]
        existing = track["clips"][0]
        existing["start_us"] = 1_000_000
        track["clips"].append({
            "id": "inserted-clip",
            "kind": "video",
            "media_id": "asset-video",
            "start_us": 0,
            "duration_us": 1_000_000,
            "source_in_us": 0,
            "source_out_us": 1_000_000,
            "playback_rate": 1.0,
            "effects": [],
            "keyframes": [],
        })
        planned = compile_render_plan(self.project, self.root)["tracks"][0]["clips"]
        self.assertEqual([item["id"] for item in planned], ["inserted-clip", existing["id"]])
        self.assertEqual([item["start_frame"] for item in planned], [0, 25])
        self.assertEqual([item["duration_frames"] for item in planned], [25, 50])


class SlipEditRenderPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_slipped_clip_renders_the_new_source_window_without_timeline_change(self):
        clip = self.project["tracks"][0]["clips"][0]
        clip["source_in_us"] = 500_000
        clip["source_out_us"] = 2_500_000
        plan_clip = compile_render_plan(self.project, self.root)["tracks"][0]["clips"][0]
        self.assertEqual(plan_clip["source_in_frame"], 13)
        self.assertEqual(plan_clip["source_out_frame"], 62)
        self.assertEqual(plan_clip["start_frame"], 0)
        self.assertEqual(plan_clip["duration_frames"], 50)


class ClipSourceReplacementRenderPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_replaced_clip_render_plan_points_to_the_new_media_asset(self):
        replacement = self.root / "replacement.mp4"
        replacement.write_bytes(b"replacement video source")
        self.project["assets"].append({
            "id": "asset-replacement",
            "media_type": "video",
            "file_name": "replacement.mp4",
            "storage_key": "replacement.mp4",
            "size_bytes": replacement.stat().st_size,
            "duration_us": 8_000_000,
        })
        clip = self.project["tracks"][0]["clips"][0]
        clip["media_id"] = "asset-replacement"
        plan_clip = compile_render_plan(self.project, self.root)["tracks"][0]["clips"][0]
        self.assertEqual(plan_clip["media_id"], "asset-replacement")
        self.assertEqual(plan_clip["path"], replacement.resolve())


class TrackVisibilityRenderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_render_plan_keeps_invisible_visual_track_audio_unmuted(self):
        self.project["tracks"][0]["visible"] = False
        track = compile_render_plan(self.project, self.root)["tracks"][0]
        self.assertFalse(track["visible"])
        self.assertFalse(track["muted"])

    def test_mlt_hide_flags_keep_visual_visibility_and_audio_mute_independent(self):
        from mlt_engine.renderer import _playlist_hide_flags

        self.assertEqual(_playlist_hide_flags({
            "type": "video", "visible": True, "muted": False,
        }), 0)
        self.assertEqual(_playlist_hide_flags({
            "type": "video", "visible": False, "muted": False,
        }), 1)
        self.assertEqual(_playlist_hide_flags({
            "type": "video", "visible": True, "muted": True,
        }), 2)
        self.assertEqual(_playlist_hide_flags({
            "type": "video", "visible": False, "muted": True,
        }), 3)
        self.assertEqual(_playlist_hide_flags({
            "type": "audio", "visible": True, "muted": False,
        }), 1)
        self.assertEqual(_playlist_hide_flags({
            "type": "audio", "visible": True, "muted": True,
        }), 3)


class GeneratedFreezeFrameMltRenderTests(unittest.TestCase):
    """Exercise extraction -> timeline hold -> real MLT render -> decoded pixels."""
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()


    @unittest.skipUnless(
        importlib.util.find_spec("mlt7") is not None
        and shutil.which("ffmpeg")
        and shutil.which("ffprobe"),
        "The real MLT/FFmpeg runtime is not installed.",
    )
    def test_generated_freeze_frame_is_visible_for_the_full_hold_duration(self):
        import json
        import subprocess
        from project_tool_executor import ProjectToolExecutor
        from mlt_engine.renderer import render_project

        root = self.root
        base = root / "source.mp4"
        freeze_source = root / "freeze-source.mp4"
        output = root / "freeze-frame-hold-render.mp4"

        def make_colour_video(path, colour, duration):
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i",
                f"color=c={colour}:s=320x240:r=25:d={duration}",
                "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path),
            ], check=True, capture_output=True, text=True, timeout=120)

        make_colour_video(base, "blue", 3)
        make_colour_video(freeze_source, "red", 2)
        self.project["assets"][0].update({
            "size_bytes": base.stat().st_size, "duration_us": 3_000_000,
        })
        main_clip = self.project["tracks"][0]["clips"][0]
        main_clip.update({"duration_us": 3_000_000, "source_out_us": 3_000_000})
        self.project["assets"].append({
            "id": "freeze-source", "media_type": "video",
            "file_name": freeze_source.name, "storage_key": freeze_source.name,
            "size_bytes": freeze_source.stat().st_size, "duration_us": 2_000_000,
        })
        self.project["tracks"].append({
            "id": "track-overlay", "type": "overlay", "name": "Freeze holds",
            "order": 1, "locked": False, "clips": [],
        })

        executor = ProjectToolExecutor(self.project, asset_root=root)
        result = executor.execute("timeline.create_freeze_frame", {
            "media_id": "freeze-source", "track_id": "track-overlay",
            "timestamp_us": 500_000, "start_us": 1_000_000,
            "duration_us": 1_500_000,
        })
        generated = result["results"][0]["result"]
        generated_asset = next(
            item for item in executor.get_project()["assets"]
            if item["id"] == generated["media_id"]
        )
        still_path = root / generated_asset["storage_key"]
        self.assertTrue(still_path.is_file())
        self.assertGreater(still_path.stat().st_size, 0)

        receipt = render_project(executor.get_project(), root, output, timeout_seconds=120)
        self.assertTrue(receipt["ok"])
        self.assertTrue(output.is_file())
        self.assertGreater(output.stat().st_size, 0)

        def centre_rgb(timestamp):
            decoded = subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-i", str(output), "-ss", f"{timestamp:.3f}",
                "-vf", "crop=20:20:150:110,scale=1:1:flags=area,format=rgb24",
                "-frames:v", "1", "-f", "rawvideo", "-",
            ], check=True, capture_output=True, timeout=60)
            self.assertEqual(len(decoded.stdout), 3)
            return tuple(decoded.stdout)

        before_hold = centre_rgb(0.5)
        during_hold = centre_rgb(1.25)
        near_hold_end = centre_rgb(2.4)
        after_hold = centre_rgb(2.7)
        self.assertGreater(before_hold[2], 150, f"Expected blue before hold, got {before_hold}")
        for timestamp, pixel in ((1.25, during_hold), (2.4, near_hold_end)):
            self.assertGreater(pixel[0], 150, f"Expected red freeze at {timestamp}s, got {pixel}")
            self.assertLess(pixel[1], 90, f"Unexpected green at {timestamp}s: {pixel}")
            self.assertLess(pixel[2], 90, f"Unexpected blue at {timestamp}s: {pixel}")
        self.assertGreater(after_hold[2], 150, f"Expected blue after hold, got {after_hold}")


class EditedCaptionMltRenderTests(unittest.TestCase):
    """Render a caption after editing it and inspect decoded output pixels."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    @unittest.skipUnless(
        importlib.util.find_spec("mlt7") is not None
        and shutil.which("ffmpeg")
        and shutil.which("ffprobe"),
        "The real MLT/FFmpeg runtime is not installed.",
    )
    def test_edited_caption_is_visible_in_a_real_render(self):
        import subprocess
        from project_tool_executor import ProjectToolExecutor
        from mlt_engine.renderer import render_project

        source = self.root / "source.mp4"
        original_output = self.root / "caption-before.mp4"
        edited_output = self.root / "caption-after.mp4"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=25:d=2",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
        ], check=True, capture_output=True, text=True, timeout=120)

        self.project["assets"][0].update({
            "size_bytes": source.stat().st_size,
            "duration_us": 2_000_000,
        })
        self.project["tracks"][0]["clips"][0].update({
            "duration_us": 2_000_000,
            "source_out_us": 2_000_000,
        })
        self.project["tracks"].append({
            "id": "captions", "type": "text", "name": "Captions",
            "order": 1, "locked": False, "clips": [{
                "id": "caption-one", "kind": "text",
                "start_us": 0, "duration_us": 2_000_000,
                "text": {
                    "content": "ORIGINAL CAPTION",
                    "family": "Sans", "size": 42, "weight": 700,
                    "fgcolour": "#FFFFFF", "olcolour": "#000000", "outline": 1,
                    "halign": "center", "valign": "middle",
                    "x_percent": 5, "y_percent": 35,
                    "width_percent": 90, "height_percent": 30,
                },
                "effects": [], "keyframes": [],
            }],
        })

        executor = ProjectToolExecutor(self.project, asset_root=self.root)
        before_receipt = render_project(executor.get_project(), self.root, original_output, timeout_seconds=120)
        self.assertTrue(before_receipt["ok"])
        executor.execute("text.update_clip", {
            "clip_id": "caption-one",
            "content": "CORRECTED CAPTION",
            "text_style": {"fgcolour": "#FFFF00"},
        })
        edited_caption = next(
            clip for track in executor.get_project()["tracks"]
            for clip in track["clips"] if clip["id"] == "caption-one"
        )
        self.assertEqual(edited_caption["text"]["content"], "CORRECTED CAPTION")
        self.assertEqual(edited_caption["text"]["fgcolour"], "#FFFF00")

        after_receipt = render_project(executor.get_project(), self.root, edited_output, timeout_seconds=120)
        self.assertTrue(after_receipt["ok"])

        def decoded_frame(path):
            result = subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-ss", "1.0", "-i", str(path),
                "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
            ], check=True, capture_output=True, timeout=60)
            self.assertEqual(len(result.stdout), 320 * 240 * 3)
            return result.stdout

        before_pixels = decoded_frame(original_output)
        after_pixels = decoded_frame(edited_output)
        self.assertGreater(
            sum(left != right for left, right in zip(before_pixels, after_pixels)),
            100,
            "Editing the caption should change the decoded rendered frame.",
        )
        yellow_glyph_pixels = sum(
            1 for red, green, blue in zip(after_pixels[0::3], after_pixels[1::3], after_pixels[2::3])
            if red > 150 and green > 150 and blue < 120
        )
        self.assertGreater(
            yellow_glyph_pixels, 20,
            "The edited caption's requested yellow text should be visible in the actual render.",
        )

    @unittest.skipUnless(
        importlib.util.find_spec("mlt7") is not None
        and shutil.which("ffmpeg")
        and shutil.which("ffprobe"),
        "The real MLT/FFmpeg runtime is not installed.",
    )
    def test_two_language_caption_tracks_render_only_during_their_own_cue_windows(self):
        import subprocess
        from mlt_engine.renderer import render_project

        source = self.root / "source.mp4"
        output = self.root / "bilingual-output.mp4"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=25:d=2",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
        ], check=True, capture_output=True, text=True, timeout=120)
        self.project["assets"][0].update({"size_bytes": source.stat().st_size, "duration_us": 2_000_000})
        self.project["tracks"][0]["clips"][0].update({"duration_us": 2_000_000, "source_out_us": 2_000_000})
        for track in self.project["tracks"]:
            if track["type"] == "text":
                track["clips"] = []
        self.project["tracks"].extend([
            {"id": "captions-en", "type": "text", "name": "English", "language": "en", "order": 1, "locked": False, "clips": [{
                "id": "caption-en", "kind": "text", "start_us": 0, "duration_us": 1_250_000,
                "text": {"content": "ENGLISH CAPTION", "size": 40, "weight": 700, "fgcolour": "#FFFF00", "x_percent": 5, "y_percent": 25, "width_percent": 90, "height_percent": 30},
                "effects": [], "keyframes": [],
            }]},
            {"id": "captions-fr", "type": "text", "name": "French", "language": "fr", "order": 2, "locked": False, "clips": [{
                "id": "caption-fr", "kind": "text", "start_us": 750_000, "duration_us": 1_000_000,
                "text": {"content": "FRENCH CAPTION", "size": 40, "weight": 700, "fgcolour": "#00FF00", "x_percent": 5, "y_percent": 65, "width_percent": 90, "height_percent": 30},
                "effects": [], "keyframes": [],
            }]},
        ])
        receipt = render_project(self.project, self.root, output, timeout_seconds=120)
        self.assertTrue(receipt["ok"])

        def colour_counts(timestamp):
            frame = subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", str(timestamp),
                "-i", str(output), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
            ], check=True, capture_output=True, timeout=60).stdout
            self.assertEqual(len(frame), 320 * 240 * 3)
            pixels = list(zip(frame[0::3], frame[1::3], frame[2::3]))
            yellow = sum(1 for red, green, blue in pixels if red > 150 and green > 150 and blue < 120)
            green = sum(1 for red, green, blue in pixels if green > 150 and red < 120 and blue < 120)
            return yellow, green

        english_frame = colour_counts(0.5)
        overlapping_frame = colour_counts(1.0)
        french_frame = colour_counts(1.5)
        self.assertGreater(english_frame[0], 20, "English track should render during its own cue window.")
        self.assertLess(english_frame[1], 5, "French track must not render before its cue window.")
        self.assertGreater(overlapping_frame[0], 20, "English track should remain visible during the overlap.")
        self.assertGreater(overlapping_frame[1], 20, "French track should also render during the overlap.")
        self.assertGreater(french_frame[1], 20, "French track should render during its own cue window.")
        self.assertLess(french_frame[0], 5, "English track must not render after its cue window.")


class VisualOverlayDiagnosticsTests(unittest.TestCase):
    def test_debug_diagnostics_are_structured_and_exclude_private_text(self):
        from mlt_engine.renderer import _log_visual_overlay_diagnostics

        overlay = {
            "kind": "text",
            "start_frame": 10,
            "duration_frames": 20,
            "text": {"content": "PRIVATE TITLE CONTENT"},
        }
        with self.assertLogs("mlt_engine.renderer", level="DEBUG") as captured:
            _log_visual_overlay_diagnostics(
                overlay, 25, 1, ["fade=t=in:s=0:n=10:alpha=1"]
            )

        record = captured.records[0]
        self.assertEqual(record.getMessage(), "visual_overlay_prepared")
        self.assertEqual(record.overlay_kind, "text")
        self.assertEqual(record.overlay_start_frame, 10)
        self.assertEqual(record.overlay_duration_frames, 20)
        self.assertEqual(record.overlay_timeline_start_seconds, 0.4)
        self.assertEqual(record.overlay_timeline_end_seconds, 1.2)
        self.assertTrue(record.overlay_has_opacity_animation)
        self.assertEqual(record.overlay_opacity_filter_count, 1)
        self.assertNotIn("PRIVATE TITLE CONTENT", record.getMessage())

    def test_debug_diagnostics_are_silent_when_debug_logging_is_disabled(self):
        from mlt_engine.renderer import _log_visual_overlay_diagnostics

        overlay = {"kind": "text", "start_frame": 0, "duration_frames": 10}
        logger = logging.getLogger("mlt_engine.renderer")
        with patch.object(logger, "isEnabledFor", return_value=False):
            with patch.object(logger, "debug") as debug:
                _log_visual_overlay_diagnostics(overlay, 25, 1, [])
        debug.assert_not_called()


class TextOpacityExpressionTests(unittest.TestCase):
    def test_opacity_keyframes_compile_to_native_alpha_fade_filter(self):
        from mlt_engine.renderer import _ffmpeg_text_opacity_filters

        filters = _ffmpeg_text_opacity_filters([
            {"property": "opacity", "time_us": 0, "value": 0.0, "interpolation": "linear"},
            {"property": "opacity", "time_us": 400_000, "value": 1.0, "interpolation": "linear"},
        ], 25, 1)
        self.assertEqual(filters, ["fade=t=in:s=0:n=10:alpha=1"])


class AnimatedTextOpacityMltRenderTests(unittest.TestCase):
    """Decode real output frames to verify text fades and clip boundaries."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    @unittest.skipUnless(
        importlib.util.find_spec("mlt7") is not None
        and shutil.which("ffmpeg")
        and shutil.which("ffprobe"),
        "The real MLT/FFmpeg runtime is not installed.",
    )
    def test_text_opacity_keyframes_fade_in_without_leaking_past_clip(self):
        import subprocess
        from mlt_engine.renderer import render_project

        source = self.root / "source.mp4"
        output = self.root / "animated-text-opacity.mp4"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=25:d=2",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
        ], check=True, capture_output=True, text=True, timeout=120)
        self.project["assets"][0].update({
            "size_bytes": source.stat().st_size, "duration_us": 2_000_000,
        })
        self.project["tracks"][0]["clips"][0].update({
            "duration_us": 2_000_000, "source_out_us": 2_000_000,
        })
        self.project["tracks"].append({
            "id": "captions", "type": "text", "name": "Animated title",
            "order": 1, "locked": False, "clips": [{
                "id": "fade-title", "kind": "text",
                "start_us": 400_000, "duration_us": 800_000,
                "text": {
                    "content": "FADE TITLE", "family": "Sans", "size": 42,
                    "weight": 700, "fgcolour": "#FFFFFF", "olcolour": "#000000",
                    "outline": 1, "halign": "center", "valign": "middle",
                    "x_percent": 5, "y_percent": 35,
                    "width_percent": 90, "height_percent": 30,
                },
                "effects": [], "keyframes": [
                    {"property": "opacity", "time_us": 0, "value": 0.0,
                     "interpolation": "linear"},
                    {"property": "opacity", "time_us": 400_000, "value": 1.0,
                     "interpolation": "linear"},
                    {"property": "position_x", "time_us": 0, "value": -80,
                     "interpolation": "ease_in_out"},
                    {"property": "position_x", "time_us": 400_000, "value": 0,
                     "interpolation": "ease_in_out"},
                    {"property": "scale_x", "time_us": 0, "value": 0.5,
                     "interpolation": "ease_in_out"},
                    {"property": "scale_x", "time_us": 400_000, "value": 1.0,
                     "interpolation": "ease_in_out"},
                    {"property": "scale_y", "time_us": 0, "value": 0.5,
                     "interpolation": "ease_in_out"},
                    {"property": "scale_y", "time_us": 400_000, "value": 1.0,
                     "interpolation": "ease_in_out"},
                    {"property": "rotation_deg", "time_us": 0, "value": -8,
                     "interpolation": "ease_in_out"},
                    {"property": "rotation_deg", "time_us": 400_000, "value": 0,
                     "interpolation": "ease_in_out"},
                ],
            }],
        })

        receipt = render_project(self.project, self.root, output, timeout_seconds=120)
        self.assertTrue(receipt["ok"], receipt)

        def decoded_frame(timestamp):
            decoded = subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-ss", f"{timestamp:.3f}", "-i", str(output),
                "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
            ], check=True, capture_output=True, timeout=60)
            self.assertEqual(len(decoded.stdout), 320 * 240 * 3)
            return decoded.stdout

        def bright_glyph_pixels(frame):
            return sum(
                1 for red, green, blue in zip(
                    frame[0::3], frame[1::3], frame[2::3]
                )
                if red > 190 and green > 190 and blue > 190
            )

        def title_region_red_green_mean(frame):
            samples = [
                (frame[(y * 320 + x) * 3] + frame[(y * 320 + x) * 3 + 1]) / 2
                for y in range(80, 160)
                for x in range(16, 304)
            ]
            return sum(samples) / len(samples)

        early_frame = decoded_frame(0.5)
        transform_start_frame = decoded_frame(0.6)
        visible_frame = decoded_frame(0.9)
        after_frame = decoded_frame(1.4)
        early = bright_glyph_pixels(early_frame)
        fully_visible = bright_glyph_pixels(visible_frame)
        after_clip = bright_glyph_pixels(after_frame)
        early_mean = title_region_red_green_mean(early_frame)
        visible_mean = title_region_red_green_mean(visible_frame)
        after_mean = title_region_red_green_mean(after_frame)
        self.assertLess(
            early_mean, visible_mean,
            "Text should become brighter during its fade-in "
            f"(early={early_mean:.4f}, visible={visible_mean:.4f}).",
        )
        self.assertGreater(fully_visible, 20, "Fully faded text should be visible in decoded frames.")

        def white_pixel_bounds(frame):
            points = [
                (index % 320, index // 320)
                for index in range(320 * 240)
                if frame[index * 3] > 100
                and frame[index * 3 + 1] > 100
                and frame[index * 3 + 2] > 180
            ]
            self.assertGreater(len(points), 10, "Animated text should be measurable in the decoded frame.")
            return (
                min(x for x, _ in points), min(y for _, y in points),
                max(x for x, _ in points), max(y for _, y in points),
            )

        early_bounds = white_pixel_bounds(transform_start_frame)
        visible_bounds = white_pixel_bounds(visible_frame)
        early_width = early_bounds[2] - early_bounds[0]
        visible_width = visible_bounds[2] - visible_bounds[0]
        early_center_x = (early_bounds[0] + early_bounds[2]) / 2
        visible_center_x = (visible_bounds[0] + visible_bounds[2]) / 2
        self.assertGreater(
            visible_width, early_width + 8,
            "Text scale keyframes should enlarge the decoded title during entrance.",
        )
        self.assertLess(
            early_center_x, visible_center_x - 8,
            "Text position keyframes should move the decoded title to its final position.",
        )
        self.assertEqual(after_clip, 0, "Text must disappear after its clip ends.")
        self.assertAlmostEqual(
            after_mean, 0.0, delta=2.0,
            msg="The title region should return to the blue background after the clip ends.",
        )


class WordTimedHighlightMltIntegrationTests(unittest.TestCase):
    """Decode output frames to verify supplied word timings control emphasis."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    @unittest.skipUnless(
        importlib.util.find_spec("mlt7") is not None
        and shutil.which("ffmpeg")
        and shutil.which("ffprobe"),
        "The real MLT/FFmpeg runtime is not installed.",
    )
    def test_supplied_word_times_render_each_highlighted_word_only_in_its_window(self):
        import subprocess
        from project_tool_executor import ProjectToolExecutor
        from mlt_engine.renderer import render_project

        source = self.root / "source.mp4"
        output = self.root / "word-highlight-render.mp4"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=25:d=2",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
        ], check=True, capture_output=True, text=True, timeout=120)
        self.project["assets"][0].update({
            "size_bytes": source.stat().st_size, "duration_us": 2_000_000,
        })
        self.project["tracks"][0]["clips"][0].update({
            "duration_us": 2_000_000, "source_out_us": 2_000_000,
        })
        self.project["tracks"].append({
            "id": "captions", "type": "text", "name": "Captions",
            "order": 1, "locked": False, "clips": [],
        })
        executor = ProjectToolExecutor(
            self.project, asset_root=self.root, output_dir=self.root
        )
        executor.execute_batch([{
            "name": "captions.add_word_timed",
            "arguments": {
                "track_id": "captions",
                "mode": "karaoke",
                "words": [
                    {"text": "FIRST", "start_us": 400_000, "end_us": 800_000},
                    {"text": "SECOND", "start_us": 800_000, "end_us": 1_200_000},
                ],
                "text_style": {
                    "size": 48, "weight": 700, "fgcolour": "#FFFFFF",
                    "highlight_colour": "#FFD700",
                    "outline": 0, "halign": "center", "valign": "middle",
                    "x_percent": 5, "y_percent": 35,
                    "width_percent": 90, "height_percent": 30,
                },
            },
        }])
        receipt = render_project(executor.get_project(), self.root, output, timeout_seconds=120)
        self.assertTrue(receipt["ok"], receipt)

        def yellow_pixels(timestamp):
            decoded = subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-ss", f"{timestamp:.3f}", "-i", str(output),
                "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
            ], check=True, capture_output=True, timeout=60)
            frame = decoded.stdout
            self.assertEqual(len(frame), 320 * 240 * 3)
            return sum(
                1 for red, green, blue in zip(
                    frame[0::3], frame[1::3], frame[2::3]
                )
                if red > 180 and green > 150 and blue < 150
            )

        first_word_frame = yellow_pixels(0.6)
        second_word_frame = yellow_pixels(1.0)
        self.assertGreater(first_word_frame, 10, "The first word should be highlighted in its supplied time window.")
        self.assertGreater(
            second_word_frame, first_word_frame + 10,
            "The next word should receive the highlight at its supplied start time.",
        )
        self.assertEqual(yellow_pixels(1.4), 0, "No karaoke text should remain after its supplied end time.")


class TextLoopAndExitMltIntegrationTests(unittest.TestCase):
    """Decode rendered frames at loop and exit boundaries."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def make_source(self):
        import subprocess
        source = self.root / "source.mp4"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=25:d=2",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
        ], check=True, capture_output=True, text=True, timeout=120)
        self.project["assets"][0].update({
            "size_bytes": source.stat().st_size, "duration_us": 2_000_000,
        })
        self.project["tracks"][0]["clips"][0].update({
            "duration_us": 2_000_000, "source_out_us": 2_000_000,
        })

    def decoded_white_bounds(self, output, timestamp):
        import subprocess
        decoded = subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-ss", f"{timestamp:.3f}", "-i", str(output),
            "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ], check=True, capture_output=True, timeout=60)
        frame = decoded.stdout
        self.assertEqual(len(frame), 320 * 240 * 3)
        points = [
            (index % 320, index // 320)
            for index in range(320 * 240)
            if frame[index * 3] > 100
            and frame[index * 3 + 1] > 100
            and frame[index * 3 + 2] > 180
        ]
        if not points:
            return None
        return (
            min(x for x, _ in points), min(y for _, y in points),
            max(x for x, _ in points), max(y for _, y in points),
        )

    @unittest.skipUnless(
        importlib.util.find_spec("mlt7") is not None
        and shutil.which("ffmpeg")
        and shutil.which("ffprobe"),
        "The real MLT/FFmpeg runtime is not installed.",
    )
    def test_pulse_loop_renders_three_distinct_cycles_and_stops_at_clip_end(self):
        from mlt_engine.renderer import render_project

        self.make_source()
        times = [0, 200_000, 400_000, 600_000, 800_000, 1_000_000, 1_200_000]
        values = [1.0, 1.08, 1.0, 1.08, 1.0, 1.08, 1.0]
        keyframes = []
        for property_name in ("scale_x", "scale_y"):
            keyframes.extend({
                "property": property_name,
                "time_us": at,
                "value": value,
                "interpolation": "ease_in_out",
            } for at, value in zip(times, values))
        self.project["tracks"].append({
            "id": "loop-track", "type": "text", "name": "Pulse loop",
            "order": 1, "locked": False, "clips": [{
                "id": "pulse-title", "kind": "text",
                "start_us": 400_000, "duration_us": 1_200_000,
                "text": {
                    "content": "LOOP", "size": 48, "fgcolour": "#FFFFFF",
                    "outline": 0, "halign": "center", "valign": "middle",
                    "x_percent": 5, "y_percent": 35,
                    "width_percent": 90, "height_percent": 30,
                },
                "effects": [], "keyframes": keyframes,
            }],
        })
        output = self.root / "pulse-loop-render.mp4"
        receipt = render_project(self.project, self.root, output, timeout_seconds=120)
        self.assertTrue(receipt["ok"], receipt)

        peaks = [self.decoded_white_bounds(output, time) for time in (0.6, 1.0, 1.4)]
        troughs = [self.decoded_white_bounds(output, time) for time in (0.8, 1.2, 1.55)]
        for cycle, (peak, trough) in enumerate(zip(peaks, troughs), start=1):
            self.assertIsNotNone(peak, f"Pulse cycle {cycle} peak should render text.")
            self.assertIsNotNone(trough, f"Pulse cycle {cycle} trough should render text.")
            peak_width = peak[2] - peak[0]
            trough_width = trough[2] - trough[0]
            self.assertGreater(
                peak_width, trough_width + 3,
                f"Pulse cycle {cycle} should visibly grow then return to its base size.",
            )
        self.assertIsNone(
            self.decoded_white_bounds(output, 1.7),
            "Looped text must disappear immediately after its clip boundary.",
        )

    @unittest.skipUnless(
        importlib.util.find_spec("mlt7") is not None
        and shutil.which("ffmpeg")
        and shutil.which("ffprobe"),
        "The real MLT/FFmpeg runtime is not installed.",
    )
    def test_text_fade_out_finishes_before_clip_end_without_leaking(self):
        from mlt_engine.renderer import render_project

        self.make_source()
        self.project["tracks"].append({
            "id": "exit-track", "type": "text", "name": "Exit title",
            "order": 1, "locked": False, "clips": [{
                "id": "exit-title", "kind": "text",
                "start_us": 400_000, "duration_us": 800_000,
                "text": {
                    "content": "EXIT", "size": 48, "fgcolour": "#FFFFFF",
                    "outline": 0, "halign": "center", "valign": "middle",
                    "x_percent": 5, "y_percent": 35,
                    "width_percent": 90, "height_percent": 30,
                },
                "effects": [], "keyframes": [
                    {"property": "opacity", "time_us": 0, "value": 1.0, "interpolation": "linear"},
                    {"property": "opacity", "time_us": 400_000, "value": 0.0, "interpolation": "linear"},
                ],
            }],
        })
        output = self.root / "fade-out-render.mp4"
        receipt = render_project(self.project, self.root, output, timeout_seconds=120)
        self.assertTrue(receipt["ok"], receipt)
        self.assertIsNotNone(self.decoded_white_bounds(output, 0.45))
        self.assertIsNone(self.decoded_white_bounds(output, 0.9))
        self.assertIsNone(self.decoded_white_bounds(output, 1.3))


class MeasuredSilenceMltIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    @unittest.skipUnless(
        importlib.util.find_spec("mlt7") is not None
        and shutil.which("ffmpeg")
        and shutil.which("ffprobe"),
        "The real MLT/FFmpeg runtime is not installed.",
    )
    def test_approved_measured_silence_cut_changes_real_render_and_is_undoable(self):
        import array
        import json
        import subprocess
        from project_tool_executor import ProjectToolExecutor
        from mlt_engine.renderer import render_project

        source = self.root / "source.mp4"
        output = self.root / "silence-cut-render.mp4"
        project = make_project(self.root)
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=25:d=2.5",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=0.5",
            "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000:duration=1",
            "-filter_complex", "[1:a][2:a][3:a]concat=n=3:v=0:a=1[a]",
            "-map", "0:v:0", "-map", "[a]",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k", "-shortest", str(source),
        ], check=True, capture_output=True, text=True, timeout=120)
        original_source = source.read_bytes()

        project["assets"][0].update({
            "size_bytes": source.stat().st_size, "duration_us": 2_500_000,
        })
        project["tracks"][0]["clips"][0].update({
            "duration_us": 2_500_000, "source_out_us": 2_500_000,
        })
        executor = ProjectToolExecutor(project, asset_root=self.root, output_dir=self.root)
        imported = executor.execute("transcript.import_words", {
            "media_id": "asset-video", "language": "en",
            "words": [
                {"text": "first", "start_us": 200_000, "end_us": 700_000},
                {"text": "second", "start_us": 1_700_000, "end_us": 2_200_000},
            ],
        })
        transcript_id = imported["results"][0]["result"]["transcript_id"]
        review = executor.execute("transcript.review_silence", {
            "transcript_id": transcript_id, "clip_id": "clip-main",
            "analysis_seconds": 600, "silence_threshold_db": -40,
            "minimum_silence_us": 300_000,
        })
        payload = review["results"][0]["result"]
        self.assertEqual(payload["measurement_status"], "measured")
        self.assertEqual(len(payload["candidates"]), 1, payload)
        candidate = payload["candidates"][0]
        self.assertTrue(candidate["can_apply"], candidate["blockers"])
        self.assertEqual(candidate["adjacent_words"], {"before": "first", "after": "second"})

        applied = executor.execute("transcript.apply_silence_cut", {
            "transcript_id": transcript_id, "clip_id": "clip-main",
            "source_start_us": candidate["source_start_us"],
            "source_end_us": candidate["source_end_us"],
            "analysis_seconds": 600, "silence_threshold_db": -40,
            "minimum_silence_us": 300_000,
        }, expected_revision=executor.revision, confirmed=True)
        self.assertTrue(applied["results"][0]["result"]["applied"])
        cut_project = executor.get_project()
        self.assertEqual(len(cut_project["tracks"][0]["clips"]), 2)
        self.assertEqual(len(cut_project["transcripts"][0]["words"]), 2)

        executor.execute("history.undo", {})
        self.assertEqual(len(executor.get_project()["tracks"][0]["clips"]), 1)
        executor.execute("history.redo", {})
        self.assertEqual(len(executor.get_project()["tracks"][0]["clips"]), 2)

        receipt = render_project(
            executor.get_project(), self.root, output, timeout_seconds=120
        )
        self.assertTrue(receipt["ok"], receipt)
        self.assertTrue(output.is_file())
        probe = subprocess.run([
            "ffprobe", "-v", "error", "-show_entries",
            "format=duration:stream=codec_type", "-of", "json", str(output),
        ], check=True, capture_output=True, text=True, timeout=60)
        metadata = json.loads(probe.stdout)
        duration = float(metadata["format"]["duration"])
        self.assertAlmostEqual(duration, 2.0, delta=0.15)
        self.assertTrue(any(stream.get("codec_type") == "audio" for stream in metadata["streams"]))

        decoded = subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-ss", "1.1", "-i", str(output), "-t", "0.1",
            "-vn", "-ac", "1", "-ar", "48000", "-f", "s16le", "-",
        ], check=True, capture_output=True, timeout=60)
        samples = array.array("h")
        samples.frombytes(decoded.stdout)
        self.assertGreater(len(samples), 1000)
        crossings = sum(1 for left, right in zip(samples, samples[1:]) if left <= 0 < right)
        measured_frequency = crossings / (len(samples) / 48_000)
        self.assertGreater(measured_frequency, 700)
        self.assertLess(measured_frequency, 1_000)
        self.assertEqual(source.read_bytes(), original_source)


class AdvancedTextOverlayTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def render(self, name, **style):
        import subprocess
        from mlt_engine.renderer import _make_text_overlay_image
        output = self.root / (name + ".png")
        text_spec = {
            "content": "WIDE\nTEXT", "size": 34, "weight": 400,
            "fgcolour": "#FFFFFF", "olcolour": "#000000", "outline": 0,
            "halign": "left", "valign": "top",
            "x_percent": 10, "y_percent": 10,
            "width_percent": 80, "height_percent": 80,
        }
        text_spec.update(style)
        _make_text_overlay_image(text_spec, 320, 240, output, self.root)
        self.assertTrue(output.is_file())
        decoded = subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-i", str(output), "-f", "rawvideo", "-pix_fmt", "rgba", "-",
        ], check=True, capture_output=True, timeout=30)
        self.assertEqual(decoded.stdout[(8 * 320 + 8) * 4 + 3], 0)
        return decoded.stdout

    def bbox(self, raw, threshold=16):
        points = []
        for y in range(240):
            for x in range(320):
                if raw[(y * 320 + x) * 4 + 3] > threshold:
                    points.append((x, y))
        self.assertTrue(points, "Expected non-transparent rendered text pixels.")
        return (
            min(x for x, _ in points), min(y for _, y in points),
            max(x for x, _ in points), max(y for _, y in points),
        )

    def test_letter_spacing_line_spacing_weight_background_and_shadow_render(self):
        import subprocess
        filters = subprocess.run(
            ["ffmpeg", "-hide_banner", "-filters"],
            check=True, capture_output=True, text=True, timeout=30,
        ).stdout
        if " ass " not in filters:
            self.skipTest("FFmpeg was built without the libass filter.")

        normal = self.render("normal", content="WIDE\nTEXT", weight=700)
        spaced = self.render("spaced", content="WIDE\nTEXT", weight=700, letter_spacing_px=8)
        normal_box, spaced_box = self.bbox(normal), self.bbox(spaced)
        self.assertGreater(spaced_box[2] - spaced_box[0], normal_box[2] - normal_box[0] + 8)

        tight_lines = self.render("tight-lines", content="A\nB", weight=700, line_spacing_px=0)
        loose_lines = self.render("loose-lines", content="A\nB", weight=700, line_spacing_px=20)
        self.assertGreater(self.bbox(loose_lines)[3] - self.bbox(loose_lines)[1],
                           self.bbox(tight_lines)[3] - self.bbox(tight_lines)[1] + 10)

        no_shadow = self.render("no-shadow", content="A", weight=700, shadow_x=0, shadow_y=0, shadow_opacity=0)
        with_shadow = self.render("with-shadow", content="A", weight=700, shadow_x=8, shadow_y=8,
                                  shadow_color="#000000", shadow_opacity=1)
        self.assertGreater(self.bbox(with_shadow)[2], self.bbox(no_shadow)[2] + 3)
        self.assertGreater(self.bbox(with_shadow)[3], self.bbox(no_shadow)[3] + 3)

        blurred_shadow = self.render(
            "blurred-shadow", content="A", weight=700, shadow_x=8, shadow_y=8,
            shadow_color="#000000", shadow_opacity=1, shadow_blur=3,
        )
        self.assertNotEqual(with_shadow, blurred_shadow)
        ass_script = (self.root / "blurred-shadow.ass").read_text(encoding="utf-8")
        self.assertEqual(ass_script.count(r"\blur3.00"), 1)
        self.assertIn(r"\1a&HFF&\3a&HFF&", ass_script)
        self.assertIn(r"\4a&HFF&", ass_script)
        for y in range(24, 28):
            for x in range(32, 40):
                offset = (y * 320 + x) * 4
                self.assertEqual(with_shadow[offset:offset + 4], blurred_shadow[offset:offset + 4])

        normal_weight = self.render("normal-weight", content="BOLD", weight=400)
        bold_weight = self.render("bold-weight", content="BOLD", weight=700)
        self.assertNotEqual(normal_weight, bold_weight)

        background = self.render(
            "background", content="A", background_fill=True,
            bgcolour="#FF0000", bgopacity=0.5, pad=0,
        )
        pixel = (200 * 320 + 280) * 4
        red, green, blue, alpha = background[pixel:pixel + 4]
        self.assertGreater(alpha, 90)
        self.assertLess(alpha, 170)
        self.assertGreater(red, 180)
        self.assertLess(green, 60)
        self.assertLess(blue, 60)


class NativeGraphicMltRenderTests(unittest.TestCase):
    """Inspect real decoded frames to prove a native shape is timed correctly."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    @unittest.skipUnless(
        importlib.util.find_spec("mlt7") is not None
        and shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "The real MLT/FFmpeg runtime is not installed.",
    )
    def test_native_rectangle_is_visible_only_during_its_clip(self):
        import subprocess
        from project_tool_executor import ProjectToolExecutor
        from mlt_engine.renderer import render_project

        source = self.root / "source.mp4"
        output = self.root / "graphic-overlay.mp4"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=25:d=2",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
        ], check=True, capture_output=True, text=True, timeout=120)
        self.project["assets"][0].update({
            "size_bytes": source.stat().st_size, "duration_us": 2_000_000,
        })
        self.project["tracks"][0]["clips"][0].update({
            "duration_us": 2_000_000, "source_out_us": 2_000_000,
        })
        self.project["tracks"].append({
            "id": "graphics", "type": "overlay", "name": "Graphics",
            "order": 1, "locked": False, "clips": [],
        })
        executor = ProjectToolExecutor(self.project, asset_root=self.root)
        executor.execute("graphics.add_clip", {
            "track_id": "graphics", "start_us": 500_000, "duration_us": 1_000_000,
            "graphic": {
                "type": "rectangle", "x": 0.25, "y": 0.25,
                "width": 0.5, "height": 0.5, "rotation_deg": 0,
                "opacity": 0.5, "fill": "#FF0000", "stroke": "#FFFFFF",
                "stroke_width": 0,
            },
        })
        receipt = render_project(executor.get_project(), self.root, output, timeout_seconds=120)
        self.assertTrue(receipt["ok"])

        def centre_rgb(timestamp):
            decoded = subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(output),
                "-ss", f"{timestamp:.3f}",
                "-vf", "crop=20:20:150:110,scale=1:1:flags=area,format=rgb24",
                "-frames:v", "1", "-f", "rawvideo", "-",
            ], check=True, capture_output=True, timeout=60)
            self.assertEqual(len(decoded.stdout), 3)
            return tuple(decoded.stdout)

        before = centre_rgb(0.25)
        during = centre_rgb(1.0)
        after = centre_rgb(1.75)
        self.assertGreater(before[2], 150, f"Expected blue before shape, got {before}")
        self.assertGreater(during[0], 80, f"Expected red contribution, got {during}")
        self.assertGreater(during[2], 80, f"Expected partial blue through translucent shape, got {during}")
        outside = subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(output),
            "-ss", "1.0", "-vf", "crop=20:20:10:10,scale=1:1:flags=area,format=rgb24",
            "-frames:v", "1", "-f", "rawvideo", "-"
        ], check=True, capture_output=True, timeout=60)
        outside_rgb = tuple(outside.stdout)
        self.assertGreater(outside_rgb[2], 150, f"Expected blue outside the shape bounds, got {outside_rgb}")
        self.assertGreater(after[2], 150, f"Expected blue after shape, got {after}")

class Task37TransitionAndChromaRenderIntegrationTests(unittest.TestCase):
    """Exercise Task 3.7 transitions and advanced chroma through real MLT output."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    @unittest.skipUnless(
        importlib.util.find_spec("mlt7") is not None
        and shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "The real MLT/FFmpeg runtime is not installed.",
    )
    def test_advanced_chroma_key_changes_real_rendered_pixels(self):
        import subprocess
        from mlt_engine.renderer import render_project

        background = self.root / "source.mp4"
        keyed_source = self.root / "keyed-source.mp4"
        output = self.root / "advanced-chroma.mp4"
        for destination, filter_input in (
            (background, "color=c=blue:s=320x240:r=25:d=2"),
            (keyed_source,
             "color=c=0x00ff00:s=320x240:r=25:d=2,drawbox=x=100:y=80:w=120:h=80:color=red:t=fill"),
        ):
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", filter_input,
                "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(destination),
            ], check=True, capture_output=True, text=True, timeout=120)

        self.project["assets"][0].update({
            "size_bytes": background.stat().st_size, "duration_us": 2_000_000,
        })
        self.project["tracks"][0]["clips"][0].update({
            "duration_us": 2_000_000, "source_out_us": 2_000_000,
        })
        self.project["assets"].append({
            "id": "asset-keyed", "media_type": "video",
            "file_name": keyed_source.name, "storage_key": keyed_source.name,
            "size_bytes": keyed_source.stat().st_size, "duration_us": 2_000_000,
        })
        self.project["tracks"].append({
            "id": "track-keyed", "type": "overlay", "name": "Keyed foreground",
            "order": 1, "locked": False, "clips": [{
                "id": "clip-keyed", "kind": "video", "media_id": "asset-keyed",
                "start_us": 0, "duration_us": 2_000_000,
                "source_in_us": 0, "source_out_us": 2_000_000,
                "playback_rate": 1, "keyframes": [],
                "effects": [{
                    "id": "advanced-key", "type": "chroma", "enabled": True,
                    "parameters": {
                        "key": "#00ff00", "similarity": 0.3, "blend": 0.0,
                    },
                }],
            }],
        })

        receipt = render_project(self.project, self.root, output, timeout_seconds=120)
        self.assertTrue(receipt["ok"], receipt)

        def sample_rgb(x, y):
            decoded = subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(output),
                "-ss", "1.0",
                "-vf", f"crop=20:20:{x}:{y},scale=1:1:flags=area,format=rgb24",
                "-frames:v", "1", "-f", "rawvideo", "-",
            ], check=True, capture_output=True, timeout=60)
            self.assertEqual(len(decoded.stdout), 3)
            return tuple(decoded.stdout)

        keyed_background = sample_rgb(10, 10)
        foreground_subject = sample_rgb(150, 110)
        self.assertGreater(
            keyed_background[2],
            150,
            f"Expected keyed green to reveal the blue lower track, got {keyed_background}",
        )
        self.assertLess(keyed_background[0], 80)
        self.assertGreater(
            foreground_subject[0],
            150,
            f"Expected red foreground subject to remain visible, got {foreground_subject}",
        )
        self.assertLess(foreground_subject[1], 100)
        self.assertLess(foreground_subject[2], 100)

    @unittest.skipUnless(
        importlib.util.find_spec("mlt7") is not None
        and shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "The real MLT/FFmpeg runtime is not installed.",
    )
    def test_horizontal_wipe_transition_renders_real_output(self):
        import subprocess
        from mlt_engine.renderer import render_project

        first = self.root / "source.mp4"
        second = self.root / "incoming.mp4"
        output = self.root / "wipe-transition.mp4"
        for destination, colour in ((first, "red"), (second, "blue")):
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", f"color=c={colour}:s=320x240:r=25:d=2",
                "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(destination),
            ], check=True, capture_output=True, text=True, timeout=120)

        first_asset = self.project["assets"][0]
        first_asset.update({
            "size_bytes": first.stat().st_size, "duration_us": 2_000_000,
        })
        incoming_asset = {
            "id": "asset-incoming", "media_type": "video",
            "file_name": second.name, "storage_key": second.name,
            "size_bytes": second.stat().st_size, "duration_us": 2_000_000,
        }
        self.project["assets"].append(incoming_asset)
        outgoing = self.project["tracks"][0]["clips"][0]
        outgoing.update({
            "duration_us": 2_000_000, "source_out_us": 2_000_000,
        })
        incoming = {
            "id": "clip-incoming", "kind": "video", "media_id": "asset-incoming",
            "start_us": 1_600_000, "duration_us": 1_500_000,
            "source_in_us": 0, "source_out_us": 1_500_000,
            "playback_rate": 1, "effects": [], "keyframes": [],
        }
        self.project["tracks"][0]["clips"].append(incoming)
        self.project["transitions"] = [{
            "id": "wipe-render", "type": "wipe",
            "from_clip_id": outgoing["id"], "to_clip_id": incoming["id"],
            "duration_us": 400_000,
            "parameters": {"direction": "left_to_right", "softness": 0.08},
        }]

        receipt = render_project(self.project, self.root, output, timeout_seconds=120)
        self.assertTrue(receipt["ok"], receipt)
        probe = subprocess.run([
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(output),
        ], check=True, capture_output=True, text=True, timeout=60)
        self.assertGreater(float(probe.stdout.strip()), 3.0)

class ExportSettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_export_settings_override_profile_without_mutating_project(self):
        original = dict(self.project["video_profile"])
        plan = compile_render_plan(self.project, self.root, {
            "width": 640,
            "height": 360,
            "fps_numerator": 30,
            "fps_denominator": 1,
            "quality": "high",
        })
        self.assertEqual((plan["width"], plan["height"]), (640, 360))
        self.assertEqual((plan["fps_num"], plan["fps_den"]), (30, 1))
        self.assertEqual(plan["quality"], "high")
        self.assertEqual(self.project["video_profile"], original)

    def test_export_settings_reject_odd_dimensions_and_unsupported_rates(self):
        for settings in (
            {"width": 641, "height": 360},
            {"width": 640},
            {"fps_numerator": 30},
            {"width": 640, "height": 360, "fps_numerator": 29, "fps_denominator": 1},
            {"width": 640, "height": 360, "quality": "lossless"},
        ):
            with self.subTest(settings=settings):
                with self.assertRaises(MltRenderError):
                    compile_render_plan(self.project, self.root, settings)

class ExistingProjectProfileCompatibilityTests(unittest.TestCase):
    def test_default_export_preserves_existing_high_resolution_fractional_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = make_project(root)
            project["video_profile"] = {
                "width": 2560,
                "height": 1440,
                "frame_rate": {"numerator": 30000, "denominator": 1001},
            }
            plan = compile_render_plan(project, root)
            self.assertEqual((plan["width"], plan["height"]), (2560, 1440))
            self.assertEqual((plan["fps_num"], plan["fps_den"]), (30000, 1001))



class AudioVoiceEffectCompilationTests(unittest.TestCase):
    def test_compiles_bounded_voice_high_pass_filter(self):
        clip = {
            "duration_us": 2_000_000,
            "effects": [{
                "type": "voice_highpass", "enabled": True,
                "parameters": {"frequency_hz": 80, "poles": 2},
            }],
        }
        self.assertEqual(
            _validate_effects(clip, "audio"),
            [{"type": "avfilter.highpass", "frequency": 80.0, "poles": 2}],
        )

    def test_compiles_bounded_voice_compressor_filter(self):
        clip = {
            "duration_us": 2_000_000,
            "effects": [{
                "type": "voice_compressor", "enabled": True,
                "parameters": {
                    "threshold_db": -18.0, "ratio": 3.0,
                    "attack_ms": 10.0, "release_ms": 120.0,
                },
            }],
        }
        self.assertEqual(
            _validate_effects(clip, "audio"),
            [{
                "type": "avfilter.acompressor",
                "threshold": 0.125892541,
                "ratio": 3.0, "attack": 10.0, "release": 120.0,
            }],
        )

    def test_voice_effects_reject_unsafe_or_out_of_range_parameters(self):
        invalid = [
            {"frequency_hz": 0, "poles": 2},
            {"frequency_hz": 80, "poles": 7},
            {"frequency_hz": 80, "poles": 2, "filter": "arbitrary"},
        ]
        for parameters in invalid:
            clip = {"duration_us": 2_000_000, "effects": [{
                "type": "voice_highpass", "parameters": parameters,
            }]}
            with self.subTest(parameters=parameters), self.assertRaises(MltRenderError):
                _validate_effects(clip, "audio")

