-- Runs in POSTGRES_DB on the first initialization of an empty data volume.
-- Enable geography(Point, 4326) and the PostGIS functions required by W03.
CREATE EXTENSION IF NOT EXISTS postgis;
