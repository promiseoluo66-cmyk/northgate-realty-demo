"""Test-first coverage for the verified Layer 1 professional colour effects."""

import tempfile
import unittest
from pathlib import Path

from mlt_engine.renderer import MltRenderError, compile_render_plan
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
        before = executor.get_project()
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
        self.assertEqual(executor.get_project(), before)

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
                with self.subTest(effect_type=effect_type), self.assertRaises(MltRenderError):
                    compile_render_plan(project, root)


if __name__ == "__main__":
    unittest.main()
