"""Reproducible, entirely synthetic Portuguese tourism fixtures."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cached_property
from hashlib import sha256
from random import Random
from uuid import NAMESPACE_URL, uuid5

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
    ("museum", "Museu", "Exposição de história local", "An exhibition on local history"),
    ("park", "Parque", "Jardins e percursos pedestres", "Gardens and walking trails"),
    ("restaurant", "Restaurante", "Pratos regionais de Portugal", "Regional Portuguese dishes"),
    ("monument", "Monumento", "Património e arquitetura local", "Local heritage and architecture"),
    ("viewpoint", "Miradouro", "Vista panorâmica e trilhos", "Panoramic views and hiking trails"),
)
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
        sizes = ":".join(str(self.sizes[entity]) for entity in ENTITIES)
        return uuid5(NAMESPACE_URL, f"tabdd-tourism-v1:{self.profile}:{self.seed}:{self.anchor.date()}:{sizes}")

    @cached_property
    def ids(self):
        return {
            entity: tuple(uuid5(self.namespace, f"{entity}:{i}") for i in range(self.sizes[entity]))
            for entity in ("destinations", "pois", "users")
        }

    def document_prefix(self, entity):
        return sha256(self.namespace.bytes + entity.encode()).digest()[:8]

    def rng(self, phase):
        return Random(f"tabdd-tourism-v1:{self.seed}:{phase}")

    def created_at(self):
        return self.anchor - timedelta(days=180)

    def destinations(self):
        for i, identifier in enumerate(self.ids["destinations"]):
            city, region, lon, lat = PLACES[i % len(PLACES)]
            district = i // len(PLACES) + 1
            yield (identifier, f"{city} · zona {district:02d}", f"Roteiro sintético de {city}.",
                   region, lon, lat, self.created_at())

    def pois(self, category_ids):
        rng = self.rng("pois")
        for i, identifier in enumerate(self.ids["pois"]):
            destination = i % self.sizes["destinations"]
            city, _, lon, lat = PLACES[destination % len(PLACES)]
            slug, label, pt, en = CATEGORIES[i % len(CATEGORIES)]
            description = f"{pt} em {city}." if i % 3 else f"{en} in {city}."
            yield (identifier, self.ids["destinations"][destination], category_ids[slug],
                   f"{label} {i + 1:05d} · {city}", description,
                   round(lon + rng.uniform(-0.02, 0.02), 6),
                   round(lat + rng.uniform(-0.02, 0.02), 6), self.created_at())

    def users(self):
        for i, identifier in enumerate(self.ids["users"], start=1):
            yield (identifier, f"Visitante {i:05d}", f"{identifier.hex}@example.invalid", self.created_at())

    def preferences(self, category_ids):
        rng = self.rng("preferences")
        categories = list(category_ids.values())
        for user in self.ids["users"]:
            for category in rng.sample(categories, 2):
                yield user, category, self.created_at()

    def favorites(self):
        rng = self.rng("favorites")
        for user in self.ids["users"]:
            for poi in rng.sample(self.ids["pois"], min(3, self.sizes["pois"])):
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
        users, pois = self.ids["users"], self.ids["pois"]
        for i in range(self.sizes["events"]):
            user = users[int(rng.random() ** 2 * len(users))]
            event = {
                "user_id": str(user),
                "created_at": self.anchor - timedelta(seconds=rng.randrange(1, 60 * 86400)),
            }
            if i % 5 == 0:
                _, category, _, _ = rng.choice(CATEGORIES)
                city, _, _, _ = rng.choice(PLACES)
                event.update(event_type="semantic_search", details={
                    "query_text": f"Procurar {category.lower()} em {city}", "result_count": rng.randrange(1, 21),
                })
            else:
                event.update(
                    event_type="poi_view", poi_id=str(pois[int(rng.random() ** 2 * len(pois))]),
                    details={"source": rng.choice(("search", "catalog", "recommendation")),
                             "view_duration_s": rng.randrange(5, 181)},
                )
            yield event
