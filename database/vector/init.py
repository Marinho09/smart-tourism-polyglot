"""Initialize and verify the Qdrant collection through its HTTP API."""

import argparse
import hashlib
import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import UUID

COLLECTION = "/collections/poi_embeddings_v1"
VECTOR_CONFIG = {"size": 384, "distance": "Cosine"}
PAYLOAD_INDEXES = {"category_id": "integer", "destination_id": "keyword", "location": "geo"}


def request(method, path, body=None, *, missing_ok=False):
    endpoint = os.environ.get("QDRANT_URL", "http://127.0.0.1:6333").rstrip("/")
    headers = {"api-key": os.environ["QDRANT_API_KEY"], "Content-Type": "application/json"}
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urlopen(Request(endpoint + path, data, headers, method=method), timeout=30) as response:
            result = json.load(response)
    except HTTPError as error:
        if missing_ok and error.code == 404:
            return None
        message = error.read().decode(errors="replace")
        raise RuntimeError(f"{method} {path}: HTTP {error.code}: {message}") from error
    if result["status"] != "ok":
        raise RuntimeError(f"{method} {path}: {result['status']}")
    return result["result"]


def check_vector_config(info):
    vectors = info["config"]["params"]["vectors"]
    if any(vectors.get(key) != value for key, value in VECTOR_CONFIG.items()):
        raise RuntimeError(f"Incompatible vector configuration for {COLLECTION}: {vectors}")


def check_payload_index(info, name, expected):
    index = info["payload_schema"].get(name)
    if index is None:
        return False
    if index["data_type"] != expected:
        raise RuntimeError(f"Incompatible Qdrant index for {name}: {index['data_type']}, expected {expected}")
    return True


def initialize():
    info = request("GET", COLLECTION, missing_ok=True)
    if info is None:
        request("PUT", COLLECTION, {"vectors": VECTOR_CONFIG})
        info = request("GET", COLLECTION)
    check_vector_config(info)
    missing = [
        (name, data_type) for name, data_type in PAYLOAD_INDEXES.items()
        if not check_payload_index(info, name, data_type)
    ]
    for name, data_type in missing:
        request("PUT", COLLECTION + "/index?wait=true", {"field_name": name, "field_schema": data_type})
    verify_schema()
    print("Qdrant vector configuration and payload indexes are ready.")


def verify_schema():
    info = request("GET", COLLECTION)
    check_vector_config(info)
    for name, data_type in PAYLOAD_INDEXES.items():
        if not check_payload_index(info, name, data_type):
            raise RuntimeError(f"Missing Qdrant payload index: {name}")


def smoke_test(phase, point_id):
    vector = [1.0] + [0.0] * (VECTOR_CONFIG["size"] - 1)
    location = {"lon": -8.63, "lat": 41.15}
    payload = {
        "poi_id": point_id,
        "destination_id": point_id,
        "category_id": 4,
        "location": location,
        "content_hash": hashlib.sha256(b"milestone smoke test").hexdigest(),
        "model_version": "synthetic-smoke-test",
        "text_template_version": "v1",
    }
    if phase == "cleanup":
        request("POST", COLLECTION + "/points/delete?wait=true", {"points": [point_id]})
        return
    if phase == "write":
        request("PUT", COLLECTION + "/points?wait=true", {
            "points": [{"id": point_id, "vector": vector, "payload": payload}],
        })

    verify_schema()
    point = request("GET", COLLECTION + "/points/" + point_id)
    if point["id"] != point_id or point["payload"] != payload:
        raise RuntimeError("Qdrant smoke point or payload differs from the expected fixture")

    conditions = [
        {"key": "category_id", "match": {"value": 4}},
        {"key": "destination_id", "match": {"value": point_id}},
        {"key": "location", "geo_radius": {"center": location, "radius": 1000}},
    ]
    misses = [
        {"key": "category_id", "match": {"value": 5}},
        {"key": "destination_id", "match": {"value": str(UUID(int=0))}},
        {"key": "location", "geo_radius": {"center": {"lon": 0, "lat": 0}, "radius": 1000}},
    ]
    for filters in [conditions, *([condition] for condition in misses)]:
        points = request("POST", COLLECTION + "/points/query", {
            "query": vector,
            "filter": {"must": [{"has_id": [point_id]}, *filters]},
            "limit": 1,
        })["points"]
        expected = [point_id] if filters == conditions else []
        if [point["id"] for point in points] != expected:
            raise RuntimeError("Qdrant filtered similarity query returned unexpected points")
    print(f"Qdrant {phase} check passed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["init", "write", "verify", "cleanup"], default="init", nargs="?")
    parser.add_argument("point_id", nargs="?", type=UUID)
    args = parser.parse_args()
    if args.phase != "init" and args.point_id is None:
        parser.error("smoke test phases require a point UUID")
    try:
        if args.phase == "init":
            initialize()
        else:
            smoke_test(args.phase, str(args.point_id))
    except (RuntimeError, URLError, OSError, KeyError) as error:
        parser.exit(1, f"Qdrant operation failed: {error}\n")


if __name__ == "__main__":
    main()
