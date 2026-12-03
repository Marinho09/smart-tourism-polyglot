"""Measure synthetic dataset coverage and preferences without database writes."""

import argparse
import json
from datetime import UTC, datetime
from itertools import islice
from math import asin, cos, radians, sin, sqrt

from scripts.tourism_data import CATEGORIES, DEMO_EDITIONS, ENTITIES, PLACES, PROFILES, Dataset
from scripts.demo_zones import DEMO_ZONES


def distance_km(origin, destination):
    lon1, lat1 = map(radians, origin)
    lon2, lat2 = map(radians, destination)
    distance = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(distance))


def measure(data, event_limit=None):
    categories = {slug: slug for slug, _ in CATEGORIES}
    destinations = {row[0]: (row[1].split(" · ", 1)[0], row[4:6]) for row in data.destinations()}
    pois = {row[0]: (row[1], row[2], row[4], row[5:7]) for row in data.pois(categories)}
    preferences = {str(user): data.interests(i) for i, user in enumerate(data.ids["users"])}
    coverage = {(destinations[destination][0], category) for destination, category, _, _ in pois.values()}
    cities = {row[0] for row in destinations.values()}
    expected = {(city, slug) for city, *_ in PLACES for slug in categories if city in cities}
    if data.profile == "demo":
        expected = {(city, slug) for city, slug in expected
                    if slug != "beach" or any(zone[3] for zone in DEMO_ZONES[city])}
    favorite_matches = favorite_total = 0
    for user, poi, _ in data.favorites():
        favorite_total += 1
        favorite_matches += pois[poi][1] in preferences[str(user)]
    poi_categories = {str(poi): row[1] for poi, row in pois.items()}
    view_matches = view_total = events = 0
    for event in islice(data.events(), event_limit):
        events += 1
        if event["event_type"] == "poi_view":
            view_total += 1
            view_matches += poi_categories[event["poi_id"]] in preferences[event["user_id"]]
    return {
        "city_categories": len(coverage),
        "expected_city_categories": len(expected),
        "missing_city_categories": sorted(expected - coverage),
        "distinct_descriptions": len({row[2] for row in pois.values()}),
        "pois": len(pois),
        "distinct_centers": len({row[1] for row in destinations.values()}),
        "destinations": len(destinations),
        "furthest_poi_km": round(max(distance_km(destinations[destination][1], coords)
                                     for destination, _, _, coords in pois.values()), 2),
        "favorites_matching": favorite_matches,
        "favorites_total": favorite_total,
        "views_matching": view_matches,
        "views_total": view_total,
        "events": events,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PROFILES, required=True)
    parser.add_argument("--demo-edition", choices=DEMO_EDITIONS, default="editorial")
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()
    sizes = dict(zip(ENTITIES, PROFILES[args.profile], strict=True))
    data = Dataset(args.profile, args.seed, datetime(2026, 12, 3, tzinfo=UTC), sizes, args.demo_edition)
    results = measure(data)
    results["reviews"] = sum(1 for _ in data.reviews())
    print(json.dumps(results, ensure_ascii=False))
