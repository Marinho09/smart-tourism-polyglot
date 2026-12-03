import os
import subprocess
import sys
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import islice

from scripts.dataset_stats import measure
from scripts.tourism_data import CATEGORIES, ENTITIES, PLACES, PROFILES, Dataset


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

    def test_activity_and_review_extension_preserves_existing_prefix(self):
        original = dataset()
        extended = replace(original, sizes=original.sizes | {"reviews": 601, "events": 1201})
        self.assertEqual(original.namespace, extended.namespace)
        self.assertEqual(original.ids, extended.ids)
        for entity in ("reviews", "events"):
            self.assertEqual(original.document_prefix(entity), extended.document_prefix(entity))
            self.assertEqual(list(getattr(original, entity)()),
                             list(islice(getattr(extended, entity)(), original.sizes[entity])))

    def test_geography_semantic_diversity_and_personalization(self):
        for profile in PROFILES:
            with self.subTest(profile=profile):
                data = dataset(profile)
                stats = measure(data, event_limit=50_000)
                self.assertEqual(stats["city_categories"], len(PLACES) * len(CATEGORIES))
                self.assertEqual(stats["city_categories"], stats["expected_city_categories"])
                self.assertFalse(stats["missing_city_categories"])
                self.assertGreaterEqual(stats["distinct_descriptions"] / stats["pois"], .9)
                self.assertEqual(stats["distinct_centers"], data.sizes["destinations"])
                self.assertLess(stats["furthest_poi_km"], 16)
                for kind in ("favorites", "views"):
                    share = stats[f"{kind}_matching"] / stats[f"{kind}_total"]
                    self.assertTrue(.70 <= share <= .80, f"{kind} preference match: {share:.1%}")
                rows = list(data.pois(dict(CATEGORIES)))
                for row in rows:
                    self.assertTrue(-180 <= row[5] <= 180 and -90 <= row[6] <= 90)
                descriptions = " ".join(row[4].lower() for row in rows)
                for term in (
                    "praia atlântica", "praia fluvial", "freshwater beach", "famílias", "family-friendly",
                    "tranquilo", "quiet", "comida tradicional portuguesa", "traditional portuguese food",
                    "história local", "nature trails",
                ):
                    self.assertIn(term, descriptions)

    def test_seed_changes_catalog_and_is_stable_across_processes(self):
        command = """
from datetime import UTC, datetime
from hashlib import sha256
from scripts.tourism_data import ENTITIES, PROFILES, Dataset, CATEGORIES
import sys
d = Dataset('small', int(sys.argv[1]), datetime(2026, 12, 3, tzinfo=UTC),
            dict(zip(ENTITIES, PROFILES['small'])))
rows = (list(d.destinations()), list(d.pois(dict(CATEGORIES))), list(d.events()), list(d.favorites()))
print(sha256(repr(rows).encode()).hexdigest())
"""
        def digest(seed, hash_seed):
            return subprocess.check_output([sys.executable, "-c", command, str(seed)],
                                           env=os.environ | {"PYTHONHASHSEED": str(hash_seed)})

        self.assertEqual(digest(2026, 1), digest(2026, 2))
        self.assertNotEqual(digest(2026, 1), digest(2027, 1))


if __name__ == "__main__":
    unittest.main()
