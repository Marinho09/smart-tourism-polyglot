import os
import subprocess
import sys
import unittest
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import islice
from math import hypot

from scripts.dataset_stats import measure
from scripts.demo_editorial import LAND_CENTRES, SHORE_APPROACHES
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
                data = replace(dataset(profile), demo_edition="classic")
                stats = measure(data, event_limit=50_000)
                if profile != "demo":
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

    def test_demo_covers_named_zones_and_connects_seeded_interactions(self):
        data = dataset("demo")
        zones = {row[0]: row[1] for row in data.destinations()}
        cities = Counter(zone.split(" · ")[0] for zone in zones.values())
        self.assertEqual(cities, {city: 4 for city, *_ in PLACES})
        pois = {row[0]: (row[1], row[2]) for row in data.pois({slug: slug for slug, _ in CATEGORIES})}
        self.assertEqual(len(pois), 400)
        self.assertEqual(Counter(zone for zone, _ in pois.values()), {zone: 10 for zone in zones})
        self.assertEqual(len({zone for zone, _ in pois.values()}), 40)
        self.assertNotEqual(data.namespace, dataset("small").namespace)
        self.assertFalse(set(zones) & set(dataset("small").ids["destinations"]))
        expected_saved = {(user, pois[poi][0]) for user, poi, _ in data.favorites()}
        self.assertEqual({(user, zone) for user, zone, _ in data.destination_favorites()}, expected_saved)
        review_targets = {(review["target_type"], review["target_id"]) for review in data.reviews()}
        self.assertEqual(review_targets, {("destination", str(zone)) for zone in zones}
                         | {("poi", str(poi)) for poi in pois})
        self.assertEqual(list(data.pois(dict(CATEGORIES))), list(dataset("demo").pois(dict(CATEGORIES))))

    def test_editorial_content_uses_unique_names_and_coherent_coordinates(self):
        data = dataset("demo")
        classic = replace(data, demo_edition="classic")
        self.assertNotEqual(data.namespace, classic.namespace)
        self.assertFalse(set(data.ids["pois"]) & set(classic.ids["pois"]))
        rows = list(data.pois({slug: slug for slug, _ in CATEGORIES}))
        destinations = {row[0]: (row[1], row[4:6]) for row in data.destinations()}
        self.assertEqual(len({name.casefold() for _, _, _, name, *_ in rows}), 400)
        self.assertEqual(len({description for _, _, _, _, description, *_ in rows}), 400)
        self.assertEqual({row[2] for row in rows}, {slug for slug, _ in CATEGORIES})
        for _, destination, slug, name, description, lon, lat, _ in rows:
            label, centre = destinations[destination]
            city, zone = label.split(" · ", 1)
            self.assertNotRegex(name, r"\d")
            self.assertIn(city, description)
            self.assertIn(zone, description)
            self.assertNotIn("Paragem turística perto de", description)
            if slug == "beach":
                anchor = SHORE_APPROACHES[(city, zone)]
                self.assertLess(hypot(lon - anchor[0], lat - anchor[1]), .00015)
            else:
                self.assertLess(hypot(lon - centre[0], lat - centre[1]), .0015)
                if (city, zone) in SHORE_APPROACHES:
                    self.assertIn((city, zone), LAND_CENTRES)
                    self.assertNotEqual(centre, SHORE_APPROACHES[(city, zone)])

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
