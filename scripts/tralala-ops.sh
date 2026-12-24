#!/usr/bin/env bash
# Portable installation, upgrade, verified SQLite backup, restore verification, and rollback
# template for self-hosted Tralala Docker deployments (Linux, macOS, and Windows Git Bash).
#
# Override defaults through environment variables or a config file pointed to by
# TRALALA_OPS_CONFIG (see scripts/tralala-ops.env.example). Keep secrets in TRALALA_ENV_FILE.
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)

if [ -n "${TRALALA_OPS_CONFIG:-}" ]; then
  if [ ! -f "$TRALALA_OPS_CONFIG" ] || [ ! -r "$TRALALA_OPS_CONFIG" ]; then
    echo "tralala-ops: config file missing or unreadable: $TRALALA_OPS_CONFIG" >&2
    exit 1
  fi
  # shellcheck disable=SC1090
  . "$TRALALA_OPS_CONFIG"
fi

PROJECT=${TRALALA_PROJECT:-tralala}
ENV_FILE=${TRALALA_ENV_FILE:-$REPO_ROOT/.env}
COMPOSE_FILES_SPEC=${TRALALA_COMPOSE_FILES:-docker-compose.yml}
STATE_DIR=${TRALALA_STATE_DIR:-$REPO_ROOT/.tralala-ops/state}
SNAPSHOT_DIR=${TRALALA_SNAPSHOT_DIR:-$REPO_ROOT/.tralala-ops/snapshots}
BACKUP_KEEP=${TRALALA_BACKUP_KEEP:-3}
KEEP_ROLLBACKS=${TRALALA_KEEP_ROLLBACKS:-2}
HEALTH_URL=${TRALALA_HEALTH_URL:-}
PUBLIC_HEALTH_URL=${TRALALA_PUBLIC_HEALTH_URL:-}
POST_DEPLOY_HOOK=${TRALALA_POST_DEPLOY_HOOK:-}
HEALTH_TIMEOUT=${TRALALA_HEALTH_TIMEOUT:-180}
POLL=${TRALALA_POLL:-3}
MAX_RESTARTS=${TRALALA_MAX_RESTARTS:-3}
MIN_FREE_MB=${TRALALA_MIN_FREE_MB:-512}
PRUNE_CACHE_AGE=${TRALALA_PRUNE_CACHE_AGE:-12h}
BACKEND_IMAGE=${TRALALA_BACKEND_IMAGE:-tralala-backend}
FRONTEND_IMAGE=${TRALALA_FRONTEND_IMAGE:-tralala-frontend}
RUN_TAG=${TRALALA_RUN_TAG:-latest}

LEDGER=$STATE_DIR/rollback.ledger
SHA_FILE=$STATE_DIR/current.sha
STARTED_FILE=$STATE_DIR/started.sha
SCHEMA_FILE=$STATE_DIR/current.schema
LOG_FILE=$STATE_DIR/deploy.log
IMAGE_OVERLAY=$STATE_DIR/image-tags.override.yml
LOCK_FILE=$STATE_DIR/ops.lock
LOCK_DIR=$STATE_DIR/ops.lock.d
LOCK_OWNED=0

IMAGES=("$BACKEND_IMAGE" "$FRONTEND_IMAGE")
ME=$(basename "$0")
HINT=""

die() {
  echo "$ME: $*" >&2
  [ -z "$HINT" ] || echo "$HINT" >&2
  exit 1
}

warn() {
  echo "$ME: WARNING: $*" >&2
}

usage() {
  cat >&2 <<'EOF'
Usage: bash scripts/tralala-ops.sh <command> [args]

Commands:
  init                       Create .env from .env.example with generated secrets and validate config
  deploy                     Safe fail-fast build, verified SQLite snapshot, upgrade, smoke, auto-rollback
  backup                     Verified online SQLite snapshot (registry + all boards) with retention pruning
  restore-verify [snapshot]  Non-destructive PRAGMA integrity_check + foreign_key_check on a snapshot
  rollback [tag]             Roll back to a recorded image tag when the schema has not changed
  check                      Read-only status check (containers, health, schema, snapshots, ledger)

Environment:
  TRALALA_OPS_CONFIG=<file>  Optional host-specific config file (see scripts/tralala-ops.env.example)
EOF
  exit 2
}

require_cmd() {
  command -v "$1" >/dev/null 2>&1 || die "required command not found: $1"
}

require_docker() {
  require_cmd docker
  docker compose version >/dev/null 2>&1 || die "docker compose plugin is required"
}

hash_stdin() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum | awk '{ print $1 }'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 | awk '{ print $1 }'
  else
    die "neither sha256sum nor shasum is available"
  fi
}

generate_hex_secret() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 32 | tr -d '\r\n'
  elif command -v python3 >/dev/null 2>&1; then
    python3 -c 'import secrets; print(secrets.token_hex(32))'
  elif command -v python >/dev/null 2>&1; then
    python -c 'import secrets; print(secrets.token_hex(32))'
  else
    die "install openssl or python3 to generate secrets, or create $ENV_FILE manually"
  fi
}

release_lock() {
  if [ "$LOCK_OWNED" = 1 ]; then
    rm -rf "$LOCK_DIR" 2>/dev/null || true
    LOCK_OWNED=0
  fi
}

take_lock() {
  mkdir -p "$STATE_DIR"
  if command -v flock >/dev/null 2>&1; then
    exec 9>"$LOCK_FILE"
    flock -n 9 || die "another tralala-ops run is in progress (lock $LOCK_FILE); nothing changed"
    return 0
  fi
  if mkdir "$LOCK_DIR" 2>/dev/null; then
    printf '%s\n' "$$" >"$LOCK_DIR/pid"
    LOCK_OWNED=1
    trap release_lock EXIT
    return 0
  fi
  if [ -f "$LOCK_DIR/pid" ]; then
    local old_pid
    old_pid=$(cat "$LOCK_DIR/pid" 2>/dev/null || true)
    if [[ "$old_pid" =~ ^[0-9]+$ ]] && ! kill -0 "$old_pid" 2>/dev/null; then
      rm -rf "$LOCK_DIR"
      if mkdir "$LOCK_DIR" 2>/dev/null; then
        printf '%s\n' "$$" >"$LOCK_DIR/pid"
        LOCK_OWNED=1
        trap release_lock EXIT
        return 0
      fi
    fi
  fi
  die "another tralala-ops run is in progress (lock $LOCK_DIR); nothing changed"
}

run_with_log() {
  mkdir -p "$STATE_DIR"
  local tee_args=(-a "$LOG_FILE")
  if tee --help 2>&1 | grep -q -- '-p'; then
    tee_args=(-p -a "$LOG_FILE")
  fi
  (
    set -o pipefail
    "$@" 2>&1 | tee "${tee_args[@]}"
  )
}

env_value() {
  local key=$1 value
  [ -f "$ENV_FILE" ] || return 1
  value=$(sed -n "s/^[[:space:]]*${key}[[:space:]]*=//p" "$ENV_FILE" | tail -n 1 | tr -d '\r')
  value=${value#"${value%%[![:space:]]*}"}
  value=${value%"${value##*[![:space:]]}"}
  case "$value" in
    \"*\" | \'*\') value=${value:1:${#value}-2} ;;
  esac
  printf '%s' "$value"
}

resolve_health_url() {
  if [ -n "$HEALTH_URL" ]; then
    return 0
  fi
  local port
  port=$(env_value TRALALA_HTTP_PORT || true)
  port=${port:-8080}
  HEALTH_URL="http://127.0.0.1:$port"
}

validate_env_file() {
  [ -f "$ENV_FILE" ] && [ -r "$ENV_FILE" ] \
    || die "$ENV_FILE is missing or unreadable; run '$ME init' first. Nothing changed"
  local secret pass lower_pass
  secret=$(env_value TRALALA_SECRET_KEY || true)
  pass=$(env_value TRALALA_BOOTSTRAP_PASSWORD || true)
  [ -n "$secret" ] || die "TRALALA_SECRET_KEY is empty in $ENV_FILE; nothing changed"
  case "$secret" in
    change-me* | CHANGE-ME* | changeme*)
      die "TRALALA_SECRET_KEY in $ENV_FILE still holds a placeholder; nothing changed"
      ;;
  esac
  [ "${#secret}" -ge 32 ] || die "TRALALA_SECRET_KEY in $ENV_FILE must be at least 32 characters; nothing changed"
  [ -n "$pass" ] || die "TRALALA_BOOTSTRAP_PASSWORD is empty in $ENV_FILE; nothing changed"
  lower_pass=$(printf '%s' "$pass" | tr '[:upper:]' '[:lower:]')
  case "$lower_pass" in
    password | change-me | changeme | tralala-dev-1)
      die "TRALALA_BOOTSTRAP_PASSWORD in $ENV_FILE holds a placeholder value; nothing changed"
      ;;
  esac
}

ensure_image_overlay() {
  mkdir -p "$STATE_DIR"
  cat >"$IMAGE_OVERLAY" <<EOF
services:
  backend:
    image: ${BACKEND_IMAGE}:\${TRALALA_IMAGE_TAG:-${RUN_TAG}}
  frontend:
    image: ${FRONTEND_IMAGE}:\${TRALALA_IMAGE_TAG:-${RUN_TAG}}
EOF
}

compose() {
  ensure_image_overlay
  local -a args=(-p "$PROJECT" --env-file "$ENV_FILE")
  local IFS=':' raw path
  for raw in $COMPOSE_FILES_SPEC; do
    [ -n "$raw" ] || continue
    case "$raw" in
      /* | [A-Za-z]:/* | [A-Za-z]:\\*) path=$raw ;;
      *) path="$REPO_ROOT/$raw" ;;
    esac
    [ -f "$path" ] || die "compose file not found: $path"
    args+=(-f "$path")
  done
  args+=(-f "$IMAGE_OVERLAY")
  (cd "$REPO_ROOT" && docker compose "${args[@]}" "$@")
}

compose_next() {
  TRALALA_IMAGE_TAG=next compose "$@"
}

service_container_id() {
  compose ps -a -q "$1" 2>/dev/null | head -n 1 || true
}

backend_running() {
  local cid status
  cid=$(service_container_id backend)
  [ -n "$cid" ] || return 1
  status=$(docker container inspect -f '{{.State.Status}}' "$cid" 2>/dev/null || true)
  [ "$status" = running ]
}

require_disk_space() {
  local target avail
  [ "$MIN_FREE_MB" -gt 0 ] 2>/dev/null || return 0
  target=$SNAPSHOT_DIR
  while [ ! -d "$target" ]; do
    local parent
    parent=$(dirname "$target")
    [ "$parent" != "$target" ] || break
    target=$parent
  done
  avail=$(df -Pm "$target" 2>/dev/null | awk 'NR==2 { print $4 }')
  if [[ "$avail" =~ ^[0-9]+$ ]] && [ "$avail" -lt "$MIN_FREE_MB" ]; then
    die "only ${avail} MB free on $target (need at least ${MIN_FREE_MB} MB); nothing changed"
  fi
}

require_compose_valid() {
  compose config -q >/dev/null || die "docker compose config validation failed; nothing changed"
}

all_images_tagged() {
  local image
  for image in "${IMAGES[@]}"; do
    docker image inspect "$image:$1" >/dev/null 2>&1 || return 1
  done
}

current_revision() {
  if [ -f "$REPO_ROOT/../REVISION" ]; then
    tr -d '\r\n' <"$REPO_ROOT/../REVISION"
    return 0
  fi
  if command -v git >/dev/null 2>&1 && git -C "$REPO_ROOT" rev-parse --verify HEAD >/dev/null 2>&1; then
    git -C "$REPO_ROOT" rev-parse HEAD
    return 0
  fi
  printf 'manual-%s' "$(date -u +%Y%m%d%H%M%S)"
}

build_stamp() {
  if [ -n "${TRALALA_BUILD:-}" ]; then
    printf '%s' "$TRALALA_BUILD"
    return 0
  fi
  if command -v git >/dev/null 2>&1 && git -C "$REPO_ROOT" rev-parse --verify HEAD >/dev/null 2>&1; then
    git -C "$REPO_ROOT" log -1 --format='%h %cs' 2>/dev/null || true
    return 0
  fi
  printf ''
}

running_sha() {
  cat "$SHA_FILE" 2>/dev/null || current_revision
}

containers_unapproved() {
  [ -f "$STARTED_FILE" ] && [ "$(cat "$STARTED_FILE" 2>/dev/null || true)" != "$(cat "$SHA_FILE" 2>/dev/null || true)" ]
}

ledger_line() {
  [ -f "$LEDGER" ] || return 0
  awk -v t="$1" '$1 == t' "$LEDGER" | tail -n 1
}

ledger_last_tag() {
  [ -f "$LEDGER" ] || return 0
  tail -n 1 "$LEDGER" | awk '{ print $1 }'
}

ledger_put() {
  mkdir -p "$STATE_DIR"
  { awk -v t="$1" '$1 != t' "$LEDGER" 2>/dev/null || true; printf '%s %s %s\n' "$1" "$2" "$3"; } >"$LEDGER.new"
  mv -f "$LEDGER.new" "$LEDGER"
}

ledger_has_snapshot() {
  awk -v s="$1" '$3 == s { found = 1 } END { exit !found }' "$LEDGER" 2>/dev/null
}

schema_fingerprint() {
  if ! backend_running; then
    printf 'none'
    return 0
  fi
  local raw
  raw=$(compose exec -T backend python - <<'PY' 2>/dev/null || true
import pathlib, sqlite3
root = pathlib.Path("/data")
rows = []
def read_ver(label, path):
    if not path.is_file():
        return
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        cur = con.execute("SELECT version_num FROM alembic_version ORDER BY version_num")
        vers = ",".join(r[0] for r in cur.fetchall())
    except sqlite3.Error:
        vers = "none"
    finally:
        con.close()
    rows.append(f"{label}={vers}")
read_ver("registry", root / "registry.sqlite")
boards = root / "boards"
if boards.is_dir():
    for d in sorted(boards.iterdir()):
        if d.is_dir():
            read_ver(f"board:{d.name}", d / "board.sqlite")
print("\n".join(rows))
PY
  )
  if [ -z "$raw" ]; then
    printf 'empty'
    return 0
  fi
  printf '%s\n' "$raw" | hash_stdin | awk '{ print substr($1, 1, 16) }'
}

prune_snapshots() {
  local keep_name=${1:-} kept=0 name
  [ -d "$SNAPSHOT_DIR" ] || return 0
  while IFS= read -r name; do
    [ -n "$name" ] || continue
    if [ "$name" = "$keep_name" ] || ledger_has_snapshot "$name"; then
      kept=$((kept + 1))
      continue
    fi
    if [ "$kept" -lt "$BACKUP_KEEP" ]; then
      kept=$((kept + 1))
      continue
    fi
    rm -rf "${SNAPSHOT_DIR:?}/${name:?}"
    echo "pruned old snapshot: $name"
  done < <(find "$SNAPSHOT_DIR" -mindepth 1 -maxdepth 1 -type d -name 'snapshot-*' ! -name '*.partial' -exec basename {} \; | sort -r)
}

take_snapshot() {
  backend_running || die "backend container is not running; cannot take online SQLite snapshot"
  mkdir -p "$SNAPSHOT_DIR"
  chmod 700 "$SNAPSHOT_DIR" 2>/dev/null || true
  find "$SNAPSHOT_DIR" -mindepth 1 -maxdepth 1 -name 'snapshot-*.partial' -exec rm -rf {} + 2>/dev/null || true

  local stamp name final partial
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  name="snapshot-$stamp"
  final="$SNAPSHOT_DIR/$name"
  partial="$final.partial"
  mkdir -p "$partial"

  if ! compose exec -T backend python - <<'PY' | tar -xf - -C "$partial"
import io, os, pathlib, sqlite3, sys, tarfile, tempfile

data_root = pathlib.Path("/data")
dbs = []
reg = data_root / "registry.sqlite"
if reg.is_file():
    dbs.append(("registry.sqlite", reg))
boards = data_root / "boards"
if boards.is_dir():
    for d in sorted(boards.iterdir()):
        b = d / "board.sqlite"
        if d.is_dir() and b.is_file():
            dbs.append((f"boards/{d.name}/board.sqlite", b))

if not dbs:
    sys.stderr.write("no sqlite databases found under /data\n")
    sys.exit(1)

with tempfile.TemporaryDirectory(prefix="tralala-snap-") as tmp:
    tmp_path = pathlib.Path(tmp)
    manifest = []
    out = tarfile.open(fileobj=sys.stdout.buffer, mode="w|")
    for rel, src in dbs:
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        src_con = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=30.0)
        dst_con = sqlite3.connect(str(dst))
        try:
            src_con.backup(dst_con)
        finally:
            dst_con.close()
            src_con.close()
        chk = sqlite3.connect(f"file:{dst}?mode=ro&immutable=1", uri=True)
        try:
            ic = [r[0] for r in chk.execute("PRAGMA integrity_check").fetchall()]
            if ic != ["ok"]:
                sys.stderr.write(f"integrity_check failed for {rel}: {ic}\n")
                sys.exit(1)
            fk = chk.execute("PRAGMA foreign_key_check").fetchall()
            if fk:
                sys.stderr.write(f"foreign_key_check failed for {rel}: {len(fk)} violations\n")
                sys.exit(1)
            try:
                ver = ",".join(r[0] for r in chk.execute("SELECT version_num FROM alembic_version ORDER BY version_num").fetchall())
            except sqlite3.Error:
                ver = "none"
        finally:
            chk.close()
        manifest.append(f"{rel}\t{dst.stat().st_size}\t{ver}")
        out.add(dst, arcname=rel)
    manifest_bytes = ("\n".join(manifest) + "\n").encode("utf-8")
    info = tarfile.TarInfo(name="manifest.tsv")
    info.size = len(manifest_bytes)
    out.addfile(info, io.BytesIO(manifest_bytes))
    out.close()
PY
  then
    rm -rf "$partial"
    die "online SQLite snapshot failed; previous snapshots left untouched"
  fi

  [ -f "$partial/manifest.tsv" ] && [ -f "$partial/registry.sqlite" ] || {
    rm -rf "$partial"
    die "snapshot incomplete (missing manifest.tsv or registry.sqlite); aborted"
  }

  mv "$partial" "$final"
  chmod 700 "$final" 2>/dev/null || true
  prune_snapshots "$name"
  printf '%s' "$name"
}

verify_snapshot() {
  local target=${1:-}
  if [ -z "$target" ]; then
    target=$(find "$SNAPSHOT_DIR" -mindepth 1 -maxdepth 1 -type d -name 'snapshot-*' ! -name '*.partial' -exec basename {} \; 2>/dev/null | sort | tail -n 1 || true)
    [ -n "$target" ] || die "no snapshots found in $SNAPSHOT_DIR"
  fi
  local snap_path="$SNAPSHOT_DIR/$target"
  [ -d "$snap_path" ] || snap_path=$target
  [ -d "$snap_path" ] || die "snapshot not found: $target"
  [ -f "$snap_path/registry.sqlite" ] || die "registry.sqlite missing in $snap_path"

  echo "verifying snapshot: $(basename "$snap_path")"
  if backend_running; then
    tar -cf - -C "$snap_path" . | compose exec -T backend python - <<'PY'
import pathlib, sqlite3, sys, tarfile, tempfile

with tempfile.TemporaryDirectory(prefix="tralala-verify-") as tmp:
    tmp_path = pathlib.Path(tmp)
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as tf:
        tf.extractall(tmp_path, filter="data")
    dbs = sorted(tmp_path.rglob("*.sqlite"))
    if not dbs:
        sys.stderr.write("no sqlite files in snapshot\n")
        sys.exit(1)
    for db in dbs:
        rel = db.relative_to(tmp_path).as_posix()
        con = sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True)
        try:
            ic = [r[0] for r in con.execute("PRAGMA integrity_check").fetchall()]
            if ic != ["ok"]:
                sys.stderr.write(f"FAIL {rel}: integrity_check={ic}\n")
                sys.exit(1)
            fk = con.execute("PRAGMA foreign_key_check").fetchall()
            if fk:
                sys.stderr.write(f"FAIL {rel}: foreign_key_check={len(fk)} violations\n")
                sys.exit(1)
            tables = con.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
            try:
                ver = ",".join(r[0] for r in con.execute("SELECT version_num FROM alembic_version ORDER BY version_num").fetchall())
            except sqlite3.Error:
                ver = "none"
            print(f"  ok   {rel} (tables={tables}, alembic={ver}, size={db.stat().st_size})")
        finally:
            con.close()
    print(f"verified {len(dbs)} SQLite databases: integrity=ok, foreign_keys=0 violations")
PY
  elif command -v python3 >/dev/null 2>&1 || command -v python >/dev/null 2>&1; then
    local py
    py=$(command -v python3 || command -v python)
    "$py" - "$snap_path" <<'PY'
import pathlib, sqlite3, sys
snap = pathlib.Path(sys.argv[1])
dbs = sorted(snap.rglob("*.sqlite"))
if not dbs:
    sys.stderr.write("no sqlite files in snapshot\n")
    sys.exit(1)
for db in dbs:
    rel = db.relative_to(snap).as_posix()
    con = sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True)
    try:
        ic = [r[0] for r in con.execute("PRAGMA integrity_check").fetchall()]
        if ic != ["ok"]:
            sys.stderr.write(f"FAIL {rel}: integrity_check={ic}\n")
            sys.exit(1)
        fk = con.execute("PRAGMA foreign_key_check").fetchall()
        if fk:
            sys.stderr.write(f"FAIL {rel}: foreign_key_check={len(fk)} violations\n")
            sys.exit(1)
        tables = con.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
        print(f"  ok   {rel} (tables={tables}, size={db.stat().st_size})")
    finally:
        con.close()
print(f"verified {len(dbs)} SQLite databases: integrity=ok, foreign_keys=0 violations")
PY
  else
    die "neither running backend container nor local python3 available for snapshot verification"
  fi
}

http_code() {
  curl -s -o /dev/null --max-time 25 -w '%{http_code}' "$1" || true
}

container_crashed() {
  local svc=$1 cid state status restarting restarts
  cid=$(service_container_id "$svc")
  [ -n "$cid" ] || return 1
  state=$(docker container inspect -f '{{.State.Status}} {{.State.Restarting}} {{.RestartCount}}' "$cid" 2>/dev/null || true)
  [ -n "$state" ] || return 1
  read -r status restarting restarts <<<"$state"
  case "$status" in
    exited | dead)
      echo "$svc: $state"
      return 0
      ;;
  esac
  if [[ "${restarts:-}" =~ ^[0-9]+$ ]] && [ "$MAX_RESTARTS" -gt 0 ] && [ "$restarts" -ge "$MAX_RESTARTS" ]; then
    echo "$svc: $state"
    return 0
  fi
  return 1
}

wait_health() {
  resolve_health_url
  local waited=0 crash=""
  until [ "$(http_code "$HEALTH_URL/api/v1/health")" = 200 ]; do
    for svc in backend frontend; do
      if crash=$(container_crashed "$svc"); then
        compose logs --tail 40 "$svc" >&2 || true
        die "container crashed before becoming healthy ($crash)"
      fi
    done
    if [ "$waited" -ge "$HEALTH_TIMEOUT" ]; then
      compose logs --tail 40 backend frontend >&2 || true
      die "health check did not return 200 at $HEALTH_URL/api/v1/health within ${HEALTH_TIMEOUT}s"
    fi
    sleep "$POLL"
    waited=$((waited + POLL))
  done
  echo "health: $HEALTH_URL/api/v1/health answers 200"
}

expect_http() {
  local name=$1 url=$2 want=$3 got
  got=$(http_code "$url")
  [ "$got" = "$want" ] || die "smoke: $name: got HTTP ${got:-none}, expected $want ($url)"
  echo "  ok   $name ($got)"
}

smoke() {
  resolve_health_url
  echo "smoke:"
  expect_http "GET /api/v1/health" "$HEALTH_URL/api/v1/health" 200
  expect_http "GET /" "$HEALTH_URL/" 200
  expect_http "GET /llms.txt" "$HEALTH_URL/llms.txt" 200
  if [ -n "$PUBLIC_HEALTH_URL" ]; then
    expect_http "public GET /api/v1/health" "$PUBLIC_HEALTH_URL/api/v1/health" 200
    expect_http "public GET /" "$PUBLIC_HEALTH_URL/" 200
  fi
}

prune_rollbacks() {
  [ -f "$LEDGER" ] || return 0
  local count remove_count tag image
  count=$(wc -l <"$LEDGER" | tr -d ' ')
  [ "$count" -gt "$KEEP_ROLLBACKS" ] || return 0
  remove_count=$((count - KEEP_ROLLBACKS))
  while read -r tag _ _; do
    [ -n "$tag" ] || continue
    for image in "${IMAGES[@]}"; do
      docker image rm "$image:$tag" >/dev/null 2>&1 || true
    done
  done < <(head -n "$remove_count" "$LEDGER")
  tail -n "$KEEP_ROLLBACKS" "$LEDGER" >"$LEDGER.new"
  mv -f "$LEDGER.new" "$LEDGER"
}

cleanup_docker() {
  local image ref tag removed=0
  docker builder prune -af --filter "until=$PRUNE_CACHE_AGE" >/dev/null 2>&1 \
    || warn "build cache could not be pruned"
  for image in "${IMAGES[@]}"; do
    while read -r ref; do
      [ -n "$ref" ] || continue
      tag=${ref#*:}
      case "$tag" in "$RUN_TAG" | "<none>") continue ;; esac
      [ -z "$(ledger_line "$tag")" ] || continue
      if docker image rm "$ref" >/dev/null 2>&1; then
        removed=$((removed + 1))
      fi
    done < <(docker image ls --format '{{.Repository}}:{{.Tag}}' "$image" 2>/dev/null || true)
  done
  docker image prune -f >/dev/null 2>&1 || warn "dangling image layers could not be pruned"
  echo "cleanup: build cache >$PRUNE_CACHE_AGE, $removed stale tags outside :$RUN_TAG and rollback ledger, dangling layers; no volume touched"
}

cmd_init() {
  require_docker
  if [ -f "$ENV_FILE" ]; then
    echo "keeping existing $ENV_FILE"
  else
    [ -f "$REPO_ROOT/.env.example" ] || die ".env.example missing in $REPO_ROOT"
    mkdir -p "$(dirname "$ENV_FILE")"
    local secret bootstrap_pass
    secret=$(generate_hex_secret)
    bootstrap_pass=$(generate_hex_secret | cut -c1-24)
    umask 077
    sed \
      -e "s|^TRALALA_SECRET_KEY=.*|TRALALA_SECRET_KEY=$secret|" \
      -e "s|^TRALALA_BOOTSTRAP_PASSWORD=.*|TRALALA_BOOTSTRAP_PASSWORD=$bootstrap_pass|" \
      "$REPO_ROOT/.env.example" >"$ENV_FILE"
    chmod 600 "$ENV_FILE" 2>/dev/null || true
    echo "created $ENV_FILE (mode 600) with generated TRALALA_SECRET_KEY and TRALALA_BOOTSTRAP_PASSWORD"
    echo "inspect TRALALA_BOOTSTRAP_PASSWORD in $ENV_FILE for first admin sign-in, then change it under Settings -> Your password"
  fi
  validate_env_file
  require_compose_valid
  echo "init ok: Compose configuration is valid. Run 'bash scripts/tralala-ops.sh deploy' to start."
}

auto_rollback() {
  local tag=$1 before_schema=$2 snap=$3 after_schema image
  echo "" >&2
  echo "$ME: deploy failed; evaluating automatic rollback to $tag" >&2
  after_schema=$(schema_fingerprint)
  if [ "$before_schema" != "none" ] && [ "$before_schema" != "$after_schema" ]; then
    echo "$ME: refusing automatic rollback: schema changed ($before_schema -> $after_schema)" >&2
    echo "$ME: restore SQLite databases from $SNAPSHOT_DIR/$snap before rolling back code (see public_docs/Operations.md#rolling-back)" >&2
    exit 1
  fi
  if ! all_images_tagged "$tag"; then
    echo "$ME: rollback images for $tag are missing; cannot roll back automatically" >&2
    exit 1
  fi
  for image in "${IMAGES[@]}"; do
    docker tag "$image:$tag" "$image:$RUN_TAG"
  done
  compose up -d --no-build --remove-orphans
  wait_health
  smoke
  rm -f "$STARTED_FILE"
  echo "$ME: rolled back to $tag and verified healthy; deploy still returns exit 1" >&2
  exit 1
}

deploy_inner() {
  require_docker
  validate_env_file
  require_disk_space
  require_compose_valid

  local new_sha prev_sha before_schema snap="" rb_tag="" stamp image
  new_sha=$(current_revision)
  prev_sha=$(running_sha)
  before_schema=$(schema_fingerprint)

  echo "=== tralala-ops deploy ($(date -u +%Y-%m-%dT%H:%M:%SZ)) ==="
  echo "revision: $new_sha (previous: $prev_sha, schema: $before_schema)"

  if backend_running; then
    snap=$(take_snapshot)
    echo "pre-deploy snapshot: $snap"
  else
    echo "pre-deploy snapshot: skipped (backend not yet running)"
  fi

  if all_images_tagged "$RUN_TAG"; then
    if containers_unapproved; then
      rb_tag=$(ledger_last_tag)
      echo "previous deploy was unapproved; preserving rollback tag ${rb_tag:-none}"
    else
      rb_tag="rollback-$(date -u +%Y%m%d-%H%M%S)-${prev_sha:0:8}"
      for image in "${IMAGES[@]}"; do
        docker tag "$image:$RUN_TAG" "$image:$rb_tag"
      done
      ledger_put "$rb_tag" "$before_schema" "${snap:-none}"
      echo "recorded rollback tag: $rb_tag"
    fi
  fi

  stamp=$(build_stamp)
  echo "building staging images (:next, build stamp: '${stamp:-unknown}')..."
  TRALALA_BUILD="$stamp" compose_next build

  for image in "${IMAGES[@]}"; do
    docker tag "$image:next" "$image:$RUN_TAG"
    docker image rm "$image:next" >/dev/null 2>&1 || true
  done

  mkdir -p "$STATE_DIR"
  printf '%s\n' "$new_sha" >"$STARTED_FILE"

  if ! (
    compose up -d --no-build --remove-orphans
    wait_health
    smoke
    if [ -n "$POST_DEPLOY_HOOK" ]; then
      echo "running post-deploy hook..."
      bash -euo pipefail -c "$POST_DEPLOY_HOOK"
    fi
  ); then
    if [ -n "$rb_tag" ]; then
      auto_rollback "$rb_tag" "$before_schema" "${snap:-none}"
    fi
    die "deploy failed and no previous rollback image was recorded"
  fi

  local after_schema
  after_schema=$(schema_fingerprint)
  printf '%s\n' "$new_sha" >"$SHA_FILE"
  printf '%s\n' "$after_schema" >"$SCHEMA_FILE"
  rm -f "$STARTED_FILE"
  prune_rollbacks
  cleanup_docker
  echo "deploy ok: revision=$new_sha schema=$after_schema"
}

cmd_deploy() {
  take_lock
  run_with_log deploy_inner
}

cmd_backup() {
  take_lock
  require_docker
  validate_env_file
  require_disk_space
  local snap
  snap=$(take_snapshot)
  echo "backup ok: $SNAPSHOT_DIR/$snap"
}

cmd_restore_verify() {
  require_docker
  verify_snapshot "${1:-}"
}

cmd_rollback() {
  take_lock
  require_docker
  validate_env_file
  local tag=${1:-} line rec_schema rec_snap live_schema image
  [ -n "$tag" ] || tag=$(ledger_last_tag)
  [ -n "$tag" ] || die "no rollback entry found in $LEDGER"
  line=$(ledger_line "$tag")
  [ -n "$line" ] || die "tag $tag is not recorded in $LEDGER"
  read -r _ rec_schema rec_snap <<<"$line"

  live_schema=$(schema_fingerprint)
  if [ "$rec_schema" != "none" ] && [ "$rec_schema" != "$live_schema" ]; then
    die "refusing rollback to $tag: live schema ($live_schema) differs from recorded schema ($rec_schema). Restore snapshot $SNAPSHOT_DIR/$rec_snap first (public_docs/Operations.md#rolling-back)"
  fi
  all_images_tagged "$tag" || die "images for rollback tag $tag are missing"

  for image in "${IMAGES[@]}"; do
    docker tag "$image:$tag" "$image:$RUN_TAG"
  done
  compose up -d --no-build --remove-orphans
  wait_health
  smoke
  rm -f "$STARTED_FILE"
  echo "rollback ok: running $tag (schema=$live_schema)"
}

cmd_check() {
  require_docker
  validate_env_file
  require_compose_valid
  resolve_health_url
  echo "project:    $PROJECT"
  echo "compose:    $COMPOSE_FILES_SPEC"
  echo "revision:   $(running_sha)"
  echo "schema:     $(schema_fingerprint)"
  echo "unapproved: $(containers_unapproved && echo yes || echo no)"
  compose ps
  wait_health
  smoke
  local latest
  latest=$(find "$SNAPSHOT_DIR" -mindepth 1 -maxdepth 1 -type d -name 'snapshot-*' ! -name '*.partial' -exec basename {} \; 2>/dev/null | sort | tail -n 1 || true)
  echo "latest snapshot: ${latest:-none}"
  echo "rollback ledger:"
  if [ -f "$LEDGER" ]; then
    cat "$LEDGER"
  else
    echo "  (empty)"
  fi
}

case "${1:-}" in
  init) [ "$#" -eq 1 ] || usage; cmd_init ;;
  deploy) [ "$#" -eq 1 ] || usage; cmd_deploy ;;
  backup) [ "$#" -eq 1 ] || usage; cmd_backup ;;
  restore-verify) [ "$#" -le 2 ] || usage; cmd_restore_verify "${2:-}" ;;
  rollback) [ "$#" -le 2 ] || usage; cmd_rollback "${2:-}" ;;
  check) [ "$#" -eq 1 ] || usage; cmd_check ;;
  *) usage ;;
esac
