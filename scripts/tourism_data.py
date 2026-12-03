"""Reproducible, entirely synthetic Portuguese tourism fixtures."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cached_property
from hashlib import sha256
from random import Random
from uuid import NAMESPACE_URL, uuid5

from scripts.tourism_descriptions import describe

ENTITIES = ("destinations", "pois", "users", "reviews", "events")
PROFILES = {
    "small": (10, 100, 100, 500, 1_000),
    "benchmark": (300, 20_000, 50_000, 500_000, 5_000_000),
}
PLACES = (
    ("Porto", "Norte", -8.61, 41.15),
    ("Braga", "Norte", -8.43, 41.55),
    ("Aveiro", "Centro", -8.65, 40.64),
    ("Coimbra", "Centro", -8.43, 40.21),
    ("Lisboa", "Lisboa", -9.14, 38.72),
    ("Sintra", "Lisboa", -9.38, 38.80),
    ("Évora", "Alentejo", -7.91, 38.57),
    ("Faro", "Algarve", -7.93, 37.02),
    ("Funchal", "Madeira", -16.91, 32.65),
    ("Ponta Delgada", "Açores", -25.67, 37.74),
)
CATEGORIES = (
    ("museum", "Museu"),
    ("park", "Parque"),
    ("restaurant", "Restaurante"),
    ("monument", "Monumento"),
    ("viewpoint", "Miradouro"),
    ("beach", "Praia"),
)
# Approximate regional reference points. Inland cities use river/reservoir shores.
WATERFRONTS = (
    (-8.69, 41.16, "coast"), (-8.38, 41.57, "freshwater"),
    (-8.75, 40.62, "coast"), (-8.42, 40.18, "freshwater"),
    (-9.28, 38.70, "coast"), (-9.47, 38.82, "coast"),
    (-7.92, 38.68, "freshwater"), (-7.99, 37.00, "coast"),
    (-16.95, 32.64, "coast"), (-25.61, 37.75, "coast"),
)
PERSONAS = (
    ("museum", "monument"),
    ("park", "viewpoint"),
    ("restaurant", "monument"),
    ("beach", "viewpoint"),
    ("park", "beach"),
)
INTEREST_SHARE = 0.75
COMMENTS = {
    "pt": ("Visita pouco interessante.", "Esperava mais.", "Visita agradável.",
           "Boa experiência.", "Excelente visita, recomendo."),
    "en": ("The visit was disappointing.", "I expected more.", "A pleasant visit.",
           "A good experience.", "An excellent visit. Highly recommended."),
}


@dataclass(frozen=True)
class Dataset:
    profile: str
    seed: int
    anchor: datetime
    sizes: dict

    @cached_property
    def namespace(self):
        catalog = ":".join(str(self.sizes[entity]) for entity in ENTITIES[:3])
        return uuid5(NAMESPACE_URL, f"tabdd-tourism-v2:{self.profile}:{self.seed}:{self.anchor.date()}:{catalog}")

    @cached_property
    def ids(self):
        return {
            entity: tuple(uuid5(self.namespace, f"{entity}:{i}") for i in range(self.sizes[entity]))
            for entity in ("destinations", "pois", "users")
        }

    def document_prefix(self, entity):
        return sha256(self.namespace.bytes + entity.encode()).digest()[:8]

    def rng(self, phase):
        return Random(f"tabdd-tourism-v2:{self.seed}:{phase}")

    def created_at(self):
        return self.anchor - timedelta(days=180)

    @cached_property
    def destination_centers(self):
        rng = self.rng("destinations")
        # Spread districts across a local grid, with bounded within-cell jitter.
        centers = []
        for i in range(self.sizes["destinations"]):
            district, city = divmod(i, len(PLACES))
            _, _, lon, lat = PLACES[city]
            centers.append((
                round(lon + ((district % 7) - 3) * .004 + rng.uniform(-.001, .001), 6),
                round(lat + ((district // 7 % 7) - 3) * .003 + rng.uniform(-.0008, .0008), 6),
            ))
        return tuple(centers)

    def destinations(self):
        for i, identifier in enumerate(self.ids["destinations"]):
            city, region, _, _ = PLACES[i % len(PLACES)]
            lon, lat = self.destination_centers[i]
            district = i // len(PLACES) + 1
            yield (identifier, f"{city} · zona {district:02d}", f"Zona turística simulada na região de {city}.",
                   region, lon, lat, self.created_at())

    def poi_category(self, i):
        lap, destination = divmod(i, self.sizes["destinations"])
        district, city = divmod(destination, len(PLACES))
        return CATEGORIES[(lap + district + city) % len(CATEGORIES)]

    def pois(self, category_ids):
        geometry = self.rng("poi-locations")
        text = self.rng("poi-descriptions")
        for i, identifier in enumerate(self.ids["pois"]):
            destination = i % self.sizes["destinations"]
            city_index = destination % len(PLACES)
            city, _, _, _ = PLACES[city_index]
            slug, label = self.poi_category(i)
            lon, lat = self.destination_centers[destination]
            spread = .012
            shore = None
            if slug == "beach":
                lon, lat, shore = WATERFRONTS[city_index]
                spread = .002
            description = describe(text, slug, city, shore, text.random() < .4)
            yield (identifier, self.ids["destinations"][destination], category_ids[slug],
                   f"{label} {i + 1:05d} · {city}", description,
                   round(lon + geometry.uniform(-spread, spread), 6),
                   round(lat + geometry.uniform(-spread, spread), 6), self.created_at())

    def users(self):
        for i, identifier in enumerate(self.ids["users"], start=1):
            yield (identifier, f"Visitante {i:05d}", f"{identifier.hex}@example.invalid", self.created_at())

    @cached_property
    def persona_order(self):
        return self.rng("personas").sample(PERSONAS, len(PERSONAS))

    def interests(self, user_index):
        return self.persona_order[user_index % len(PERSONAS)]

    @cached_property
    def poi_pools(self):
        by_category = {slug: [] for slug, _ in CATEGORIES}
        for i, poi in enumerate(self.ids["pois"]):
            by_category[self.poi_category(i)[0]].append(poi)
        return {
            persona: tuple(
                [poi for slug, _ in CATEGORIES if (slug in persona) == preferred for poi in by_category[slug]]
                for preferred in (True, False)
            )
            for persona in PERSONAS
        }

    def preferences(self, category_ids):
        for i, user in enumerate(self.ids["users"]):
            for slug in self.interests(i):
                yield user, category_ids[slug], self.created_at()

    def favorites(self):
        rng = self.rng("favorites")
        count = min(3, self.sizes["pois"])
        for i, user in enumerate(self.ids["users"]):
            preferred, explore = self.poi_pools[self.interests(i)]
            ideal = count * INTEREST_SHARE
            favored_count = int(ideal) + int(rng.random() < ideal % 1)
            favored_count = min(len(preferred), max(favored_count, count - len(explore)))
            for poi in rng.sample(preferred, favored_count) + rng.sample(explore, count - favored_count):
                yield user, poi, self.created_at()

    def reviews(self):
        rng = self.rng("reviews")
        for i in range(self.sizes["reviews"]):
            target_type = "destination" if i % 5 == 0 else "poi"
            targets = self.ids["destinations" if target_type == "destination" else "pois"]
            target = targets[int(rng.random() ** 2 * len(targets))]
            created = self.anchor - timedelta(seconds=rng.randrange(1, 150 * 86400))
            rating = rng.choice((1, 2, 3, 4, 4, 5, 5, 5))
            language = rng.choice(("pt", "pt", "en"))
            yield {
                "user_id": str(rng.choice(self.ids["users"])),
                "target_type": target_type, "target_id": str(target), "rating": rating,
                "comment": COMMENTS[language][rating - 1], "language": language,
                "created_at": created, "updated_at": created,
            }

    def events(self):
        rng = self.rng("events")
        users = self.ids["users"]
        for i in range(self.sizes["events"]):
            user_index = int(rng.random() ** 2 * len(users))
            user = users[user_index]
            event = {
                "user_id": str(user),
                "created_at": self.anchor - timedelta(seconds=rng.randrange(1, 60 * 86400)),
            }
            if i % 5 == 0:
                _, category = rng.choice(CATEGORIES)
                city, _, _, _ = rng.choice(PLACES)
                event.update(event_type="semantic_search", details={
                    "query_text": f"Procurar {category.lower()} em {city}", "result_count": rng.randrange(1, 21),
                })
            else:
                preferred, explore = self.poi_pools[self.interests(user_index)]
                pool = (preferred if rng.random() < INTEREST_SHARE else explore) or preferred or explore
                event.update(
                    event_type="poi_view", poi_id=str(pool[int(rng.random() ** 2 * len(pool))]),
                    details={"source": rng.choice(("search", "catalog", "recommendation")),
                             "view_duration_s": rng.randrange(5, 181)},
                )
            yield event
