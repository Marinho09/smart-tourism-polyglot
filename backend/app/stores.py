"""Read adapters for PostgreSQL, MongoDB and Qdrant."""

import os
from pathlib import Path

import httpx
import psycopg
from dotenv import dotenv_values
from fastapi.concurrency import run_in_threadpool
from psycopg.rows import dict_row
from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError

from backend.app.embeddings import MODEL_VERSION
from database.vector.init import COLLECTION

POINT = "ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography"
POI_COLUMNS = """
    p.id, p.destination_id, p.category_id, p.name, p.description,
    ST_X(p.location::geometry) AS lon, ST_Y(p.location::geometry) AS lat,
    p.rating_count, p.rating_average, p.ratings_updated_at
"""
POI_FROM = "FROM points_of_interest p JOIN destinations d ON d.id = p.destination_id"
ACTIVE_POI = "p.deleted_at IS NULL AND d.deleted_at IS NULL"
DESTINATION_COLUMNS = """
    id, name, description, region, country_code, rating_count, rating_average, ratings_updated_at,
    ST_X(center_location::geometry) AS lon, ST_Y(center_location::geometry) AS lat
"""


class StoreUnavailable(Exception):
    def __init__(self, source):
        super().__init__(source)
        self.source = source


def settings():
    path = Path(__file__).resolve().parents[2] / ".env"
    values = dotenv_values(path, interpolate=False) | dict(os.environ)
    missing = [key for key in ("POSTGRES_PASSWORD", "MONGO_INITDB_ROOT_PASSWORD", "QDRANT_API_KEY")
               if not values.get(key)]
    if missing:
        raise RuntimeError("Missing API database settings: " + ", ".join(missing))
    return values


def poi_filters(category_id=None, destination_id=None):
    conditions = [ACTIVE_POI]
    params = []
    if category_id is not None:
        conditions.append("p.category_id = %s")
        params.append(category_id)
    if destination_id is not None:
        conditions.append("p.destination_id = %s")
        params.append(destination_id)
    return conditions, params


class Catalog:
    def __init__(self, config):
        self.connection = {
            "host": "127.0.0.1",
            "port": config.get("POSTGRES_PORT") or "5432",
            "dbname": config.get("POSTGRES_DB") or "smart_tourism",
            "user": config.get("POSTGRES_USER") or "tourism_admin",
            "password": config["POSTGRES_PASSWORD"],
            "connect_timeout": 5,
            "options": "-c statement_timeout=5000 -c default_transaction_read_only=on",
        }

    async def fetch(self, query, params=()):
        return await run_in_threadpool(self.fetch_sync, query, params)

    def fetch_sync(self, query, params):
        try:
            with psycopg.connect(
                **self.connection, autocommit=True, row_factory=dict_row,
            ) as pg:
                return pg.execute(query, params).fetchall()
        except (psycopg.OperationalError, psycopg.errors.QueryCanceled) as error:
            raise StoreUnavailable("postgresql") from error

    async def list_destinations(self, limit, offset):
        return await self.fetch(
            f"SELECT {DESTINATION_COLUMNS} FROM destinations WHERE deleted_at IS NULL ORDER BY id LIMIT %s OFFSET %s",
            (limit, offset),
        )

    async def list_categories(self):
        return await self.fetch("SELECT id, slug, name FROM categories ORDER BY slug, id")

    async def list_pois(self, limit, offset, category_id, destination_id, geo=None):
        conditions, params = poi_filters(category_id, destination_id)
        where = " AND ".join(conditions)
        if geo is None:
            return await self.fetch(
                f"SELECT {POI_COLUMNS} {POI_FROM} WHERE {where} ORDER BY p.id LIMIT %s OFFSET %s",
                (*params, limit, offset),
            )
        lat, lon, radius = geo
        return await self.fetch(
            f"""SELECT {POI_COLUMNS}, ST_Distance(p.location, q.center) AS distance_m
                {POI_FROM} CROSS JOIN (SELECT {POINT} AS center) q
                WHERE {where} AND ST_DWithin(p.location, q.center, %s)
                ORDER BY p.location <-> q.center, p.id LIMIT %s OFFSET %s""",
            (lon, lat, *params, radius, limit, offset),
        )

    async def detail(self, target_type, identifier):
        if target_type == "poi":
            rows = await self.fetch(f"SELECT {POI_COLUMNS} {POI_FROM} WHERE {ACTIVE_POI} AND p.id = %s", (identifier,))
        else:
            rows = await self.fetch(
                f"SELECT {DESTINATION_COLUMNS} FROM destinations WHERE deleted_at IS NULL AND id = %s",
                (identifier,),
            )
        return rows[0] if rows else None

    async def hydrate(self, ids, category_id=None, destination_id=None, geo=None):
        if not ids:
            return {}
        conditions, params = poi_filters(category_id, destination_id)
        conditions.append("p.id = ANY(%s::uuid[])")
        params.append(ids)
        if geo:
            lat, lon, radius = geo
            conditions.append(f"ST_DWithin(p.location, {POINT}, %s)")
            params.extend((lon, lat, radius))
        rows = await self.fetch(f"SELECT {POI_COLUMNS} {POI_FROM} WHERE " + " AND ".join(conditions), params)
        return {row["id"]: row for row in rows}

    async def user_context(self, user_id):
        rows = await self.fetch(
            """SELECT ARRAY(SELECT category_id FROM user_preferences WHERE user_id = u.id) AS categories,
                      ARRAY(SELECT poi_id FROM favorites WHERE user_id = u.id) AS favorites
               FROM users u WHERE u.id = %s AND u.status = 'active'""",
            (user_id,),
        )
        return rows[0] if rows else None

    async def popular(self, category_ids, excluded, limit):
        return await self.fetch(
            f"""WITH ranked AS (
                  SELECT {POI_COLUMNS}, p.category_id = ANY(%s::smallint[]) AS preferred,
                         ROW_NUMBER() OVER (PARTITION BY p.category_id ORDER BY
                             (p.rating_count >= 3) DESC, p.rating_average DESC NULLS LAST,
                             p.rating_count DESC, p.id) AS category_rank
                  {POI_FROM}
                  WHERE {ACTIVE_POI} AND NOT (p.id = ANY(%s::uuid[]))
                )
                SELECT * FROM ranked ORDER BY preferred DESC, category_rank,
                    (rating_count >= 3) DESC, rating_average DESC NULLS LAST, rating_count DESC, id LIMIT %s""",
            (category_ids, excluded, limit),
        )


class Documents:
    def __init__(self, config):
        self.client = AsyncMongoClient(
            host="127.0.0.1", port=int(config.get("MONGO_PORT") or "27017"),
            username=config.get("MONGO_INITDB_ROOT_USERNAME") or "tourism_admin",
            password=config["MONGO_INITDB_ROOT_PASSWORD"], authSource="admin",
            serverSelectionTimeoutMS=3000, timeoutMS=5000, tz_aware=True,
        )
        self.db = self.client[config.get("MONGO_APP_DATABASE") or "smart_tourism"]

    async def reviews(self, target_type, identifier):
        try:
            cursor = self.db.reviews.find(
                {"target_type": target_type, "target_id": str(identifier)},
                {"rating": 1, "comment": 1, "created_at": 1, "language": 1, "user_id": 1},
            ).sort([("created_at", -1), ("_id", -1)]).limit(5)
            return [{**row, "id": str(row["_id"])} async for row in cursor]
        except PyMongoError as error:
            raise StoreUnavailable("mongodb") from error

    async def recent_views(self, user_id, since):
        try:
            cursor = self.db.activity_events.find(
                {"user_id": str(user_id), "event_type": "poi_view", "created_at": {"$gte": since}},
                {"_id": 0, "poi_id": 1},
            ).sort("created_at", -1).limit(30)
            return [row["poi_id"] async for row in cursor]
        except PyMongoError as error:
            raise StoreUnavailable("mongodb") from error


class Vectors:
    def __init__(self, config):
        base = config.get("QDRANT_URL") or f"http://127.0.0.1:{config.get('QDRANT_HTTP_PORT') or '6333'}"
        self.client = httpx.AsyncClient(base_url=base.rstrip("/"), headers={"api-key": config["QDRANT_API_KEY"]},
                                        timeout=5, trust_env=False)

    async def post(self, path, body):
        try:
            response = await self.client.post(COLLECTION + path, json=body)
            response.raise_for_status()
            document = response.json()
            if document["status"] != "ok":
                raise ValueError("Unexpected Qdrant response status")
            return document["result"]
        except (httpx.HTTPError, ValueError, KeyError) as error:
            raise StoreUnavailable("qdrant") from error

    async def search(self, vector, limit, category_id=None, destination_id=None, geo=None, excluded=()):
        filters = {"must": [{"key": "model_version", "match": {"value": MODEL_VERSION}}]}
        if category_id is not None:
            filters["must"].append({"key": "category_id", "match": {"value": category_id}})
        if destination_id is not None:
            filters["must"].append({"key": "destination_id", "match": {"value": str(destination_id)}})
        if geo is not None:
            lat, lon, radius = geo
            filters["must"].append({"key": "location", "geo_radius": {"center": {"lat": lat, "lon": lon}, "radius": radius}})
        if excluded:
            filters["must_not"] = [{"has_id": [str(identifier) for identifier in excluded]}]
        result = await self.post("/points/query", {"query": vector, "filter": filters, "limit": limit})
        return result["points"]

    async def retrieve(self, ids):
        if not ids:
            return []
        points = await self.post("/points", {"ids": [str(identifier) for identifier in ids],
                                            "with_payload": ["model_version"], "with_vector": True})
        return [point for point in points if (point.get("payload") or {}).get("model_version") == MODEL_VERSION]
