"""Time a fresh ingestion and its idempotent replay, retaining the dataset."""

import json
import sys
from contextlib import redirect_stdout

from scripts.ingest import MODEL, MODEL_REVISION, cli, run


if __name__ == "__main__":
    parser, args, data = cli()
    if args.phase != "all":
        parser.error("The ingestion performance test runs all phases.")
    try:
        with redirect_stdout(sys.stderr):
            initial = run(args, data, require_new=True)
            replay = run(args, data)
        print(json.dumps({
            "profile": data.profile, "seed": data.seed, "as_of": str(data.anchor.date()),
            "dataset": str(data.namespace), "sizes": data.sizes, "model": MODEL, "revision": MODEL_REVISION,
            "batch_size": args.batch_size, "embedding_batch_size": args.embedding_batch_size,
            "initial_seconds": initial, "replay_seconds": replay,
            "initial_rates_per_second": {
                "reviews_with_rating_projection": data.sizes["reviews"] / initial["reviews_and_ratings"],
                "events": data.sizes["events"] / initial["events"],
                "embeddings": data.sizes["pois"] / initial["vectors"],
            },
        }, indent=2))
    except Exception as error:
        parser.exit(1, f"Ingestion performance test failed: {error}\n")
