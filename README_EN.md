<p align="center">
  <img src="docs/assets/brand/p2-mark.png" width="84" alt="P2 Lingjing Workbench logo">
</p>

<h1 align="center">P2 · Lingjing Workbench</h1>

<p align="center">
  <strong>A local-first learning workspace that brings videos, notes, tasks, calendar, focus and an AI assistant into one place.</strong><br>
  Video learning · learning paths · time management · governed agent · standalone transcription console · Lite
</p>

<p align="center">
  <a href="README.md">中文主页</a> · <a href="docs/releases/2026-11-20-p2-7.2-media-split.md">Architecture &amp; split</a> · <a href="docs/README.md">Documentation</a>
</p>

![P2 runtime architecture](docs/assets/architecture.svg)

## Overview

P2 is not another course bookmark manager. It brings local videos, subtitles, notes, tasks, calendar, Pomodoro, time tracking and an AI assistant into one workspace, then turns subtitles and semantic chunks into searchable, citable learning evidence. Learning paths are bound to videos that actually exist in the library.

The current line is **P2 7.7.3**. One repository ships four modes:

| Mode | Default entry | Purpose |
|---|---|---|
| **P2 Media** | `80` / `12302` | Main site: video browsing, subtitle reading, search, notes, workspace, learning paths and the AI assistant |
| **P2 Transcribe** | `127.0.0.1:12703` | Local control console: scan video folders, batch transcribe / summarize, pause the queue and inspect workers |
| **P2 Lite** | `12305` / `12705` | 2 GB lightweight profile: keeps the agent, questions, notes, tasks and calendar; drops video, vectors and workers |
| **P2 Lite Demo** | `12306` / `12706` | Separate demo database with seeded sample data; the login page is prefilled with `demo / P2Demo2026` |

When P5 and P6 run on the same host, Lite uses `12315` / `12715` and Lite Demo uses `12316` / `12716`. These overrides belong in each profile's local `.env`, not in the shared Compose defaults.

Data baseline (measured 2026-12-17): `videos` 14,369; `content_chunks` 98,473 (0 missing vectors); `subtitle_segments` 5,664,806.

## Screens

<p align="center">
  <img src="docs/demo/assets/01-dashboard.png" width="49%" alt="Workspace with tasks, calendar, Pomodoro and recent notes">
  <img src="docs/demo/assets/02-video-library.png" width="49%" alt="IT video library with folder navigation and continue watching">
</p>

<p align="center">
  <img src="docs/demo/assets/03-learning-path.png" width="49%" alt="Learning path with goals, weekly time and real video steps">
  <img src="docs/demo/assets/04-chat-history.png" width="49%" alt="Lingjing assistant with conversation history and learning suggestions">
</p>

## Capabilities

- **Video learning**: local library, folder navigation, continue watching, subtitle reading and AI summaries. Search has two modes: title / folder and subtitle content. The main site reads existing subtitles and summaries; it does not scan or transcribe.
- **Learning paths**: generate a step-by-step path from profile, target role, deadline and weekly time. Every step points to a real video in the library, can be opened directly, and exposes progress to the chat agent.
- **Learning trail**: levels, weekly comparison, streaks, achievement badges and a 90-day heatmap.
- **Daily workspace**: tasks, month / week calendar, Pomodoro, time center, sticky notes and Markdown notes; the left plugin rail expands by workflow.
- **Lingjing assistant**: a LangGraph ReAct agent with SSE streaming and cancellation. Twenty-one governed tools cover retrieval, video search, profile lookup, path lookup, video recommendations, note search and save, calendar scheduling, Todo creation, interview question bank / knowledge base / project state / personal interview archives, and web search. The interview assistant can read the current generated plan outline and resolve references such as “what about question 2”.
- **Interview / question-generation agent**: 572 static questions — original 428 (General 294 / My Project Follow-ups 56 across 18 projects / Hand-written Code 78) plus 144 full learning-bank questions (Agent Development / Agent FDE / Manufacturing FDE, 48 each) — and a per-account custom question area stored in PostgreSQL. Local / external model quick selection, AI-generated JDs, mock interview plans (web search + personal bank + resume parsing), separate `interview_plan` queue, resumable progress, 120-minute / 20-question mode and an unlimited full-learning mode, external segmented generation with topic de-duplication and 60–80 character main questions plus follow-ups. Plan / JD history and archives are isolated per account, with persistent job logs, and an Interview Schedule tab links schedules to JDs and rounds, syncs events into the weekly calendar, stores post-interview reviews and prefills the next round.
- **Tool contracts separate from model routing**: intent selects the tool set for the turn, while the registry, budgets, timeouts, circuit breakers and audit layer enforce the boundary. Local LLM (Strata `qwen4-35b-a3b-gsq-rco-q3_k_xxs`, stress-tested 2026-12-17) and external LLM (default `deepseek-v4.1-flash-1017` via Duanyan) switch on a fallback policy, with per-channel parameter presets; chat and interview-plan generation also offer quick per-request local / external and model selection (explicit selection stays strictly single-channel). Error classification, exponential backoff, 429 / `Retry-After`, budgets and cross-channel degradation are documented in [Model backoff strategy](docs/architecture/2026-12-17-model-backoff-strategy.md).
- **Confirmable, reversible writes**: saving a note, calendar event or Todo opens a LangGraph `interrupt` confirmation card. Nothing is written before confirmation; at most one write action is allowed per turn, followed by a receipt and an undo entry in the message.
- **Memory and retrieval**: four memory layers (raw messages, conversation summaries, long-term memory and a profile KV store). Retrieval combines lexical `pg_trgm + ILIKE`, HNSW vector search (SiliconFlow `BAAI/bge-m3`, 1024 dimensions) and video-level metadata, fuses with weighted RRF and reranks with SiliconFlow `BAAI/bge-reranker-v2-m3`; client-side RPM + TPM sliding windows, 429 backoff and shared cooldown protect the free tier, falling back to lexical search or LLM listwise rerank. See [SiliconFlow rate limits](docs/architecture/2026-12-16-siliconflow-rate-limit.md).
- **Configuration and governance**: seven configuration assets—prompts, retrieval, vectors, LLM routing, database policy and tool governance—live in a PostgreSQL-native version store with commit, branch, tag, diff, merge, rollback, release and audit.
- **Lite / Lite Demo**: an independent profile that does not import the video, category, AI job, retrieval, learning path, watch event or ops route groups; it creates no vector tables and starts no video scan or embedding warm-up, making it suitable for a 2 GB shared data plane.

## Architecture

The frontend is a React single-page application. Nginx serves the static assets and proxies `/api` to FastAPI on the same origin. The backend owns authentication, business APIs, SSE, agent orchestration, the Ops control plane and MCP. PostgreSQL 17 with pgvector stores both business data and vectors. Redis and RQ run asynchronous jobs; the main worker transcribes, chunks, embeds and summarizes, while a dedicated `interview-worker` consumes the interview plan / JD queue. Model access supports a local Strata endpoint and an external DeepSeek channel with unified error classification, provider throttling, exponential backoff, budgets and policy-based cross-channel degradation; embedding and reranking use SiliconFlow behind a separate upstream rate limiter.

| Component | Responsibility |
|---|---|
| `frontend` | React 19 + Vite; pages, plugins, state and API client; Nginx static hosting and `/api` proxy |
| `backend` | FastAPI; JWT / multi-user identity, business APIs, SSE, agent, MCP, Ops API and health probes |
| `postgres` | PostgreSQL 17 + pgvector; videos, subtitles, semantic chunks and vectors, notes, tasks, calendar, memory, jobs and audit |
| `redis` | Redis 7 + RQ; `ai_jobs` / `background` / `interview_plan` queues, cache, rate limits and job state |
| `audio-prep` | Always-on audio preprocessing poller (ffmpeg WAV extraction) splitting CPU prep from GPU/Whisper work |
| `worker` | `SimpleWorker` reusing the backend image; transcription, chunking, embeddings and summaries on `ai_jobs` / `background` |
| `interview-worker` | Dedicated consumer for the `interview_plan` queue (interview plans / JD), isolated from long transcription jobs |
| Model channel | Local Strata Qwen4 / external DeepSeek V4.1 Flash; quick per-request model selection, `auto` follows policy while explicit choice stays single-channel; per-channel parameter presets |

**P2 Transcribe is a control plane, not a second data plane.** It calls `/api/ops` with `X-Ops-Token` and shares the same `videos` table, `ai_jobs`, RQ queues and workers with the main site. The main site is responsible for browsing and retrieval only. See the [7.2 product split](docs/releases/2026-11-20-p2-7.2-media-split.md), [retrieval and metadata design](docs/architecture/retrieval-metadata-design.md) and [deployment guide](docs/operations/deploy.md) for request flows, retrieval strategy and deployment details.

## Stack

- **Frontend**: React 19.2, TypeScript ~6.0, Vite 8, react-router-dom 7 (HashRouter), Tailwind CSS 3.4, lucide-react, Zustand 5, IndexedDB / Dexie 4.
- **Backend**: FastAPI 0.115, SQLAlchemy 2.0.36, Alembic 1.13.3, psycopg3, pgvector, Pydantic 2.9, PyJWT 2.9.
- **Agent / LLM**: langchain-core 1.x, langchain-openai 1.x, langgraph 1.x, LM Studio or an OpenAI-compatible API.
- **Data / queue**: PostgreSQL 17 + pgvector, Redis 7, RQ 1.16.
- **Video / AI**: ffmpeg, Faster-Whisper 1.0.3, whisper.cpp.
- **Tests**: Vitest 4, jsdom, Playwright 1.57; pytest for the backend.

## Quick start

Prerequisites: Docker Desktop or Docker Engine with Compose, plus at least one `.env` file.

```bash
cp .env.example .env
# Fill POSTGRES_PASSWORD and JWT_SECRET (at least 32 characters).
# Add EXTERNAL_LLM_API_KEY only when using an external LLM.
```

On Windows, open `ops\start.bat` and choose:

- `[1]` Full stack: `postgres + redis + backend + audio-prep + worker + interview-worker + frontend` (use this for transcription, indexing and interview plan background jobs)
- `[2]` Web only: `postgres + redis + backend + frontend`, without workers (background jobs queue up but are not consumed)
- `[7]` Stop everything, keeping data volumes

From a WSL, macOS or Linux shell:

```bash
./ops/start.sh            # full stack, including the AI worker
./ops/start.sh web        # web only, no worker
./ops/start.sh stop       # stop everything, keep data volumes
./ops/start.sh status     # container status and probes
```

Or use Compose directly:

```bash
docker compose --env-file .env -f infra/docker-compose.yml up -d
```

Then open `http://localhost` or `http://localhost:12302`. For troubleshooting and the development loop, see [docs/guides/run.md](docs/guides/run.md).

## Ports

Ports follow `<service prefix><two-digit project number>`; P2 uses the `02` suffix.

| Port | Purpose |
|---|---|
| `80` / `12302` | P2 Media web UI; Nginx static site and `/api` proxy |
| `127.0.0.1:12402` | Backend API loopback; external traffic goes through `http://localhost/api` |
| `127.0.0.1:12502` | PostgreSQL; loopback only |
| `127.0.0.1:12602` | Redis; loopback only |
| `127.0.0.1:12702` | Read-only pipeline monitor (standalone process, not in compose) |
| `127.0.0.1:12703` | P2 Transcribe console |
| `12322` | Vite dev server; `/api` proxied to `12302` |
| `12305` / `12705` | P2 Lite frontend / API |
| `12306` / `12706` | P2 Lite Demo frontend / API |

The `worker` publishes no host port. The backend listens on `8000` inside the container and is mapped only to loopback `12402` on the host.

## Repository layout

```text
SiteYeb/
  frontend/             React app, pages, plugins, state, contract tests and e2e
  backend/              FastAPI app, agent, retrieval, migrations and pytest
  configs/              prompts and retrieval / vector / LLM / database / tool governance settings
  infra/                main Compose, Lite / Demo, Nginx, HTTPS / GPU / cloud deployment
  ops/                  start, stop, diagnostics, logs and backup scripts
  artifacts/            demos, monitors and design assets
  data/                 video library, models, logs and caches (not tracked by default)
  docs/                 documentation center (see docs/README.md)
    guides/             setup, testing, migrations, logging, tuning and versioning
    architecture/       architecture, model backoff, retrieval, memory, tool governance
    operations/         deployment, Docker, cloud, tracing and security
    interview/          interview plans, question bank, schedules and materials
    quality/            performance, bugfixes, test records and delivery audit
    releases/           release and milestone records
    archive/            historical reports and superseded proposals
    assets/             README architecture and brand mark
    demo/assets/        README screenshots and demo recordings
```

## Tests and build

```bash
cd frontend
npm test
npm run build
npm run test:e2e

cd ../backend
python -m compileall app
pytest
```

Current baseline (2026-12-17, v7.7.3): frontend **62 files / 479 test cases pass** and `npm run build` passes; the latest complete backend baseline is **228 passed / 2 skipped** on an RX 7800 XT (isolated test DB + Redis DB 1, before later regression additions), with 48 targeted tests passing for v7.7.3. The full backend suite includes live-probe / external-dependency cases and did not finish in this round, so it is not claimed as a full pass. See [Testing workflow](docs/guides/testing-workflow.md). The 189.8 MiB Lite peak with four concurrent agents is a historical measurement from 2026-11-20.

## Operations and troubleshooting

- **Configuration asset registry**: Settings → Configuration Assets, or `/asset-registry.html`. Seven text assets support editing, commit, branch, tag, diff, merge, rollback, release and audit. Secrets still come only from `.env`.
- **MCP**: `POST /api/mcp`, JSON-RPC 2.0, using the same login session as the site. The Lite profile filters the tool list to its capability boundary.
- **Read-only diagnostics**: `bash ops/scripts/diagnose.sh` reports container state, probes, PostgreSQL lock waits, worker registration, Nginx errors and recent logs.
- **Per-request logs**: `bash ops/scripts/logq.sh req <request_id>`; aggregate errors with `logq.sh errors --since 1h`.

## Documentation

- [Documentation center](docs/README.md)
- [Project structure and layout rules](docs/architecture/project-structure.md)
- [Delivery-grade structure audit (2026-12-17)](docs/quality/2026-12-17-delivery-structure-audit.md)
- [Contributing](CONTRIBUTING.md) · [Security policy](SECURITY.md)
- [Runbook](docs/guides/run.md)
- [Docker and container layout](docs/operations/docker.md)
- [Deployment](docs/operations/deploy.md)
- [Testing workflow](docs/guides/testing-workflow.md)
- [Configuration and tuning playbook](docs/guides/config-tuning-playbook.md)
- [Background tasks and queues](docs/guides/background-tasks.md)
- [MCP and note AI](docs/guides/mcp.md)
- [Performance notes](docs/quality/PERFORMANCE.md)
- [Bugfix log](docs/quality/BUGFIXES.md)
- [Changelog](CHANGELOG.md)

## Scope

P2 is currently an internal tool for individuals, families and small teams on a trusted LAN, not a turnkey public SaaS. Before exposing it to the internet, add HTTPS, access control, account and permission policy, backups, video-folder isolation, and quotas, logging and audit for AI calls.

> Historical note: the root `README_cn.md` is an older Chinese copy from 2026-11-20, retained for compatibility with old links. This `README_EN.md` is the English entry point; the Chinese `README.md` is the source of truth.

## License

[MIT](LICENSE)
