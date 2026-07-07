#!/usr/bin/env bash
# =============================================================================
# CARE Platform - Full Startup & Health Check Script
# =============================================================================
# This script checks, fixes, and starts the entire CARE platform.
# Run from: /root/UOM/care_v2/care
#
# Usage:
#   bash /root/UOM/care_v2/start_care.sh                  # Full startup
#   bash /root/UOM/care_v2/start_care.sh --deploy-modal    # Deploy Modal + full startup
#   bash /root/UOM/care_v2/start_care.sh --update-scribe   # Only update Scribe URLs & restart
# =============================================================================

# Don't use set -e — we handle errors explicitly so non-critical failures
# (Metabase, analytics FE) don't abort the entire startup.

# ─── Config ──────────────────────────────────────────────────────────────────
BE_DIR="/root/UOM/care_v2/care"
FE_DIR="/root/UOM/care_v2/care_fe"
ANALYTICS_FE_DIR="/root/UOM/care_v2/dashboard_plug/care_analytics_fe"
MODAL_SERVER="/root/UOM/care_v2/modal_scribe_server.py"
ENV_FILE="$BE_DIR/docker/.local.env"
SERVER_IP="65.109.236.175"

FE_PORT=4000
ANALYTICS_FE_PORT=10120
BACKEND_PORT=9000
METABASE_PORT=3000

ADMIN_USER="admin"
ADMIN_PASS="Admin@123"
METABASE_EMAIL="admin@care.com"
METABASE_PASS="MetaAdmin@123"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

log()  { echo -e "${CYAN}[INFO]${NC}  $1"; }
ok()   { echo -e "${GREEN}[OK]${NC}    $1"; }
warn() { echo -e "${YELLOW}[WARN]${NC}  $1"; }
fail() { echo -e "${RED}[FAIL]${NC}  $1"; }
step() { echo -e "\n${CYAN}━━━ $1 ━━━${NC}"; }

# ─── Helper: Set Scribe URLs in .local.env ──────────────────────────────────

set_scribe_urls() {
  local BASE_URL="$1"

  # Update or add SCRIBE_LOCAL_ASR_URL
  if grep -q "^SCRIBE_LOCAL_ASR_URL=" "$ENV_FILE"; then
    sed -i "s|^SCRIBE_LOCAL_ASR_URL=.*|SCRIBE_LOCAL_ASR_URL=${BASE_URL}/asr|" "$ENV_FILE"
  else
    echo "SCRIBE_LOCAL_ASR_URL=${BASE_URL}/asr" >> "$ENV_FILE"
  fi

  # Update or add SCRIBE_LOCAL_CHAT_URL
  if grep -q "^SCRIBE_LOCAL_CHAT_URL=" "$ENV_FILE"; then
    sed -i "s|^SCRIBE_LOCAL_CHAT_URL=.*|SCRIBE_LOCAL_CHAT_URL=${BASE_URL}/chat|" "$ENV_FILE"
  else
    echo "SCRIBE_LOCAL_CHAT_URL=${BASE_URL}/chat" >> "$ENV_FILE"
  fi

  # Make sure SCRIBE_API_PROVIDER is set to local
  if grep -q "^SCRIBE_API_PROVIDER=" "$ENV_FILE"; then
    sed -i "s|^SCRIBE_API_PROVIDER=.*|SCRIBE_API_PROVIDER=local|" "$ENV_FILE"
  else
    echo "SCRIBE_API_PROVIDER=local" >> "$ENV_FILE"
  fi
}

# ─── Helper: Deploy Modal Server & extract URL ──────────────────────────────

deploy_modal_server() {
  echo ""
  echo -e "${CYAN}┌────────────────────────────────────────────────────┐${NC}"
  echo -e "${CYAN}│       🚀  Deploying Scribe to Modal GPU            │${NC}"
  echo -e "${CYAN}└────────────────────────────────────────────────────┘${NC}"
  echo ""

  if ! command -v modal &>/dev/null; then
    fail "modal CLI not found — install with: pip install modal"
    return 1
  fi

  log "Running: modal deploy $MODAL_SERVER ..."
  DEPLOY_OUTPUT=$(modal deploy "$MODAL_SERVER" 2>&1)
  DEPLOY_EXIT=$?
  echo "$DEPLOY_OUTPUT"

  if [ $DEPLOY_EXIT -ne 0 ]; then
    fail "Modal deploy failed (exit code $DEPLOY_EXIT)"
    return 1
  fi

  # Extract the URL from deploy output (Modal prints: "Created web endpoint ... => https://...")
  MODAL_URL=$(echo "$DEPLOY_OUTPUT" | grep -oP 'https://[a-zA-Z0-9._-]+\.modal\.run' | head -1)

  if [ -z "$MODAL_URL" ]; then
    warn "Could not auto-detect Modal URL from deploy output."
    echo -e "Please paste the Modal URL (e.g. ${YELLOW}https://yourname--care-scribe-server-serve.modal.run${NC}):"
    read -rp "Modal URL: " MODAL_URL
    MODAL_URL=$(echo "$MODAL_URL" | sed 's|/$||; s|/asr$||; s|/chat$||; s|/$||')
  fi

  if [ -z "$MODAL_URL" ]; then
    fail "No Modal URL provided — aborting."
    return 1
  fi

  ok "Modal deployed: $MODAL_URL"

  # Health check
  log "Checking Modal Scribe health..."
  for i in $(seq 1 12); do
    HEALTH=$(curl -sf "$MODAL_URL/health" 2>/dev/null)
    if [ $? -eq 0 ]; then
      ok "Modal Scribe is healthy!"
      echo -e "   ${GREEN}$HEALTH${NC}"
      break
    fi
    if [ "$i" -eq 12 ]; then
      warn "Modal health check failed after 60s — cold start may take longer."
      warn "Try manually: curl $MODAL_URL/health"
    fi
    sleep 5
  done

  # Update .local.env
  set_scribe_urls "$MODAL_URL"
  ok "Updated .local.env:"
  echo -e "   SCRIBE_LOCAL_ASR_URL=${GREEN}${MODAL_URL}/asr${NC}"
  echo -e "   SCRIBE_LOCAL_CHAT_URL=${GREEN}${MODAL_URL}/chat${NC}"
  echo ""

  return 0
}

# ─── Scribe URL Update (fast path) ──────────────────────────────────────────
# If called with --update-scribe, prompt for URL, update .local.env, restart
# only backend+celery, and exit. No full startup needed.

update_scribe_urls() {
  echo ""
  echo -e "${CYAN}┌────────────────────────────────────────────────────┐${NC}"
  echo -e "${CYAN}│       🔗  Update Scribe Modal URL                  │${NC}"
  echo -e "${CYAN}└────────────────────────────────────────────────────┘${NC}"
  echo ""
  echo -e "Paste the Modal ${GREEN}base URL${NC} (without /asr or /chat)."
  echo -e "Example: ${YELLOW}https://yourname--care-scribe-server-serve.modal.run${NC}"
  echo ""
  read -rp "Modal URL: " MODAL_URL

  # Strip trailing slash and /asr or /chat if user pasted the full path
  MODAL_URL=$(echo "$MODAL_URL" | sed 's|/$||; s|/asr$||; s|/chat$||; s|/$||')

  if [ -z "$MODAL_URL" ]; then
    fail "No URL provided — aborting."
    return 1
  fi

  set_scribe_urls "$MODAL_URL"

  ok "Updated .local.env:"
  echo -e "   SCRIBE_LOCAL_ASR_URL=${GREEN}${MODAL_URL}/asr${NC}"
  echo -e "   SCRIBE_LOCAL_CHAT_URL=${GREEN}${MODAL_URL}/chat${NC}"
  echo ""

  log "Restarting backend & celery to pick up new URLs..."
  cd "$BE_DIR"
  docker compose -f docker-compose.yaml -f docker-compose.local.yaml up -d --force-recreate backend celery 2>&1 | tail -3

  # Wait for backend to be healthy
  for i in $(seq 1 20); do
    STATUS=$(docker compose ps backend --format json 2>/dev/null | python3 -c "
import sys, json
data = sys.stdin.read().strip()
if not data: print('')
else:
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
        else: print('')
" 2>/dev/null || echo "")
    if [ "$STATUS" = "healthy" ]; then
      ok "Backend is healthy with new Scribe URLs!"
      break
    fi
    if [ "$i" -eq 20 ]; then warn "Backend still starting — check logs with: docker compose logs -f backend"; fi
    sleep 3
  done

  echo ""
  echo -e "${GREEN}✅ Done! Scribe is now pointing to the new Modal endpoint.${NC}"
  echo -e "   Test it from the Care frontend's Scribe feature."
  echo ""
}

# ─── Flag handling ───────────────────────────────────────────────────────────

DEPLOY_MODAL=false

if [ "$1" = "--update-scribe" ]; then
  update_scribe_urls
  exit $?
fi

if [ "$1" = "--deploy-modal" ]; then
  DEPLOY_MODAL=true
fi

# ─── Step 0: Modal Scribe Server ─────────────────────────────────────────────
step "0/7  Modal Scribe Server (GPU)"

if [ "$DEPLOY_MODAL" = true ]; then
  # Deploy Modal server and auto-configure URLs
  deploy_modal_server
  if [ $? -ne 0 ]; then
    fail "Modal deployment failed — continuing with existing Scribe config."
  fi
else
  # Just verify existing Modal URL and offer to change it
  CURRENT_ASR=$(grep -E "^SCRIBE_LOCAL_ASR_URL=" "$ENV_FILE" 2>/dev/null | head -1 | cut -d= -f2-)
  CURRENT_BASE=$(echo "$CURRENT_ASR" | sed 's|/asr$||')

  echo ""
  echo -e "Current Scribe URL: ${YELLOW}${CURRENT_BASE:-not set}${NC}"

  # Health check the current URL
  if [ -n "$CURRENT_BASE" ]; then
    HEALTH=$(curl -sf "$CURRENT_BASE/health" 2>/dev/null)
    if [ $? -eq 0 ]; then
      ok "Modal Scribe is healthy ✓"
    else
      warn "Modal Scribe not responding at $CURRENT_BASE/health"
      warn "It may be cold-starting, or the URL may need updating."
    fi
  fi

  echo ""
  echo -e "Options:"
  echo -e "  ${GREEN}Enter${NC}     → Keep current URL"
  echo -e "  ${GREEN}URL${NC}       → Paste a new Modal URL"
  echo -e "  ${GREEN}deploy${NC}    → Deploy modal_scribe_server.py now"
  echo ""
  read -rp "Choice [keep current]: " SCRIBE_CHOICE

  if [ "$SCRIBE_CHOICE" = "deploy" ]; then
    deploy_modal_server
    if [ $? -ne 0 ]; then
      warn "Modal deployment failed — keeping existing config."
    fi
  elif [ -n "$SCRIBE_CHOICE" ]; then
    # User pasted a URL
    NEW_URL=$(echo "$SCRIBE_CHOICE" | sed 's|/$||; s|/asr$||; s|/chat$||; s|/$||')
    set_scribe_urls "$NEW_URL"
    ok "Scribe URLs updated:"
    echo -e "   ASR:  ${GREEN}${NEW_URL}/asr${NC}"
    echo -e "   Chat: ${GREEN}${NEW_URL}/chat${NC}"
  else
    ok "Keeping current Scribe URL: ${CURRENT_BASE:-not set}"
  fi
fi

# ─── Step 0b: Radiology AI Ensemble API Key ──────────────────────────────────
step "0b/7  Radiology AI Ensemble API Key"

echo ""
echo -e "${CYAN}┌────────────────────────────────────────────────────┐${NC}"
echo -e "${CYAN}│    🧠  Radiology AI Ensemble Configuration         │${NC}"
echo -e "${CYAN}│                                                    │${NC}"
echo -e "${CYAN}│  All 3 voter models + judge run on NVIDIA NIM.     │${NC}"
echo -e "${CYAN}│  Only one API key is needed.                       │${NC}"
echo -e "${CYAN}└────────────────────────────────────────────────────┘${NC}"
echo ""

# Helper: mask API key for display (show first 8 + last 4 chars)
mask_key() {
  local key="$1"
  if [ ${#key} -le 12 ]; then
    echo "$key"
  else
    echo "${key:0:8}...${key: -4}"
  fi
}

# Helper: set or update a key in .local.env
set_env_key() {
  local KEY_NAME="$1"
  local KEY_VALUE="$2"
  if grep -q "^${KEY_NAME}=" "$ENV_FILE"; then
    sed -i "s|^${KEY_NAME}=.*|${KEY_NAME}=${KEY_VALUE}|" "$ENV_FILE"
  else
    echo "${KEY_NAME}=${KEY_VALUE}" >> "$ENV_FILE"
  fi
}

# ── NVIDIA NIM API Key (All Voters + Judge) ──
CURRENT_NV_KEY=$(grep -E "^SCRIBE_NVIDIA_API_KEY=" "$ENV_FILE" 2>/dev/null | head -1 | cut -d= -f2-)
echo -e "${YELLOW}NVIDIA NIM API Key${NC} ${CYAN}(All 3 Voters + Judge)${NC}"
echo -e "     Get yours free at: ${GREEN}https://build.nvidia.com${NC} → any model → Get API Key"
if [ -n "$CURRENT_NV_KEY" ]; then
  echo -e "     Current: ${GREEN}$(mask_key "$CURRENT_NV_KEY")${NC}"
  echo -e "     Press ${GREEN}Enter${NC} to keep, or paste a new key:"
else
  echo -e "     Current: ${RED}not set${NC}"
  echo -e "     Paste your NVIDIA API key (starts with ${YELLOW}nvapi-...${NC}):"
fi
read -rp "     > " NEW_NV_KEY
if [ -n "$NEW_NV_KEY" ]; then
  set_env_key "SCRIBE_NVIDIA_API_KEY" "$NEW_NV_KEY"
  ok "NVIDIA NIM API key updated: $(mask_key "$NEW_NV_KEY")"
elif [ -n "$CURRENT_NV_KEY" ]; then
  ok "NVIDIA NIM API key kept: $(mask_key "$CURRENT_NV_KEY")"
else
  warn "NVIDIA NIM API key not set — radiology analysis will be unavailable"
fi
echo ""

# Summary
if [ -n "${NEW_NV_KEY:-$CURRENT_NV_KEY}" ]; then
  ok "Radiology AI Ensemble: NVIDIA NIM configured ✓"
else
  warn "Radiology AI Ensemble: No API key configured — radiology analysis will be unavailable"
fi

# ─── Step 1: Check env file & PostgreSQL password ────────────────────────────
step "1/7  Checking environment configuration"

if [ ! -f "$ENV_FILE" ]; then
  fail "Environment file not found: $ENV_FILE"
  exit 1
fi
ok "Environment file exists"

# Extract password from env
PG_PASS=$(grep -E "^POSTGRES_PASSWORD=" "$ENV_FILE" | head -1 | cut -d= -f2-)
if [ -z "$PG_PASS" ]; then
  fail "POSTGRES_PASSWORD not set in $ENV_FILE"
  exit 1
fi
ok "PostgreSQL password configured"

# Check DATABASE_URL has properly encoded password
DB_URL=$(grep -E "^DATABASE_URL=" "$ENV_FILE" | head -1 | cut -d= -f2-)
if echo "$PG_PASS" | grep -qE '[/+@]'; then
  ENCODED=$(python3 -c "import urllib.parse; print(urllib.parse.quote('$PG_PASS', safe=''))")
  if ! echo "$DB_URL" | grep -q "$ENCODED"; then
    warn "DATABASE_URL may have unencoded special chars — fixing"
    NEW_URL="postgres://postgres:${ENCODED}@db:5432/care"
    sed -i "s|^DATABASE_URL=.*|DATABASE_URL=${NEW_URL}|" "$ENV_FILE"
    ok "DATABASE_URL updated with URL-encoded password"
  else
    ok "DATABASE_URL properly encoded"
  fi
else
  ok "Password has no special chars — no encoding needed"
fi

# Check required env vars
for VAR in POSTGRES_USER POSTGRES_HOST POSTGRES_DB REDIS_URL METABASE_SITE_URL METABASE_SECRET_KEY ADDITIONAL_PLUGS; do
  if ! grep -q "^${VAR}=" "$ENV_FILE"; then
    fail "Missing env var: $VAR"
    exit 1
  fi
done
ok "All required env vars present"

METABASE_SECRET=$(grep -E "^METABASE_SECRET_KEY=" "$ENV_FILE" | head -1 | cut -d= -f2-)

# ─── Step 2: Start Docker services ──────────────────────────────────────────
step "2/7  Starting Docker services"
cd "$BE_DIR"

docker compose up -d 2>&1 | tail -5
log "Waiting for services to become healthy..."

# Wait for PostgreSQL
for i in $(seq 1 30); do
  if docker compose exec -T db pg_isready -U postgres > /dev/null 2>&1; then
    ok "PostgreSQL is ready"
    break
  fi
  if [ "$i" -eq 30 ]; then
    fail "PostgreSQL failed to start after 30 attempts"
  fi
  sleep 2
done

# Test actual DB authentication — fix if broken
DB_TEST=$(docker compose exec -T db psql -U postgres -d care -c "SELECT 1;" 2>&1)
if echo "$DB_TEST" | grep -qi "authentication\|password"; then
  warn "PostgreSQL authentication error detected — resetting password..."
  docker compose exec -T db psql -U postgres -d postgres -c "ALTER USER postgres WITH PASSWORD '$PG_PASS';" 2>/dev/null
  if [ $? -eq 0 ]; then
    ok "PostgreSQL password reset successful"
  else
    fail "Password reset failed — may need manual intervention"
  fi
  # Restart backend to pick up the fix
  docker compose restart backend > /dev/null 2>&1
  log "Restarted backend after password fix"
  sleep 5
else
  ok "PostgreSQL authentication OK"
fi

# Wait for backend
for i in $(seq 1 30); do
  # Handle both single JSON object and JSON-per-line output from docker compose ps
  STATUS=$(docker compose ps backend --format json 2>/dev/null | python3 -c "
import sys, json
data = sys.stdin.read().strip()
if not data:
    print('')
else:
    try:
        obj = json.loads(data)
        if isinstance(obj, list):
            obj = obj[0] if obj else {}
        print(obj.get('Health', ''))
    except json.JSONDecodeError:
        # Try line-by-line (docker compose v2 outputs one JSON per line)
        for line in data.splitlines():
            try:
                obj = json.loads(line)
                print(obj.get('Health', ''))
                break
            except:
                pass
        else:
            print('')
" 2>/dev/null || echo "")
  if [ "$STATUS" = "healthy" ]; then
    ok "Backend is healthy"
    break
  fi
  if [ "$i" -eq 30 ]; then fail "Backend not healthy after 60s"; fi
  sleep 2
done

# Wait for Redis
for i in $(seq 1 15); do
  if docker compose exec -T redis redis-cli ping 2>/dev/null | grep -q PONG; then
    ok "Redis is ready"
    break
  fi
  sleep 2
done

# Check all services
log "Service status:"
docker compose ps --format "table {{.Name}}\t{{.Status}}" 2>/dev/null || docker compose ps

# ─── Step 3: Create Superuser ────────────────────────────────────────────────
step "3/7  Creating Super Admin user"

docker compose exec -T backend python manage.py shell -c "
from care.users.models import User
if User.objects.filter(username='$ADMIN_USER').exists():
    u = User.objects.get(username='$ADMIN_USER')
    if not u.is_superuser:
        u.is_superuser = True
        u.is_staff = True
        u.save()
        print('  [FIX] Upgraded $ADMIN_USER to superuser')
    else:
        print('  [OK]  Super Admin already exists: $ADMIN_USER')
else:
    User.objects.create_superuser(
        username='$ADMIN_USER',
        email='admin@care.com',
        password='$ADMIN_PASS',
        first_name='Super',
        last_name='Admin',
        user_type='administrator'
    )
    print('  [NEW] Super Admin created: $ADMIN_USER / $ADMIN_PASS')
"
ok "Super Admin user ready"

# ─── Step 3b: Reset all non-admin user passwords ─────────────────────────────
step "3b/7  Resetting all non-admin user passwords to Pass@123"

docker compose exec -T backend python manage.py shell -c "
from care.users.models import User
admin_username = '$ADMIN_USER'
count = 0
for u in User.objects.exclude(username=admin_username):
    u.set_password('Pass@123')
    u.save()
    count += 1
if count > 0:
    print(f'  [OK]  Reset {count} user(s) password to Pass@123 (excluded: {admin_username})')
else:
    print('  [OK]  No non-admin users found to reset')
"
ok "User passwords reset"

# ─── Step 4: Load Karnataka Government Organizations ─────────────────────────
step "4/7  Loading Karnataka government organizations (districts)"

# Cleanup helper: kill temp HTTP server on exit
CSV_SERVER_PID=""
cleanup_csv_server() {
  if [ -n "$CSV_SERVER_PID" ] && kill -0 "$CSV_SERVER_PID" 2>/dev/null; then
    kill "$CSV_SERVER_PID" 2>/dev/null
  fi
}
trap cleanup_csv_server EXIT

# Copy govt.csv into the container
docker compose exec -T backend bash -c "find /app/data -mindepth 1 -maxdepth 1 -type d -name 'data' -exec rm -rf {} + 2>/dev/null; true"
if [ -f "$BE_DIR/data/govt.csv" ]; then
  docker compose cp "$BE_DIR/data/govt.csv" backend:/app/data/
else
  fail "govt.csv not found in $BE_DIR/data/"
  exit 1
fi

# Load govt organizations with error checking
log "Loading Karnataka districts from govt.csv via temporary local server..."
# Start a temporary http server to host the csv since the command requires a URL
cd "$BE_DIR/data"
python3 -m http.server 8999 > /tmp/csv_server.log 2>&1 &
CSV_SERVER_PID=$!
sleep 2

GATEWAY_IP=$(docker inspect care-db-1 --format '{{range .NetworkSettings.Networks}}{{.Gateway}}{{end}}')
CSV_URL="http://$GATEWAY_IP:8999/govt.csv"

if docker compose -f "$BE_DIR/docker-compose.yaml" exec -T backend python manage.py load_govt_organization_csv "$CSV_URL" 2>&1; then
  cleanup_csv_server
  CSV_SERVER_PID=""
  cd "$BE_DIR"
  DISTRICT_COUNT=$(docker compose -f "$BE_DIR/docker-compose.yaml" exec -T backend python manage.py shell -c "
from care.emr.models import Organization
print(Organization.objects.filter(metadata__govt_org_type='district').count())
" 2>/dev/null | tr -d '[:space:]')
  ok "Loaded $DISTRICT_COUNT districts successfully"
else
  cleanup_csv_server
  CSV_SERVER_PID=""
  fail "load_govt_organization_csv FAILED"
  fail "Fix the data/govt.csv file and re-run this script"
  exit 1
fi

# ─── Step 5: Metabase setup ─────────────────────────────────────────────────
step "5/7  Configuring Metabase"

# Wait for Metabase
log "Waiting for Metabase..."
METABASE_READY=false
for i in $(seq 1 60); do
  if curl -sf http://localhost:$METABASE_PORT/api/health > /dev/null 2>&1; then
    ok "Metabase is healthy"
    METABASE_READY=true
    break
  fi
  if [ "$i" -eq 60 ]; then warn "Metabase not ready after 2 minutes — skipping Metabase config"; fi
  sleep 2
done

if [ "$METABASE_READY" = true ]; then
  # Check if Metabase already has a user
  HAS_USER=$(curl -s http://localhost:$METABASE_PORT/api/session/properties | python3 -c "import sys,json; print(json.load(sys.stdin).get('has-user-setup', False))" 2>/dev/null || echo "False")

  if [ "$HAS_USER" = "False" ]; then
    log "Running Metabase initial setup..."
    SETUP_TOKEN=$(curl -s http://localhost:$METABASE_PORT/api/session/properties | python3 -c "import sys,json; print(json.load(sys.stdin).get('setup-token',''))" 2>/dev/null)

    if [ -n "$SETUP_TOKEN" ] && [ "$SETUP_TOKEN" != "None" ]; then
      curl -s -X POST "http://localhost:$METABASE_PORT/api/setup" \
        -H "Content-Type: application/json" \
        -d "{
          \"token\": \"$SETUP_TOKEN\",
          \"user\": {
            \"first_name\": \"Admin\", \"last_name\": \"Care\",
            \"email\": \"$METABASE_EMAIL\", \"password\": \"$METABASE_PASS\",
            \"site_name\": \"CARE Analytics\"
          },
          \"database\": {
            \"engine\": \"postgres\", \"name\": \"CARE Database\",
            \"details\": {
              \"host\": \"db\", \"port\": 5432, \"dbname\": \"care\",
              \"user\": \"postgres\", \"password\": \"$PG_PASS\", \"ssl\": false
            }
          },
          \"prefs\": {\"site_name\": \"CARE Analytics\", \"allow_tracking\": false}
        }" > /dev/null 2>&1
      ok "Metabase initial setup complete"
    else
      warn "No setup token available — Metabase may already be configured"
    fi
  else
    ok "Metabase already has user setup"
  fi

  # Login to Metabase
  MB_SESSION=$(curl -s -X POST "http://localhost:$METABASE_PORT/api/session" \
    -H "Content-Type: application/json" \
    -d "{\"username\":\"$METABASE_EMAIL\",\"password\":\"$METABASE_PASS\"}" | \
    python3 -c "import sys,json; print(json.load(sys.stdin).get('id',''))" 2>/dev/null)

  if [ -z "$MB_SESSION" ]; then
    warn "Could not login to Metabase — skipping Metabase config"
  else
    ok "Logged into Metabase"

    # Check if CARE DB exists
    CARE_DB_ID=$(curl -s "http://localhost:$METABASE_PORT/api/database" \
      -H "X-Metabase-Session: $MB_SESSION" | \
      python3 -c "import sys,json; dbs=json.load(sys.stdin).get('data',[]); match=[d for d in dbs if d['engine']=='postgres']; print(match[0]['id'] if match else '')" 2>/dev/null)

    if [ -z "$CARE_DB_ID" ]; then
      log "Adding CARE Database to Metabase..."
      curl -s -X POST "http://localhost:$METABASE_PORT/api/database" \
        -H "Content-Type: application/json" -H "X-Metabase-Session: $MB_SESSION" \
        -d "{
          \"engine\": \"postgres\", \"name\": \"CARE Database\",
          \"details\": {
            \"host\": \"db\", \"port\": 5432, \"dbname\": \"care\",
            \"user\": \"postgres\", \"password\": \"$PG_PASS\", \"ssl\": false
          }
        }" > /dev/null 2>&1
      ok "CARE Database added to Metabase"
    else
      ok "CARE Database already in Metabase (DB #$CARE_DB_ID)"
    fi

    # Enable embedding
    curl -s -X PUT "http://localhost:$METABASE_PORT/api/setting/enable-embedding" \
      -H "Content-Type: application/json" -H "X-Metabase-Session: $MB_SESSION" \
      -d '{"value": true}' > /dev/null 2>&1
    curl -s -X PUT "http://localhost:$METABASE_PORT/api/setting/enable-embedding-static" \
      -H "Content-Type: application/json" -H "X-Metabase-Session: $MB_SESSION" \
      -d '{"value": true}' > /dev/null 2>&1
    ok "Embedding enabled (static + general)"

    # Set secret key
    curl -s -X PUT "http://localhost:$METABASE_PORT/api/setting/embedding-secret-key" \
      -H "Content-Type: application/json" -H "X-Metabase-Session: $MB_SESSION" \
      -d "{\"value\": \"$METABASE_SECRET\"}" > /dev/null 2>&1
    ok "Embedding secret key synced with backend"

    # Create dashboards if they don't exist
    DASH_COUNT=$(curl -s "http://localhost:$METABASE_PORT/api/dashboard" \
      -H "X-Metabase-Session: $MB_SESSION" | \
      python3 -c "import sys,json; d=json.load(sys.stdin); print(len([x for x in d if 'Facility' in x.get('name','') or 'Patient' in x.get('name','') or 'Oxygen' in x.get('name','')]))" 2>/dev/null || echo "0")

    if [ "$DASH_COUNT" -lt 4 ]; then
      log "Creating analytics dashboards..."
      for DASH_NAME in "Facility Overview" "Facility Bed Occupancy" "Patient Census Trends" "Oxygen Inventory Level"; do
        curl -s -X POST "http://localhost:$METABASE_PORT/api/dashboard" \
          -H "Content-Type: application/json" -H "X-Metabase-Session: $MB_SESSION" \
          -d "{\"name\":\"$DASH_NAME\",\"description\":\"Auto-created by CARE startup script\"}" > /dev/null 2>&1
      done
      ok "Dashboards created"
    else
      ok "Dashboards already exist ($DASH_COUNT found)"
    fi

    # Enable embedding on all dashboards
    ALL_DASHES=$(curl -s "http://localhost:$METABASE_PORT/api/dashboard" \
      -H "X-Metabase-Session: $MB_SESSION" | \
      python3 -c "import sys,json; [print(d['id']) for d in json.load(sys.stdin)]" 2>/dev/null)
    for DID in $ALL_DASHES; do
      curl -s -X PUT "http://localhost:$METABASE_PORT/api/dashboard/$DID" \
        -H "Content-Type: application/json" -H "X-Metabase-Session: $MB_SESSION" \
        -d '{"enable_embedding": true}' > /dev/null 2>&1
    done
    ok "Embedding enabled on all dashboards"
  fi
fi

# ─── Step 6: Start Main Frontend ────────────────────────────────────────────
step "6/7  Starting Main Frontend (port $FE_PORT)"

if ss -tlnp | grep -q ":$FE_PORT "; then
  ok "Frontend already running on port $FE_PORT"
else
  cd "$FE_DIR"
  [ ! -d "node_modules" ] && npm install > /dev/null 2>&1
  export NODE_OPTIONS="--max-old-space-size=1536"
  nohup npx vite --host 0.0.0.0 --port $FE_PORT > "$FE_DIR/vite.log" 2>&1 &
  log "Waiting for frontend to start..."
  for i in $(seq 1 20); do
    if ss -tlnp | grep -q ":$FE_PORT "; then
      ok "Frontend started on port $FE_PORT"
      break
    fi
    if [ "$i" -eq 20 ]; then warn "Frontend may still be starting — check $FE_DIR/vite.log"; fi
    sleep 2
  done
fi

# ─── Step 7: Start Analytics Frontend ───────────────────────────────────────
step "7/7  Starting Analytics Frontend (port $ANALYTICS_FE_PORT)"

if ss -tlnp | grep -q ":$ANALYTICS_FE_PORT "; then
  ok "Analytics Frontend already running on port $ANALYTICS_FE_PORT"
else
  if [ -d "$ANALYTICS_FE_DIR" ]; then
    cd "$ANALYTICS_FE_DIR"
    [ ! -d "node_modules" ] && npm install > /dev/null 2>&1

    # Build if dist/ doesn't exist (vite preview needs a build)
    if [ ! -d "$ANALYTICS_FE_DIR/dist" ]; then
      log "Building analytics frontend..."
      npm run build > /dev/null 2>&1
    fi

    nohup npm run start > "$ANALYTICS_FE_DIR/serve.log" 2>&1 &
    log "Waiting for analytics frontend to start..."
    for i in $(seq 1 20); do
      if ss -tlnp | grep -q ":$ANALYTICS_FE_PORT "; then
        ok "Analytics Frontend started on port $ANALYTICS_FE_PORT"
        break
      fi
      if [ "$i" -eq 20 ]; then warn "Analytics Frontend may still be starting — check $ANALYTICS_FE_DIR/serve.log"; fi
      sleep 2
    done
  else
    warn "Analytics Frontend directory not found: $ANALYTICS_FE_DIR — skipping"
  fi
fi

# ─── Health Check ────────────────────────────────────────────────────────────
step "Final Health Check & Summary"

check_port() {
  if ss -tlnp | grep -q ":$1 "; then
    ok "$2 → port $1"
    return 0
  else
    fail "$2 → port $1 NOT listening"
    return 1
  fi
}

PASS=0
TOTAL=0

for CHECK in \
  "$BACKEND_PORT:Backend API" \
  "$FE_PORT:Main Frontend" \
  "$METABASE_PORT:Metabase" \
  "$ANALYTICS_FE_PORT:Analytics Frontend"; do
  PORT=$(echo "$CHECK" | cut -d: -f1)
  NAME=$(echo "$CHECK" | cut -d: -f2)
  TOTAL=$((TOTAL + 1))
  if check_port "$PORT" "$NAME"; then
    PASS=$((PASS + 1))
  fi
done

# Modal Scribe health check
TOTAL=$((TOTAL + 1))
SCRIBE_URL=$(grep -E "^SCRIBE_LOCAL_ASR_URL=" "$ENV_FILE" 2>/dev/null | head -1 | cut -d= -f2- | sed 's|/asr$||')
if [ -n "$SCRIBE_URL" ]; then
  if curl -sf "$SCRIBE_URL/health" >/dev/null 2>&1; then
    ok "Modal Scribe → $SCRIBE_URL"
    PASS=$((PASS + 1))
  else
    warn "Modal Scribe → $SCRIBE_URL (not responding — may be cold-starting)"
  fi
else
  fail "Modal Scribe → URL not configured"
fi

# DB and Redis checks (from backend directory)
cd "$BE_DIR"

# DB check
TOTAL=$((TOTAL + 1))
if docker compose exec -T db pg_isready -U postgres > /dev/null 2>&1; then
  ok "PostgreSQL → healthy"
  PASS=$((PASS + 1))
else
  fail "PostgreSQL connection failed"
fi

# Redis check
TOTAL=$((TOTAL + 1))
if docker compose exec -T redis redis-cli ping 2>/dev/null | grep -q PONG; then
  ok "Redis → healthy"
  PASS=$((PASS + 1))
else
  fail "Redis connection failed"
fi

# ─── Summary ─────────────────────────────────────────────────────────────────

SCRIBE_DISPLAY=$(grep -E "^SCRIBE_LOCAL_ASR_URL=" "$ENV_FILE" 2>/dev/null | head -1 | cut -d= -f2- | sed 's|/asr$||')

echo ""
echo -e "${CYAN}┌─────────────────────────────────────────────────────────┐${NC}"
echo -e "${CYAN}│         CARE Platform Status: $PASS/$TOTAL                             ${CYAN}│${NC}"
echo -e "${CYAN}├─────────────────────────────────────────────────────────┤${NC}"
echo -e "${CYAN}│${NC}  Frontend:       http://$SERVER_IP:$FE_PORT               ${CYAN}│${NC}"
echo -e "${CYAN}│${NC}  Backend:        http://$SERVER_IP:$BACKEND_PORT               ${CYAN}│${NC}"
echo -e "${CYAN}│${NC}  Metabase:       http://$SERVER_IP:$METABASE_PORT               ${CYAN}│${NC}"
echo -e "${CYAN}│${NC}  Analytics FE:   http://$SERVER_IP:$ANALYTICS_FE_PORT          ${CYAN}│${NC}"
echo -e "${CYAN}│${NC}  Modal Scribe:   ${SCRIBE_DISPLAY:-not configured}${NC}          ${CYAN}│${NC}"
echo -e "${CYAN}├─────────────────────────────────────────────────────────┤${NC}"
echo -e "${CYAN}│${NC}  Admin Account:                                         ${CYAN}│${NC}"
echo -e "${CYAN}│${NC}    admin / Admin@123           → Superuser              ${CYAN}│${NC}"
echo -e "${CYAN}│${NC}    Metabase: admin@care.com / MetaAdmin@123            ${CYAN}│${NC}"
echo -e "${CYAN}├─────────────────────────────────────────────────────────┤${NC}"
echo -e "${CYAN}│${NC}  Scribe Models:                                         ${CYAN}│${NC}"
echo -e "${CYAN}│${NC}    ASR:  Whisper Large V3 (GPU T4)                      ${CYAN}│${NC}"
echo -e "${CYAN}│${NC}    Chat: Qwen2.5-7B-Instruct (GPU T4)                  ${CYAN}│${NC}"
echo -e "${CYAN}├─────────────────────────────────────────────────────────┤${NC}"
echo -e "${CYAN}│${NC}  Radiology AI Ensemble (3 Voters + Judge):              ${CYAN}│${NC}"
RAD_NV=$(grep -E "^SCRIBE_NVIDIA_API_KEY=" "$ENV_FILE" 2>/dev/null | head -1 | cut -d= -f2-)
if [ -n "$RAD_NV" ]; then
  echo -e "${CYAN}│${NC}    ${GREEN}✓${NC} Voter 1: Llama 3.2 90B Vision (NVIDIA)         ${CYAN}│${NC}"
  echo -e "${CYAN}│${NC}    ${GREEN}✓${NC} Voter 2: Phi 4 Multimodal (NVIDIA)             ${CYAN}│${NC}"
  echo -e "${CYAN}│${NC}    ${GREEN}✓${NC} Voter 3: Llama 3.2 11B Vision (NVIDIA)         ${CYAN}│${NC}"
  echo -e "${CYAN}│${NC}    ${GREEN}✓${NC} Judge:   Llama 3.2 90B Vision (NVIDIA)         ${CYAN}│${NC}"
else
  echo -e "${CYAN}│${NC}    ${RED}✗${NC} Voter 1: Llama 3.2 90B Vision (NVIDIA)         ${CYAN}│${NC}"
  echo -e "${CYAN}│${NC}    ${RED}✗${NC} Voter 2: Phi 4 Multimodal (NVIDIA)             ${CYAN}│${NC}"
  echo -e "${CYAN}│${NC}    ${RED}✗${NC} Voter 3: Llama 3.2 11B Vision (NVIDIA)         ${CYAN}│${NC}"
  echo -e "${CYAN}│${NC}    ${RED}✗${NC} Judge:   Llama 3.2 90B Vision (NVIDIA)         ${CYAN}│${NC}"
fi
echo -e "${CYAN}└─────────────────────────────────────────────────────────┘${NC}"
echo ""

if [ "$PASS" -eq "$TOTAL" ]; then
  echo -e "${GREEN}All services are running! 🚀${NC}"
else
  echo -e "${YELLOW}$((TOTAL - PASS)) service(s) need attention.${NC}"
fi
