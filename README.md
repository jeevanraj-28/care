# CARE V2 — Open Healthcare Network EMR Platform

> **CARE** (Comprehensive AI-assisted Real-time EMR) is a Digital Public Good enabling TeleICU & decentralised administration of healthcare capacity. This repository integrates the backend, frontend, analytics dashboard, AI Scribe, and Metabase analytics into a single deployable stack.

---

## Table of Contents

1. [Architecture Overview](#architecture-overview)
2. [Project Structure](#project-structure)
3. [Prerequisites](#prerequisites)
4. [Getting Started — Full Setup Guide](#getting-started--full-setup-guide)
   - [Step 1: Clone the Repositories](#step-1-clone-the-repositories)
   - [Step 2: Backend Environment Configuration](#step-2-backend-environment-configuration)
   - [Step 3: Frontend Environment Configuration](#step-3-frontend-environment-configuration)
   - [Step 4: Build & Start Backend Services (Docker)](#step-4-build--start-backend-services-docker)
   - [Step 5: Start the Frontend Dev Server](#step-5-start-the-frontend-dev-server)
   - [Step 6: Create Super Admin User](#step-6-create-super-admin-user)
   - [Step 7: Load Fixtures (Seed Data)](#step-7-load-fixtures-seed-data)
   - [Step 8: Load Government Organizations (Karnataka Districts)](#step-8-load-government-organizations-karnataka-districts)
5. [Metabase Analytics Setup](#metabase-analytics-setup)
6. [Analytics Frontend Setup](#analytics-frontend-setup)
7. [Scribe AI — Full Implementation Guide](#scribe-ai--full-implementation-guide)
8. [Known Issues & Troubleshooting](#known-issues--troubleshooting)
9. [Automated Start Script](#automated-start-script)
10. [Useful Commands Reference](#useful-commands-reference)
11. [Port Reference](#port-reference)
12. [Default Credentials](#default-credentials)

---

## Architecture Overview

```
┌──────────────────────────────────────────────────────────────────────────┐
│                          CARE V2 Platform                               │
│                                                                         │
│  ┌─────────────┐  ┌──────────────┐  ┌──────────────┐  ┌─────────────┐ │
│  │  Frontend    │  │  Analytics   │  │  Metabase    │  │  Modal GPU  │ │
│  │  (Vite/React)│  │  Frontend    │  │  (BI Tool)   │  │  (Scribe)   │ │
│  │  Port: 4000  │  │  Port: 10120 │  │  Port: 3000  │  │  Cloud GPU  │ │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘  └──────┬──────┘ │
│         │                  │                  │                 │        │
│         └──────────────────┼──────────────────┼─────────────────┘        │
│                            │                  │                          │
│                    ┌───────▼──────────────────▼───────┐                  │
│                    │      Backend (Django/DRF)         │                  │
│                    │      Port: 9000                   │                  │
│                    │      + Celery Worker/Beat         │                  │
│                    └───────┬──────────┬────────────────┘                  │
│                            │          │                                   │
│              ┌─────────────▼┐   ┌────▼─────┐   ┌──────────┐             │
│              │  PostgreSQL  │   │  Redis   │   │  MinIO   │             │
│              │  Port: 5433  │   │ Port:6380│   │ Port:9100│             │
│              └──────────────┘   └──────────┘   └──────────┘             │
└──────────────────────────────────────────────────────────────────────────┘
```

| Component         | Technology         | Purpose                                        |
| ----------------- | ------------------ | ---------------------------------------------- |
| **Backend**       | Django 5 + DRF     | REST API, business logic, Celery tasks          |
| **Frontend**      | React 19 + Vite 6  | Main EMR UI (TypeScript, TailwindCSS v4)        |
| **Celery**        | Celery + Redis     | Async tasks (Scribe AI, notifications)          |
| **Database**      | PostgreSQL (Alpine)| Primary data store                              |
| **Cache/Broker**  | Redis 8            | Caching + Celery message broker                 |
| **Object Storage**| MinIO              | S3-compatible file storage (patient files, etc) |
| **Metabase**      | Metabase (latest)  | Embedded analytics dashboards                   |
| **Analytics FE**  | React + Vite       | Module-federated analytics dashboard plugin     |
| **Scribe AI**     | Modal (GPU T4)     | Whisper Large V3 (ASR) + Qwen2.5-7B (Chat)     |

---

## Project Structure

```
care_v2/
├── care/                           # Backend (Django)
│   ├── care/                       #   Django apps (users, emr, facility, etc.)
│   ├── config/                     #   Django settings (base, local, deployment)
│   ├── data/                       #   Seed data files
│   │   ├── govt.csv                #     Karnataka government organizations
│   │   └── questionnaire_fixtures.json
│   ├── docker/                     #   Docker configuration
│   │   ├── dev.Dockerfile          #     Development Dockerfile (Python 3.13)
│   │   ├── .local.env              #     ← YOUR local env vars (create from template)
│   │   └── .prebuilt.env           #     Pre-built/production env vars
│   ├── scripts/                    #   Startup & utility scripts
│   │   ├── start-dev.sh            #     Backend entrypoint (installs plugins, runs server)
│   │   ├── celery-dev.sh           #     Celery entrypoint (migrations, worker+beat)
│   │   └── healthcheck.sh          #     Container health check
│   ├── plugs/                      #   Plugin system
│   ├── plug_config.py              #   Plugin registration (scribe, analytics)
│   ├── docker-compose.yaml         #   Main Docker Compose (all services)
│   ├── docker-compose.local.yaml   #   Local dev overrides
│   ├── Makefile                    #   Convenience targets
│   ├── Pipfile / Pipfile.lock      #   Python dependencies
│   └── manage.py                   #   Django management entry point
│
├── care_fe/                        # Frontend (React/Vite)
│   ├── src/                        #   Source code
│   │   ├── components/             #     UI components (inc Scribe/)
│   │   ├── pages/                  #     Page components
│   │   └── types/                  #     TypeScript type definitions
│   ├── care.config.ts              #   Central Care configuration
│   ├── vite.config.mts             #   Vite build configuration
│   ├── .env                        #   Default env vars
│   ├── .env.local                  #   ← YOUR local overrides (create this)
│   ├── .example.env                #   Full env var reference
│   ├── package.json                #   Node dependencies (React 19, TailwindCSS v4)
│   └── tailwind.config.js          #   Tailwind configuration
│
├── care_scribe/                    # Scribe AI Plugin (Django app)
│   ├── care_scribe/
│   │   ├── models/                 #   Django models
│   │   │   ├── scribe.py           #     Scribe session model
│   │   │   ├── scribe_file.py      #     Audio/document file model
│   │   │   └── scribe_quota.py     #     Usage quota model
│   │   ├── serializers/            #   DRF serializers
│   │   ├── tasks/
│   │   │   └── scribe.py           #   Celery task: process_ai_form_fill
│   │   ├── viewsets/               #   DRF viewsets (API endpoints)
│   │   ├── settings.py             #   Plugin settings & validation
│   │   └── urls.py                 #   URL routing
│   └── setup.py                    #   Package installer
│
├── dashboard_plug/                 # Analytics & Metabase plugins
│   ├── analytics_plug/             #   Backend analytics Django app
│   ├── care_analytics_fe/          #   Frontend analytics (module federation)
│   └── metabase/                   #   Metabase source (for reference)
│
├── modal_scribe_server.py          # Modal GPU server (Whisper + Qwen)
├── start_care.sh                   # Automated full-stack startup script
└── README.md                       # ← This file
```

---

## Prerequisites

| Requirement   | Minimum Version | Notes                                     |
| ------------- | --------------- | ----------------------------------------- |
| **Docker**    | 24+             | Docker Engine + Docker Compose v2          |
| **Node.js**   | 22.x            | Required for frontend dev server           |
| **npm**       | 10+             | Comes with Node.js                         |
| **Python**    | 3.11+           | Only needed for Modal deployment           |
| **Git**       | 2.30+           | For cloning repositories                   |
| **RAM**       | 8GB minimum     | Docker services use ~4-5GB total           |
| **Disk**      | 20GB free       | For Docker images, node_modules, models    |

### Optional (for Scribe AI)

| Requirement      | Notes                                              |
| ---------------- | -------------------------------------------------- |
| **Modal Account**| Free tier gives $30/month GPU credits              |
| **Modal CLI**    | `pip install modal` + `modal setup`                |

---

## Getting Started — Full Setup Guide

### Step 1: Clone the Repositories

All five repositories below are **required**. The backend Docker containers mount the analytics and scribe plugins as volumes and the Docker Compose stack includes Metabase as a hard dependency.

```bash
# Create project directory
mkdir care_v2 && cd care_v2

# 1. Backend (Django REST API + Docker Compose stack)
git clone https://github.com/ohcnetwork/care.git

# 2. Frontend (React/Vite EMR UI)
git clone https://github.com/ohcnetwork/care_fe.git

# 3. Scribe AI Plugin (Django plugin — mounted into backend container)
git clone https://github.com/ohcnetwork/care_scribe.git

# 4. Dashboard Plugins — all three repos go inside a dashboard_plug/ directory
mkdir dashboard_plug && cd dashboard_plug

# 4a. Analytics Backend Plugin (Django app — mounted at /analytics_plug in container)
#     WHY: Registered in ADDITIONAL_PLUGS, volume-mounted by docker-compose.yaml,
#          installed via "pip install -e /analytics_plug" at container startup.
#          Without it the backend and celery containers will fail to start.
git clone https://github.com/ohcnetwork/analytics_plug.git

# 4b. Analytics Frontend (Module-federated React app on port 10120)
#     WHY: Provides the embedded analytics dashboard UI inside the Care frontend.
git clone https://github.com/ohcnetwork/care_analytics_fe.git

# 4c. Metabase (BI tool source — needed for reference/customisation)
#     WHY: The ohcnetwork fork contains Care-specific configuration.
#          The Metabase Docker image itself is pulled from Docker Hub,
#          but this repo is kept for documentation and custom SQL queries.
git clone https://github.com/ohcnetwork/metabase.git

cd ..  # back to care_v2/
```

Your directory **must** look like this:
```
care_v2/
├── care/                   ← Backend + Docker Compose
├── care_fe/                ← Frontend
├── care_scribe/            ← Scribe AI plugin
└── dashboard_plug/
    ├── analytics_plug/     ← Backend analytics plugin (REQUIRED)
    ├── care_analytics_fe/  ← Analytics frontend
    └── metabase/           ← Metabase reference/config
```

> **⚠️ Why are analytics_plug and metabase required?**
>
> The `docker-compose.yaml` in `care/` has **hardcoded volume mounts** that expect these directories to exist:
> ```yaml
> # In both backend and celery service definitions:
> volumes:
>   - ../dashboard_plug/analytics_plug:/analytics_plug
>   - ../care_scribe:/care_scribe
> ```
> The startup scripts (`start-dev.sh`, `celery-dev.sh`) then run `pip install -e /analytics_plug` inside the container. If the directory is missing, Docker Compose will fail to create the containers.
>
> Metabase runs as a separate Docker service defined in `docker-compose.yaml` (`metabase` + `metabase-db`). It connects to the Care PostgreSQL database to power embedded analytics dashboards.

---

### Step 2: Backend Environment Configuration

The backend configuration lives in `care/docker/.local.env`. You must create this file.

```bash
cd care/docker
cp .prebuilt.env .local.env
```

Now edit `.local.env` with your values:

```env
# ============================================================================
# DATABASE
# ============================================================================
POSTGRES_USER=postgres
POSTGRES_PASSWORD=YourSecurePassword123
POSTGRES_HOST=db
POSTGRES_DB=care
POSTGRES_PORT=5432

# IMPORTANT: If your password has special characters (+, /, @, etc.),
# you MUST URL-encode them in DATABASE_URL.
# Example: password "a+b/c" → "a%2Bb%2Fc"
# Use Python: python3 -c "import urllib.parse; print(urllib.parse.quote('YourPassword', safe=''))"
DATABASE_URL=postgres://postgres:YourSecurePassword123@db:5432/care

# ============================================================================
# REDIS
# ============================================================================
REDIS_URL=redis://redis:6379
CELERY_BROKER_URL=redis://redis:6379/0

# ============================================================================
# DJANGO
# ============================================================================
DJANGO_DEBUG=true
ATTACH_DEBUGGER=false

# IMPORTANT: Set your server's IP or domain for CORS
DJANGO_ALLOWED_HOSTS=["*"]
CORS_ALLOWED_ORIGINS=["http://<YOUR_SERVER_IP>:4000", "http://localhost:4000"]

# ============================================================================
# OBJECT STORAGE (MinIO - S3 compatible)
# ============================================================================
BUCKET_REGION=ap-south-1
BUCKET_KEY=minioadmin
BUCKET_SECRET=minioadmin
BUCKET_ENDPOINT=http://minio:9000
BUCKET_EXTERNAL_ENDPOINT=http://<YOUR_SERVER_IP>:9100
FILE_UPLOAD_BUCKET=patient-bucket
FACILITY_S3_BUCKET=facility-bucket

# ============================================================================
# PLUGINS
# ============================================================================
# Include both analytics and scribe plugins
ADDITIONAL_PLUGS=[{"name":"analytics","package_name":"analytics"},{"name":"care_scribe","package_name":"care_scribe"}]

# ============================================================================
# METABASE (Analytics Dashboard)
# ============================================================================
METABASE_SITE_URL=http://<YOUR_SERVER_IP>:3000
METABASE_SECRET_KEY=<generate-a-64-char-hex-key>
# Generate key: python3 -c "import secrets; print(secrets.token_hex(32))"

# ============================================================================
# SCRIBE AI (see Scribe section below for full details)
# ============================================================================
SCRIBE_API_PROVIDER=local
SCRIBE_LOCAL_ASR_URL=https://<your-modal-url>/asr
SCRIBE_LOCAL_CHAT_URL=https://<your-modal-url>/chat
```

#### Important Notes on `.local.env`:

> **⚠️ PostgreSQL Password Special Characters**
>
> If your `POSTGRES_PASSWORD` contains `+`, `/`, `@`, or other special characters,
> you **must** URL-encode them in the `DATABASE_URL` value. The startup script
> handles this automatically, but if setting up manually:
> ```bash
> python3 -c "import urllib.parse; print(urllib.parse.quote('YourPass+Word/Here', safe=''))"
> # Output: YourPass%2BWord%2FHere
> ```
> Then use: `DATABASE_URL=postgres://postgres:YourPass%2BWord%2FHere@db:5432/care`

---

### Step 3: Frontend Environment Configuration

Create `care_fe/.env.local` (this file is gitignored and overrides `.env`):

```env
# Point to YOUR backend API server
REACT_CARE_API_URL=http://<YOUR_SERVER_IP>:9000

# Enable Scribe plugin
REACT_ENABLED_APPS="ohcnetwork/care_scribe_fe"
```

**Key environment variables** (see `care_fe/.example.env` for the full list):

| Variable                  | Default                          | Description                         |
| ------------------------- | -------------------------------- | ----------------------------------- |
| `REACT_CARE_API_URL`      | `https://careapi.ohc.network`    | Backend API URL (no `/api` prefix)  |
| `REACT_ENABLED_APPS`      | (none)                           | Comma-separated plugin list         |
| `REACT_RECAPTCHA_SITE_KEY`| (empty)                          | Google reCAPTCHA key                |
| `REACT_ALLOWED_LOCALES`   | `en,hi,ta,ml,mr,kn`             | Available languages                 |
| `REACT_ALLOWED_ENCOUNTER_CLASSES` | `hh,imp,amb,obsenc,emer,vr` | Encounter types                |

---

### Step 4: Build & Start Backend Services (Docker)

```bash
cd care_v2/care

# Build the Docker image (first time only, or after Pipfile changes)
docker compose -f docker-compose.yaml -f docker-compose.local.yaml build

# Start all services
docker compose -f docker-compose.yaml -f docker-compose.local.yaml up -d

# Verify all services are healthy
docker compose ps
```

**What happens on first start:**
1. PostgreSQL initializes the `care` database
2. Redis starts on port 6379 (mapped to host 6380)
3. MinIO starts and initializes S3 buckets
4. Celery runs `migrate`, `sync_permissions_roles`, `sync_valueset`, then starts worker+beat
5. Backend waits for DB+Redis, installs plugins (`care_scribe`, `analytics`), runs collectstatic, starts Django dev server

**Docker Compose Architecture:**

The main `docker-compose.yaml` defines all 7 services:
- `db` — PostgreSQL (host port 5433 → container 5432)
- `redis` — Redis (host port 6380 → container 6379)
- `minio` — MinIO S3 (host ports 9100/9001)
- `backend` — Django app (host port 9000)
- `celery` — Celery worker + beat
- `metabase-db` — Separate PostgreSQL for Metabase
- `metabase` — Metabase BI (host port 3000)

The `docker-compose.local.yaml` provides local development overrides (volume mounts, debug ports).

**Plugin Volume Mounts:**

The backend and celery containers mount plugin source code for live development:
```yaml
volumes:
  - .:/app                                      # Backend source
  - ../dashboard_plug/analytics_plug:/analytics_plug   # Analytics plugin
  - ../care_scribe:/care_scribe                 # Scribe plugin
```

These are installed as editable packages (`pip install -e`) at container startup by `start-dev.sh` and `celery-dev.sh`.

---

### Step 5: Start the Frontend Dev Server

```bash
cd care_v2/care_fe

# Install dependencies (first time)
npm install

# Start the Vite dev server
npm run dev
# OR with explicit host binding for remote access:
npx vite --host 0.0.0.0 --port 4000
```

> **💡 Memory Optimization:** On memory-constrained servers, set:
> ```bash
> export NODE_OPTIONS="--max-old-space-size=1536"
> ```

The frontend will be available at `http://<YOUR_SERVER_IP>:4000`.

**How Remote Apps (Scribe FE) Work:**

The care_fe dynamically loads remote React micro-frontends using **Vite Module Federation**. When you set:
```
REACT_ENABLED_APPS="ohcnetwork/care_scribe_fe"
```

It resolves to the GitHub Pages deployment at `https://ohcnetwork.github.io/care_scribe_fe`. For local development, use:
```
REACT_ENABLED_APPS="ohcnetwork/care_scribe_fe@localhost:4173"
```

---

### Step 6: Create Super Admin User

```bash
cd care_v2/care

docker compose exec backend python manage.py shell -c "
from care.users.models import User
if not User.objects.filter(username='admin').exists():
    User.objects.create_superuser(
        username='admin',
        email='admin@care.com',
        password='Admin@123',
        first_name='Super',
        last_name='Admin',
        user_type='administrator'
    )
    print('Super Admin created: admin / Admin@123')
else:
    print('Admin already exists')
"
```

---

### Step 7: Load Fixtures (Seed Data)

Load built-in test/demo data (facilities, users, patients, questionnaires):

```bash
cd care_v2/care

# Using the Makefile shortcut
make load-fixtures

# OR directly
docker compose exec backend python manage.py load_fixtures
```

**What `load_fixtures` does:**
- Creates demo facilities, organizations
- Creates sample users with different roles (doctor, nurse, staff)
- Creates sample patients and encounters
- Loads questionnaire templates
- Sets up permission roles

**Reset all non-admin user passwords** (useful after loading fixtures):

```bash
docker compose exec backend python manage.py shell -c "
from care.users.models import User
for u in User.objects.exclude(username='admin'):
    u.set_password('Pass@123')
    u.save()
print('All non-admin passwords reset to: Pass@123')
"
```

**Reset a specific user password:**
```bash
docker compose exec backend python manage.py shell -c "
from care.users.models import User
u = User.objects.get(username='doctor_2_0')
u.set_password('Pass@123')
u.save()
print('Password reset for doctor_2_0')
"
```

---

### Step 8: Load Government Organizations (Karnataka Districts)

The `govt.csv` file contains Karnataka government organization hierarchy (state → districts). It must be loaded via a management command that takes a **URL** (not a file path), so we spin up a temporary HTTP server.

```bash
cd care_v2/care

# 1. Copy the CSV into the container
docker compose cp data/govt.csv backend:/app/data/

# 2. Start a temporary HTTP server to serve the CSV
cd data
python3 -m http.server 8999 &
CSV_PID=$!
sleep 2

# 3. Find the Docker network gateway IP
GATEWAY_IP=$(docker inspect care-db-1 --format '{{range .NetworkSettings.Networks}}{{.Gateway}}{{end}}')

# 4. Run the management command
docker compose -f ../docker-compose.yaml exec -T backend \
  python manage.py load_govt_organization_csv "http://$GATEWAY_IP:8999/govt.csv"

# 5. Stop the temporary server
kill $CSV_PID

# 6. Verify
docker compose exec backend python manage.py shell -c "
from care.emr.models import Organization
print(f'Loaded {Organization.objects.filter(metadata__govt_org_type=\"district\").count()} districts')
"
```

---

## Metabase Analytics Setup

Metabase is included as a Docker service and provides embedded analytics dashboards within Care.

### How Metabase Works in Care

1. **Metabase runs as a Docker container** with its own PostgreSQL database for metadata
2. **It connects to the Care PostgreSQL** database to run analytics queries
3. **Dashboards are embedded** in the Care frontend using static embedding with JWT tokens
4. The backend signs embedding URLs using `METABASE_SECRET_KEY`

### Initial Metabase Setup

After services start, Metabase needs ~1-2 minutes to initialize on first boot.

```bash
# 1. Wait for Metabase to be ready
curl -sf http://localhost:3000/api/health
# Should return: {"status":"ok"}

# 2. Check if setup is needed
HAS_USER=$(curl -s http://localhost:3000/api/session/properties | \
  python3 -c "import sys,json; print(json.load(sys.stdin).get('has-user-setup', False))")

# 3. If HAS_USER is "False", run initial setup:
SETUP_TOKEN=$(curl -s http://localhost:3000/api/session/properties | \
  python3 -c "import sys,json; print(json.load(sys.stdin).get('setup-token',''))")

curl -X POST "http://localhost:3000/api/setup" \
  -H "Content-Type: application/json" \
  -d '{
    "token": "'$SETUP_TOKEN'",
    "user": {
      "first_name": "Admin",
      "last_name": "Care",
      "email": "admin@care.com",
      "password": "MetaAdmin@123",
      "site_name": "CARE Analytics"
    },
    "database": {
      "engine": "postgres",
      "name": "CARE Database",
      "details": {
        "host": "db",
        "port": 5432,
        "dbname": "care",
        "user": "postgres",
        "password": "<YOUR_POSTGRES_PASSWORD>",
        "ssl": false
      }
    },
    "prefs": {"site_name": "CARE Analytics", "allow_tracking": false}
  }'
```

### Configure Embedding

```bash
# Login to get session token
MB_SESSION=$(curl -s -X POST "http://localhost:3000/api/session" \
  -H "Content-Type: application/json" \
  -d '{"username":"admin@care.com","password":"MetaAdmin@123"}' | \
  python3 -c "import sys,json; print(json.load(sys.stdin).get('id',''))")

# Enable embedding
curl -X PUT "http://localhost:3000/api/setting/enable-embedding" \
  -H "Content-Type: application/json" -H "X-Metabase-Session: $MB_SESSION" \
  -d '{"value": true}'

curl -X PUT "http://localhost:3000/api/setting/enable-embedding-static" \
  -H "Content-Type: application/json" -H "X-Metabase-Session: $MB_SESSION" \
  -d '{"value": true}'

# Sync the secret key with the backend
curl -X PUT "http://localhost:3000/api/setting/embedding-secret-key" \
  -H "Content-Type: application/json" -H "X-Metabase-Session: $MB_SESSION" \
  -d '{"value": "<YOUR_METABASE_SECRET_KEY>"}'
```

### Create Dashboards

```bash
for DASH_NAME in "Facility Overview" "Facility Bed Occupancy" "Patient Census Trends" "Oxygen Inventory Level"; do
  curl -s -X POST "http://localhost:3000/api/dashboard" \
    -H "Content-Type: application/json" -H "X-Metabase-Session: $MB_SESSION" \
    -d "{\"name\":\"$DASH_NAME\",\"description\":\"CARE Analytics Dashboard\"}"
done

# Enable embedding on all dashboards
ALL_DASHES=$(curl -s "http://localhost:3000/api/dashboard" \
  -H "X-Metabase-Session: $MB_SESSION" | \
  python3 -c "import sys,json; [print(d['id']) for d in json.load(sys.stdin)]")

for DID in $ALL_DASHES; do
  curl -s -X PUT "http://localhost:3000/api/dashboard/$DID" \
    -H "Content-Type: application/json" -H "X-Metabase-Session: $MB_SESSION" \
    -d '{"enable_embedding": true}'
done
```

### Environment Variables for Metabase

In `care/docker/.local.env`:
```env
METABASE_SITE_URL=http://<YOUR_SERVER_IP>:3000
METABASE_SECRET_KEY=<64-char-hex-key>
```

Generate the secret key:
```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

> **⚠️ Resource Note:** Metabase consumes ~1GB RAM. On memory-constrained servers (≤4GB), consider not starting Metabase if you don't need analytics.

---

## Analytics Frontend Setup

The Analytics Frontend is a separate React app that connects to Metabase via module federation.

```bash
cd care_v2/dashboard_plug/care_analytics_fe

# Install dependencies
npm install

# Build the app
npm run build

# Start the server (builds + serves on port 10120)
npm run start
```

The analytics frontend uses `@originjs/vite-plugin-federation` for module federation, allowing it to be loaded as a remote app within the main Care frontend.

---

## Scribe AI — Full Implementation Guide

Scribe is an AI-powered clinical documentation copilot that transcribes audio recordings and auto-fills EMR forms.

### Architecture Overview

```
┌──────────────────────────────────────────────────────────────┐
│                     Scribe AI Pipeline                        │
│                                                               │
│  ┌─────────────┐    ┌───────────────┐    ┌────────────────┐  │
│  │ Frontend     │    │  Backend      │    │  Modal GPU     │  │
│  │ (Scribe UI)  │───▶│  (Celery Task)│───▶│  Server        │  │
│  │              │    │              │    │                │  │
│  │ • Record    │    │ • Validate   │    │ • Whisper V3   │  │
│  │   audio     │    │   quota      │    │   (ASR)        │  │
│  │ • Show form │    │ • Send to    │    │ • Qwen 2.5-7B  │  │
│  │   fields    │    │   Modal      │    │   (JSON Gen)   │  │
│  │ • Display   │◀───│ • Parse JSON │◀───│ • 4-bit quant  │  │
│  │   results   │    │ • Fill form  │    │   (T4 16GB)    │  │
│  └─────────────┘    └───────────────┘    └────────────────┘  │
└──────────────────────────────────────────────────────────────┘
```

### Step 1: Set Up Modal Account

1. **Create Account**: Visit [modal.com](https://modal.com) and sign up (free tier: $30/month GPU credits)
2. **Install CLI**:
   ```bash
   pip install modal
   modal setup  # Authenticate with your Modal account
   ```

### Step 2: Deploy the Modal GPU Server

The `modal_scribe_server.py` file at the project root deploys a FastAPI server with:
- **Whisper Large V3** — Audio speech recognition (ASR)
- **Qwen2.5-7B-Instruct** — Clinical data extraction (4-bit quantized)

Both models are pre-downloaded into the Docker image during build, so cold starts only need to load from disk to GPU (~30s).

```bash
cd care_v2

# Dev mode (temporary URL, good for testing)
modal serve modal_scribe_server.py

# Production mode (permanent URL)
modal deploy modal_scribe_server.py
```

The deploy command outputs a URL like:
```
https://yourname--care-scribe-server-serve.modal.run
```

**Endpoints:**
| Endpoint     | Method | Description                              |
| ------------ | ------ | ---------------------------------------- |
| `/health`    | GET    | Health check (returns model info)        |
| `/asr`       | POST   | Audio → Text (accepts raw audio bytes)   |
| `/chat`      | POST   | Text → JSON (clinical entity extraction) |

**Technical details of `modal_scribe_server.py`:**

```python
# GPU: NVIDIA T4 (16GB VRAM)
# Qwen uses 4-bit quantization (BitsAndBytesConfig):
#   - nf4 quant type, double quantization
#   - Reduces model from ~14GB to ~4GB VRAM
# Whisper uses fp16 for fast transcription
# Container keeps warm for 5 min after last request (scaledown_window=300)
# Max 2 concurrent requests to prevent OOM
# Max 10 min timeout per request
```

### Step 3: Configure Backend for Scribe

In `care/docker/.local.env`, set:

```env
# Scribe provider: openai | azure | openrouter | huggingface | local
SCRIBE_API_PROVIDER=local

# Modal server URLs (replace with your actual Modal URL)
SCRIBE_LOCAL_ASR_URL=https://yourname--care-scribe-server-serve.modal.run/asr
SCRIBE_LOCAL_CHAT_URL=https://yourname--care-scribe-server-serve.modal.run/chat

# Optional: HuggingFace fallback
SCRIBE_HF_API_KEY=hf_your_key_here
SCRIBE_HF_AUDIO_MODEL_NAME=openai/whisper-small
SCRIBE_HF_CHAT_MODEL_NAME=HuggingFaceH4/zephyr-7b-beta
```

After updating, restart backend and celery:
```bash
cd care_v2/care
docker compose restart backend celery
```

### Step 4: Plugin Registration

The Scribe plugin is registered in `care/plug_config.py`:

```python
scribe_plug = Plug(
    name="care_scribe",
    package_name="/care_scribe/",  # Mounted from ../care_scribe
    configs={
        "SCRIBE_API_PROVIDER": os.getenv("SCRIBE_API_PROVIDER", "openai"),
        "SCRIBE_LOCAL_ASR_URL": os.getenv("SCRIBE_LOCAL_ASR_URL", ""),
        "SCRIBE_LOCAL_CHAT_URL": os.getenv("SCRIBE_LOCAL_CHAT_URL", ""),
        # ... other config keys
    },
)
```

And in `.local.env`, ensure both plugins are included:
```env
ADDITIONAL_PLUGS=[{"name":"analytics","package_name":"analytics"},{"name":"care_scribe","package_name":"care_scribe"}]
```

### Step 5: Frontend Scribe Configuration

In `care_fe/.env.local`:
```env
REACT_ENABLED_APPS="ohcnetwork/care_scribe_fe"
```

This loads the Scribe UI component from its GitHub Pages deployment.

### Scribe Processing Pipeline (Detailed)

When a user clicks "AI Scribe" in the Care frontend:

1. **Audio Recording**: React component records audio via browser MediaRecorder
2. **File Upload**: Audio is uploaded as a `ScribeFile` to MinIO via the API
3. **Scribe Creation**: A `Scribe` object is created with:
   - `audio_file_ids` — References to uploaded audio files
   - `form_data` — JSON schema of the form fields to populate
   - `status` → `READY`
4. **Celery Task**: `process_ai_form_fill(external_id)` is dispatched
5. **Quota Check**: Validates user & facility quota (auto-creates if missing)
6. **Transcription** (`status → GENERATING_TRANSCRIPT`):
   - For `local` provider: sends raw audio bytes to `SCRIBE_LOCAL_ASR_URL` (Whisper)
   - Response: `{"text": "transcribed text"}`
7. **JSON Extraction** (`status → GENERATING_AI_RESPONSE`):
   - Builds a prompt with:
     - System prompt (clinical extraction instructions)
     - Audio transcript
     - Output JSON schema with field descriptions
   - Sends to `SCRIBE_LOCAL_CHAT_URL` (Qwen2.5)
   - Response format: `{"choices": [{"message": {"content": "{JSON}"}}]}`
8. **Response Parsing**:
   - `_loose_json_loads()` handles markdown-wrapped JSON, code fences, etc.
   - `_unwrap_ai_response()` handles model echoing schema instead of values
   - Maps `q0`, `q1`, etc. back to original field IDs
9. **Completion** (`status → COMPLETED`):
   - `ai_response` stored on the Scribe object
   - Frontend polls and displays extracted values
   - User reviews and confirms form fill

### Scribe Provider Options

| Provider       | Audio Model           | Chat Model                   | Notes                        |
| -------------- | --------------------- | ---------------------------- | ---------------------------- |
| `local`        | Custom (Modal)        | Custom (Modal)               | Self-hosted GPU, free*       |
| `openai`       | `whisper-1`           | `gpt-4o`                     | Best quality, paid API       |
| `azure`        | Azure Whisper         | Azure GPT                    | Enterprise, paid             |
| `openrouter`   | OpenAI Whisper        | Various models               | Multi-model routing, paid    |
| `huggingface`  | `whisper-large-v3`    | `Meta-Llama-3-8B-Instruct`   | HF Inference API, free tier  |

\* Modal free tier provides $30/month in GPU credits.

### Scribe Data Models

```
Scribe
├── external_id (UUID)
├── status: READY → GENERATING_TRANSCRIPT → GENERATING_AI_RESPONSE → COMPLETED/FAILED
├── form_data (JSON) — Schema of fields to fill
├── ai_response (JSON) — Extracted values
├── transcript (text) — Audio transcription
├── requested_by → User
├── requested_in_facility → Facility
├── audio_file_ids → [ScribeFile UUIDs]
├── document_file_ids → [ScribeFile UUIDs]
└── meta (JSON) — Processing history, timings, errors

ScribeFile
├── internal_name — File path in MinIO
├── files_manager — S3 file handler
└── meta — Duration, size metadata

ScribeQuota
├── facility — Facility FK (null = facility-level quota)
├── user — User FK (null = facility-level quota)
├── tokens — Total quota
├── tokens_per_user — Per-user limit
├── used — Consumed quota (auto-calculated)
└── allow_ocr — Enable document scanning
```

---

## Known Issues & Troubleshooting

### 1. PostgreSQL Authentication Error

**Symptom**: Backend logs show `FATAL: password authentication failed for user "postgres"`

**Cause**: The password in `POSTGRES_PASSWORD` doesn't match what PostgreSQL has stored (usually happens after changing the password without resetting the DB volume).

**Fix** (automated in `start_care.sh`):
```bash
cd care_v2/care

# Reset the PostgreSQL password from inside the container
docker compose exec -T db psql -U postgres -d postgres \
  -c "ALTER USER postgres WITH PASSWORD 'YourNewPassword';"

# Restart backend to pick up the fix
docker compose restart backend
```

**Permanent fix**: If this recurs, destroy the volume and re-initialize:
```bash
docker compose down -v  # WARNING: deletes all data
docker compose up -d
```

### 2. DATABASE_URL Special Character Encoding

**Symptom**: Django can't connect to database; logs show `invalid dsn`

**Cause**: `POSTGRES_PASSWORD` contains `+`, `/`, `@`, or `=` characters that must be URL-encoded in `DATABASE_URL`.

**Fix**:
```bash
ENCODED=$(python3 -c "import urllib.parse; print(urllib.parse.quote('YourPass+Word', safe=''))")
# Use the encoded password in DATABASE_URL
# DATABASE_URL=postgres://postgres:$ENCODED@db:5432/care
```

### 3. Docker Compose `ps --format json` Parsing

**Symptom**: Health check scripts fail to parse Docker Compose output

**Cause**: Different Docker Compose versions output JSON differently (single object vs. one JSON per line).

**Fix**: The `start_care.sh` script includes a Python parser that handles both formats:
```python
# Handles both docker compose v1 (single JSON) and v2 (JSON-per-line)
data = sys.stdin.read().strip()
try:
    obj = json.loads(data)
    if isinstance(obj, list): obj = obj[0] if obj else {}
    print(obj.get('Health', ''))
except:
    for line in data.splitlines():
        try:
            obj = json.loads(line)
            print(obj.get('Health', ''))
            break
        except: pass
```

### 4. Celery OOM (Out of Memory)

**Symptom**: Celery worker gets killed by Docker OOM killer

**Fix**: Increase the memory limit in `docker-compose.yaml`:
```yaml
celery:
  deploy:
    resources:
      limits:
        memory: 2G  # Increase from 1G
```

### 5. Frontend Vite Memory Issues

**Symptom**: Vite dev server crashes or is very slow

**Fix**:
```bash
export NODE_OPTIONS="--max-old-space-size=1536"
npx vite --host 0.0.0.0 --port 4000
```

### 6. Modal Cold Starts

**Symptom**: First Scribe request after inactivity takes 60-90 seconds

**Cause**: Modal containers shut down after 5 minutes of inactivity. Cold start downloads model from cached image to GPU memory.

**Fix**: This is expected behavior. Use `modal serve` for development (faster cold starts) or keep traffic flowing. The `scaledown_window=300` setting in `modal_scribe_server.py` controls warm time.

### 7. Scribe Returns Schema Instead of Values

**Symptom**: AI response contains `{"type": "string", "description": "..."}` instead of extracted values

**Cause**: The LLM echoed back the JSON schema instead of extracting actual values

**Fix**: Already handled by `_unwrap_ai_response()` in `care_scribe/tasks/scribe.py`. If persistent, check the prompt template and ensure `format: "json"` is sent to the chat endpoint.

---

## Automated Start Script

The `start_care.sh` script automates the entire platform startup with health checks:

```bash
# Full startup
bash start_care.sh

# Deploy Modal Scribe + full startup
bash start_care.sh --deploy-modal

# Only update Scribe URLs & restart
bash start_care.sh --update-scribe
```

**What the script does (7 steps):**

| Step | Description                                                                   |
| ---- | ----------------------------------------------------------------------------- |
| 0/7  | Check/deploy Modal Scribe server (health check, URL configuration)            |
| 1/7  | Validate `.local.env` — password encoding, required vars                      |
| 2/7  | `docker compose up -d` — wait for PostgreSQL, Redis, backend health           |
| 3/7  | Create super admin user + reset all non-admin passwords to `Pass@123`         |
| 4/7  | Load Karnataka government organizations from `govt.csv`                       |
| 5/7  | Configure Metabase (setup, database connection, dashboards, embedding)        |
| 6/7  | Start main frontend (Vite, port 4000)                                         |
| 7/7  | Start analytics frontend (port 10120)                                         |

> **Note**: To run this script on a new system, update the `BE_DIR`, `FE_DIR`, `ANALYTICS_FE_DIR`, `SERVER_IP`, and file paths at the top of the script to match your directory structure.

---

## Useful Commands Reference

### Backend (Django)

```bash
cd care_v2/care

# Run Django management commands
docker compose exec backend python manage.py <command>

# Run migrations
make migrate
# OR: docker compose exec backend python manage.py migrate

# Create migrations
make makemigrations

# Load fixtures (seed data)
make load-fixtures

# Django shell
docker compose exec backend python manage.py shell

# View backend logs
docker compose logs -f backend

# View celery logs
docker compose logs -f celery

# Rebuild backend image
make build
# OR: docker compose -f docker-compose.yaml -f docker-compose.local.yaml build

# Dump database
make dump-db  # Creates care_db.dump

# Load database dump
make load-db  # Restores from care_db.dump

# Reset database (WARNING: deletes all data)
make reset-and-setup  # reset-db + migrate + load-fixtures

# Full teardown (removes volumes)
make teardown
```

### Frontend

```bash
cd care_v2/care_fe

# Development
npm run dev           # Start dev server
npm run build         # Production build
npm run lint          # ESLint check
npm run lint-fix      # ESLint auto-fix
npm run format        # Prettier format
```

### Docker

```bash
cd care_v2/care

# Start services
docker compose up -d

# Stop services
docker compose down

# Stop and remove volumes (DESTRUCTIVE)
docker compose down -v

# View service status
docker compose ps

# Follow logs for all services
docker compose logs -f

# Restart specific service
docker compose restart backend

# Execute command in container
docker compose exec backend bash
docker compose exec db psql -U postgres -d care
docker compose exec redis redis-cli
```

### Modal (Scribe)

```bash
# Deploy
modal deploy modal_scribe_server.py

# Dev serve (temporary URL)
modal serve modal_scribe_server.py

# Check health
curl https://yourname--care-scribe-server-serve.modal.run/health

# Test ASR
curl -X POST https://yourname--care-scribe-server-serve.modal.run/asr \
  --data-binary @test_audio.wav

# View Modal dashboard
modal app list
```

---

## Port Reference

| Port  | Service             | Protocol    | Notes                          |
| ----- | ------------------- | ----------- | ------------------------------ |
| 4000  | Frontend (Vite)     | HTTP        | Main Care UI                   |
| 9000  | Backend (Django)    | HTTP        | REST API                       |
| 9876  | Backend (debugpy)   | TCP         | Python debugger (opt-in)       |
| 3000  | Metabase            | HTTP        | Analytics BI tool              |
| 10120 | Analytics Frontend  | HTTP        | Module-federated analytics     |
| 5433  | PostgreSQL          | TCP         | Host-mapped (container: 5432)  |
| 6380  | Redis               | TCP         | Host-mapped (container: 6379)  |
| 9100  | MinIO (S3 API)      | HTTP        | Host-mapped (container: 9000)  |
| 9001  | MinIO (Console)     | HTTP        | Web-based file browser         |

---

## Default Credentials

| Service       | Username / Email        | Password             | Notes                            |
| ------------- | ----------------------- | -------------------- | -------------------------------- |
| Care Admin    | `admin`                 | `Admin@123`          | Superuser                        |
| Fixture Users | Various (`doctor_2_0`)  | `Pass@123`           | Reset by startup script          |
| Metabase      | `admin@care.com`        | `MetaAdmin@123`      |                                  |
| MinIO         | `minioadmin`            | `minioadmin`         | Default, change in production    |

---

## License

MIT License — see individual repository `LICENSE` files for details.

---

*Built with ❤️ by the Open Healthcare Network*
