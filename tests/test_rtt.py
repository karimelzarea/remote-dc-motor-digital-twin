import unittest
from net.rtt import RTTTracker

class RTTTrackerTests(unittest.TestCase):
    def test_ack_calculates_rtt_from_matching_command(self):
        tracker = RTTTracker()
        tracker.record_send(7, sent_at=10.0)
        self.assertAlmostEqual(tracker.acknowledge(7, received_at=10.0125), 12.5)

    def test_unknown_ack_has_no_rtt_sample(self):
        tracker = RTTTracker()
        self.assertIsNone(tracker.acknowledge(0, received_at=10.0))
        self.assertEqual(tracker.summary()["count"], 0)

    def test_summary(self):
        tracker = RTTTracker()
        tracker.record_send(1, sent_at=1.0)
        tracker.acknowledge(1, received_at=1.010)
        tracker.record_send(2, sent_at=2.0)
        tracker.acknowledge(2, received_at=2.020)
        self.assertEqual(tracker.summary()["count"], 2)
        self.assertAlmostEqual(tracker.summary()["mean_ms"], 15.0)

if __name__ == "__main__":
    unittest.main()
