# smart-tourism-polyglot
Smart Tourism Platform using Polyglot Persistence | TABDD 2026/27

## Local database infrastructure

Requires Docker Desktop with the Linux engine running and Docker Compose v2.
The stack follows [the system architecture](docs/architecture/system-architecture.md):
PostgreSQL/PostGIS, MongoDB and Qdrant, each with persistent named volumes.

From the repository root in PowerShell:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Edit .env: set POSTGRES_PASSWORD, MONGO_INITDB_ROOT_PASSWORD and QDRANT_API_KEY.
docker compose config --quiet
docker compose up -d --wait --wait-timeout 180
docker compose ps
```

Copy the example only when creating a new local `.env`. The example contains no
secrets; `.env` is ignored by Git. Compose refuses to start with empty secrets.
Use single-quoted values in `.env` when a secret includes a literal `$`.

| Service | Host endpoint (default) | Address from other Compose services |
| --- | --- | --- |
| PostgreSQL / PostGIS | `127.0.0.1:5432` | `postgres:5432` |
| MongoDB | `127.0.0.1:27017` | `mongodb:27017` |
| Qdrant HTTP | `http://127.0.0.1:6333` | `http://qdrant:6333` |
| Qdrant gRPC | `127.0.0.1:6334` | `qdrant:6334` |

Host ports are configurable in `.env` and bound to loopback for local development.
MongoDB's bootstrap administrator authenticates against `admin` (`authSource=admin`);
the application database can later be created as `smart_tourism` on first write.
Qdrant requests must include the `api-key` header. Bootstrap accounts are for local
administration; application-specific database users belong to a later milestone.

Images are pinned to maintained version tags: `postgis/postgis:17-3.6`,
`mongo:8.0.34-noble` and `qdrant/qdrant:v1.16.3`. Tags can receive upstream rebuilds;
record image digests when preparing reproducible benchmark environments.

PostgreSQL's health check connects over TCP and checks `PostGIS_Version()`;
MongoDB's verifies authentication and ping; Qdrant's checks HTTP `/readyz` using
Bash built-ins because its upstream image has no curl/wget.

### PostgreSQL initialization

`database/relational/00-extensions.sql` enables PostGIS in `POSTGRES_DB`.
`database/relational/schema.sql` is mounted as `20-schema.sql` and creates the seven
application tables and their indexes in one transaction. Both scripts are mounted
individually and read-only, preserving the image's own initialization scripts.

Initialization scripts and PostgreSQL/MongoDB bootstrap credentials apply only to
empty data volumes. Editing `.env` or adding SQL does not migrate an existing
database or change its stored password; apply deliberate migrations/credential
changes to existing instances. If initialization fails, inspect the logs before
restarting because the entrypoint runs the scripts only on an empty data directory.

### Verify the database

After startup, `docker compose ps` should show all three services as healthy.

```powershell
$pgUser = docker compose exec -T postgres printenv POSTGRES_USER
$pgDb = docker compose exec -T postgres printenv POSTGRES_DB
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U $pgUser -d $pgDb -c "SELECT PostGIS_Full_Version();"
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U $pgUser -d $pgDb -c '\dt public.*'
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U $pgUser -d $pgDb -c '\di public.*'
```

Expect `users`, `destinations`, `categories`, `points_of_interest`,
`user_preferences`, `favorites` and `background_jobs`. PostGIS also provides
`spatial_ref_sys`. In addition to primary-key and unique-constraint indexes,
expect these workload indexes:

- `points_of_interest_destination_category_idx`
- `points_of_interest_category_idx`
- `points_of_interest_location_gist_idx`
- `favorites_poi_idx`
- `background_jobs_poll_idx`
- `background_jobs_target_idx`

If you started the earlier extension-only draft and confirmed that PostGIS is
enabled and none of the seven application tables exists, apply the schema once
to that existing volume, then repeat the verification commands.

```powershell
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U $pgUser -d $pgDb -f /docker-entrypoint-initdb.d/20-schema.sql
```

### Stop and restart

```powershell
docker compose down
docker compose up -d --wait --wait-timeout 180
docker compose ps
```

`docker compose down` stops/removes containers and preserves named volumes.
`docker compose down --volumes` also destroys persisted database data; use it only
when deliberately resetting a disposable local dataset.
Repeat the verification commands after restart. For startup failures, use
`docker compose logs --tail 100 postgres mongodb qdrant`.
