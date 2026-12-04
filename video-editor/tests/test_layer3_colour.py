"""Layer 3 creative colour contracts and render-plan regression tests."""
import importlib.util
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from mlt_engine.renderer import compile_render_plan
from project_model import validate_project
from project_tool_executor import ProjectToolExecutor
from tool_registry import validate_tool_call
from test_mlt_renderer import make_project
from test_project_tool_extensions import make_project as make_tool_project


class LayerThreeColourContracts(unittest.TestCase):
    def test_new_colour_effects_are_registered_with_strict_tool_contracts(self):
        cases = [
            ("lut3d", {"asset_id": "lut-asset", "interpolation": "tetrahedral"}),
            ("film_grain", {"strength": 18, "seed": 7}),
            ("vignette", {"angle": 0.75}),
            ("sharpen", {"amount": 0.8, "size": 5}),
        ]
        for effect_type, parameters in cases:
            with self.subTest(effect_type=effect_type):
                validate_tool_call("effect.add", {
                    "clip_id": "main-clip", "effect_type": effect_type,
                    "parameters": parameters,
                })

    def test_lut_effect_is_bound_to_a_registered_project_asset(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = make_project(root)
            lut = root / "identity.cube"
            lut.write_text("LUT_3D_SIZE 2\n" + "0 0 0\n" * 8, encoding="utf-8")
            project["assets"].append({
                "id": "lut-asset", "media_type": "lut", "file_name": "identity.cube",
                "storage_key": "identity.cube", "size_bytes": lut.stat().st_size,
            })
            project["tracks"][0]["clips"][0]["effects"] = [{
                "id": "lut-effect", "type": "lut3d",
                "parameters": {"asset_id": "lut-asset", "interpolation": "tetrahedral"},
            }]
            validate_project(project)
            effects = compile_render_plan(project, root)["tracks"][0]["clips"][0]["effects"]
            self.assertEqual(effects[0]["type"], "avfilter.lut3d")
            self.assertEqual(effects[0]["interpolation"], "tetrahedral")
            self.assertEqual(Path(effects[0]["file"]).resolve(), lut.resolve())

    def test_lut_effect_rejects_unknown_asset_and_path_parameters(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = make_project(root)
            project["tracks"][0]["clips"][0]["effects"] = [{
                "id": "bad-lut", "type": "lut3d",
                "parameters": {"asset_id": "../../external.cube"},
            }]
            with self.assertRaises(Exception):
                compile_render_plan(project, root)

    def test_executor_rejects_lut_ids_not_registered_as_private_project_assets(self):
        executor = ProjectToolExecutor(make_tool_project())
        with self.assertRaises(Exception):
            executor.execute_batch([{
                "name": "effect.add",
                "arguments": {"clip_id": "main-clip", "effect_type": "lut3d",
                              "parameters": {"asset_id": "../external.cube"}},
        }])

    def test_grain_vignette_and_sharpen_compile_to_pinned_avfilters(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = make_project(root)
            project["tracks"][0]["clips"][0]["effects"] = [
                {"id": "grain", "type": "film_grain",
                 "parameters": {"strength": 18, "seed": 7}},
                {"id": "vignette", "type": "vignette",
                 "parameters": {"angle": 0.75}},
                {"id": "sharpen", "type": "sharpen",
                 "parameters": {"amount": 0.8, "size": 5}},
            ]
            effects = compile_render_plan(project, root)["tracks"][0]["clips"][0]["effects"]
            self.assertEqual([effect["type"] for effect in effects], [
                "avfilter.noise", "avfilter.vignette", "avfilter.unsharp"
            ])


if __name__ == "__main__":
    unittest.main()


class LayerThreeColourPixelTests(unittest.TestCase):
    @unittest.skipUnless(__import__("shutil").which("ffmpeg"), "FFmpeg is required for decoded-pixel checks")
    def test_lut_grain_vignette_and_sharpen_change_decoded_pixels(self):
        import itertools
        import subprocess

        def run_ffmpeg(arguments, input_bytes=None):
            result = subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", *arguments],
                input=input_bytes, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                check=False,
            )
            if result.returncode:
                self.fail(result.stderr.decode("utf-8", errors="replace"))
            return result.stdout

        source = run_ffmpeg([
            "-f", "lavfi", "-i", "testsrc2=size=64x64:rate=1",
            "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1",
        ])
        self.assertEqual(len(source), 64 * 64 * 3)

        def filtered(filter_value):
            return run_ffmpeg([
                "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", "64x64",
                "-framerate", "1", "-i", "pipe:0", "-vf", filter_value,
                "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1",
            ], source)

        self.assertNotEqual(filtered("noise=alls=40:all_seed=7:all_flags=t"), source)
        self.assertNotEqual(filtered("vignette=angle=0.8:mode=forward"), source)
        self.assertNotEqual(filtered("unsharp=5:5:1.0:5:5:0.0"), source)

        with tempfile.TemporaryDirectory() as directory:
            lut_path = Path(directory) / "invert-red.cube"
            rows = []
            for blue, green, red in itertools.product((0, 1), repeat=3):
                rows.append(f"{1-red} {green} {blue}")
            lut_path.write_text(
                "TITLE \"Invert red channel\"\nLUT_3D_SIZE 2\n" + "\n".join(rows) + "\n",
                encoding="utf-8",
            )
            output = filtered(f"lut3d=file='{lut_path.as_posix()}':interp=tetrahedral")
            self.assertNotEqual(output, source)



@unittest.skipUnless(
    importlib.util.find_spec("mlt7") is not None
    and shutil.which("ffmpeg")
    and shutil.which("ffprobe"),
    "The real MLT/FFmpeg runtime is required for editor render integration.",
)
class LayerThreeColourRenderIntegrationTests(unittest.TestCase):
    """Exercise creative colour effects through the real editor renderer."""

    def test_creative_colour_effects_change_pixels_in_real_editor_render(self):
        import itertools

        from mlt_engine.renderer import render_project

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.mp4"
            baseline_output = root / "baseline.mp4"
            effected_output = root / "creative-colour.mp4"
            project = make_project(root)

            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=2",
                "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
            ], check=True, capture_output=True, text=True, timeout=120)

            project["assets"][0].update({
                "size_bytes": source.stat().st_size,
                "duration_us": 2_000_000,
            })
            clip = project["tracks"][0]["clips"][0]
            clip.update({
                "duration_us": 2_000_000,
                "source_out_us": 2_000_000,
            })

            # First render the unmodified project through the same editor path.
            baseline_receipt = render_project(
                project, root, baseline_output, timeout_seconds=120
            )
            self.assertTrue(baseline_receipt["ok"])
            self.assertGreater(baseline_output.stat().st_size, 0)

            # A registered project LUT is required; the effect never receives
            # a user-supplied path. Entries use the standard red-fastest order.
            lut_path = root / "invert-red.cube"
            rows = [
                f"{1 - red} {green} {blue}"
                for blue, green, red in itertools.product((0, 1), repeat=3)
            ]
            newline = chr(10)
            lut_path.write_text(
                'TITLE "Invert red channel"' + newline
                + "LUT_3D_SIZE 2" + newline
                + newline.join(rows) + newline,
                encoding="utf-8",
            )
            project["assets"].append({
                "id": "registered-colour-lut",
                "media_type": "lut",
                "file_name": lut_path.name,
                "storage_key": lut_path.name,
                "size_bytes": lut_path.stat().st_size,
            })
            clip["effects"] = [
                {
                    "id": "lut-invert-red",
                    "type": "lut3d",
                    "parameters": {
                        "asset_id": "registered-colour-lut",
                        "interpolation": "tetrahedral",
                    },
                },
                {
                    "id": "grain",
                    "type": "film_grain",
                    "parameters": {"strength": 24, "seed": 7},
                },
                {
                    "id": "vignette",
                    "type": "vignette",
                    "parameters": {"angle": 0.8},
                },
                {
                    "id": "sharpen",
                    "type": "sharpen",
                    "parameters": {"amount": 1.0, "size": 5},
                },
            ]

            effected_receipt = render_project(
                project, root, effected_output, timeout_seconds=120
            )
            self.assertTrue(effected_receipt["ok"])
            self.assertGreater(effected_output.stat().st_size, 0)

            def decoded_frame(path):
                result = subprocess.run([
                    "ffmpeg", "-hide_banner", "-loglevel", "error",
                    "-ss", "1.0", "-i", str(path),
                    "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
                ], check=True, capture_output=True, timeout=60)
                self.assertEqual(len(result.stdout), 320 * 240 * 3)
                return result.stdout

            baseline_pixels = decoded_frame(baseline_output)
            effected_pixels = decoded_frame(effected_output)
            changed = sum(
                left != right
                for left, right in zip(baseline_pixels, effected_pixels)
            )
            self.assertGreater(
                changed, 1000,
                "The actual editor render must apply the creative colour effect stack.",
            )



class LayerThreeColourNeutralIdentityTests(unittest.TestCase):
    def test_neutral_grain_vignette_and_sharpen_compile_to_no_filters(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = make_project(root)
            project["tracks"][0]["clips"][0]["effects"] = [
                {"id": "grain-off", "type": "film_grain",
                 "parameters": {"strength": 0, "seed": 7}},
                {"id": "vignette-off", "type": "vignette",
                 "parameters": {"angle": 0}},
                {"id": "sharpen-off", "type": "sharpen",
                 "parameters": {"amount": 0, "size": 5}},
            ]
            effects = compile_render_plan(project, root)["tracks"][0]["clips"][0]["effects"]
            self.assertEqual(effects, [])
