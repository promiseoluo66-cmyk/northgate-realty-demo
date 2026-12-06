import unittest

from audio_sync import estimate_sync_offset


class AudioSyncCorrelationTests(unittest.TestCase):
    def test_estimates_external_audio_lag_and_returns_inverse_correction(self):
        video = [0.0] * 20000
        for index in range(100, 19000, 137):
            amplitude = ((index * 17) % 91 + 10) / 100
            for sample in range(index, min(index + 45, len(video))):
                video[sample] = amplitude
        delay = 320
        external = [0.0] * delay + video[:-delay]
        result = estimate_sync_offset(video, external, max_offset_ms=1000)
        self.assertEqual(result["measured_external_lag_ms"], 320.0)
        self.assertEqual(result["suggested_offset_us"], -320000)
        self.assertIn(result["confidence"], {"medium", "high"})

    def test_rejects_silence(self):
        with self.assertRaisesRegex(ValueError, "silent"):
            estimate_sync_offset([0.0] * 5000, [0.0] * 5000)

    def test_rejects_short_audio_and_unbounded_search(self):
        with self.assertRaisesRegex(ValueError, "two seconds"):
            estimate_sync_offset([0.0] * 1000, [0.0] * 1000)
        with self.assertRaisesRegex(ValueError, "between 500 and 10000"):
            estimate_sync_offset([0.0] * 5000, [0.0] * 5000, max_offset_ms=20000)


if __name__ == "__main__":
    unittest.main()
