# 📝 Smile Snap - AI Diary Generator

Smile Snap is a full-stack AI diary application that transforms user-uploaded screenshots into personal, witty diary entries enriched with optional geolocation and weather context.

[![Watch the Demo](https://img.youtube.com/vi/j5G1zcZqYFk/0.jpg)](https://www.youtube.com/watch?v=j5G1zcZqYFk)

## ✨ Features

* **Screenshot-Based Diary**: Users upload validated images (PNG, JPEG, WebP, GIF; server-side size limit + Pillow verification) to AWS S3 and view them via short-lived presigned URLs.
* **AI-Powered Diary Generation**: Uses Google Gemini (`google-genai`) to analyze screenshots alongside optional IP geolocation (IPinfo) and weather (OpenWeatherMap) context.
* **Async Generation via SQS**: `POST /generate` captures request-time context, queues a job, and returns `202`. The same Lambda consumes the queue (concurrency capped at 2), retries failures with 15 s/30 s backoff, marks the job `failed` after 3 attempts, and hands the message to a 14-day dead-letter queue. Writes are idempotent (job ID = entry primary key), so SQS redelivery never creates duplicate entries. The frontend polls `GET /screenshots/jobs/{jobId}`.
* **Redis Caching & Distributed Rate Limiting**: Cache-aside for IP geolocation (24h TTL) and weather lookups (20m TTL), plus atomic fixed-window rate limiting (`INCR` + `EXPIRE ... NX`) on signup, login (`/token`), uploads, and AI diary generation—configured to fail open if Redis is unconfigured or unreachable.
* **Secure Authentication & RBAC**: Firebase Authentication ID tokens (JWT) protecting FastAPI routes with `user` and `admin` roles.
* **User & Admin Dashboards**: React + TypeScript SPA where users upload photos, generate/edit/delete diary entries, or delete their account, and admins inspect users in read-only mode or delete accounts.
* **Automated CI/CD**: GitHub Actions runs frontend typecheck/Vitest/Vite build and backend Ruff/pytest checks on every push and PR, and deploys Python 3.14 Lambda packages via AWS IAM OIDC on `main`.

## 🚀 Tech Stack

* **Frontend**: React 19, TypeScript, Vite, React Router, Bootstrap 5, Vitest (deployed on Vercel)
* **Backend**: Python 3.14, FastAPI, Mangum (deployed on AWS Lambda)
* **Database**: PostgreSQL on Neon (SQLAlchemy 2.0 async + `asyncpg` + Alembic)
* **Cache & Rate Limiting**: Redis via `redis.asyncio` (Upstash serverless Redis)
* **File Storage**: AWS S3 (`boto3` via IAM role)
* **Authentication**: Firebase Authentication (`firebase-admin` + Identity Toolkit REST API)
* **AI**: Google Gemini API (`google-genai`)
* **Messaging**: AWS SQS + dead-letter queue (Lambda event source mapping)
* **CI/CD**: GitHub Actions + AWS IAM OIDC
* **Infrastructure as Code**: Terraform (AWS resources, S3 remote state)

## 🌐 Live Link

* **Live Frontend**: <https://smile-snap.vercel.app/>

---

## 🔧 Local Setup Instructions

This repository is organized into `server/` (FastAPI backend) and `frontend/` (React + TypeScript SPA).

### 1. Backend Setup (`server/`)

**Prerequisites:**
* Python 3.14 (matching the AWS Lambda runtime)
* A PostgreSQL database (e.g., Neon)
* An AWS S3 bucket and local AWS CLI credentials (`~/.aws/credentials` via `aws configure`; on Lambda, IAM execution roles are used automatically)
* Firebase project (Web API key + service account JSON) and Google Gemini API key
* *(Optional)* IPinfo token, OpenWeatherMap API key, and Redis URL (e.g., Upstash `rediss://...` or local Docker `redis://localhost:6379`)

**Steps:**
1. **Create and activate a virtual environment**:
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   ```
2. **Install dependencies**:
   ```bash
   pip install -r server/requirements.txt -r server/requirements-dev.txt
   ```
3. **Configure environment variables**:
   * Copy `server/.env.example` to `server/.env` and fill in your values. **Never commit `server/.env` or service account keys.**
   * See `server/.env.example` for `DATABASE_URL`, `S3_BUCKET_NAME`, `FIREBASE_WEB_API_KEY`, `GCP_SERVICE_ACCOUNT_JSON`, `GEMINI_API_KEY`, and optional `IPINFO_API_TOKEN`, `WEATHER_API_KEY`, `REDIS_URL`, `GENERATE_RATE_LIMIT`, `GENERATE_RATE_WINDOW_SECONDS`, `SIGNUP_RATE_LIMIT`, `LOGIN_RATE_LIMIT`, `LOGIN_RATE_WINDOW_SECONDS`, `UPLOAD_RATE_LIMIT`, `CORS_ORIGINS`, and `GEMINI_MODEL`.
4. **Run database migrations**:
   ```bash
   cd server && alembic upgrade head
   ```
5. **Run the API server**:
   ```bash
   cd server && uvicorn main:app --reload
   ```
   The API will be available at `http://127.0.0.1:8000` (interactive docs at `/docs`).
6. **Run backend checks**:
   ```bash
   cd server && ruff check . && pytest
   ```

### 2. Frontend Setup (`frontend/`)

**Prerequisites:**
* Node.js 24+ and npm

**Steps:**
1. **Install dependencies**:
   ```bash
   cd frontend && npm ci
   ```
2. **Configure environment variables**:
   * Copy `frontend/.env.example` to `frontend/.env.local` and set `VITE_API_BASE_URL` (defaults to `http://localhost:8000` if omitted).
3. **Start the dev server**:
   ```bash
   cd frontend && npm run dev
   ```
   Open `http://localhost:5173`.
4. **Run frontend checks**:
   ```bash
   cd frontend && npm run typecheck && npm test && npm run build
   ```

---

## ⚙️ CI/CD Pipeline

Defined in [`.github/workflows/ci-cd.yml`](.github/workflows/ci-cd.yml):
* **Frontend CI**: Runs `npm ci`, `npm run typecheck`, `npm test`, and `npm run build` on pushes and PRs targeting `main`.
* **Backend CI**: Installs `server/requirements.txt` + `server/requirements-dev.txt` on Python 3.14 and runs `ruff check .` and `pytest` (mocked unit tests plus integration tests against a Testcontainers Postgres).
* **Terraform CI**: Runs `terraform fmt -check` and `terraform validate` on `infra/` without AWS credentials.
* **Deploy Backend to AWS Lambda**: On pushes to `main` after both CI jobs pass, builds a Python 3.14 `x86_64` deployment package, authenticates to AWS via GitHub OIDC (`AWS_ROLE_ARN`), and updates the Lambda function (`LAMBDA_FUNCTION_NAME` in `AWS_REGION`).

---

## 🏗️ Infrastructure as Code (`infra/`)

The AWS resources were first created in the console and then **imported into Terraform** without changes (`terraform plan` → *No changes*):

* **Lambda**: function, public Function URL + its two invoke permissions, CloudWatch log group
* **IAM**: least-privilege Lambda execution role (logs + object CRUD on the app bucket), GitHub OIDC provider + deploy-only role (scoped to `main` of this repo)
* **S3**: app bucket with public access blocked and bucket-owner-enforced ownership

**Ownership split:** Terraform owns *configuration*. CI owns Lambda *code* (`ignore_changes` on the S3 code location). Lambda **environment variables hold secrets and are set outside Terraform**, so they never appear in `.tf` files or plan output.

**State** lives in a private, versioned, encrypted S3 bucket with S3-native locking (`use_lockfile`). The bucket was bootstrapped once by CLI, because Terraform can't manage the bucket that holds its own state. The state contains imported env values, so only admins can read it, and **`plan`/`apply` run locally, never in this public repo's CI**.

```bash
aws sso login --profile smile-snap-admin
cd infra
AWS_PROFILE=smile-snap-admin terraform init
AWS_PROFILE=smile-snap-admin terraform plan   # review before any apply
```

---

## 📊 Measured Performance

Measured on live AWS Lambda (`us-east-1`, Python 3.14 `x86_64`) via CloudWatch Logs Insights, GitHub Actions build logs, and sequential `curl` benchmarks against the deployed Function URL. The diary-generation rows were measured on 2026-11-27, **before** generation moved to SQS (synchronous handler):

| Metric | Scope / Sample | Result |
|---|---|---|
| **Diary generation (server handler)** | `POST /screenshots/{photoId}/generate`, warm Lambda (`n = 102`) | **1.01 s p50 / 1.44 s p95** (`0.78 s` min – `2.04 s` max; target `< 3 s` warm) |
| **S3 fetch + Gemini inference step** | Subset of handler above (`n = 102`) | **0.93 s p50 / 1.35 s p95** (~92% of handler p50) |
| **Diary generation (client end-to-end)** | Sequential `curl` incl. TLS, RTT, JWT auth, rate limit (`n = 75`) | **1.42 s p50 / 1.66 s p95** (`1.18 s` min – `1.92 s` max; `75/75` HTTP `200`) |
| **OpenWeather Redis cache-aside** | Upstash `rediss://`, 20m TTL (`n = 20` hits, `n = 6` misses) | **106.1 ms (miss) → 25.6 ms (hit) p50** (~76% miss-vs-hit reduction, 0 external weather calls on hits) |
| **Lambda unzipped package size** | GitHub Actions `x86_64` build (`3636f72` → `df71d97`) | **178 MB → 145 MB (-18.7%)** (under AWS Lambda's 250 MB limit) |
| **Backend quality checks** | `pytest` + `ruff` in CI | **78 tests** (43 unit + 35 integration against Testcontainers Postgres), `0` lint errors |

**Measurement notes:**
* Server handler timing (`Diary generate request completed`) measures Neon Postgres photo lookup, enrichment, S3 + Gemini generation, and Postgres entry insert; Firebase JWT verification and Redis rate limiting run before the handler timer and are captured in the client end-to-end measurement.
* Upstash Redis hits take ~26–29 ms because each call opens a fresh TLS connection (`rediss://`) rather than reusing a pooled client (tracked in Future Improvements). Cache-aside misses include both `GET` and `SET` Redis round-trips plus the upstream HTTP call.
* `ipinfo`'s Python SDK maintains a per-container in-memory `TTLCache` (L1), while Redis provides shared L2 caching across Lambda containers.

**Async generation, verified live (2026-12-14):**
* **Queued path:** `202` after enrichment + job insert + `SendMessage`; the worker runs as a separate SQS-triggered invocation of the same function.
* **Retries:** a forced failure (missing S3 object) ran attempts at `+0 s`, `+15 s`, `+45 s`, then marked the job `failed` (the UI showed the error within ~45 s). This reproduced on 3 jobs, and each message reached the dead-letter queue after the 360 s visibility timeout.
* **Duplicate delivery:** re-sending a completed job's message logged `Skipping … (status=ready)`, with no second Gemini call and no second entry.
* Warm enqueue and time-to-ready p50/p95 will be added once there are ≥ 20 samples.

---

## 📡 Key API Endpoints

Protected endpoints require `Authorization: Bearer <token>` obtained from `POST /token`.

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/token` | Sign in with email/password (`form-data`) and return a Firebase ID token + user profile (rate-limited per IP) |
| `POST` | `/users/` | Register a new user in Firebase Auth and Postgres (`role: "user"`) |
| `POST` | `/screenshots/upload` | Upload a screenshot image (`multipart/form-data`) to S3 |
| `POST` | `/screenshots/{photoId}/generate` | Queue AI diary generation for a photo; returns `202 {jobId, status}` (rate-limited via Redis when configured) |
| `GET` | `/screenshots/jobs/{jobId}` | Generation job status (`pending` / `ready` / `failed`) and the entry once ready (owner or admin) |
| `GET` | `/users/{userId}/entries` | List diary entries for a user (owner or admin) |
| `PUT` | `/users/{userId}/entries/{entryId}` | Edit diary entry content (switches `mode` to `"manual"`) |
| `DELETE` | `/users/{userId}/entries/{entryId}` | Delete a diary entry (owner or admin) |
| `GET` | `/admin/users` | List all non-admin users (admin only) |

---

## 🗺️ Future Improvements

* Route-level authorization tests with FastAPI `TestClient` + `dependency_overrides` (cross-user `403` cases)
* `/health` endpoint and pagination on list endpoints
* Shared S3 images between photos and diary entries: decide cascade, block, or retain behavior on photo deletion
* Reuse a pooled Redis client instead of a per-call connection (current tradeoff: simplicity on ephemeral AWS Lambda)
* Consolidate overlapping `GET /users/` and `GET /admin/users` endpoints
