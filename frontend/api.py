"""HTTP and presentation helpers for the Streamlit client."""

import json
import os
from collections import Counter
from math import isfinite
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from pydantic import TypeAdapter, ValidationError

from backend.app import schemas

DEFAULT_API_URL = "http://127.0.0.1:8000"
PAGE_SIZE = 8
STRATEGIES = {
    "personalized": "Personalized",
    "preferences": "Based on your preferences",
    "popular": "Popular places",
}


class ApiError(Exception):
    """A message safe to display in the frontend."""

    def __init__(self, message, *, status_code=None):
        super().__init__(message)
        self.status_code = status_code


def api_url(value=None):
    raw = (value if value is not None else os.getenv("TOURISM_API_URL", DEFAULT_API_URL)).strip()
    try:
        parts = urlsplit(raw)
        if (parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None
                or parts.password is not None or parts.query or parts.fragment or "\\" in raw
                or any(c.isspace() for c in raw)):
            raise ValueError
        _ = parts.port
    except ValueError:
        raise ApiError("Set TOURISM_API_URL to a valid FastAPI HTTP or HTTPS address.") from None
    return raw.rstrip("/")


class ApiClient:
    def __init__(self, base_url, *, transport=None):
        self.base_url = api_url(base_url)
        self.transport = transport

    def get(self, path, response_type, params=None, *, timeout=10):
        return self.request("GET", path, response_type, params=params, timeout=timeout)

    def request(self, method, path, response_type=None, *, params=None, body=None, timeout=15):
        try:
            with httpx.Client(base_url=self.base_url + "/", trust_env=False, transport=self.transport,
                              timeout=httpx.Timeout(timeout, connect=3)) as client:
                response = client.request(method, path.lstrip("/"), params=params, json=body)
                response.raise_for_status()
                return TypeAdapter(response_type).validate_python(response.json()) if response_type else None
        except httpx.TimeoutException:
            raise ApiError("The request timed out. Try again in a moment.") from None
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            message = {
                404: "This place or demo user is unavailable. Check the selection.",
                409: "This email address is already registered.",
                422: "The API rejected these inputs. Check the filters and try again.",
                429: "The service is busy. Try again in a moment.",
                503: "Part of the tourism service is temporarily unavailable. Try again shortly.",
            }.get(status, "The tourism service could not complete this request.")
            raise ApiError(message, status_code=status) from None
        except httpx.RequestError:
            raise ApiError("Cannot reach the tourism API. Check that FastAPI is running.") from None
        except httpx.InvalidURL:
            raise ApiError("Set TOURISM_API_URL to a valid FastAPI HTTP or HTTPS address.") from None
        except (ValidationError, ValueError):
            raise ApiError("The API returned an unexpected response. Check that the frontend and API versions match.") from None

    def destination_rows(self):
        offset = 0
        while True:
            page = self.get("/destinations", schemas.Page[schemas.Destination], {"limit": 100, "offset": offset})
            yield from page.items
            if page.next_offset is None:
                return
            if not page.items or page.next_offset <= offset:
                raise ApiError("The API returned invalid destination pagination.")
            offset = page.next_offset

    def destinations(self):
        return {destination.id: destination.name for destination in self.destination_rows()}

    def categories(self):
        return {row.id: row.name for row in self.get("/categories", list[schemas.Category])}

    def places(self, destination):
        offset = 0
        while True:
            page = self.get("/pois", schemas.Page[schemas.Poi],
                            {"destination_id": str(destination), "limit": 100, "offset": offset})
            yield from page.items
            if page.next_offset is None:
                return
            if not page.items or page.next_offset <= offset:
                raise ApiError("The API returned invalid place pagination.")
            offset = page.next_offset


def demo_users(raw):
    if not raw:
        return {}
    try:
        values = json.loads(raw)
        if not isinstance(values, dict) or any(
            not label.strip() or not isinstance(identifier, str) for label, identifier in values.items()
        ):
            raise ValueError
        return {label: UUID(identifier) for label, identifier in values.items()}
    except (ValueError, TypeError):
        raise ApiError("TOURISM_DEMO_USERS must map profile labels to valid UUIDs.") from None


def require_uuid(text):
    try:
        return UUID(text.strip())
    except ValueError:
        raise ApiError("Enter a valid UUID.") from None


def filters(category, destination):
    params = {}
    if category is not None:
        params["category_id"] = category
    if destination is not None:
        params["destination_id"] = str(destination)
    return params


def option_labels(values):
    counts = Counter(values.values())
    seen = Counter()
    labels = {}
    for identifier, label in values.items():
        seen[label] += 1
        labels[identifier] = label if counts[label] == 1 else f"{label} · {seen[label]}"
    return labels


def geo_params(lat, lon, radius_km):
    if (not all(isfinite(value) for value in (lat, lon, radius_km))
            or not -90 <= lat <= 90 or not -180 <= lon <= 180 or not 0 < radius_km <= 500):
        raise ApiError("Use valid coordinates and a radius between 0 and 500 km.")
    return {"lat": lat, "lon": lon, "radius_m": radius_km * 1000}


def search_text(text):
    cleaned = text.strip()
    if not 1 <= len(cleaned) <= 500:
        raise ApiError("Enter a search phrase between 1 and 500 characters.")
    return cleaned


def rating_text(average, count):
    if average is None or count == 0:
        return "No ratings yet"
    return f"{average:.2f} / 5 · {count} {'review' if count == 1 else 'reviews'}"


def distance_text(meters):
    return f"{meters:.0f} m" if meters < 1000 else f"{meters / 1000:.2f} km"


def previous_offset(offset):
    return max(0, offset - PAGE_SIZE)
