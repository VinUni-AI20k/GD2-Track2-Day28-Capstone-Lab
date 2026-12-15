# CP3 CRM/ERP and policy pipeline

CRM/ERP steps: `bronze`, `silver`, `contract`, `gold`, `publish`. Policy steps:
`docs_bronze`, `docs_silver`, `docs_contract`, `docs_embed`, implemented in
`app/documents.py` and registered in `app/pipeline.py`. Unknown names return 404.
Confirmed orders include `confirmed` and `paid`. Open requests have status `submitted`.

The image pins every dependency to the supplied Python 3.12 test environment.
It runs as UID 10001, with one Uvicorn worker. Run one pipeline replica: the
process-wide locks and Prometheus metrics require this. Documents have a separate
lock so slow CPU embeddings do not block CRM. A concurrent step in the same flow
waits 200 ms and receives 409 if its lock is still held.

## Storage and recovery

`LAKE_URI` defaults to `s3://lake`; a plain directory selects real local Delta
tables and atomic local JSON writes. MinIO uses `AWS_ENDPOINT_URL`,
`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, HTTP and path addressing. Compose
maps the existing MinIO credentials to those names. All checkpoints, provenance,
reports, pending publications and lineage objects live in the lake.

Bronze assigns partition 0 of the three topics directly. librdkafka requires a
`group.id` configuration string, but the consumer never subscribes, joins a group,
stores offsets or commits. The authoritative offsets are Delta records. It
rechecks watermarks until all topics have been quiet for two seconds. The read is
bounded by 20 seconds and 100,000 events. If the source never goes quiet, Bronze keeps
what it has read; should that split a cascading delete, the contract blocks
publication and the next run heals it.

Quarantine is appended first, skipping previously recorded offsets, then all
valid events are appended in one Bronze commit. Starting from max(Bronze offset),
processed offsets extend only through directly following quarantined offsets.
This preserves good events between bad events after a crash, while advancing
past trailing invalid records and tombstones. Tombstones do not increment the
invalid-event counter. A quarantine-only poll does not rebuild Silver/Gold.

Silver and Gold compare content before writing Delta; deterministic SQL ordering
also makes the public responses stable. The 26 contract checks run against typed
Silver values, including NULL from failed casts. Reports bind the exact contract
bytes, Bronze version and all three Silver versions. Gold and publication check
this provenance. A changed contract file triggers re-evaluation on the next
Bronze poll, even if no Kafka records arrived.

The publication manifest is the read boundary for both Gold tables. An unpublished
newer version stays hidden by Delta time travel. A pending manifest records the
publication time before the single ingest transaction, allowing a crash after
Postgres commit to heal with the same timestamp. Publishing unchanged Gold keeps
its version and time, marks the current Bronze done, and checks serving's row
count and versions to repair missing/stale rows. Bronze remains `changed=true`
after an interrupted downstream run, except when that exact Bronze version and
contract hash have already failed their contract.

Idle Bronze polls still increment the `ok` heartbeat metric, but write no lineage.
Other executions write START and COMPLETE/FAIL; lineage errors are logged without
undoing successful data work. Inverted timestamp object names allow newest-first
lineage reads by day. Publication, contract and CDC health gauges restore from
the lake on restart. `PIPELINE_TOKEN` is mandatory at startup; all routes except
`/health` and `/metrics` require its bearer token.

## Policy documents (CP3b)

`DOCS_DIR` defaults to `/docs-corpus`. Compose mounts
`${DOCS_CORPUS_DIR:-../docs-corpus}` read-only; the corpus is delivered separately.
No corpus is bundled in the application. Set `QDRANT_API_KEY` and
`PIPELINE_LITELLM_KEY`; URLs default to `http://qdrant:6333` and
`http://litellm:4000`. Neither service is contacted by CRM steps.

Document Bronze appends canonical JSON revisions against the latest sequence,
including reverts and deletion tombstones. Invalid envelopes are quarantined once
per filename/content hash; broken files retain their previous document. An empty
or missing mount with live documents fails safely. With no live documents it logs
a warning and returns unchanged. Silver retains only live latest rows. Both flows
use the same SQL contract engine; documents use `contracts/documents.yaml`
(`DOCUMENTS_CONTRACT_PATH` overrides its container path).

Documents own `bronze/documents`, `silver/documents`, `quarantine/documents`,
`silver/documents.json`, `contracts/documents.json`, reports under
`contracts/documents/reports/` and `quarantine/documents_contract/`, and
`manifests/documents.json`. They never update CRM publication or approval guards.
The documents contract gauge and quarantine counter restore from these lake objects.

H3 chunks contain at most 400 characters. Point UUIDv5 uses the fixed namespace
`4c7cdf92-3fda-5e72-a21d-df00999d12c0` and `<doc_id>#<index>`. Every embedding
(title plus newline plus bare chunk) is validated before Qdrant mutations. The
collection uses 384/Cosine and three keyword indexes. Upsert and stale-ID deletion
wait for completion; exact count precedes the manifest. Interrupted work, missing
collections and count mismatches trigger repair. An unchanged approved corpus
skips LiteLLM; a rejected version waits for source or contract changes.

`documents_qdrant` runs every ten minutes, with two retries and no retry on 422.
Its embedding task has longer request/execution limits. Run
`bash scripts/verify/cp3-docs.sh` with the same `COMPOSE` configuration as the stack.
The host corpus defaults to `docs-corpus`; for custom mounts use an absolute
`DOCS_CORPUS_DIR` for both Compose and verification. The script triggers and polls
an explicit Airflow run when a scheduler is present, otherwise calls the API in
DAG order. It checks payloads, semantic search and role filters, temporary edits,
contract rejection, quarantine, deletion, idle replay, collection reset and lineage.
It only edits files it creates and removes them on exit. The reset scenario deletes
and rebuilds collection `docs` from the approved corpus.

## Running and verifying

Use the same `COMPOSE` command/override as CP2. Add `pipeline`, `airflow` and
`airflow-scheduler` to the data profile. Set `AIRFLOW_ADMIN_PASSWORD` and
`AIRFLOW_SECRET_KEY`. The webserver alone runs the official image's migrations
and admin creation; the scheduler waits for its healthy webserver. The
connection URL embeds `AIRFLOW_DB_PASSWORD` as is, so keep it hex as `init-env` does.
Both use the same webserver secret and lean LocalExecutor settings. Memory
defaults are 2g for pipeline and 1800m for each Airflow service; override
`AIRFLOW_MEM_LIMIT` and `AIRFLOW_SCHEDULER_MEM_LIMIT` to try 750m on a smaller VM.

Run `bash scripts/verify/cp3-pipeline.sh` against a running stack. With a scheduler,
the script waits for scheduled DAG runs, checks the failing task's metadata and
log, and confirms its first attempt fails without retry. Otherwise it calls
the steps in DAG order. The deliberate idle replay probes call Bronze directly
in either mode. Temporary source rows are removed by a trap; existing customers
are never changed. SQL comparisons cover all valid source accounts and regions,
plus serving content and publication metadata. The intentionally malformed ID
is excluded from the source comparison because it must remain quarantined.

Offline tests (from repository root):

```sh
pip install -r services/pipeline/requirements.txt pytest
python -m pytest services/pipeline/tests -q
```

The tests run real Delta commits and DuckDB SQL on a temporary local lake, with
Kafka/Postgres peers replaced for CRM. Documents tests use three Vietnamese
fixtures under `tests/fixtures/docs`, real local Delta/SQL and httpx MockTransport
peers for LiteLLM/Qdrant, including durable-write crash recovery. Docker, MinIO integration and the real Airflow DAG
require the running-stack verification; they cannot run in the offline sandbox.
