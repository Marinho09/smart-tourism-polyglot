"""FastAPI routes for the W01–W05 read workloads."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import hypot, isfinite
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from backend.app import schemas
from backend.app.embeddings import QueryEncoder
from backend.app.interactions import Interactions
from backend.app.stores import Catalog, Documents, StoreUnavailable, Vectors, settings
from backend.app.user_routes import router as user_routes
from backend.app.user_store import Accounts
from database.vector.init import VECTOR_CONFIG

VECTOR_SIZE = VECTOR_CONFIG["size"]
VIEW_WINDOW = timedelta(days=60)


@dataclass
class Services:
    catalog: Catalog
    documents: Documents
    vectors: Vectors
    encode: QueryEncoder


def get_services(request: Request):
    return request.app.state.services


Service = Annotated[Services, Depends(get_services)]


def page(rows, query):
    return {"items": rows[:query.limit],
            "next_offset": query.offset + query.limit if len(rows) > query.limit else None}


def point_id(value):
    try:
        return UUID(value) if isinstance(value, str) else None
    except ValueError:
        return None


def unit_vector(vector):
    if not isinstance(vector, list) or len(vector) != VECTOR_SIZE:
        return None
    if not all(isinstance(value, (int, float)) and isfinite(value) for value in vector):
        return None
    length = hypot(*vector)
    return [value / length for value in vector] if length else None


def interest_vector(points, weights):
    aggregate = [0.0] * VECTOR_SIZE
    used = set()
    for point in points:
        identifier = point_id(point.get("id"))
        if identifier in used or identifier not in weights:
            continue
        vector = unit_vector(point.get("vector"))
        if vector is not None:
            used.add(identifier)
            weight = weights[identifier]
            for i, value in enumerate(vector):
                aggregate[i] += value * weight
    return unit_vector(aggregate)


async def ranked_pois(catalog, hits, limit, category_id=None, destination_id=None, geo=None, excluded=()):
    scores = {}
    for point in hits:
        identifier = point_id(point.get("id"))
        score = point.get("score")
        if identifier is not None and identifier not in excluded and isinstance(score, (int, float)) and isfinite(score):
            scores.setdefault(identifier, score)
    rows = await catalog.hydrate(list(scores), category_id, destination_id, geo)
    return [{**rows[identifier], "score": score} for identifier, score in scores.items()
            if identifier in rows][:limit]


async def details(services, target_type, identifier):
    item = await services.catalog.detail(target_type, identifier)
    if item is None:
        raise HTTPException(404, "Catalogue item not found")
    try:
        reviews = await services.documents.reviews(target_type, identifier)
    except StoreUnavailable:
        return {"item": item, "recent_reviews": None, "reviews_status": "unavailable"}
    return {"item": item, "recent_reviews": reviews, "reviews_status": "available"}


async def load_recent_views(documents, user_id):
    try:
        return await documents.recent_views(user_id, datetime.now(UTC) - VIEW_WINDOW), False
    except StoreUnavailable:
        return [], True


def create_app(services=None):
    @asynccontextmanager
    async def lifespan(app):
        if services is not None:
            app.state.services = services
            yield
            return
        config = settings()
        documents = Documents(config)
        try:
            vectors = Vectors(config)
            try:
                catalog = Catalog(config)
                accounts = Accounts(catalog.connection)
                interactions = Interactions(config, accounts)
                try:
                    app.state.services = Services(catalog, documents, vectors, QueryEncoder())
                    app.state.accounts = accounts
                    app.state.interactions = interactions
                    yield
                finally:
                    interactions.client.close()
            finally:
                await vectors.client.aclose()
        finally:
            await documents.client.close()

    app = FastAPI(
        title="Smart Tourism Platform",
        version="0.1.0",
        description="Local academic demo. A user UUID selects a demo profile and provides no authentication.",
        lifespan=lifespan,
    )
    app.include_router(user_routes)

    @app.exception_handler(StoreUnavailable)
    async def unavailable(_request: Request, error: StoreUnavailable):
        return JSONResponse(status_code=503, content={"detail": f"{error.source} unavailable"})

    @app.get("/destinations", response_model=schemas.Page[schemas.Destination], tags=["W01"])
    async def destinations(query: Annotated[schemas.Pagination, Query()], services: Service):
        return page(await services.catalog.list_destinations(query.limit + 1, query.offset), query)

    @app.get("/categories", response_model=list[schemas.Category], tags=["W01"])
    async def categories(services: Service):
        return await services.catalog.list_categories()

    @app.get("/pois", response_model=schemas.Page[schemas.Poi], tags=["W01"])
    async def pois(query: Annotated[schemas.CatalogQuery, Query()], services: Service):
        rows = await services.catalog.list_pois(query.limit + 1, query.offset, query.category_id, query.destination_id)
        return page(rows, query)

    @app.get("/destinations/{destination_id}", response_model=schemas.Detail[schemas.Destination], tags=["W02"])
    async def destination_detail(destination_id: UUID, services: Service):
        return await details(services, "destination", destination_id)

    @app.get("/pois/{poi_id}", response_model=schemas.Detail[schemas.Poi], tags=["W02"])
    async def poi_detail(poi_id: UUID, services: Service):
        return await details(services, "poi", poi_id)

    @app.get("/search/nearby", response_model=schemas.Page[schemas.NearbyPoi], tags=["W03"])
    async def nearby(query: Annotated[schemas.NearbyQuery, Query()], services: Service):
        rows = await services.catalog.list_pois(query.limit + 1, query.offset, query.category_id,
                                               query.destination_id, query.geo())
        return page(rows, query)

    @app.get("/search/semantic", response_model=list[schemas.RankedPoi], tags=["W04"])
    async def semantic(query: Annotated[schemas.SemanticQuery, Query()], services: Service):
        try:
            vector = unit_vector(await run_in_threadpool(services.encode, query.q))
        except (OSError, RuntimeError, ImportError) as error:
            raise StoreUnavailable("embedding model") from error
        if vector is None:
            raise StoreUnavailable("embedding model")
        geo = query.geo()
        hits = await services.vectors.search(vector, query.limit * 5, query.category_id, query.destination_id, geo)
        return await ranked_pois(services.catalog, hits, query.limit, query.category_id, query.destination_id, geo)

    @app.get("/users/{user_id}/recommendations", response_model=schemas.Recommendations, tags=["W05"])
    async def recommendations(user_id: UUID, services: Service, limit: schemas.SearchLimit = 10):
        context, (views, mongo_unavailable) = await asyncio.gather(
            services.catalog.user_context(user_id), load_recent_views(services.documents, user_id),
        )
        if context is None:
            raise HTTPException(404, "Active user not found")
        degraded = ["mongodb"] if mongo_unavailable else []
        favorites = set(context["favorites"])
        view_ids = {identifier for view in views if (identifier := point_id(view)) is not None}
        weights = {identifier: 3 * (identifier in favorites) + (identifier in view_ids)
                   for identifier in favorites | view_ids}
        active = await services.catalog.hydrate(list(weights))
        weights = {identifier: weights[identifier] for identifier in active}
        try:
            vector = interest_vector(await services.vectors.retrieve(list(weights)), weights) if weights else None
            if vector is not None:
                hits = await services.vectors.search(vector, limit * 5, excluded=favorites)
                items = await ranked_pois(services.catalog, hits, limit, excluded=favorites)
                if items:
                    return {"strategy": "personalized", "degraded_sources": degraded, "items": items}
        except StoreUnavailable as error:
            if error.source != "qdrant":
                raise
            degraded.append("qdrant")
        preferred = context["categories"]
        items = await services.catalog.popular(preferred, list(favorites), limit)
        return {"strategy": "preferences" if preferred else "popular", "degraded_sources": degraded, "items": items}

    return app


app = create_app()
