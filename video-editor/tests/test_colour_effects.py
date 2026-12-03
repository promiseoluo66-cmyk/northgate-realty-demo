"""Test-first coverage for the verified Layer 1 professional colour effects."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from mlt_engine.renderer import MltRenderError, compile_render_plan, render_project
from project_model import ProjectValidationError, validate_project
from project_tool_executor import ProjectToolExecutionError, ProjectToolExecutor
from tool_registry import ToolValidationError, validate_tool_call
from test_mlt_renderer import make_project
from test_project_tool_extensions import make_project as make_tool_project


class ColourEffectContractTests(unittest.TestCase):
    def test_tool_contract_accepts_bounded_layer_one_controls(self):
        cases = [
            ("exposure", {"exposure": 1.25, "black": 0.0}),
            ("temperature", {"temperature": 7200, "mix": 1.0, "preserve_lightness": True}),
            ("hue", {"hue_degrees": 35, "saturation": 1.1, "brightness": 0.0}),
            ("color_balance", {"red_shadows": 0.1, "green_midtones": -0.1,
                               "blue_highlights": 0.2, "preserve_lightness": True}),
        ]
        for effect_type, parameters in cases:
            with self.subTest(effect_type=effect_type):
                validate_tool_call("effect.add", {
                    "clip_id": "main-clip",
                    "effect_type": effect_type,
                    "parameters": parameters,
                })

    def test_tool_contract_rejects_out_of_range_layer_one_values(self):
        cases = [
            ("exposure", {"exposure": 3.1}),
            ("temperature", {"temperature": 40001}),
            ("hue", {"hue_degrees": 181}),
            ("color_balance", {"red_shadows": 1.1}),
        ]
        for effect_type, parameters in cases:
            with self.subTest(effect_type=effect_type), self.assertRaises(ToolValidationError):
                validate_tool_call("effect.add", {
                    "clip_id": "main-clip",
                    "effect_type": effect_type,
                    "parameters": parameters,
                })

    def test_effect_add_uses_existing_undoable_effect_lifecycle(self):
        executor = ProjectToolExecutor(make_tool_project())
        before_effects = executor.get_project()["tracks"][0]["clips"][0]["effects"]
        result = executor.execute_batch([{
            "name": "effect.add",
            "arguments": {
                "clip_id": "main-clip",
                "effect_type": "exposure",
                "parameters": {"exposure": 1.0, "black": 0.0},
            },
        }])
        self.assertTrue(result.get("ok", True))
        effect = executor.get_project()["tracks"][0]["clips"][0]["effects"][-1]
        self.assertEqual(effect["type"], "exposure")
        self.assertEqual(effect["parameters"]["exposure"], 1.0)
        executor.execute_batch([{"name": "history.undo", "arguments": {}}])
        restored_effects = executor.get_project()["tracks"][0]["clips"][0]["effects"]
        self.assertEqual(restored_effects, before_effects)

    def test_project_model_validates_new_colour_effect_parameters(self):
        project = make_tool_project()
        clip = project["tracks"][0]["clips"][0]
        clip["effects"] = [{
            "id": "colour-valid", "type": "color_balance",
            "parameters": {"red_shadows": 0.2, "preserve_lightness": True},
        }]
        validate_project(project)
        for parameters in (
            {"red_shadows": True},
            {"red_shadows": 0.2, "remote_url": "https://example.invalid/lut.cube"},
            {"red_shadows": 1.2},
        ):
            clip["effects"][0]["parameters"] = parameters
            with self.subTest(parameters=parameters), self.assertRaises(ProjectValidationError):
                validate_project(project)

    def test_executor_rejects_parameters_from_another_effect_family(self):
        executor = ProjectToolExecutor(make_tool_project())
        with self.assertRaises(ProjectToolExecutionError):
            executor.execute_batch([{
                "name": "effect.add",
                "arguments": {
                    "clip_id": "main-clip",
                    "effect_type": "exposure",
                    "parameters": {"temperature": 7200},
                },
            }])

    def test_renderer_compiles_layer_one_effects_to_verified_avfilters_in_order(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = make_project(root)
            project["tracks"][0]["clips"][0]["effects"] = [
                {"id": "exp-1", "type": "exposure", "parameters": {"exposure": 1.0, "black": 0.0}},
                {"id": "temp-1", "type": "temperature", "parameters": {"temperature": 7200, "mix": 0.8, "preserve_lightness": True}},
                {"id": "hue-1", "type": "hue", "parameters": {"hue_degrees": 30, "saturation": 1.2, "brightness": 0.0}},
                {"id": "balance-1", "type": "color_balance", "parameters": {"red_shadows": 0.1, "green_midtones": -0.1, "blue_highlights": 0.2, "preserve_lightness": True}},
            ]
            effects = compile_render_plan(project, root)["tracks"][0]["clips"][0]["effects"]
            self.assertEqual(
                [item["type"] for item in effects],
                ["avfilter.exposure", "avfilter.colortemperature", "avfilter.hue", "avfilter.colorbalance"],
            )
            self.assertEqual(effects[0]["exposure"], 1.0)
            self.assertEqual(effects[1]["temperature"], 7200.0)
            self.assertEqual(effects[2]["hue"], 30.0)
            self.assertEqual(effects[3]["rs"], 0.1)

    def test_renderer_rejects_nonfinite_or_unknown_colour_parameters(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = make_project(root)
            for effect_type, parameters in (
                ("exposure", {"exposure": float("nan")}),
                ("temperature", {"temperature": 6500, "remote_url": "https://example.invalid/x.cube"}),
                ("hue", {"hue_degrees": 181}),
                ("color_balance", {"red_shadows": True}),
            ):
                project["tracks"][0]["clips"][0]["effects"] = [{
                    "id": "bad-colour", "type": effect_type, "parameters": parameters,
                }]
                with self.subTest(effect_type=effect_type), self.assertRaises(
                    (MltRenderError, ProjectValidationError)
                ):
                    compile_render_plan(project, root)




    def test_layer_one_filters_change_decoded_pixels_and_neutral_values_are_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = make_project(root)
            source = root / "source.mp4"
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "color=c=0x606080:s=320x240:r=25:d=2",
                "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
            ], check=True, capture_output=True, text=True, timeout=120)
            project["assets"][0].update({
                "size_bytes": source.stat().st_size, "duration_us": 2_000_000,
            })
            clip = project["tracks"][0]["clips"][0]
            clip.update({"duration_us": 2_000_000, "source_out_us": 2_000_000})

            def render_and_sample(effect, suffix):
                clip["effects"] = [] if effect is None else [effect]
                output = root / (suffix + ".mp4")
                receipt = render_project(project, root, output, timeout_seconds=120)
                self.assertTrue(receipt["ok"], receipt)
                decoded = subprocess.run([
                    "ffmpeg", "-hide_banner", "-loglevel", "error",
                    "-ss", "1.0", "-i", str(output), "-frames:v", "1",
                    "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
                ], check=True, capture_output=True, timeout=60)
                offset = (120 * 320 + 160) * 3
                return tuple(decoded.stdout[offset:offset + 3])

            baseline = render_and_sample(None, "baseline")
            neutral_effects = [
                {"id": "neutral-brightness", "type": "brightness", "parameters": {"level": 1}},
                {"id": "neutral-contrast", "type": "contrast", "parameters": {"value": 1}},
                {"id": "neutral-saturation", "type": "saturation", "parameters": {"value": 1}},
                {"id": "neutral-exp", "type": "exposure", "parameters": {"exposure": 0, "black": 0}},
                {"id": "neutral-temp", "type": "temperature", "parameters": {"temperature": 6500, "mix": 0, "preserve_lightness": True}},
                {"id": "neutral-hue", "type": "hue", "parameters": {"hue_degrees": 0, "saturation": 1, "brightness": 0}},
                {"id": "neutral-balance", "type": "color_balance", "parameters": {"preserve_lightness": True}},
                {"id": "neutral-curves", "type": "curves", "parameters": {"master": "0/0 1/1"}},
                {"id": "neutral-vibrance", "type": "vibrance", "parameters": {"intensity": 0}},
                {"id": "neutral-range", "type": "hsl_range", "parameters": {
                    "color_range": "blue", "hue_degrees": 0,
                    "range_saturation": 0, "range_intensity": 0,
                }},
            ]
            clip["effects"] = neutral_effects
            neutral_output = root / "neutral.mp4"
            neutral_receipt = render_project(project, root, neutral_output, timeout_seconds=120)
            self.assertTrue(neutral_receipt["ok"], neutral_receipt)
            neutral_frame = subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", "1.0",
                "-i", str(neutral_output), "-frames:v", "1", "-f", "rawvideo",
                "-pix_fmt", "rgb24", "-",
            ], check=True, capture_output=True, timeout=60).stdout
            offset = (120 * 320 + 160) * 3
            neutral = tuple(neutral_frame[offset:offset + 3])
            self.assertLessEqual(max(abs(a - b) for a, b in zip(baseline, neutral)), 3)

            cases = [
                {"id": "brightness", "type": "brightness", "parameters": {"level": 2.0}},
                {"id": "contrast", "type": "contrast", "parameters": {"value": 2.0}},
                {"id": "saturation", "type": "saturation", "parameters": {"value": 0.2}},
                {"id": "exposure", "type": "exposure", "parameters": {"exposure": 2.0, "black": 0}},
                {"id": "temperature", "type": "temperature", "parameters": {"temperature": 12000, "mix": 1, "preserve_lightness": True}},
                {"id": "hue", "type": "hue", "parameters": {"hue_degrees": 120, "saturation": 1, "brightness": 0}},
                {"id": "balance", "type": "color_balance", "parameters": {
                    "red_shadows": 1.0, "red_midtones": 1.0, "red_highlights": 1.0,
                    "preserve_lightness": True,
                }},
                {"id": "curves", "type": "curves", "parameters": {"master": "0/0 0.5/0.8 1/1"}},
                {"id": "vibrance", "type": "vibrance", "parameters": {"intensity": 1.0}},
                {"id": "hsl-range", "type": "hsl_range", "parameters": {
                    "color_range": "blue", "hue_degrees": 120,
                    "range_saturation": 0.8, "range_intensity": 0,
                }},
            ]
            for effect in cases:
                with self.subTest(effect=effect["type"]):
                    changed = render_and_sample(effect, "changed-" + effect["type"])
                    self.assertGreater(
                        max(abs(a - b) for a, b in zip(baseline, changed)), 3,
                        effect["type"] + " must change decoded output pixels; baseline="
                        + str(baseline) + ", changed=" + str(changed),
                    )



    def test_layer_two_tool_contract_accepts_curves_vibrance_and_hue_ranges(self):
        cases = [
            ("curves", {"master": "0/0 0.5/0.65 1/1", "red": "0/0 1/1"}),
            ("vibrance", {"intensity": 0.65}),
            ("hsl_range", {"color_range": "red", "hue_degrees": 18,
                           "range_saturation": 0.25, "range_intensity": -0.1}),
        ]
        for effect_type, parameters in cases:
            with self.subTest(effect_type=effect_type):
                validate_tool_call("effect.add", {
                    "clip_id": "main-clip", "effect_type": effect_type,
                    "parameters": parameters,
                })

    def test_layer_two_tool_contract_rejects_invalid_curves_and_colour_ranges(self):
        cases = [
            ("curves", {"master": "0/0 0.8/0.7 0.5/1"}),
            ("curves", {"master": "0/0 0.5/1 1/1;movie=evil"}),
            ("vibrance", {"intensity": 2.1}),
            ("hsl_range", {"color_range": "orange", "hue_degrees": 0,
                           "range_saturation": 0, "range_intensity": 0}),
            ("hsl_range", {"color_range": "blue", "hue_degrees": 181,
                           "range_saturation": 0, "range_intensity": 0}),
        ]
        for effect_type, parameters in cases:
            with self.subTest(effect_type=effect_type, parameters=parameters), self.assertRaises(ToolValidationError):
                validate_tool_call("effect.add", {
                    "clip_id": "main-clip", "effect_type": effect_type,
                    "parameters": parameters,
                })

    def test_layer_two_effects_validate_in_project_and_use_undoable_lifecycle(self):
        project = make_tool_project()
        clip = project["tracks"][0]["clips"][0]
        clip["effects"] = [
            {"id": "curve-valid", "type": "curves",
             "parameters": {"master": "0/0 0.5/0.6 1/1"}},
            {"id": "range-valid", "type": "hsl_range",
             "parameters": {"color_range": "blue", "hue_degrees": 12,
                            "range_saturation": 0.2, "range_intensity": -0.1}},
        ]
        validate_project(project)
        executor = ProjectToolExecutor(make_tool_project())
        executor.execute_batch([{
            "name": "effect.add",
            "arguments": {"clip_id": "main-clip", "effect_type": "vibrance",
                          "parameters": {"intensity": 0.7}},
        }])
        effects = executor.get_project()["tracks"][0]["clips"][0]["effects"]
        self.assertEqual(effects[-1]["type"], "vibrance")
        executor.execute_batch([{"name": "history.undo", "arguments": {}}])
        self.assertFalse(any(effect["type"] == "vibrance" for effect in
                             executor.get_project()["tracks"][0]["clips"][0]["effects"]))

    def test_layer_two_renderer_compiles_curves_vibrance_and_hue_ranges_in_order(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = make_project(root)
            project["tracks"][0]["clips"][0]["effects"] = [
                {"id": "curves", "type": "curves", "parameters": {
                    "master": "0/0 0.5/0.7 1/1", "red": "0/0 1/1"}},
                {"id": "vibrance", "type": "vibrance", "parameters": {"intensity": 0.6}},
                {"id": "range", "type": "hsl_range", "parameters": {
                    "color_range": "blue", "hue_degrees": 12,
                    "range_saturation": 0.2, "range_intensity": -0.1}},
            ]
            effects = compile_render_plan(project, root)["tracks"][0]["clips"][0]["effects"]
            self.assertEqual([item["type"] for item in effects], [
                "avfilter.curves", "avfilter.vibrance", "avfilter.huesaturation"
            ])
            self.assertEqual(effects[0]["master"], "0/0 0.5/0.7 1/1")
            self.assertEqual(effects[1]["intensity"], 0.6)
            self.assertEqual(effects[2]["colors"], "b")


if __name__ == "__main__":
    unittest.main()
