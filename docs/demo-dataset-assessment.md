# Tourism demo dataset assessment

The local dashboard used FastAPI on port 8000 and the default
`smart-tourism-polyglot` Docker stack. Read-only counts on 3 December 2026
showed the synthetic `small` catalogue with subsequent demo activity.

| Store | Entity | Count |
|---|---|---:|
| PostgreSQL | Destinations | 10 |
| PostgreSQL | Points of interest | 100 |
| PostgreSQL | Users | 101 |
| MongoDB | Reviews | 500 |
| MongoDB | Activity events | 1,001 |
| Qdrant | Vectors in `poi_embeddings_v1` | 100 |

Each destination has ten places across all six categories. The category
counts are 16 museums, 16 parks, 16 beaches, 17 viewpoints, 17 restaurants
and 18 monuments. There were no duplicate POI names or user display names
in this snapshot. The ten destinations cover mainland Portugal, Madeira
and the Azores, with only one generated zone per city. Names such as
“Miradouro 00005 · Lisboa” are systematically unique but repetitive.
Generated descriptions and reviews provide controlled search examples.
They cannot serve as factual descriptions of real attractions.

| Approach | Benefits | Trade-offs |
|---|---|---|
| Improve synthetic demo | Deterministic fixtures, balanced categories and low maintenance | Better fictional names and writing improve the demo, but the catalogue stays fictional |
| Separate real-world demo | Recognizable landmarks, useful coordinates and a natural map experience | Requires per-layer licence review, attribution, deduplication, category mapping and descriptive text with verified provenance |
| Hybrid demo | Real public places and coordinates with reproducible synthetic accounts, reviews and activity | Clearly label synthetic reviews and keep source records and editorial descriptions traceable |

For a separate hybrid demo, start with a curated set of places spanning a
few destinations and all six categories. OpenStreetMap provides mapped
names, coordinates and tags, with coverage and description quality varying
by feature. Check ODbL attribution and redistribution obligations for the
curated release. [OpenStreetMap Foundation attribution guidelines](https://osmfoundation.org/wiki/Attribution_Guidelines)

Turismo de Portugal's SIGTUR and TravelBI are official geospatial sources.
Check the licence, fields, coverage and download format for each layer
before choosing it. For attractions with only a title and coordinates,
write short factual descriptions from reusable sources before generating
E5 embeddings. Map each record to the existing destination and category
keys, validate WGS84 coordinates and generate one vector per accepted
POI with the existing pipeline. Keep this release in a separate demo
environment. [Turismo de Portugal geospatial portal](https://travelbi.turismodeportugal.pt/turismo-portugal/sigtur-sistema-informacao-geografica-turismo/)
