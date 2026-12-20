import unittest
from studio_metrics import ProcessingMeter


class AdaptiveMetricsTests(unittest.TestCase):
    def test_recent_rate_tracks_slowdown(self):
        m = ProcessingMeter(1000, started=0)
        m.snapshot(100, now=10)
        fast = m.snapshot(200, now=20)
        slow = m.snapshot(210, now=30)
        self.assertLess(slow["recent_fps"], fast["recent_fps"])
        self.assertGreater(slow["remaining_s"], fast["remaining_s"])

    def test_duplicate_sample_does_not_change_rate(self):
        m = ProcessingMeter(100, started=0)
        m.snapshot(10, now=1)
        a = m.snapshot(20, now=2)
        b = m.snapshot(20, now=2)
        self.assertEqual(a, b)

    def test_reset_discards_previous_rate(self):
        m = ProcessingMeter(1000, started=0)
        m.snapshot(100, now=10)
        m.snapshot(200, now=20)
        m.reset_rate()
        m.snapshot(210, now=30)
        self.assertEqual(m.snapshot(220, now=40)["recent_fps"], 1)
