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

## 6. Single-VM Free Cloud Deployment (Oracle Cloud Always Free ARM64)

Run the entire stack (`postgres` with `pgvector`, `redis`, multi-arch `clamav` via [backend/Dockerfile.clamav](../backend/Dockerfile.clamav), `ollama` pulling `bge-m3` + `qwen3.5:4b`, `backend`, `worker`, `frontend`, and automatic HTTPS via `caddy`) on an **Oracle Cloud Always Free `VM.Standard.A1.Flex`** (`2 OCPUs`, `12 GB RAM`, `100+ GB` Block Volume, Ubuntu 24.04 ARM64).

1. **Oracle Cloud Console setup**:
   - Launch an Ubuntu 24.04 `aarch64` (`VM.Standard.A1.Flex`) instance with **2 OCPUs**, **12 GB RAM**, and at least **50–100 GB** boot volume (200 GB max Always Free).
   - Open inbound TCP ports **`80`** and **`443`** in your VCN Security List (`0.0.0.0/0`) and inside Ubuntu (`sudo ufw allow 80,443/tcp` or `iptables` if enabled by OCI image).
2. **SSH into the VM and install Docker Engine + Compose**:

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
newgrp docker
```

3. **Clone and configure environment variables** (never reuse example secrets in production):

```bash
git clone https://github.com/Mahesh-011-vk/DATA-EXTRACTOR.git
cd DATA-EXTRACTOR
```

Create `.env` in the repository root (replace `<PUBLIC_DOMAIN>` with your domain or `<VM_PUBLIC_IP>.sslip.io` for automatic free Let's Encrypt HTTPS):

```bash
cat > .env <<EOF
APP_ENV=production
POSTGRES_USER=extractor
POSTGRES_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
POSTGRES_DB=data_extractor
SECRET_KEY=$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')
SESSION_COOKIE_SECURE=true
TRUST_PROXY_HEADERS=true
PUBLIC_DOMAIN=<PUBLIC_DOMAIN>
CORS_ORIGINS=https://<PUBLIC_DOMAIN>
OLLAMA_BASE_URL=http://ollama:11434
MALWARE_SCAN_POLICY=quarantine_if_unavailable
BOOTSTRAP_ORG_NAME=Enterprise Org
BOOTSTRAP_ORG_SLUG=enterprise
BOOTSTRAP_ADMIN_EMAIL=you@example.com
EOF
```

Optionally add your initial 12+ character `BOOTSTRAP_ADMIN_PASSWORD` temporarily (or create it interactively after startup with `docker compose exec -it backend python -m app.cli bootstrap-admin --email you@example.com`), then start everything with:

```bash
docker compose --profile full up -d --build
```

4. **Verify health once `clamav` signatures (~1–2 min) and `ollama-init` model pulls (`bge-m3` + `qwen3.5:4b`, ~4.5 GB) complete**:

```bash
docker compose ps
curl -s https://<PUBLIC_DOMAIN>/api/v1/health/ready
```

Once `https://<PUBLIC_DOMAIN>` loads cleanly, you can either use `https://<PUBLIC_DOMAIN>` directly or point Vercel `vercel.json` `/api/(.*)` rewrites to `https://<PUBLIC_DOMAIN>/api/$1`.
