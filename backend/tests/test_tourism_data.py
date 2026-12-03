import unittest
from datetime import UTC, datetime, timedelta
from itertools import islice

from scripts.tourism_data import ENTITIES, PROFILES, Dataset


def dataset(profile="small", seed=2026):
    return Dataset(profile, seed, datetime(2026, 12, 3, tzinfo=UTC),
                   dict(zip(ENTITIES, PROFILES[profile], strict=True)))


class DatasetTests(unittest.TestCase):
    def test_repeatable_rows_and_namespaces(self):
        first, replay = dataset(), dataset()
        self.assertEqual(first.ids, replay.ids)
        self.assertEqual(list(first.reviews()), list(replay.reviews()))
        self.assertEqual(list(first.events()), list(replay.events()))
        self.assertEqual(first.document_prefix("events"), replay.document_prefix("events"))
        self.assertNotEqual(first.document_prefix("events"), first.document_prefix("reviews"))
        self.assertNotEqual(first.namespace, dataset(seed=7).namespace)
        self.assertNotEqual(first.namespace, dataset("benchmark").namespace)

    def test_small_counts_and_references(self):
        data = dataset()
        targets = {
            "destination": set(map(str, data.ids["destinations"])),
            "poi": set(map(str, data.ids["pois"])),
        }
        users = set(map(str, data.ids["users"]))
        self.assertEqual(tuple(len(data.ids[key]) for key in ENTITIES[:3]), (10, 100, 100))
        reviews, events = list(data.reviews()), list(data.events())
        self.assertEqual((len(reviews), len(events)), (500, 1000))
        self.assertEqual({review["target_type"] for review in reviews}, set(targets))
        for review in reviews:
            self.assertIn(review["user_id"], users)
            self.assertIn(review["target_id"], targets[review["target_type"]])
            self.assertIn(review["rating"], range(1, 6))
        for event in events:
            self.assertIn(event["user_id"], users)
            self.assertGreater(event["created_at"], data.anchor - timedelta(days=60))
            self.assertLess(event["created_at"], data.anchor)
            if event["event_type"] == "poi_view":
                self.assertIn(event["poi_id"], targets["poi"])
            else:
                self.assertNotIn("poi_id", event)
                self.assertIn("query_text", event["details"])

    def test_benchmark_event_stream_can_be_partially_consumed(self):
        data = dataset("benchmark")
        self.assertEqual(data.sizes["events"], 5_000_000)
        self.assertEqual(len(list(islice(data.events(), 3))), 3)


if __name__ == "__main__":
    unittest.main()
