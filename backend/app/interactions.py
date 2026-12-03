"""MongoDB reviews and activity, coordinated with PostgreSQL catalogue and rating jobs."""

import logging
from contextlib import contextmanager
from datetime import UTC, datetime
from itertools import batched
from uuid import UUID

import psycopg
from bson import ObjectId
from fastapi import HTTPException
from psycopg.rows import tuple_row
from pymongo import MongoClient, ReturnDocument
from pymongo.errors import PyMongoError

from backend.app.stores import StoreUnavailable
from scripts import background_jobs as jobs
from scripts.ingest import RATING_JOB
from scripts.refresh_ratings import refresh_rating

logger = logging.getLogger(__name__)
RECENT = [("created_at", -1), ("_id", -1)]


def timestamp():
    now = datetime.now(UTC)
    return now.replace(microsecond=now.microsecond // 1000 * 1000)


def document(row):
    return {**row, "id": str(row["_id"])}


class Interactions:
    def __init__(self, config, accounts):
        self.accounts = accounts
        self.client = MongoClient(
            host="127.0.0.1", port=int(config.get("MONGO_PORT") or "27017"),
            username=config.get("MONGO_INITDB_ROOT_USERNAME") or "tourism_admin",
            password=config["MONGO_INITDB_ROOT_PASSWORD"], authSource="admin",
            serverSelectionTimeoutMS=3000, timeoutMS=5000, tz_aware=True,
        )
        self.db = self.client[config.get("MONGO_APP_DATABASE") or "smart_tourism"]

    @contextmanager
    def mongo(self):
        try:
            yield self.db
        except PyMongoError as error:
            raise StoreUnavailable("mongodb") from error

    def check_target(self, user_id, target_type, target_id):
        with self.accounts.connect() as pg, pg.transaction():
            self.accounts.active_user(pg, user_id, "FOR SHARE")
            self.accounts.active_target(pg, target_type, target_id)

    def record_view(self, user_id, poi_id):
        self.check_target(user_id, "poi", poi_id)
        row = {"_id": ObjectId(), "user_id": str(user_id), "event_type": "poi_view",
               "poi_id": str(poi_id), "created_at": timestamp(), "details": {"source": "catalog"}}
        with self.mongo() as mongo:
            mongo.activity_events.insert_one(row)
        return document(row)

    def activity(self, user_id, limit, offset):
        self.accounts.profile(user_id)
        with self.mongo() as mongo:
            return [document(row) for row in mongo.activity_events.find(
                {"user_id": str(user_id)},
            ).sort(RECENT).skip(offset).limit(limit)]

    def active_review_rows(self, pg, rows):
        poi_ids = [UUID(row["target_id"]) for row in rows if row["target_type"] == "poi"]
        destination_ids = [UUID(row["target_id"]) for row in rows if row["target_type"] == "destination"]
        active = {("poi", str(row["id"])) for row in pg.execute(
            """SELECT p.id FROM points_of_interest p JOIN destinations d ON d.id = p.destination_id
               WHERE p.deleted_at IS NULL AND d.deleted_at IS NULL AND p.id = ANY(%s::uuid[])""", (poi_ids,),
        )}
        active.update(("destination", str(row["id"])) for row in pg.execute(
            "SELECT id FROM destinations WHERE deleted_at IS NULL AND id = ANY(%s::uuid[])", (destination_ids,),
        ))
        return [row for row in rows if (row["target_type"], row["target_id"]) in active]

    def list_reviews(self, user_id, limit, offset):
        items = []
        with self.accounts.connect() as pg, self.mongo() as mongo:
            self.accounts.active_user(pg, user_id)
            with mongo.reviews.find({"user_id": str(user_id)}).sort(RECENT) as cursor:
                for rows in batched(cursor, 100):
                    for row in self.active_review_rows(pg, rows):
                        if offset:
                            offset -= 1
                            continue
                        items.append(document(row))
                        if len(items) == limit:
                            return items
        return items

    def create_review(self, user_id, payload):
        self.check_target(user_id, payload.target_type, payload.target_id)
        now = timestamp()
        row = {"_id": ObjectId(), "user_id": str(user_id), "target_id": str(payload.target_id),
               "target_type": payload.target_type, "rating": payload.rating, "comment": payload.comment,
               "created_at": now, "updated_at": now}
        if payload.language is not None:
            row["language"] = payload.language
        with self.mongo() as mongo:
            mongo.reviews.insert_one(row)
        return {"review": document(row), "rating_refresh": self.after_review_write(row)}

    def owned_review(self, user_id, review_id):
        self.accounts.profile(user_id)
        query = {"_id": ObjectId(review_id), "user_id": str(user_id)}
        with self.mongo() as mongo:
            row = mongo.reviews.find_one(query)
        if row is None:
            raise HTTPException(404, "Review not found")
        self.check_target(user_id, row["target_type"], UUID(row["target_id"]))
        return query

    def update_review(self, user_id, review_id, payload):
        query = self.owned_review(user_id, review_id)
        changes = {"$set": {"rating": payload.rating, "comment": payload.comment, "updated_at": timestamp()}}
        if payload.language is None:
            changes["$unset"] = {"language": ""}
        else:
            changes["$set"]["language"] = payload.language
        with self.mongo() as mongo:
            row = mongo.reviews.find_one_and_update(query, changes, return_document=ReturnDocument.AFTER)
        if row is None:
            raise HTTPException(404, "Review not found")
        return {"review": document(row), "rating_refresh": self.after_review_write(row)}

    def delete_review(self, user_id, review_id):
        query = self.owned_review(user_id, review_id)
        with self.mongo() as mongo:
            row = mongo.reviews.find_one_and_delete(query)
        if row is None:
            raise HTTPException(404, "Review not found")
        return {"id": review_id, "rating_refresh": self.after_review_write(row)}

    def enqueue_rating(self, target_type, target_id):
        with self.accounts.connect(row_factory=tuple_row) as pg, pg.transaction(), pg.cursor() as cursor:
            jobs.enqueue(cursor, RATING_JOB, target_type, [target_id])

    def project_rating(self, target_type, target_id):
        with self.accounts.connect(row_factory=tuple_row) as pg:
            return refresh_rating(pg, self.db.reviews, target_type, target_id)

    def after_review_write(self, review):
        kind, identifier = review["target_type"], UUID(review["target_id"])
        try:
            self.enqueue_rating(kind, identifier)
        except (StoreUnavailable, psycopg.Error) as error:
            logger.warning("Review persisted; B06 must recover rating for %s/%s (%s)",
                           kind, identifier, type(error).__name__)
            return "reconciliation_required"
        try:
            if self.project_rating(kind, identifier):
                return "updated"
        except (StoreUnavailable, psycopg.Error, PyMongoError, RuntimeError) as error:
            logger.warning("Rating refresh pending for %s/%s (%s)", kind, identifier, type(error).__name__)
        return "pending"
