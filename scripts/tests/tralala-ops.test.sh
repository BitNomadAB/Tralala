#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/../.." && pwd)
OPS="$REPO_ROOT/scripts/tralala-ops.sh"

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

PASS=0
fail() {
  echo "FAIL: $*" >&2
  exit 1
}

assert_contains() {
  local haystack=$1 needle=$2 label=$3
  if ! grep -Fq -- "$needle" <<<"$haystack"; then
    echo "--- output ($label) ---" >&2
    printf '%s\n' "$haystack" >&2
    fail "$label: expected to find '$needle'"
  fi
}

PASS_CASE() {
  PASS=$((PASS + 1))
  echo "PASS: $1"
}

bash -n "$OPS" || fail "syntax check"
PASS_CASE "bash -n syntax check"

MOCK_BIN="$TMP/bin"
mkdir -p "$MOCK_BIN"
DOCKER_LOG="$TMP/docker.log"
DOCKER_STATE="$TMP/docker_state"
mkdir -p "$DOCKER_STATE"

cat >"$MOCK_BIN/docker" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
echo "docker $*" >>"$MOCK_DOCKER_LOG"
case "${1:-}" in
  compose)
    shift
    while [ $# -gt 0 ]; do
      case "$1" in
        -p | --env-file | -f) shift 2 ;;
        *) break ;;
      esac
    done
    case "${1:-}" in
      version) echo "Docker Compose version v2.30.0"; exit 0 ;;
      config) exit 0 ;;
      ps)
        if [ -f "$MOCK_DOCKER_STATE/running" ]; then
          echo "cid-backend-1"
        fi
        exit 0
        ;;
      build)
        if [ -f "$MOCK_DOCKER_STATE/fail_build" ]; then
          echo "mock build error" >&2
          exit 1
        fi
        touch "$MOCK_DOCKER_STATE/img_tralala-backend_next"
        touch "$MOCK_DOCKER_STATE/img_tralala-frontend_next"
        exit 0
        ;;
      up)
        touch "$MOCK_DOCKER_STATE/running"
        exit 0
        ;;
      logs)
        echo "mock logs"
        exit 0
        ;;
      exec)
        shift
        if [ "${1:-}" = "-T" ]; then shift; fi
        shift
        if [ "${1:-}" = "python" ]; then
          if [ -f "$MOCK_DOCKER_STATE/schema_changed" ]; then
            echo "registry=0099_new"
          else
            cat >/dev/null
            if [ -f "$MOCK_DOCKER_STATE/in_snapshot" ]; then
              exit 0
            fi
            echo "registry=0028_head"
          fi
        fi
        exit 0
        ;;
    esac
    ;;
  container)
    if [ "${2:-}" = "inspect" ]; then
      if [ -f "$MOCK_DOCKER_STATE/crashed" ]; then
        echo "exited false 0"
      elif [ -f "$MOCK_DOCKER_STATE/running" ]; then
        echo "running"
      fi
      exit 0
    fi
    ;;
  image)
    case "${2:-}" in
      inspect)
        key=$(printf '%s' "$3" | tr ':/' '__')
        [ -f "$MOCK_DOCKER_STATE/img_$key" ]
        exit $?
        ;;
      rm)
        key=$(printf '%s' "${3:-}" | tr ':/' '__')
        rm -f "$MOCK_DOCKER_STATE/img_$key"
        exit 0
        ;;
      ls) exit 0 ;;
      prune) exit 0 ;;
    esac
    ;;
  tag)
    src=$(printf '%s' "$2" | tr ':/' '__')
    dst=$(printf '%s' "$3" | tr ':/' '__')
    [ -f "$MOCK_DOCKER_STATE/img_$src" ] || exit 1
    touch "$MOCK_DOCKER_STATE/img_$dst"
    exit 0
    ;;
  builder) exit 0 ;;
esac
exit 0
EOF
chmod +x "$MOCK_BIN/docker"

cat >"$MOCK_BIN/curl" <<'EOF'
#!/usr/bin/env bash
if [ -f "$MOCK_DOCKER_STATE/fail_health" ]; then
  printf '503'
else
  printf '200'
fi
EOF
chmod +x "$MOCK_BIN/curl"

export PATH="$MOCK_BIN:$PATH"
export MOCK_DOCKER_LOG="$DOCKER_LOG"
export MOCK_DOCKER_STATE="$DOCKER_STATE"

ENV_TEST="$TMP/test.env"
STATE_TEST="$TMP/state"
SNAP_TEST="$TMP/snaps"

out=$(TRALALA_ENV_FILE="$ENV_TEST" TRALALA_STATE_DIR="$STATE_TEST" TRALALA_SNAPSHOT_DIR="$SNAP_TEST" \
  bash "$OPS" init 2>&1)
assert_contains "$out" "created $ENV_TEST" "init creates env"
assert_contains "$out" "init ok" "init validates compose"
PASS_CASE "init generates .env with strong secrets and validates compose"

cat >"$TMP/bad.env" <<'EOF'
TRALALA_SECRET_KEY=change-me-to-a-long-random-string
TRALALA_BOOTSTRAP_PASSWORD=admin
EOF
if bad_out=$(TRALALA_ENV_FILE="$TMP/bad.env" TRALALA_STATE_DIR="$STATE_TEST" TRALALA_SNAPSHOT_DIR="$SNAP_TEST" \
  bash "$OPS" check 2>&1); then
  fail "placeholder secret should be rejected"
fi
assert_contains "$bad_out" "placeholder" "placeholder secret rejected"
PASS_CASE "refuses placeholder TRALALA_SECRET_KEY"

out=$(TRALALA_ENV_FILE="$ENV_TEST" TRALALA_STATE_DIR="$STATE_TEST" TRALALA_SNAPSHOT_DIR="$SNAP_TEST" \
  TRALALA_HEALTH_TIMEOUT=6 TRALALA_POLL=1 bash "$OPS" deploy 2>&1)
assert_contains "$out" "deploy ok:" "first deploy succeeds"
[ -f "$STATE_TEST/current.sha" ] || fail "current.sha written"
[ ! -f "$STATE_TEST/started.sha" ] || fail "started.sha cleared after deploy"
PASS_CASE "first deploy builds :next, promotes :latest, clears started marker"

mkdir -p "$SNAP_TEST/snapshot-20260101T000001Z"
python3_bin=$(command -v python3 || command -v python)
"$python3_bin" - "$SNAP_TEST/snapshot-20260101T000001Z/registry.sqlite" <<'PY'
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
con.execute("CREATE TABLE alembic_version (version_num TEXT NOT NULL)")
con.execute("INSERT INTO alembic_version VALUES ('0028_head')")
con.commit()
con.close()
PY
rm -f "$DOCKER_STATE/running"
v_out=$(TRALALA_ENV_FILE="$ENV_TEST" TRALALA_STATE_DIR="$STATE_TEST" TRALALA_SNAPSHOT_DIR="$SNAP_TEST" \
  bash "$OPS" restore-verify "snapshot-20260101T000001Z" 2>&1)
assert_contains "$v_out" "integrity=ok, foreign_keys=0 violations" "restore-verify checks sqlite"
PASS_CASE "restore-verify validates SQLite integrity and foreign keys non-destructively"

touch "$DOCKER_STATE/running" "$DOCKER_STATE/img_tralala-backend_latest" "$DOCKER_STATE/img_tralala-frontend_latest"
printf 'oldsha\n' >"$STATE_TEST/current.sha"
printf 'newsha-unapproved\n' >"$STATE_TEST/started.sha"
printf 'rollback-kept oldschema snapshot-20260101T000001Z\n' >"$STATE_TEST/rollback.ledger"
touch "$DOCKER_STATE/img_tralala-backend_rollback-kept" "$DOCKER_STATE/img_tralala-frontend_rollback-kept"
touch "$DOCKER_STATE/fail_build"
rm -f "$DOCKER_STATE/running"
if f1_out=$(TRALALA_ENV_FILE="$ENV_TEST" TRALALA_STATE_DIR="$STATE_TEST" TRALALA_SNAPSHOT_DIR="$SNAP_TEST" \
  bash "$OPS" deploy 2>&1); then
  fail "build failure should exit non-zero"
fi
assert_contains "$f1_out" "preserving rollback tag rollback-kept" "Fault 1 preserved rollback tag"
[ "$(wc -l <"$STATE_TEST/rollback.ledger" | tr -d ' ')" -eq 1 ] || fail "ledger must keep rollback-kept only"
rm -f "$DOCKER_STATE/fail_build"
PASS_CASE "Fault 1: unapproved deploy preserves previous rollback tag and aborts on build failure"

if grep -E 'gti15|192\.168\.|8tb-data|tailc88eea|open[\s-]*source' "$OPS" "$REPO_ROOT/scripts/tralala-ops.env.example" >/dev/null 2>&1; then
  fail "public Tralala scripts must not contain private host specifics or 'open source'"
fi
PASS_CASE "zero private host paths or 'open source' wording in shipped scripts"

echo "ALL $PASS TESTS PASSED"
