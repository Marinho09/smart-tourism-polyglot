"""PostgreSQL operations for the demo profiles and destination favourites."""

from contextlib import contextmanager

import psycopg
from fastapi import HTTPException
from psycopg.rows import dict_row

from backend.app.stores import DESTINATION_COLUMNS, StoreUnavailable

PROFILE = "id, display_name, email, created_at, updated_at"


class Accounts:
    def __init__(self, connection):
        self.options = {**connection, "options": "-c statement_timeout=5000 -c lock_timeout=3000"}

    @contextmanager
    def connect(self, *, row_factory=dict_row):
        try:
            with psycopg.connect(**self.options, autocommit=True, row_factory=row_factory) as pg:
                yield pg
        except (psycopg.OperationalError, psycopg.errors.QueryCanceled, psycopg.errors.LockNotAvailable) as error:
            raise StoreUnavailable("postgresql") from error

    @staticmethod
    def active_user(pg, user_id, lock=""):
        row = pg.execute(
            f"SELECT {PROFILE} FROM users WHERE id = %s AND status = 'active' {lock}", (user_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Active user not found")
        return row

    @staticmethod
    def active_target(pg, target_type, target_id):
        if target_type == "poi":
            query = """SELECT p.id FROM points_of_interest p JOIN destinations d ON d.id = p.destination_id
                       WHERE p.id = %s AND p.deleted_at IS NULL AND d.deleted_at IS NULL FOR SHARE OF p, d"""
        else:
            query = "SELECT id FROM destinations WHERE id = %s AND deleted_at IS NULL FOR SHARE"
        if pg.execute(query, (target_id,)).fetchone() is None:
            raise HTTPException(404, "Active catalogue item not found")

    def list_profiles(self, limit, offset):
        with self.connect() as pg:
            return pg.execute(
                """SELECT id, display_name FROM users WHERE status = 'active'
                   ORDER BY created_at DESC, id LIMIT %s OFFSET %s""", (limit, offset),
            ).fetchall()

    def profile(self, user_id):
        with self.connect() as pg:
            return self.active_user(pg, user_id)

    def create_profile(self, payload):
        with self.connect() as pg:
            try:
                return pg.execute(
                    f"INSERT INTO users(display_name, email) VALUES (%s, %s) RETURNING {PROFILE}",
                    (payload.display_name, payload.email),
                ).fetchone()
            except psycopg.errors.UniqueViolation:
                raise HTTPException(409, "Email already registered") from None

    def update_profile(self, user_id, payload):
        with self.connect() as pg:
            try:
                row = pg.execute(
                    f"""UPDATE users SET display_name = %s, email = %s, updated_at = now()
                        WHERE id = %s AND status = 'active' RETURNING {PROFILE}""",
                    (payload.display_name, payload.email, user_id),
                ).fetchone()
            except psycopg.errors.UniqueViolation:
                raise HTTPException(409, "Email already registered") from None
            if row is None:
                raise HTTPException(404, "Active user not found")
            return row

    def preferences(self, user_id):
        with self.connect() as pg, pg.transaction():
            self.active_user(pg, user_id, "FOR SHARE")
            return {"category_ids": [row["category_id"] for row in pg.execute(
                "SELECT category_id FROM user_preferences WHERE user_id = %s ORDER BY category_id", (user_id,),
            )]}

    def replace_preferences(self, user_id, category_ids):
        category_ids = sorted(set(category_ids))
        with self.connect() as pg, pg.transaction(), pg.cursor() as cursor:
            self.active_user(pg, user_id, "FOR UPDATE")
            known = cursor.execute("SELECT id FROM categories WHERE id = ANY(%s::smallint[]) FOR SHARE",
                                   (category_ids,)).fetchall()
            if len(known) != len(category_ids):
                raise HTTPException(422, "Unknown preference category")
            cursor.execute(
                "DELETE FROM user_preferences WHERE user_id = %s AND NOT (category_id = ANY(%s::smallint[]))",
                (user_id, category_ids),
            )
            cursor.executemany(
                """INSERT INTO user_preferences(user_id, category_id) VALUES (%s, %s)
                   ON CONFLICT (user_id, category_id) DO NOTHING""",
                [(user_id, category_id) for category_id in category_ids],
            )
        return {"category_ids": category_ids}

    def favorites(self, user_id, limit, offset):
        with self.connect() as pg, pg.transaction():
            self.active_user(pg, user_id, "FOR SHARE")
            return pg.execute(
                f"""SELECT {DESTINATION_COLUMNS}, saved_at FROM (
                      SELECT d.*, f.created_at AS saved_at FROM destination_favorites f
                      JOIN destinations d ON d.id = f.destination_id
                      WHERE f.user_id = %s AND d.deleted_at IS NULL
                    ) AS saved ORDER BY saved_at DESC, id LIMIT %s OFFSET %s""",
                (user_id, limit, offset),
            ).fetchall()

    def save_favorite(self, user_id, destination_id):
        with self.connect() as pg, pg.transaction():
            self.active_user(pg, user_id, "FOR SHARE")
            self.active_target(pg, "destination", destination_id)
            pg.execute(
                """INSERT INTO destination_favorites(user_id, destination_id) VALUES (%s, %s)
                   ON CONFLICT (user_id, destination_id) DO NOTHING""", (user_id, destination_id),
            )

    def remove_favorite(self, user_id, destination_id):
        with self.connect() as pg, pg.transaction():
            self.active_user(pg, user_id, "FOR SHARE")
            pg.execute("DELETE FROM destination_favorites WHERE user_id = %s AND destination_id = %s",
                       (user_id, destination_id))
