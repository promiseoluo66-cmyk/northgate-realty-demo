"""Keep the master feature catalogue aligned with the implemented tool registry."""

import json
import re
import unittest
from pathlib import Path

from tool_registry import get_tool_catalog


CATALOGUE_PATH = (
    Path(__file__).resolve().parents[1]
    / "architecture"
    / "CAPCUT_PARITY_CAPABILITIES.json"
)
CAPABILITY_MARKDOWN_PATH = CATALOGUE_PATH.with_name("CAPCUT_PARITY_FEATURE_CATALOGUE.md")


class CapabilityCatalogueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalogue = json.loads(CATALOGUE_PATH.read_text(encoding="utf-8"))
        cls.features = [
            feature
            for category in cls.catalogue["categories"]
            for feature in category["features"]
        ]

    def test_capability_ids_are_unique_and_count_matches_audit(self):
        ids = [feature[0] for feature in self.features]
        self.assertTrue(ids)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(
            len(ids),
            self.catalogue["audit"]["capability_entry_count"],
        )

    def test_every_feature_uses_a_known_status(self):
        allowed = set(self.catalogue["status_vocabulary"])
        for feature_id, description, status in self.features:
            with self.subTest(feature_id=feature_id):
                self.assertTrue(feature_id)
                self.assertTrue(description)
                self.assertIn(status, allowed)

    def test_status_totals_match_the_feature_rows(self):
        actual = {}
        for _, _, status in self.features:
            actual[status] = actual.get(status, 0) + 1
        self.assertEqual(actual, self.catalogue["audit"]["status_counts"])

    def test_registered_tool_count_matches_the_real_registry(self):
        registry = get_tool_catalog()
        names = [tool["name"] for tool in registry]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(self.catalogue["audit"]["registered_tool_count"], 34)
        self.assertEqual(self.catalogue["audit"]["stage1_registered_tool_count"], 52)
        self.assertEqual(self.catalogue["audit"]["stage2_registered_tool_count"], 62)
        self.assertEqual(self.catalogue["audit"]["stage3_registered_tool_count"], 63)
        self.assertEqual(len(names), 63)
        self.assertTrue(self.catalogue["audit"]["registered_tool_names_are_unique"])
        self.assertTrue(self.catalogue["audit"]["stage1_registered_tool_names_are_unique"])

    def test_stage1_registry_additions_are_present(self):
        names = {tool["name"] for tool in get_tool_catalog()}
        self.assertTrue({
            "track.reorder", "animation.remove_keyframe",
            "animation.clear_keyframes", "media.organize_asset",
            "clip.set_crop", "timeline.replace_clip_media",
            "timeline.slip_clip", "timeline.ripple_insert_clip",
            "captions.import_subtitles",
            "timeline.ripple_overwrite_clip",
            "timeline.group_clips",
            "timeline.ungroup_clips",
            "transcript.review_silence", "transcript.apply_silence_cut",
            "timeline.add_marker",
            "timeline.move_marker",
            "timeline.remove_marker", "media.create_proxy",
        }.issubset(names))

    def test_tts_candidate_research_does_not_enable_synthesis(self):
        statuses = {feature_id: status for feature_id, _, status in self.features}
        self.assertEqual(statuses["tts_dubbing"], "gated_optional")
        self.assertEqual(statuses["tts_audio"], "gated_optional")
        evidence = self.catalogue["stage2_task_2_12"]
        self.assertEqual(evidence["status"], "gated_optional")
        self.assertFalse(evidence["enabled"])
        self.assertTrue(evidence["exact_model_card_and_training_chain_required"])
        self.assertTrue(evidence["candidate_voice_shortlist"])
        self.assertEqual(evidence["voice_quality_benchmark"], "not_performed")
        registered_names = [tool["name"].lower() for tool in get_tool_catalog()]
        self.assertFalse(any("tts" in name or "dubbing" in name for name in registered_names))


    def test_unapproved_ai_capabilities_fail_closed_and_manual_paths_remain_available(self):
        statuses = {feature_id: status for feature_id, _, status in self.features}
        for feature_id in ("auto_captions", "ai_stickers", "tts_dubbing", "tts_audio"):
            with self.subTest(feature_id=feature_id):
                self.assertEqual(statuses[feature_id], "gated_optional")

        self.assertEqual(self.catalogue["stage2_task_2_5"]["status"], "gated_optional")
        self.assertEqual(self.catalogue["stage2_task_2_10"]["status"], "gated_optional")
        tts = self.catalogue["stage2_task_2_12"]
        self.assertEqual(tts["status"], "gated_optional")
        self.assertFalse(tts["enabled"])

        operation_names = {tool["name"].lower() for tool in get_tool_catalog()}
        provider_terms = ("transcrib", "ai_sticker", "sticker.generate", "tts", "dubbing", "translate")
        self.assertFalse(
            any(any(term in name for term in provider_terms) for name in operation_names),
            "An unapproved AI provider operation must not be exposed.",
        )
        self.assertTrue({
            "captions.import_subtitles",
            "captions.add_word_timed",
            "transcript.import_words",
            "graphics.add_clip",
        }.issubset(operation_names))

    def test_markdown_capability_status_summary_matches_machine_readable_catalogue(self):
        markdown = CAPABILITY_MARKDOWN_PATH.read_text(encoding="utf-8")
        summary = re.search(
            r"contains \*\*(\d+) capability entries\*\*:\s*"
            r"\*\*(\d+) prototype-verified\*\*,\s*"
            r"\*\*(\d+) partially implemented\*\*,\s*"
            r"\*\*(\d+) under test\*\*,\s*"
            r"\*\*(\d+) planned\*\*, and\s*"
            r"\*\*(\d+) gated optional\*\*",
            markdown,
            flags=re.IGNORECASE,
        )
        self.assertIsNotNone(summary, "The Markdown catalogue must publish one machine-checkable status summary.")
        expected = self.catalogue["audit"]["status_counts"]
        self.assertEqual(
            tuple(int(value) for value in summary.groups()),
            (
                self.catalogue["audit"]["capability_entry_count"],
                expected["prototype_verified"],
                expected["partially_implemented"],
                expected["under_test"],
                expected["planned"],
                expected["gated_optional"],
            ),
        )

    def test_six_reference_derived_capabilities_are_present(self):
        ids = {feature[0] for feature in self.features}
        self.assertTrue({
            "transcript_driven_editing",
            "audio_sync",
            "technical_quality_inspection",
            "visual_review_evidence",
            "reference_matching",
            "workflow_quality_receipts",
        }.issubset(ids))


if __name__ == "__main__":
    unittest.main()
