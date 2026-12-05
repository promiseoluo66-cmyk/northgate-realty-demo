"""Acceptance tests for the three approved Task 3.7 compositing extensions."""
from __future__ import annotations

import tempfile
import unittest
import importlib.util
import shutil
from pathlib import Path

from mlt_engine.renderer import compile_render_plan
from project_model import ProjectValidationError, validate_project
from test_mlt_renderer import make_project


class Task37DeferredCompositingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_visual_track_blend_mode_is_compiled_and_default_is_normal(self):
        self.assertEqual(self.project["tracks"][0].get("blend_mode", "normal"), "normal")
        self.project["tracks"][0]["blend_mode"] = "multiply"
        plan = compile_render_plan(self.project, self.root)
        self.assertEqual(plan["tracks"][0]["blend_mode"], "multiply")

    def test_unknown_blend_mode_is_rejected_by_canonical_model(self):
        self.project["tracks"][0]["blend_mode"] = "invented"
        with self.assertRaisesRegex(ProjectValidationError, "blend_mode"):
            validate_project(self.project)

    def test_geometric_mask_compiles_bounded_alpha_filter(self):
        self.project["tracks"][0]["clips"][0]["effects"] = [{
            "id": "mask-circle", "type": "geometric_mask",
            "parameters": {"shape": "circle", "center_x": 0.5,
                           "center_y": 0.5, "width": 0.5,
                           "height": 0.5, "softness": 0.0,
                           "invert": False},
        }]
        plan = compile_render_plan(self.project, self.root)
        effect = plan["tracks"][0]["clips"][0]["effects"][0]
        self.assertEqual(effect["type"], "avfilter.geq")
        self.assertIn("alpha", effect["alpha_expression"])
        self.assertNotIn(";", effect["alpha_expression"])
        self.assertIn("if(lte(", effect["alpha_expression"])

    def test_chroma_spill_suppression_compiles_before_keying(self):
        self.project["tracks"][0]["clips"][0]["effects"] = [{
            "id": "green-key", "type": "chroma",
            "parameters": {"key": "#00ff00", "similarity": 0.15,
                           "blend": 0.05, "spill_suppression": 0.7,
                           "spill_type": "green"},
        }]
        plan = compile_render_plan(self.project, self.root)
        effects = plan["tracks"][0]["clips"][0]["effects"]
        services = [effect["type"] for effect in effects]
        self.assertLess(services.index("avfilter.despill"),
                       services.index("avfilter.colorkey"))
        self.assertEqual(effects[0]["mix"], 0.7)

class Task37RealRenderAcceptanceTests(unittest.TestCase):
    """Decoded-pixel tests run on the pinned MLT/FFmpeg CI runner."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        self.temp.cleanup()

    @unittest.skipUnless(
        importlib.util.find_spec("mlt7") is not None
        and shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "Pinned MLT/FFmpeg runtime is required for decoded-pixel acceptance.",
    )
    def test_circle_mask_and_multiply_blend_change_composited_pixels(self):
        import subprocess
        from mlt_engine.renderer import render_project

        base = self.root / "source.mp4"
        overlay = self.root / "overlay-red.mp4"
        output = self.root / "masked-blend.mp4"
        for destination, colour in ((base, "blue"), (overlay, "red")):
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", f"color=c={colour}:s=320x240:r=25:d=2",
                "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(destination),
            ], check=True, capture_output=True, timeout=120)
        self.project["assets"][0].update({
            "size_bytes": base.stat().st_size, "duration_us": 2_000_000,
        })
        self.project["tracks"][0]["clips"][0].update({
            "duration_us": 2_000_000, "source_out_us": 2_000_000,
        })
        self.project["assets"].append({
            "id": "red-overlay", "media_type": "video", "file_name": overlay.name,
            "storage_key": overlay.name, "size_bytes": overlay.stat().st_size,
            "duration_us": 2_000_000,
        })
        self.project["tracks"].append({
            "id": "track-overlay", "type": "overlay", "name": "Masked red",
            "order": 1, "blend_mode": "normal", "clips": [{
                "id": "clip-red", "kind": "video", "media_id": "red-overlay",
                "start_us": 0, "duration_us": 2_000_000,
                "source_in_us": 0, "source_out_us": 2_000_000,
                "playback_rate": 1, "keyframes": [],
                "effects": [{
                    "id": "circle-mask", "type": "geometric_mask",
                    "parameters": {"shape": "circle", "center_x": 0.5,
                        "center_y": 0.5, "width": 0.5, "height": 0.5,
                        "softness": 0.0, "invert": False},
                }],
            }],
        })

        def pixel(x, y):
            decoded = subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(output),
                "-ss", "0.8", "-vf",
                f"crop=12:12:{x}:{y},scale=1:1:flags=area,format=rgb24",
                "-frames:v", "1", "-f", "rawvideo", "-",
            ], check=True, capture_output=True, timeout=60)
            self.assertEqual(len(decoded.stdout), 3)
            return tuple(decoded.stdout)

        receipt = render_project(self.project, self.root, output, timeout_seconds=120)
        self.assertTrue(receipt["ok"], receipt)
        masked_inside, masked_outside = pixel(154, 114), pixel(10, 10)
        self.assertGreater(masked_inside[0], 150, masked_inside)
        self.assertGreater(masked_outside[2], 150, masked_outside)

        self.project["tracks"][1]["blend_mode"] = "multiply"
        # The renderer deliberately refuses to overwrite existing outputs.
        # Keep the normal-blend render for pixel comparison and write the
        # multiply result to its own file.
        output = self.root / "multiply-blend.mp4"
        receipt = render_project(self.project, self.root, output, timeout_seconds=120)
        self.assertTrue(receipt["ok"], receipt)
        blended_inside = pixel(154, 114)
        self.assertLess(max(blended_inside), 90, blended_inside)

    @unittest.skipUnless(
        importlib.util.find_spec("mlt7") is not None
        and shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "Pinned MLT/FFmpeg runtime is required for decoded-pixel acceptance.",
    )
    def test_chroma_spill_suppression_reduces_green_in_subject_pixels(self):
        import subprocess
        from mlt_engine.renderer import render_project

        source = self.root / "source.mp4"
        output = self.root / "spill-reduced.mp4"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i",
            "color=c=0x00ff00:s=320x240:r=25:d=2,drawbox=x=80:y=60:w=160:h=120:color=0xc0ff00:t=fill",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
        ], check=True, capture_output=True, timeout=120)
        self.project["assets"][0].update({
            "size_bytes": source.stat().st_size, "duration_us": 2_000_000,
        })
        clip = self.project["tracks"][0]["clips"][0]
        clip.update({"duration_us": 2_000_000, "source_out_us": 2_000_000})
        clip["effects"] = [{
            "id": "green-key-spill", "type": "chroma",
            "parameters": {"key": "#00ff00", "similarity": 0.1,
                "blend": 0.0, "spill_suppression": 0.8, "spill_type": "green"},
        }]
        receipt = render_project(self.project, self.root, output, timeout_seconds=120)
        self.assertTrue(receipt["ok"], receipt)
        decoded = subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(output),
            "-ss", "0.8", "-vf", "crop=20:20:145:105,scale=1:1:flags=area,format=rgb24",
            "-frames:v", "1", "-f", "rawvideo", "-",
        ], check=True, capture_output=True, timeout=60)
        self.assertEqual(len(decoded.stdout), 3)
        red, green, blue = decoded.stdout
        self.assertGreater(red, 150, (red, green, blue))
        self.assertLess(green, 190, (red, green, blue))



if __name__ == "__main__":
    unittest.main()
