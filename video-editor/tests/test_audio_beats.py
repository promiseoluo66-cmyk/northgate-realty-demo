import math
import unittest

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


if __name__ == "__main__":
    unittest.main()
