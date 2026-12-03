"""Layer 3 creative colour contracts and render-plan regression tests."""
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
