# Native macOS Local Development Guide (Apple Silicon M3)

This guide runs the DATA-EXTRACTOR enterprise platform directly on macOS using native Homebrew services (no Docker required). Docker Compose remains available in [docker-compose.yml](file:///Users/maheshs/Downloads/data-extractor-ai/docker-compose.yml) as an optional deployment environment.

---

## 1. Service Bindings & Security Baseline

All local services must bind strictly to loopback (`127.0.0.1` / `::1` / `localhost`):

| Service | Loopback Endpoint | Health Verification Command |
|---|---|---|
| PostgreSQL 16 + pgvector 0.8.7 | `127.0.0.1:5432` | `pg_isready -h 127.0.0.1 -p 5432` |
| Redis | `127.0.0.1:6379` | `redis-cli -h 127.0.0.1 -p 6379 ping` |
| ClamAV (`clamd` 1.5.5) | `127.0.0.1:3310` | `clamdscan --config-file=/opt/homebrew/etc/clamav/clamd.conf --ping 3:1` |
| Tesseract OCR 5.5.5 | `PATH` (`/opt/homebrew/bin/tesseract`) | `tesseract --version && tesseract --list-langs` |

---

## 2. Homebrew Infrastructure Services

### PostgreSQL 16 & pgvector 0.8.7

Verify PostgreSQL is running on loopback and configured with `scram-sha-256`:

```bash
brew services start postgresql@16
psql -h 127.0.0.1 -p 5432 -d postgres -c "SHOW listen_addresses;" -c "SHOW password_encryption;"
```

Create the dedicated non-superuser application role and `data_extractor` database, then enable `vector` **inside `data_extractor`** (leave the default `postgres` database untouched):

```sql
CREATE ROLE data_extractor_app WITH LOGIN PASSWORD '<STRONG_LOCAL_DB_PASSWORD>' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
CREATE DATABASE data_extractor OWNER data_extractor_app ENCODING 'UTF8';
\connect data_extractor
CREATE EXTENSION IF NOT EXISTS vector;
```

Or if the role already exists and needs its password set/updated interactively in `psql`:

```sql
\password data_extractor_app
```

Verify extension availability and role privileges specifically in `data_extractor`:

```bash
psql -h 127.0.0.1 -p 5432 -U data_extractor_app -d data_extractor \
  -c "SELECT extname, extversion FROM pg_extension WHERE extname = 'vector';"
```

> **Authentication Hardening (`pg_hba.conf`)**: Homebrew PostgreSQL defaults to `trust` in `/opt/homebrew/var/postgresql@16/pg_hba.conf`. After setting the `data_extractor_app` password and saving `DATABASE_URL` in `backend/.env`, switch `local`, `127.0.0.1`, and `::1` methods in `pg_hba.conf` from `trust` to `scram-sha-256` and reload PostgreSQL (`pg_ctl -D /opt/homebrew/var/postgresql@16 reload`).

### Redis

```bash
brew services start redis
redis-cli -h 127.0.0.1 -p 6379 ping
redis-cli -h 127.0.0.1 -p 6379 CONFIG GET bind
```

Application setting: `REDIS_URL=redis://127.0.0.1:6379/0`.

### ClamAV (`clamd` & `freshclam`)

Ensure `/opt/homebrew/etc/clamav/clamd.conf` binds strictly to loopback (`TCPAddr 127.0.0.1`, `TCPSocket 3310`), keeps `EnableShutdownCommand no` / `EnableReloadCommand no`, and uses a writable `TemporaryDirectory /opt/homebrew/var/tmp/clamav`.

Start `clamd` cleanly without creating duplicate daemons:

- Because Homebrew's `clamav` formula sets `require_root true`, user-space `brew services list` reports `clamav none`.
- Run `clamd` directly in user space as the owner of `/opt/homebrew/var/lib/clamav`:

```bash
/opt/homebrew/opt/clamav/sbin/clamd --config-file=/opt/homebrew/etc/clamav/clamd.conf
```

*(Alternatively, if an administrator explicitly wants launchd root management: `sudo brew services start clamav`.)*

Verify daemon health with explicit attempt/interval syntax:

```bash
clamdscan --config-file=/opt/homebrew/etc/clamav/clamd.conf --ping 3:1
```

#### Signature Updates (`freshclam`) & `ERROR: NULL X509 store`

Update malware databases safely via:

```bash
freshclam --config-file=/opt/homebrew/etc/clamav/freshclam.conf
```

> **Note on `ERROR: NULL X509 store`**: Homebrew's `freshclam` links both Homebrew `openssl@4` (`libssl.4.dylib`) and macOS system `/usr/lib/libcurl.4.dylib` (which uses Apple SecureTransport and loads root certificates from `/etc/ssl/cert.pem` + the macOS System Root Keychain). Because SecureTransport does not expose an OpenSSL `X509_STORE` pointer to `libfreshclam`'s TLS callback, `libfreshclam` logs `ERROR: NULL X509 store`, while Apple `libcurl` **still performs full TLS verification (`SSL certificate verify ok.`)** and `.sign` CVD digital signature checks succeed. **Never disable TLS certificate verification** to suppress that message.

For periodic automatic updates without `sudo`, either run `freshclam -d --checks=12 --config-file=/opt/homebrew/etc/clamav/freshclam.conf` in a user-owned LaunchAgent or execute manual updates before security testing.

### Tesseract OCR

Verify executable discovery, version, and trained language packs:

```bash
which tesseract
tesseract --version
tesseract --list-langs
```

---

## 3. Python 3.12 & Environment Configuration

Create or sync the project virtual environment (`backend/.venv`):

```bash
cd backend
uv venv --python 3.12 .venv
uv pip sync --python .venv/bin/python requirements-dev.lock
```

Configure `backend/.env` without overwriting existing entries (copy `backend/.env.macos.example` only if `backend/.env` does not exist yet):

```bash
cp -n backend/.env.macos.example backend/.env
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
chmod 600 backend/.env
mkdir -p backend/data/private_storage backend/data/uploads
chmod 700 backend/data/private_storage backend/data/uploads
```

If your `data_extractor_app` password contains URL-reserved characters (`@`, `:`, `/`, `#`, `%`, etc.), URL-encode the password before saving `DATABASE_URL` (run interactively so secrets stay out of shell history and files):

```bash
python3 -c "import getpass, urllib.parse; print(urllib.parse.quote(getpass.getpass('DB password: '), safe=''))"
```

Expected variables read by [backend/app/core/config.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/core/config.py):
- `APP_ENV`, `APP_NAME`, `SECRET_KEY`, `SESSION_TTL_MINUTES`, `SESSION_COOKIE_SECURE`, `SESSION_COOKIE_SAMESITE`, `CORS_ORIGINS`, `ALLOW_ANONYMOUS_LEGACY_EXTRACT`
- `DATABASE_URL=postgresql+psycopg://data_extractor_app:<URL_ENCODED_PASSWORD>@127.0.0.1:5432/data_extractor`
- `REDIS_URL=redis://127.0.0.1:6379/0`
- `STORAGE_BACKEND=local`, `LOCAL_STORAGE_ROOT=data/private_storage`, `UPLOAD_DIR=data/uploads`
- `MALWARE_SCAN_POLICY=quarantine_if_unavailable`, `CLAMAV_HOST=127.0.0.1`, `CLAMAV_PORT=3310`, `CLAMAV_TIMEOUT_SECONDS=10`
- `AI_PROVIDER=ollama`, `OLLAMA_BASE_URL=http://127.0.0.1:11434`, `OLLAMA_EMBEDDING_MODEL=bge-m3`, `OLLAMA_CHAT_MODEL=qwen3.5:4b`, `ALLOW_EXTERNAL_AI=false`

---

## 4. Database Migrations & Admin Bootstrap

Always execute Alembic through the project virtual environment (never a global `alembic` binary):

```bash
cd backend
./.venv/bin/python -m alembic upgrade head
./.venv/bin/python -m alembic current
```

Bootstrap your initial organization, department, and `system_admin` account:

```bash
./.venv/bin/python -m app.cli bootstrap-admin \
  --org-name "Enterprise Org" \
  --org-slug "enterprise" \
  --dept-code "ADMIN" \
  --dept-name "Administration" \
  --email "admin@enterprise.local"
```

---

## 5. Application Startup Commands

Ensure PostgreSQL 16, Redis, and `clamd` are running, then launch Celery, FastAPI, and React in separate terminals:

```bash
# Terminal 1 — Celery Worker (exposes app.workers.health_ping and app.workers.db_health_ping)
cd backend
./.venv/bin/celery -A app.workers.celery_app worker --loglevel=info --concurrency=2

# Terminal 2 — FastAPI Backend (loopback only)
cd backend
./.venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# Terminal 3 — Frontend (Vite, loopback only)
# frontend/package.json declares Node ^22.12.0 || ^24.0.0 || >=26.0.0 (non-LTS Node emits EBADENGINE warnings)
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

Verify readiness:

```bash
curl -s http://127.0.0.1:8000/api/v1/health/live
curl -s http://127.0.0.1:8000/api/v1/health/ready
```

Open the UI at `http://localhost:5173`.

---

## 6. Shutdown & Restart Commands

Stop the foreground processes with `Ctrl+C` (or `SIGTERM`) in each terminal:
- **Vite Frontend**: `Ctrl+C` in the frontend terminal.
- **FastAPI Backend (`uvicorn`)**: `Ctrl+C` in the backend terminal.
- **Celery Worker**: `Ctrl+C` in the worker terminal (graceful warm shutdown finishes active tasks).
- **ClamAV (`clamd`)**: `Ctrl+C` if run in foreground, or `pkill -TERM -f "/opt/homebrew/opt/clamav/sbin/clamd"` (note `EnableShutdownCommand no` disables remote TCP `SHUTDOWN`).
- **Redis**: `brew services stop redis` / `brew services restart redis`
- **PostgreSQL 16**: `brew services stop postgresql@16` / `brew services restart postgresql@16`

---

## 7. Integration Tests & Frontend Verification

Run the complete backend and live infrastructure test suites (always non-destructive against `data_extractor`):

```bash
cd backend
TEST_DATABASE_URL="postgresql+psycopg://data_extractor_app:<URL_ENCODED_PASSWORD>@127.0.0.1:5432/data_extractor" \
TEST_REDIS_URL="redis://127.0.0.1:6379/0" \
TEST_CLAMAV_HOST="127.0.0.1" \
TEST_CLAMAV_PORT="3310" \
  ./.venv/bin/python -m pytest -v -rs
```

Run frontend TypeScript compilation, unit tests, and production build:

```bash
cd frontend
./node_modules/.bin/tsc --noEmit && npm test && npm run build
```

---

## 8. Troubleshooting

- **`clamdscan` connection refused on `127.0.0.1:3310`**: Start `/opt/homebrew/opt/clamav/sbin/clamd --config-file=/opt/homebrew/etc/clamav/clamd.conf` (and verify `clamd.conf` uses `TCPAddr 127.0.0.1`).
- **`freshclam` logs `ERROR: NULL X509 store`**: Expected harmless diagnostic from macOS system `libcurl` SecureTransport vs Homebrew `openssl@4`; confirm `* SSL certificate verify ok.` appears and keep TLS verification enabled.
- **`psycopg` password auth failure after enabling `scram-sha-256`**: Run `\password data_extractor_app` in `psql` and URL-encode any reserved characters in `backend/.env`.
- **`EBADENGINE` warnings during `npm` commands**: Install/select Node `22` LTS matching [/.nvmrc](file:///Users/maheshs/Downloads/data-extractor-ai/.nvmrc) and [frontend/.node-version](file:///Users/maheshs/Downloads/data-extractor-ai/frontend/.node-version).
