# Decisions

## Phase 0: Foundation

### Package rename

- Renamed Python package from `narko_bot` to `sentinel`.
- Console script renamed from `narko-bot` to `sentinel`.
- Module paths updated to `services/core/src/sentinel`.
- UI strings, log names, and panel titles updated to "Sentinel".

### Monorepo layout

- Moved the existing Python backend into `services/core/`.
- Reserved directories for future services: `services/ml-worker`, `services/prefilter`, `services/simulator`.
- Reserved directories for web apps: `apps/admin-ui`, `apps/reporting`, `apps/frontpage`.
- Reserved directory for fixtures: `datasets`.
- Root `pyproject.toml` remains the primary installable package definition to keep `pip install -e .` working from the repo root.

### Database

- Kept existing PostgreSQL user `narko`, password `narko`, and database `narko_bot` to avoid breaking existing `.env` files and Docker volumes during the rename.
- Future phases may rename the database to `sentinel`; that change will be documented and migration steps provided.

### Python version

- Current environment provides Python 3.11.15.
- The build prompt targets Python 3.12; we will upgrade when 3.12 is available on the host.

### Alembic

- Added Alembic with async support for SQLAlchemy 2.
- Created a baseline migration for the existing `targets` and `suspected_stores` tables.
- `sentinel migrate` runs `alembic upgrade head`.

### Docker / Compose

- `Dockerfile` copies source from `services/core/src` and Alembic files from `services/core/`.
- `deploy/compose.yml` is the new core stack definition (Postgres + pgvector, Redis, MinIO, core panel, Caddy).
- Root `docker-compose.yml` is kept as a lightweight developer file for the current single-service setup.

## Phase 1: Data & Auth

### Full schema

- Replaced the provisional two-table baseline with the full Sentinel schema (~28 tables):
  users, user_sessions, audit_log, telegram_apps, tg_sessions, proxies, handle_lists,
  handle_list_items, candidates, runs, targets, interactions, messages, media,
  media_clusters, signals, scores, challenges, review_items, labels, links, artifacts,
  cases, case_targets, evidence_bundles, chain_of_custody, reports, report_files,
  settings, settings_history, dictionaries, model_registry, notifications.
- The baseline migration was rewritten in place (greenfield project, no production data);
  it enables the `vector` extension, runs `Base.metadata.create_all`, and installs
  append-only triggers on `audit_log` and `settings_history`.
- `SuspectedStore` was removed; a suspected store is now a `Target` with
  `status=suspected` plus a `signals` row (`kind="suspected_store"`) carrying the reason.
- `Target.id` is now a UUID PK; the Telegram entity id moved to `targets.tg_id`
  (BigInteger). `ProcessingState` still accepts the `entity_id` metadata key.
- `media.cluster_id` ↔ `media_clusters.representative_media_id` is a circular FK;
  resolved with `use_alter=True` on the cluster's representative FK.
- `media.embedding` uses `pgvector` `Vector(512)` with an HNSW index.

### Authentication

- Argon2id password hashing via `argon2-cffi` (`sentinel.auth.passwords`).
- Account lockout: 5 failed logins → 15-minute lock.
- Authentication uses username/password with expiring, revocable sessions.
- Session tokens are stored as SHA-256 hashes in `user_sessions`; plaintext tokens
  never hit the DB. Sessions expire after 12 h and support revocation.

### RBAC

- Roles: `admin`, `investigator`, `analyst`, `auditor` with a fixed permission map
  in `sentinel.auth.rbac`. Admin gets all permissions; auditor is read-only;
  `sensitive_media:view` is restricted to admin + investigator.
- No public registration; accounts are created by IT staff via CLI (`bootstrap-admin`
  for the first admin) or later via the admin API.

### Audit chain

- `audit_log` rows are hash-chained: `entry_hash = sha256(prev_hash || canonical(entry))`.
- `sentinel.audit.chain.append_audit` appends; `verify_chain` recomputes the whole
  chain and reports the first broken row.
- Postgres triggers reject UPDATE/DELETE/TRUNCATE on `audit_log` and
  `settings_history`.

### Envelope encryption

- `sentinel.crypto.envelope` implements AES-256-GCM envelope encryption: a random
  256-bit data key encrypts the secret; the data key is wrapped with a derived
  master key. Both nonces and the wrapped key are embedded in the blob.
- Master key is loaded from `SENTINEL_MASTER_KEY`, `SENTINEL_MASTER_KEY_FILE`, or
  `/run/secrets/sentinel_master_key` — never from the database.

### Database rename

- Database renamed `narko_bot` → `sentinel` across `.env.example`, `config.yaml`,
  and both compose files. The Postgres user/password remain `narko`/`narko`.

### Deferred to later phases

- The legacy panel has been removed; the Admin UI uses DB-backed accounts.
- `runner` still uses `create_tables()` for dev convenience; Alembic remains the
  canonical schema path for deployments.

## Phase 2: Gateway & Simulator

### TelegramGateway abstraction

- New `sentinel.gateway` package isolates all Telegram I/O behind a small
  protocol (`get_entity`, `send_message`, `get_messages`, `click_button`,
  `join_invite`) with protocol-neutral types (`EntityInfo`, `GatewayMessage`,
  `GatewayButton`) and normalized errors (`EntityNotFoundError`,
  `FloodWaitError`, `SessionBannedError`).
- `TelethonGateway` adapts `TelegramClient` to the protocol, translating
  Telethon exceptions into the normalized error types.

### GatewayPool replaces SessionPool

- `session_pool/` removed; `gateway/pool.py` provides `GatewayPool`, a
  transport-agnostic round-robin pool with min inter-request delay,
  FloodWait lockout (+pad), banned-session exclusion, and acquire timeouts.
- Fixed a latent defect carried over from `SessionPool`: retry-on-FloodWait
  inside an `@asynccontextmanager` attempted a second `yield`, which raises
  `RuntimeError("generator didn't stop")`. Retries now live in `execute()`;
  `acquire()` marks the session and re-raises.
- `gateway/factory.py` builds the real Telegram pool only from enabled,
  database-managed sessions supplied by the runner. Add credentials through
  the Sessions tab; legacy environment sessions are no longer loaded.

### Simulator

- `SimWorld`/`SimulatedGateway` run scripted synthetic bots from a YAML
  scenario (`datasets/simulator.yaml`) — no network, no real accounts.
  Supports per-session latency, scripted flood-waits, and banned sessions.
- In simulator mode the runner skips the real `t.me` HTTP prefilter.
- The harvester was rewritten against the gateway protocol (no Telethon
  imports); callback-button clicks go through `gateway.click_button`.

## Phase 3: Pipeline refactor

### Stream bus

- `sentinel.pipeline.bus` defines a `StreamBus` protocol
  (publish / ensure_group / read_group / ack) with two implementations:
  `RedisBus` (Redis Streams + consumer groups, `redis.asyncio`) and
  `MemoryBus` (same semantics in-process for tests/dev).
- `pipeline.backend: redis|memory` config selects the bus; `pipeline.redis_url`
  points at Redis. Compose already ships Redis.
- Streams: `sentinel:candidates` → (prefilter) → `sentinel:alive` →
  (resolve) → `sentinel:resolved` → (interact) → `sentinel:interactions`
  (side-channel events: invites joined, link traces).

### Stages

- `stage_produce` — streams generator output onto `candidates`.
- `stage_prefilter` — batches candidates through the existing
  `ExistencePrefilter` (still the Python implementation; the Go prefilter
  service is deferred until the pipeline is proven) and publishes alive
  handles.
- `stage_resolve` — resolves entities via the gateway pool, persists
  `targets` + `candidates`, publishes bots to `resolved`. In simulator
  mode it consumes `candidates` directly (no HTTP prefilter).
- `stage_interact` — harvests bots, fetches history, extracts Telegram
  links (`pipeline/links.py`) and republishes discovered handles to
  `candidates` with `source=snowball`, evaluates suspicion, writes
  suspects/signals.
- Each stage opens its own DB session per batch via `session_factory` —
  `AsyncSession` is never shared across tasks.

### Supervisor

- `pipeline/supervisor.py` runs stage coroutines as named tasks, restarts
  them on failure with bounded backoff (`max_restarts`), and exposes a
  status snapshot (`uptime`, per-stage running/restarts/last_error).
- `sentinel pipeline` runs the supervisor; `--auto-stop` exits once the
  producer drains (demo/test mode).
- The legacy `sentinel run` sequential path is kept unchanged for
  compatibility; the pipeline is the forward path.

## Phase 4: Challenge engine

### Detection

- `sentinel.challenges.detector` is rule-based (regex + structure) and
  classifies inbound bot messages into `ChallengeKind`: arithmetic,
  keyword_reply, button_confirm, captcha_image, url_gate, payment_gate,
  phone_gate, contact_gate, trust_gate, unknown.
- Detection returns a confidence score and extracted evidence (e.g. the
  arithmetic operands or the keyword to echo).

### Solvers — local only

- Implemented: `ArithmeticSolver` (replies with computed value),
  `KeywordReplySolver` (echoes the requested word), `ButtonConfirmSolver`
  (clicks "I'm not a robot"-style callback buttons).
- `NEVER_SOLVE` policy set: payment_gate, phone_gate, contact_gate,
  trust_gate, captcha_image, url_gate. These are never attempted —
  bypassing them crosses authorization boundaries or needs third-party
  captcha services, both out of scope. They are routed straight to the
  human queue.

### Engine & human queue

- `ChallengeEngine.handle()` runs the state machine: detect → pick solver →
  bounded attempts (`challenges.max_attempts`, default 3) → on failure or
  never-solve, escalate.
- Escalations persist a `challenges` row and a `review_items` row
  (`kind=challenge`) for analyst resolution — the human queue.
- Persistence is optional (`session_factory`); the engine works standalone
  for tests/simulator runs.
- `BotHarvester` accepts an optional `ChallengeEngine`; after each inbound
  message batch it runs detection/solving through the gateway pool.

## Phase 5: ML worker & media

### Media acquisition & storage

- `gateway.download_media(entity, message_id)` added to the protocol;
  Telethon adapter uses `client.download_media`, the simulator returns
  synthetic payloads with embedded readable text.
- `sentinel.media.store` — `MediaStore` protocol with `LocalMediaStore`
  (filesystem under `media.path`) and `MinioMediaStore` (lazy `minio`
  import; bucket auto-created).
- `sentinel.media.hashes` — sha256 + a 64-bit average perceptual hash
  (Pillow) + image dimension probe.

### Analysis backends — pluggable

- `sentinel.ml.backends` defines protocols for OCR, embedding, classifier,
  and captioner, with deterministic stubs as defaults:
  - `StubOCR` extracts ASCII runs from payloads (synthetic media embeds
    text); `TesseractOCR` wraps the tesseract CLI lazily.
  - `DeterministicEmbedding` — hash-seeded 512-dim unit vector, stable
    per payload; `CLIPEmbedding` wraps open-clip lazily when enabled.
  - `HeuristicClassifier` — keyword labels (pricelist, storefront_menu,
    payment_prompt) until a trained model ships.
  - `StubCaption` / `OllamaCaption` (VLM via `/api/generate`).
- No torch/open-clip/easyocr installed by default — heavy backends are
  lazy imports selected via `ml.*` config; stubs keep tests and the demo
  dependency-free.

### Media stage

- `stage_media` consumes `sentinel:media` tasks, downloads via the gateway
  pool, runs `analyze_media` (hash→store→OCR→embed→classify→caption), and
  writes `media` rows (deduped on sha256+target).
- `stage_interact` enqueues a media task for every message flagged
  `has_media`.

## Phase 6: Scoring & extractors

### Dictionaries

- `scoring/dictionaries.py` — `DictionaryStore` merges built-in term
  categories (substances, sales, payment, opsec) with DB `dictionaries`
  rows (`enabled=true` rows override/extend). Terms are `{term: weight}`.

### Extractors

- `scoring/extractors.py` — regex artifact extraction: wallets (BTC/XMR/
  USDT/ETH), cards (Luhn-validated), phones, emails, URLs, plus handles and
  invite hashes via `pipeline.links`. Deduped, normalized, `validated` flag
  on cards.

### Signals

- `scoring/signals.py` — `produce_signals(ctx, dictionaries)` emits typed
  `SignalSpec`s with weight+confidence: substance_terms, sales_terms,
  payment_rails, opsec_terms, currency_amounts, weights, wallets,
  button_menu / interactive_bot, linked_storefronts, media_pricelist.
  Per-category caps prevent any single category from dominating.

### Fusion

- `scoring/fusion.py` — `fuse()` sums weight×confidence per kind, clamps
  to 0..1, and maps to bands (high ≥0.75, medium ≥0.40, low ≥0.15).
  `persist_score` writes a `scores` row + updates `targets.score/band`;
  `persist_signals` writes `signals` rows — the score is fully explainable
  from its signal breakdown.

### Integration

- `stage_interact` replaces the ad-hoc `_evaluate` with the scoring path:
  context → signals → fuse → persist signals + artifacts + score.
  A target is flagged `suspected` when `score >= scoring.suspect_threshold`
  (default 0.40).

## Phase 7: Graph & evidence

### Graph

- `links` rows record typed edges: target→handle (`mentions`),
  target→invite (`invite`), target→button-url (`button_url`),
  target→wallet (`wallet_shared`). Natural-key upserts keep repeated
  harvests idempotent.
- `graph/query.py` — `graph_neighborhood()` does BFS over links to a
  depth limit and returns nodes/edges for UI; target nodes are enriched
  with score/band/status. `shared_wallets()` surfaces the
  payment-infrastructure correlation case.
- `assemble_graph()` is the pure dedup/assembly step (testable).

### Evidence bundles

- `evidence/bundle.py` — `export_bundle(session, store, target_id)` builds
  a manifest (target, signals, scores, artifacts, messages, media metadata,
  links, custody) + media files into a zip with `manifest.json`,
  `files/*`, and `sha256sums.json` for integrity.
- An `evidence_bundles` row records sha256 + storage_key + file manifest;
  a `chain_of_custody` row records the export action.
- `export_case_bundle()` exports every target in a case.
- Export dir configurable via `evidence.export_dir`.

## Phase 8: Admin API

### Auth

- `sentinel/api/` — FastAPI app (`api/app.py`) with bearer-token auth
  against `user_sessions`; `auth/service.authenticate()` now returns the
  raw token alongside the session row.
- `Annotated[..., Depends]` typing throughout (ruff B008-clean).
- `POST /api/auth/login`, `/auth/logout`, `/auth/me`.
- `sentinel api --host --port` runs it via uvicorn; `pipeline.backend`
  bus feeds the WebSocket hub.

### Endpoints

- `/api/targets` (list/detail with signals+scores+artifacts+media)
- `/api/review` (queue, claim, resolve — analyst workflow)
- `/api/graph/{handle}` (BFS neighborhood), `/api/graph/wallets/shared`
- `/api/cases` + `/api/cases/{id}/export`, `/api/targets/{id}/export`
  (evidence bundles)
- `/api/reports` (list/triage) + `POST /api/internal/reports` for the
  citizen Reporting app — `X-Internal-Token` header vs
  `api.internal_token`
- `/api/users` (admin management), `/api/runs`, `/api/stats`
- `WS /api/ws` — broadcast hub fed by `sentinel:interactions` via
  `HubPublisher`; live pipeline events to the UI.

### Admin UI

- The React UI targets this API using DB-backed authentication; the old
  panel command and its env-var authentication have been removed.

## Phase 9: Admin UI

### Stack

- `services/admin-ui/` — Vite + React 18 + TypeScript SPA, react-router,
  plain fetch client (`src/api.ts`) with bearer-token localStorage auth,
  `wsUrl()` for live events. No UI framework — small dependency surface.
- Vite dev proxy forwards `/api` → `:8090` (the `sentinel api` server).
- Two-stage Dockerfile: node:20 build → caddy:2 serving `/srv` with SPA
  fallback (`try_files {path} /index.html`). Wired into `deploy/compose.yml`.

### Pages

- Login (username/password), Dashboard (stat cards + runs + live
  WS events), Targets (status/band filters), TargetDetail (signals,
  scores, artifacts, media, bundle export), Review queue (claim/resolve),
  Graph (seed BFS + shared wallets, inline SVG radial layout), Cases
  (create/export), Reports (triage/reject), Users (admin CRUD).
- RBAC is enforced API-side; the UI renders every nav item and relies on
  401/403 responses — no client-side permission model duplication.

## Phase 10: Reporting app

### Service

- `services/report/` — Go 1.24 service, **stdlib only** (no external deps,
  so `go build`/`go test` work offline). Embedded HTML form; JSON API.
- Endpoints: `GET /` form, `POST /api/reports`, `GET /api/track?code=`,
  `GET /healthz`.

### Storage & sync

- Reports persist to a JSONL file (`REPORT_DB`), atomic rewrite via
  `.tmp`+rename. A `Syncer` pushes pending reports on an interval to
  `POST /api/internal/reports` with `X-Internal-Token`, marks them synced;
  stops on first failure and retries next tick. Idempotent upstream via
  `external_id` dedupe.

### Privacy & abuse controls

- Tracking code is a random `XXXX-XXXX-XXXX-XXXX` shown once; only its
  SHA-256 hash is stored (`tracking_code_hash`) — citizens can check
  status without an account and the DB holds no cleartext codes.
- Optional contact is AES-256-GCM encrypted client-service-side with
  SHA-256(`REPORT_CONTACT_KEY`); refused if no key is set (never stored
  or forwarded in cleartext).
- Per-IP sliding-window rate limit (5 submissions/min), honeypot field,
  handle validation, 4 KB description cap, 1 MB body cap.

### Deploy

- Multi-stage Dockerfile (golang:1.24-alpine → alpine, non-root).
- Compose service `report` on :8095; `gen-secrets.sh` now emits
  `INTERNAL_TOKEN` and `REPORT_CONTACT_KEY`.

## Phase 11: Front-Page

### Service

- `services/front-page/` — Astro 7 static site (`output: static`) with a
  shared `Base.astro` layout and pages for `/`, `/about`,
  `/how-it-works`, `/faq`, and `/track`.
- The public site is intentionally informational: no investigator data,
  auth surface, target data, or private API access is exposed. The
  report CTA and tracking lookup point at the citizen Reporting app via
  build-time `PUBLIC_REPORT_URL` / `PUBLIC_REPORT_API`.
- Astro pinned to `^7.4.1`; `npm audit` is clean. Build requires
  Node >=22.22 (verified on Node 22.23.3).

### Deploy

- Multi-stage Dockerfile: node:22-alpine `npm ci && npm run build` then
  caddy:2-alpine serving `dist` with directory-index fallback.
- Compose service `front-page` on :8096.

## Phase 12: Hardening & demo

### Seed

- `sentinel demo-seed` (`demo.py`) — idempotent (`demo-seed-v1` Run
  marker) seed of a synthetic world matching `datasets/simulator.yaml`:
  a finished Run, Case, 4 Targets (suspected high/medium, dismissed,
  blocked-paygate), signals + score breakdowns, an interaction with
  messages, artifacts + graph links (shared wallet lights up
  shared-wallets query), a linked citizen Report and a ReviewItem.
- `deploy/demo/config.yaml` — demo profile config: `gateway: simulator`,
  `pipeline.backend: memory`, prefilter off, stub ML, local media.
- `deploy/compose.demo.yml` — compose override: core runs the **API** on
  the simulator config; `demo-seed` one-shot service migrates + seeds.
- `make demo` now merges both compose files; `make demo-seed` runs the
  seed locally.

### Deployment fixes found in audit

- `core` service now runs `api` on :8090 (was the deprecated panel);
  Caddy `admin.sentinel.localhost` routes `/api/*` → core and the rest
  → admin-ui, matching the SPA's same-origin `/api` client.
- `api.internal_token` now reads `INTERNAL_TOKEN` from env/.env —
  nested config sections never received env vars, so the report-sync
  endpoint was unreachable in compose.
- admin-ui Dockerfile uses `npm ci` with the lockfile (was `npm install`
  without it — unreproducible builds).

### Docs

- `docs/SECURITY.md` — threat model vs implemented mitigations + honest
  gaps (JSONL report store at rest, dev DB creds, no CI scanner yet).
- `docs/RUNBOOK.md` — sensitive-media escalation procedure, daily ops,
  common issues.
- `docs/LEGAL_NOTES.md` — legal sign-off checklist (authorization scope,
  retention, admissibility, undercover sessions, citizen data, sensitive
  media, "scores are leads" wording).
- `docs/DEMO_SCRIPT.md` — 15-minute scripted walkthrough + reset.
- `make audit` — pip-audit (if installed) + npm audit both frontends +
  go vet/test.

### Live validation (Docker daemon)

- Full demo stack brought up with `docker compose --env-file .env -f
deploy/compose.yml -f deploy/compose.demo.yml --profile demo up
--build -d` (minio skipped — registry pull denied; demo uses local
  media backend anyway).
- Verified end-to-end: Alembic migrate + demo-seed inside the
  container; `/api/auth/login` → token → `/api/stats` + `/api/targets`
  serving seeded rows; `POST /api/internal/reports` returns 200 with
  `X-Internal-Token` and 403 without; Caddy routes
  `sentinel.localhost`, `report.sentinel.localhost` and
  `admin.sentinel.localhost` all 200.
- Fixes found by running it live:
  - `media.embedding` HNSW index needed `postgresql_ops=
{"embedding": "vector_cosine_ops"}` — create_all failed on real
    pgvector.
  - `_migrate()` now resolves `alembic.ini`/`script_location` relative
    to the package, not CWD (broke inside the container).
  - `demo-seed` teardown: single `asyncio.run` (engine dispose on a
    second loop raised "Event loop is closed"); idempotent skip exits 0.
  - Caddy sites need `http://` prefix or they bind :443 TLS-only; also
    `sed -i` on a bind-mounted file swaps the inode — the running
    container keeps the old copy (recreate, not reload).
  - `requirements-freeze.txt` constraints file added to the core
    Dockerfile — fresh `pip install` was backtracking for 15+ min.
- `sentinel pipeline --auto-stop` inside the core container harvested
  the simulator world: all 6 candidates processed, 2 new targets
  resolved (gatebot, deadendbot), 1 interaction + 3 messages persisted,
  all four stages stopped cleanly with 0 restarts.

### Gap-closure round

- Live Redis Streams backend verified end-to-end inside the stack
  (RedisBus publish/group/ack + a full `run_pipeline` over real Redis).
- Caddy hardened: HSTS, CSP, nosniff, frame-deny, Referrer-Policy,
  Permissions-Policy, zstd/gzip, 4MB body cap, JSON access log;
  `/api/metrics` blocked at the edge. No built-in rate-limit plugin —
  per-IP limiting stays in the Reporting app; external WAF documented.
- Container hardening: `cap_drop ALL` (+ minimal `cap_add` back:
  NET_BIND_SERVICE for port-80 servers, SETUID/GID/CHOWN for redis/
  postgres entrypoints), `no-new-privileges`, read-only roots + tmpfs
  for stateless services, healthchecks everywhere. read_only made
  `docker cp` patching impossible — that's the point.
- `backup.sh`/`restore.sh`: pg_dump + evidence + report store + config,
  gpg-encrypted tarball; restore is a deliberate, prompted, destructive
  operation documented in RUNBOOK.
- Sensitive media: `SensitiveHashMatcher` (external sha256 list, config
  `media.sensitive_hash_file`) quarantines at ingest and skips
  auto-captioning; `POST /api/media/{id}/flag` lets any analyst flag,
  clears captions, and opens a review item; UI shows redacted rows +
  "Report sensitive" action.
- `services/prefilter`: real Go stdlib service mirroring the Python
  t.me heuristic (`GET /check`, `POST /batch`, healthz, bounded
  concurrency), tested + Dockerfile.
- Simulator scale: `synthetic_bots: N` synthesizes N deterministic
  archetype bots (dead/util/storefront/gated/paywall) — 200 in the
  demo dataset; the pipeline snowballs between synthetic storefronts.
- `ml-worker` CLI + `ml`/`obs`/`av`/`tunnel`/`vpn` compose profiles,
  `compose.reporting.yml` standalone citizen stack, prometheus config,
  `/api/metrics` scrape endpoint.
- Coverage: 58% via pytest-cov; live-API integration tests
  (`test_api_live.py`, gated on SENTINEL_LIVE_API) cover endpoint
  behavior but not in-process coverage. Honest gap vs the 80% goal:
  needs an endpoint test suite against a disposable Postgres.
