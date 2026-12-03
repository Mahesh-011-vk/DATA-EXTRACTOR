# Deployment & Local Operations Guide (MacBook Air M3 + Production)

## 1. Deployment Modes

- **Local macOS Development (No Docker Required)**: Run native Homebrew PostgreSQL 16 + `pgvector`, Redis, ClamAV, and Tesseract OCR directly by following [docs/LOCAL_MACOS_SETUP.md](file:///Users/maheshs/Downloads/data-extractor-ai/docs/LOCAL_MACOS_SETUP.md).
- **Containerized Deployment (Optional Portable Stack)**: Use Docker Compose ([docker-compose.yml](file:///Users/maheshs/Downloads/data-extractor-ai/docker-compose.yml)) for portable multi-container staging/production deployments (`postgres`, `redis`, `clamav`, `backend`, `worker`, `frontend`).

## 2. Reproducible Local Python 3.12 + Frontend Setup

### Backend (Python 3.12 + Locked Dependencies)

```bash
cd backend
uv venv --python 3.12 .venv
uv pip sync --python .venv/bin/python requirements-dev.lock
cp .env.example .env
```

### Frontend (Node 22 LTS / Pinned Dependencies)

Standardized via [/.nvmrc](file:///Users/maheshs/Downloads/data-extractor-ai/.nvmrc) and [frontend/.node-version](file:///Users/maheshs/Downloads/data-extractor-ai/frontend/.node-version) (`22`, matching `node:22-alpine` in Docker and CI). Note that non-LTS Node 25 emits `EBADENGINE` warnings for `vitest@5.1.2` / `jsdom@31.0.1`.

```bash
cd frontend
npm ci
```

## 3. Running with Docker Compose (Optional Portable Deployment)

```bash
cp .env.example .env
cp backend/.env.example backend/.env

# Core stack (PostgreSQL 16 + pgvector, Redis, Backend, Worker, Frontend)
docker compose up -d --build postgres redis backend worker frontend

# With ClamAV malware scanning enabled (recommended for security testing & staging/prod)
docker compose --profile security up -d --build
```

Bootstrap your initial organization and `system_admin` user. **Never use an example password in production**, and **do not expect host `export` variables to inherit automatically into `docker compose exec`**:

```bash
# Option A (Recommended — interactive getpass prompt inside container):
docker compose exec -it backend python -m app.cli bootstrap-admin \
  --org-name "Acme Enterprise" \
  --org-slug "acme" \
  --dept-code "ADMIN" \
  --dept-name "Administration" \
  --email "admin@acme.local"

# Option B (Automation via stdin — never exposes password in argv or container environment):
read -rs BOOTSTRAP_ADMIN_PASSWORD
printf '%s\n' "$BOOTSTRAP_ADMIN_PASSWORD" | docker compose exec -T backend python -m app.cli bootstrap-admin \
  --org-name "Acme Enterprise" \
  --org-slug "acme" \
  --dept-code "ADMIN" \
  --dept-name "Administration" \
  --email "admin@acme.local" \
  --password-stdin
unset BOOTSTRAP_ADMIN_PASSWORD
```

Verify health:

```bash
curl -s http://127.0.0.1:8000/api/v1/health/ready
```

Open `http://127.0.0.1:8080` (Docker Nginx) or run Vite dev server (`cd frontend && npm run dev` -> `http://localhost:5173`).

## 4. Production Hardening Checklist

1. Set `APP_ENV=production` and generate a cryptographic `SECRET_KEY` (`python3 -c "import secrets; print(secrets.token_urlsafe(48))"`).
2. Set `SESSION_COOKIE_SECURE=true` behind HTTPS/TLS termination.
3. Keep `ALLOW_ANONYMOUS_LEGACY_EXTRACT=false` and `MALWARE_SCAN_POLICY=quarantine_if_unavailable` (with ClamAV running in `--profile security`).
4. Keep `ALLOW_EXTERNAL_AI=false` unless corporate legal/security approval and external provider DPAs are configured.
5. Configure PostgreSQL TLS (`?sslmode=require`), managed S3/KMS encryption at rest (`STORAGE_BACKEND=s3`), and automated encrypted database + storage backups.

## 5. Backup & Recovery

```bash
# PostgreSQL logical backup
docker compose exec -T postgres pg_dump -U extractor -Fc data_extractor > backup_$(date +%Y%m%d).dump

# Restore to a fresh database
docker compose exec -T postgres pg_restore -U extractor -d data_extractor --clean --if-exists < backup_YYYYMMDD.dump
```
