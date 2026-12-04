"""Acceptance tests for the three approved Task 3.7 compositing extensions."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mlt_engine.renderer import compile_render_plan
from project_model import ProjectValidationError, validate_project
from tests.test_mlt_renderer import make_project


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


if __name__ == "__main__":
    unittest.main()
