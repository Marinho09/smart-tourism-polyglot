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
set `MONGO_APP_DATABASE` to choose the application database (default `smart_tourism`).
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

PostgreSQL entrypoint scripts and PostgreSQL/MongoDB bootstrap credentials apply only to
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
- `background_jobs_pending_uniq`

If you started the earlier extension-only draft and confirmed that PostGIS is
enabled and none of the seven application tables exists, apply the schema once
to that existing volume, then repeat the verification commands.

```powershell
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U $pgUser -d $pgDb -f /docker-entrypoint-initdb.d/20-schema.sql
```

### Upgrade an existing PostgreSQL volume

Apply migration `001_pending_jobs.sql` before using the revised importer on an
existing stack. The migration is repeatable and retains all existing job IDs
and states. If it reports duplicate pending groups, it rolls back. Inspect the
groups and resolve their disposition before applying it again.

```powershell
docker compose up -d --wait postgres
$pgUser = docker compose exec -T postgres printenv POSTGRES_USER
$pgDb = docker compose exec -T postgres printenv POSTGRES_DB
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U $pgUser -d $pgDb -f /opt/tourism/migrations/001_pending_jobs.sql
```

To find conflicts in `psql`:

```sql
SELECT job_type, target_type, target_id, array_agg(id ORDER BY created_at, id) AS pending_ids
FROM background_jobs
WHERE status = 'pending'
GROUP BY job_type, target_type, target_id
HAVING count(*) > 1;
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

## MongoDB and Qdrant initialization

After starting Compose, run the initializer from PowerShell with Python 3 on
your PATH. It uses the container's `mongosh`, Qdrant's published HTTP port, and
the API key from the running container. The Python script uses the standard library.

```powershell
./scripts/storage.ps1
```

Run the same command after an interrupted initialization or against existing
volumes. MongoDB applies strict validators to `reviews` and `activity_events`
and creates their workload indexes. Existing documents are subject to validation
on subsequent updates. The MongoDB TTL index on `activity_events.created_at`
expires BSON dates after 31,536,000 seconds (365 days), on the TTL monitor's
schedule. Reviews have no TTL. The activity validator covers `poi_view` with a
POI UUID and `semantic_search` with query text. The application remains
responsible for checking PostgreSQL references and review ownership.

| MongoDB index | Keys and options |
| --- | --- |
| `reviews_by_target_recent` | `target_type`, `target_id`, `created_at DESC`, `_id DESC` |
| `reviews_by_author_active` | `user_id`, partial on string authors |
| `events_by_user_type_recent` | `user_id`, `event_type`, `created_at DESC` |
| `events_by_user_history` | `user_id`, `created_at DESC`, `_id DESC` |
| `events_retention_12_months` | `created_at`, 365-day TTL |

Qdrant creates `poi_embeddings_v1` with a single 384-dimensional cosine vector
and indexes `category_id` as integer, `destination_id` as keyword, and
`location` as geo. The initializer adds missing indexes and reports incompatible
existing definitions. MongoDB likewise reports index definition conflicts.
Resolve such conflicts deliberately before rerunning. The vector configuration
follows the multilingual E5 model documented in the repository. Embedding
generation and revision selection belong to the embedding pipeline.

### Smoke and persistence checks

```powershell
./scripts/storage.ps1 -Mode smoke
```

Use a local development stack. This command inserts uniquely identified synthetic
fixtures, reruns both initializers, and recreates the MongoDB and Qdrant containers
with their named volumes. It checks that the records and indexes survived, tests
MongoDB validator rejections and the documented reads, waits up to 90 seconds
for an expired event to disappear, and exercises Qdrant similarity queries with
category, destination, and radius filters. The script removes its fixtures on
exit. If a service goes offline during cleanup, the printed fixture UUID identifies
the run for follow-up.

The design details live in the [MongoDB model](docs/modeling/mongodb-model.md)
and [vector model](docs/modeling/vector-model.md).

## Dataset sintético e ingestão

Pré-requisitos: Docker Compose com os três serviços saudáveis, os esquemas
inicializados como acima, Python 3.12 e acesso ao Hugging Face no primeiro
carregamento do modelo E5. Instala as dependências num ambiente virtual:

```powershell
python -m venv .venv
./.venv/Scripts/python -m pip install -r requirements.txt
```

Um comando gera, importa, projeta e verifica o perfil de desenvolvimento:

```powershell
./.venv/Scripts/python -m scripts.ingest
```

| Perfil | Destinos | POIs | Utilizadores | Reviews | Eventos | Embeddings |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `small` (predefinido) | 10 | 100 | 100 | 500 | 1 000 | 100 |
| `benchmark` | 300 | 20 000 | 50 000 | 500 000 | 5 000 000 | 20 000 |

O comando lê a configuração do Compose a partir de `.env` e aceita as mesmas
variáveis no processo, incluindo os portos publicados. O perfil, a seed, a
data de referência e as dimensões de destinos, POIs e utilizadores identificam
o catálogo. Alterar estas dimensões muda a distribuição de referências, pelo
que define um catálogo distinto. Alterar apenas `--reviews` ou `--events`
mantém os IDs e a parte já gerada da sequência. Aumentar estes limites acrescenta
documentos. Diminuí-los verifica apenas o prefixo pedido e preserva os documentos
adicionais. Os ratings abrangem sempre todas as reviews dos alvos no MongoDB.

A seed predefinida é `2026` e a data de referência é `2026-12-03` (UTC).
Os eventos cobrem os 60 dias anteriores e a data fica limitada aos últimos
305 dias para respeitar o TTL. Quando a data predefinida envelhecer, escolhe
outra com `--as-of AAAA-MM-DD`.

Todos os perfis, comentários, nomes de POIs e atividades são sintéticos.
Os destinos partem de dez cidades portuguesas, com coordenadas distintas por
zona. As seis categorias aparecem em todas as cidades nos dois perfis de
referência. As praias usam pontos de referência costeiros ou de água doce da
região. As descrições em português e inglês combinam atributos compatíveis
com a categoria. Cinco perfis de interesse orientam cerca de 75% dos favoritos
e das visualizações de POIs, com margem para exploração. Os alvos de reviews e
os utilizadores de eventos mantêm uma distribuição concentrada. Os emails usam
`example.invalid` e o dataset é inteiramente sintético.

### Isolar o dataset revisto

O gerador v2 alterou o catálogo e as interações, pelo que tem um namespace
próprio. Se já carregaste o dataset v1, mantém os volumes anteriores e usa um
novo projeto Compose para o v2. O importador recusa catálogos que ainda
contêm as descrições de destino do gerador v1. Usa sempre volumes separados
para v1 e v2, incluindo quando o catálogo antigo foi editado.

```powershell
$env:COMPOSE_PROJECT_NAME = 'tourism-dataset-v2'
$env:POSTGRES_PORT = '25432'
$env:MONGO_PORT = '47017'
$env:QDRANT_HTTP_PORT = '26333'
$env:QDRANT_GRPC_PORT = '26334'
docker compose up -d --wait --wait-timeout 180
./scripts/storage.ps1
./.venv/Scripts/python -m scripts.ingest
```

### Benchmark por fases

Usa os mesmos parâmetros em todas as fases. O exemplo reduzido testa a
configuração antes de remover os limites para executar o perfil completo.
O número de embeddings acompanha o número de POIs.

```powershell
$datasetArgs = @('--profile', 'benchmark', '--destinations', '30', '--pois', '2000',
                 '--users', '5000', '--reviews', '50000', '--events', '500000')
foreach ($phase in @('catalog', 'reviews', 'events', 'vectors', 'verify')) {
    ./.venv/Scripts/python -m scripts.ingest @datasetArgs --phase $phase
    if ($LASTEXITCODE -ne 0) { break }
}
```

`--batch-size` controla os lotes de dados (500 por omissão) e
`--embedding-batch-size` controla a inferência em CPU (16 por omissão). Reviews
e eventos são gerados por lote. Podes repetir uma fase interrompida com os
mesmos parâmetros. A importação insere dados em falta e preserva linhas e
documentos existentes. A fase de reviews recalcula as métricas a partir de
MongoDB. A fase de vetores volta a ler catálogo e categorias de PostgreSQL,
reutilizando vetores compatíveis com o conteúdo e os metadados atuais. Utiliza
o E5 com prefixo `passage: `, normalização e 384 dimensões. O download inicial
dos pesos é de aproximadamente 471 MB.
[Modelo E5 e revisão fixada](https://huggingface.co/intfloat/multilingual-e5-small/tree/fd1525a9fd15316a2d503bf26ab031a61d056e98)

O importador usa a fila PostgreSQL existente. Cada criação recebe um novo UUID,
com deduplicação apenas de trabalhos pendentes do mesmo tipo e alvo. O importador
obtém um lock por alvo, reclama o trabalho e confirma apenas o UUID reclamado.
Em caso de erro, a transação do importador é revertida e a próxima execução pode
processar o trabalho pendente. Se o Qdrant já confirmou a escrita, o importador
reconhece o vetor persistido na repetição. Usa o carregador num ambiente de
desenvolvimento sem escritores concorrentes sobre este conjunto.

### Verificação independente

```powershell
./.venv/Scripts/python -m scripts.ingest --phase verify
./.venv/Scripts/python -m unittest discover -s backend/tests
./.venv/Scripts/python -m scripts.dataset_stats --profile small
./.venv/Scripts/python -m scripts.dataset_stats --profile benchmark
```

Usa os parâmetros do carregamento na verificação independente. A fase confirma
as referências e os documentos esperados em MongoDB, as preferências, favoritos
e projeções de ratings em PostgreSQL, e os IDs, vetores, geografias e fingerprints
dos POIs esperados em Qdrant. Verifica o conjunto gerado e permite que outros
conjuntos coexistam nas três bases.

Os testes de integração da fila exigem as variáveis de ligação PostgreSQL no
processo e um servidor de teste. Define `JOBS_TEST_DATABASE` com um nome novo
iniciado por `jobs_test_` e executa
`python -m unittest discover -s backend/tests -p test_background_jobs.py -v`.
O teste cria a base indicada e conserva-a para inspeção.
Para repetir automaticamente a ingestão `small` com duas dimensões de lote,
usa um projeto Compose isolado e inicializado. Exporta as variáveis de ligação
no processo, define `RUN_INGEST_INTEGRATION=1` e executa
`python -m unittest discover -s backend/tests -p test_ingest_integration.py -v`.
O teste usa a seed `3101` e compara as contagens exatas e os IDs dos vetores.

Com a seed de referência, a geração produziu os seguintes valores antes da
importação. São estatísticas dos dados sintéticos, sem medições de desempenho.

| Perfil | Cidade × categoria | Descrições distintas | Centros distintos | Favoritos nas preferências | Visualizações nas preferências |
| --- | ---: | ---: | ---: | ---: | ---: |
| `small` | 60/60 | 100/100 | 10/10 | 232/300 (77,33%) | 593/800 (74,13%) |
| `benchmark` | 60/60 | 19 570/20 000 | 300/300 | 112 542/150 000 (75,03%) | 3 001 585/4 000 000 (75,04%) |

## Experiências de indexação e reconciliação B06

O [relatório do Milestone 3.3](docs/benchmarks/README.md) inclui a metodologia,
os resultados medidos e os ficheiros de evidência.

Usa um projeto Compose de experiências com os esquemas inicializados e dados
importados. Os comandos leem a mesma configuração da ingestão. Para as
medições finais, fixa as dimensões, a seed, as versões e os parâmetros e evita
outras cargas em simultâneo. Um perfil `small` serve para validar o procedimento.

```powershell
./.venv/Scripts/python -m scripts.benchmarks postgis --runs 20
./.venv/Scripts/python -m scripts.benchmarks mongodb --runs 20
./.venv/Scripts/python -m scripts.benchmarks prepare-hnsw
./.venv/Scripts/python -m scripts.benchmarks qdrant --runs 20 --top-k 10 --hnsw-ef 64
```

| Cenário | Comparação | Relatório JSON |
| --- | --- | --- |
| W03 PostgreSQL/PostGIS | A mesma consulta `ST_DWithin`, ordenada por proximidade com limite de 50, numa tabela temporária de POIs ativos antes e depois de criar o GiST | Mediana e p95 do cliente, seletividade, plano `EXPLAIN (ANALYZE, BUFFERS)` e tempo de criação do GiST |
| W02 MongoDB | As cinco reviews mais recentes com `$natural` e com `reviews_by_target_recent`, em alvos com volumes distintos | Mediana e p95 do cliente, plano vencedor e `executionStats`, incluindo documentos e chaves examinados |
| W04 Qdrant | As mesmas consultas E5 bilingues e filtros de categoria e raio em modo exato e aproximado | Mediana e p95 do cliente, candidatos, seletividade, configuração e Recall@k face ao resultado exato |

Cada variante faz aquecimento e recolhe tempos de execução no cliente,
incluindo transporte e leitura dos resultados. A codificação E5 das consultas
fica fora da medição W04. O modo exato ignora o percurso HNSW. O modo
aproximado permite que o planeador escolha o percurso segundo os filtros.
O Recall@k usa o número de resultados exatos devolvidos como denominador.
[Documentação Qdrant sobre indexação](https://qdrant.tech/documentation/manage-data/indexing/)

`prepare-hnsw` altera explicitamente a configuração da coleção existente, sem
a recriar nem apagar pontos. Os valores de experiência predefinidos são
`m=16`, `ef_construct=100`, `full_scan_threshold=10` e
`indexing_threshold=1` KiB, para tornar o índice disponível mesmo num conjunto
pequeno. Usa este comando no projeto de experiências, pois a otimização pode
consumir recursos e a configuração fica persistida. Com uma coleção vazia,
o comando configura-a para a próxima carga. Com pontos, aguarda o índice e
reporta o estado. W04 recusa medir enquanto a coleção ainda não estiver pronta.

### Auditoria B06

```powershell
./.venv/Scripts/python -m scripts.reconcile --fail-on-drift
./.venv/Scripts/python -m scripts.reconcile --enqueue-repairs
```

O modo predefinido é só de leitura. Compara os vetores e payloads com os POIs
ativos, identifica pontos órfãos, recomputa os ratings a partir das reviews e
verifica referências a utilizadores inexistentes ou em remoção. O JSON inclui
o estado da fila, a idade do job por concluir mais antigo e a contagem de jobs
em processamento acima do limite configurável. Com `--fail-on-drift`, o código
de saída é 2 para divergências, jobs falhados ou processamento estagnado, e 1
para erros de execução.

`--enqueue-repairs` acrescenta apenas jobs de reindexação e de atualização
de ratings. Pontos órfãos e problemas de remoção são reportados para revisão.
O comando não executa jobs nem elimina dados. Corre a auditoria sem escritas
concorrentes para evitar diferenças transitórias entre as três leituras.

### Desempenho da ingestão

```powershell
./.venv/Scripts/python -m scripts.ingest_perf --profile small --seed 42001
```

Escolhe uma seed nova para cronometrar a primeira carga. O comando recusa
reutilizar um catálogo já existente como primeira medição. Mantém o dataset
carregado, verifica a consistência e repete a mesma configuração, registando
tempos por fase e taxas de reviews, eventos e embeddings. O tempo dos vetores
na primeira carga inclui a inicialização E5 e pode incluir o download se a cache
estiver vazia. A repetição mede o carregamento idempotente. Os resultados podem
ser redirecionados para um ficheiro JSON sem incluir as mensagens de progresso.

## API FastAPI · W01–W05

Usa Python 3.12 e a configuração `.env` do projeto. Numa instalação nova,
preenche as três credenciais em `.env` antes de iniciar os serviços. Com os
esquemas e um dataset já carregados, basta iniciar o Uvicorn.

```powershell
./.venv/Scripts/python -m pip install -r requirements.txt
docker compose up -d --wait --wait-timeout 180
./scripts/storage.ps1
./.venv/Scripts/python -m scripts.ingest --profile small
./.venv/Scripts/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

O Swagger UI fica em `http://127.0.0.1:8000/docs` e o contrato OpenAPI em
`http://127.0.0.1:8000/openapi.json`. A API é uma prova de conceito local.
Escolhe um UUID de utilizador do dataset para W05. Esta seleção de perfil
de demonstração não oferece autenticação.

| Workload | Endpoints | Comportamento |
| --- | --- | --- |
| W01 | `GET /destinations`, `GET /categories`, `GET /pois` | Catálogo ativo. Destinos e POIs aceitam `limit` e `offset` e devolvem `next_offset`. POIs aceitam `category_id` e `destination_id`. |
| W02 | `GET /pois/{poi_id}`, `GET /destinations/{destination_id}` | Detalhes e ratings do PostgreSQL com até cinco reviews do MongoDB, ordenadas por data e ID descendentes. Alvos invisíveis devolvem 404. |
| W03 | `GET /search/nearby` | Exige `lat`, `lon` e `radius_m`. Usa `ST_DWithin`, ordenação de proximidade com desempate por UUID, distância geográfica em metros e os filtros de W01. |
| W04 | `GET /search/semantic` | Exige `q`. Aceita categoria, destino e o conjunto opcional `lat`, `lon`, `radius_m`. Usa E5 e Qdrant, preserva a ordem semântica e revê filtros e visibilidade numa consulta PostgreSQL em lote. |
| W05 | `GET /users/{user_id}/recommendations` | Usa favoritos e preferências do PostgreSQL, visualizações de POIs do MongoDB e vetores do Qdrant. Exclui favoritos dos resultados e devolve a estratégia usada. |

```powershell
Invoke-RestMethod 'http://127.0.0.1:8000/pois?limit=3'
Invoke-RestMethod 'http://127.0.0.1:8000/search/nearby?lat=41.15&lon=-8.61&radius_m=2000'
Invoke-RestMethod 'http://127.0.0.1:8000/search/semantic?q=museus+tranquilos&lat=41.15&lon=-8.61&radius_m=15000'
```

Para experimentar W05 com os nomes predefinidos da base e do utilizador
PostgreSQL:

```powershell
$demoUser = docker compose exec -T postgres psql -U tourism_admin -d smart_tourism -Atc "SELECT id FROM users WHERE status = 'active' ORDER BY id LIMIT 1;"
Invoke-RestMethod "http://127.0.0.1:8000/users/$demoUser/recommendations?limit=5"
```

A primeira pesquisa W04 carrega o mesmo E5 de 384 dimensões usado na ingestão
e pode descarregar os pesos. O texto recebe o prefixo `query: `. W04 e W05
pedem até cinco vezes o limite ao Qdrant para absorver resultados obsoletos.
Podem devolver menos itens se o PostgreSQL excluir candidatos. A pesquisa por
raio usa a ordem KNN do PostGIS, que pode diferir ligeiramente da distância
esferoidal apresentada.

Para W05, o PostgreSQL e o MongoDB são consultados em paralelo. São
consideradas até 30 visualizações de POIs dos últimos 60 dias, deduplicadas
por POI. Cada favorito tem peso 3 e cada visualização tem peso 1. Um POI em
ambos recebe peso 4. A média ponderada é normalizada antes da consulta ao
Qdrant. Sem resultados personalizados utilizáveis, a API devolve
`preferences` ou `popular`, prioriza ratings com pelo menos três reviews
e diversifica por categoria. `degraded_sources` sinaliza falhas no MongoDB ou
no Qdrant quando há uma alternativa disponível.

Se o MongoDB estiver indisponível em W02, o detalhe continua disponível com
`reviews_status: "unavailable"` e `recent_reviews: null`. Uma lista vazia
significa que a consulta às reviews correu e o alvo ainda não tem reviews.
O PostgreSQL é necessário para todos os endpoints de catálogo, e W04 devolve
503 quando o Qdrant ou o codificador estiver indisponível.

Para executar os testes, incluindo a integração W01–W05 num projeto Docker
local inicializado com `small`:

```powershell
./.venv/Scripts/python -m unittest discover -s backend/tests -v
$env:RUN_API_INTEGRATION = '1'
./.venv/Scripts/python -m unittest discover -s backend/tests -p test_api_integration.py -v
Remove-Item Env:RUN_API_INTEGRATION
```

Se o dataset de teste tiver sido carregado com outros parâmetros, define
`API_TEST_SEED` e `API_TEST_AS_OF` com os valores usados na ingestão.

## Streamlit frontend · Milestone 5

Run the following commands from the repository root in PowerShell. On a
fresh checkout, create the Python 3.12 virtual environment with
`python -m venv .venv`, copy `.env.example` to `.env`, and set the three
database credentials locally. The Streamlit process only needs the FastAPI URL.

**Terminal 1 · databases and API**

```powershell
if (-not (Test-Path .venv/Scripts/python.exe)) { python -m venv .venv }
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Fill POSTGRES_PASSWORD, MONGO_INITDB_ROOT_PASSWORD, and QDRANT_API_KEY in .env.
./.venv/Scripts/python -m pip install -r requirements.txt
docker compose up -d --wait --wait-timeout 180
./scripts/storage.ps1
./.venv/Scripts/python -m scripts.ingest --profile small
./.venv/Scripts/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Skip the initializer and import commands if the schemas and desired dataset
are already present. The default `small` seed is `2026` and its UTC reference
date is `2026-12-03`.

**Terminal 2 · dashboard**

```powershell
$env:TOURISM_API_URL = 'http://127.0.0.1:8000'
./.venv/Scripts/python -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

Open [Smart Tourism](http://127.0.0.1:8501). Browse featured destinations and
categories in **Discover**, or use its search box to start a semantic search.
**Explore Map** opens with pins and lets you filter by city and category.
Choose **Around city centre** for a radius search around the destination's
recorded centre or **Custom location** to enter coordinates. Radius
searches show distances from the centre. **Reset filters** returns to the
unfiltered first page. Select a pin and click **Open selected place**, or
use **Focus on map** on a result. **Search** accepts Portuguese or English
queries. The controls are in English. **For You** presents your
recommendations, **Saved Places** collects saved destinations, and
**Profile** includes editing, preferences, activity and review management.
The photo credits are available in the app and in the
[local asset documentation](frontend/assets/README.md).
After updating the checkout, restart both FastAPI and Streamlit so they reload
the shared response models. For My Account, first verify that
`Invoke-RestMethod 'http://127.0.0.1:8000/users?limit=1'` returns a page
with an `items` field. Then reload the browser and open **My Account**.
Open details from any result card. Nearby radius inputs use kilometres,
and semantic queries accept Portuguese or English. The first semantic
request may take longer while FastAPI loads E5.

Choose a name in **Profile** and click **Use demo profile**. The header
shows the active name, with **Switch profile** and **Clear selection** in
the **Demo profile** menu.
The `demo` URL parameter contains the selected demo profile UUID. Reloading
or reopening that exact URL restores the profile through FastAPI. Opening
the bare application URL starts as a guest. Treat the URL as shareable demo
state, since anyone opening the link can act as that demo identity. Profile
selection provides no authentication or authorization. Keep the demo on
loopback and use synthetic accounts. Public destination and category options
are cached for two minutes. Recommendation results are scoped to the current
profile and cleared when switching or clearing the selection.

See the [demo data assessment](docs/demo-dataset-assessment.md) for measured
counts, synthetic-data limitations and candidate sources.

**Frontend tests**

Run the lightweight tests from the root. For the live navigation test, keep
Terminal 1 open with the seeded small dataset and set the profile mapping in
the test process.

```powershell
./.venv/Scripts/python -m unittest discover -s frontend/tests -v
$env:TOURISM_API_URL = 'http://127.0.0.1:8000'
$env:TOURISM_DEMO_USERS = '{"Visitor 00001":"e42dc968-22a8-5caa-81f3-aaab9fd3330a"}'
$env:RUN_FRONTEND_INTEGRATION = '1'
./.venv/Scripts/python -m unittest discover -s frontend/tests -p test_frontend_live.py -v
Remove-Item Env:RUN_FRONTEND_INTEGRATION
```

## Dataset `demo` · ambiente isolado

A edição editorial está disponível numa pré-visualização separada. Inclui os
comandos de validação, troca de ambiente e regresso à versão anterior no
[guia do catálogo editorial](docs/editorial-demo-catalogue.md). Os comandos
abaixo continuam a apontar para a edição clássica.

O perfil `demo` tem **40 zonas em 10 cidades, 400 POIs, 100 perfis
sintéticos, 1 600 reviews, 4 000 eventos e 400 embeddings E5**. Usa os
nomes de zonas reais como referência. Os locais, coordenadas aproximadas,
descrições e interações são dados de demonstração. Cada zona recebe 10 POIs.
Os favoritos de POIs alimentam recomendações e também dão origem a favoritos
de destinos, que podem ser vistos em **Saved Places**.

Exemplos das zonas usadas incluem a Praia Fluvial de Adaúfe, a Praia de
São Jacinto, a Praia das Maçãs e a Praia Formosa. A categoria Praia fica
reservada a zonas com referência costeira ou fluvial. As zonas escolhidas
para Lisboa e Évora não incluem praias.
[Braga](https://www.cm-braga.pt/pt/1201/viver/ambiente/praias-fluviais/item/item-1-761) ·
[Aveiro](https://www.cm-aveiro.pt/visitantes/visitar/praia-de-sao-jacinto) ·
[Sintra](https://visitsintra.travel/pt/visitar/praias/praia-das-macas) ·
[Madeira](https://visitmadeira.com/pt/o-que-fazer/viver-a-cidade-do-funchal/aproveitar-o-mar/praia-formosa/)

No PowerShell, na raiz, com a mesma `.env` local e dependências instaladas:

```powershell
./scripts/demo.ps1 -Mode load
./scripts/demo.ps1 -Mode status
./scripts/demo.ps1 -Mode verify
```

O script cria o projeto Compose `smart-tourism-demo` com volumes próprios.
Usa PostgreSQL em `25436`, MongoDB em `47021`, Qdrant HTTP em `26341` e
Qdrant gRPC em `26342`. Repetir `load` no mesmo catálogo permite retomar a
ingestão, reutiliza os vetores válidos e repõe os favoritos de origem que
tenham sido removidos. Mantém a data `-AsOf` entre execuções. A data faz parte
da identidade do dataset e deve ficar dentro da janela de retenção dos
eventos quando se cria uma instalação nova.

Para comparar lado a lado, abre dois outros terminais:

```powershell
# Terminal 1
./scripts/demo.ps1 -Mode api
# Terminal 2
./scripts/demo.ps1 -Mode frontend
```

O novo [dashboard demo](http://127.0.0.1:18536) liga ao
[FastAPI demo](http://127.0.0.1:18036/docs). O dashboard original do perfil
`small` usa a configuração anterior. No seletor **City or destination**,
escreve o nome da cidade para encontrar as suas quatro zonas.

## Perfis, favoritos, atividade e reviews · W06–W10

Em **My Account** no Streamlit, cria ou seleciona um perfil de demonstração.
Podes atualizar o perfil, escolher categorias preferidas, guardar/remover
destinos, consultar o histórico e gerir reviews de destinos e POIs. Em
**POI Details**, usa **Record this POI view** para registar uma visualização.
**Destination Details** mostra o catálogo e as reviews do destino e permite
guardá-lo ou abrir o formulário de review.

**Segurança do modo de demonstração:** escolher um UUID indica em nome de que
perfil a interface vai atuar. Qualquer cliente com acesso à API pode escolher
outro UUID. As regras de autoria das reviews comparam o autor guardado com
esse perfil de demonstração. Usa o serviço em loopback e com perfis sintéticos.

### Atualizar volumes existentes

Executa a migração de PostgreSQL e o inicializador idempotente para acrescentar
o índice de histórico MongoDB. O novo relacionamento de favoritos de destinos
mantém os favoritos de POIs existentes, que continuam a alimentar W05.

```powershell
docker compose up -d --wait --wait-timeout 180
$pgUser = docker compose exec -T postgres printenv POSTGRES_USER
$pgDb = docker compose exec -T postgres printenv POSTGRES_DB
# Aplica a migração 001 primeiro se o volume ainda não a tiver.
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U $pgUser -d $pgDb -f /opt/tourism/migrations/002_destination_favorites.sql
./scripts/storage.ps1
```

Reinicia o Uvicorn e o Streamlit depois de atualizar o código. As instruções de
arranque e a configuração `TOURISM_API_URL` estão nas secções acima.

| Workload | Endpoints |
| --- | --- |
| W10 · Perfis | `GET/POST /users`, `GET/PUT /users/{user_id}` |
| W07 · Preferências | `GET/PUT /users/{user_id}/preferences` |
| W06 · Favoritos | `GET /users/{user_id}/favorites/destinations`, `PUT/DELETE /users/{user_id}/favorites/destinations/{destination_id}` |
| W09 · Histórico e registo | `GET /users/{user_id}/activity`, `POST /users/{user_id}/activity/poi-views` |
| W08 · Reviews | `GET/POST /users/{user_id}/reviews`, `PUT/DELETE /users/{user_id}/reviews/{review_id}`. W02 continua a apresentar as reviews recentes de ambos os tipos de alvo. |

### Recuperar ratings depois de uma falha parcial

Cada mutação de review grava primeiro no MongoDB. A API cria um job durável
`REFRESH_RATING` no PostgreSQL e tenta processá-lo de imediato, sob o lock do
alvo. O handler recalcula todos os ratings a partir do MongoDB e confirma só
o job reclamado. A resposta distingue `updated`, `pending` e
`reconciliation_required`. Nos dois últimos casos, a alteração da review já
foi confirmada no MongoDB. A interface mostra esse estado para evitar repetir
uma criação já confirmada.

Se falhar o enfileiramento, B06 compara os ratings e cria o trabalho em falta.
Se já houver um job pendente, a fila coalesce a reparação. Depois de as duas
bases recuperarem, usa estes comandos, que também funcionam durante uma
indisponibilidade de Qdrant:

```powershell
./.venv/Scripts/python -m scripts.reconcile --ratings-only --enqueue-repairs
./.venv/Scripts/python -m scripts.refresh_ratings --limit 100
./.venv/Scripts/python -m scripts.reconcile --ratings-only --fail-on-drift
```

Repete o processamento se houver mais de 100 jobs. A reconciliação e o
processamento em lote são comandos operacionais manuais nesta entrega.
O comando de reconciliação sem `--ratings-only` mantém a auditoria B06 das
três bases.

### Testes dos fluxos de escrita

Usa um projeto Docker isolado com o perfil `small` carregado. Os testes
criam perfis e interações sintéticas. Para o teste Streamlit, mantém a API
isolada em execução e aponta `TOURISM_API_URL` para a porta correspondente.

```powershell
$env:RUN_USER_WORKFLOW_TESTS = '1'
./.venv/Scripts/python -m unittest discover -s backend/tests -p test_user_workflows.py -v
Remove-Item Env:RUN_USER_WORKFLOW_TESTS
$env:RUN_ACCOUNT_INTEGRATION = '1'
./.venv/Scripts/python -m unittest discover -s frontend/tests -p test_account_live.py -v
Remove-Item Env:RUN_ACCOUNT_INTEGRATION
```
