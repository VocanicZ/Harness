#!/usr/bin/env bash
# test_roll_down_fleet.sh — #1270: a roll (`harness update` -> fleet-migrate --all, supervise) never changes a fleet's run status.
# A host reboot / crash / OOM leaves run/worker-*.pid naming dead pids (`harness stop`, which removes them, never ran). The roll read
# every dead pid file as "relaunch this worker" and started a fleet that had been DOWN.
#   1. every pid file dead at entry -> no `harness start`, the fleet stays down
#   2. ...the same through `fleet-migrate --all` (what `harness update` runs)
#   3. a live old-engine worker -> stopped and the fleet started again (the roll itself still works)
#   4. ROLL_RELAUNCH=1 (the caller stopped the workers itself just before) -> started
# `harness start` is a stub that records its call; the real fleet_roll / fleet-migrate run. No tmux, no claude, no gh.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
unset ENGINE_DIR STATE_DIR
source "$HERE/helpers.sh"
unset_inherited_config
REAL="$(cd "$HERE/.." && pwd)"
ROOT="$(mktemp -d)"; tmp_track "$ROOT"
pin_host_home "$ROOT/host"
export HARNESS_GH_RATE_GUARD=0 HARNESS_EVENTS_FILE="$ROOT/events.jsonl"
mkdir -p "$HARNESS_FLEETS_DIR"

# the engine under test: a copy of this one whose bin/harness is a stub recording `harness --state-dir <dir> start`
ENG="$ROOT/engine"; mkdir -p "$ENG/bin"; cp -r "$REAL/scripts" "$REAL/prompts" "$ENG/"; [[ -f $REAL/VERSION ]] && cp "$REAL/VERSION" "$ENG/"
STUB="$ENG/bin/harness"; export START_LOG="$ROOT/start.log"
printf '#!/usr/bin/env bash\necho "$2 $3" >> "$START_LOG"\n' > "$STUB"; chmod +x "$STUB"
# fleet <name> — a one-repo fleet registered on the host, with a worker pid file naming a dead pid; prints its .harness dir
fleet(){ local d="$ROOT/$1/.harness"; mkdir -p "$d/run"
  printf ': "${HARNESS_UNIT:=main}"\n: "${HARNESS_REPO:=acme/%s}"\n: "${HARNESS_SESS_PREFIX:=%s}"\n' "$1" "$1" > "$d/config"
  printf '{"prefix": "%s", "project": "%s", "run_dir": "%s/run", "slugs": [], "started_at": 1}' "$1" "$d" "$d" > "$HARNESS_FLEETS_DIR/$1.json"
  ( exit 0 ) & local dead=$!; wait "$dead" 2>/dev/null; echo "$dead" > "$d/run/worker-1.pid"
  echo "$d"; }
roll(){ ( unset_inherited_config; source "$ENG/scripts/portable.sh"; source "$ENG/scripts/roll.sh"; fleet_roll "$1" "$ENG" "$STUB" 0 ) >/dev/null 2>&1; }
started(){ grep -c "^$1 start\$" "$START_LOG" 2>/dev/null || true; }

echo "=== 1. every pid file dead (reboot): the roll leaves the fleet down ==="
: > "$START_LOG"; A="$(fleet a)"
roll "$A"
assert_eq "$(started "$A")" "0" "no harness start for a fleet with no live worker"

echo "=== 2. the same through fleet-migrate --all (harness update) ==="
: > "$START_LOG"
( unset_inherited_config; unset STATE_DIR; ENGINE_DIR="$ENG" bash "$ENG/scripts/fleet-migrate.sh" --all ) >/dev/null 2>&1
assert_eq "$(started "$A")" "0" "harness update does not start a fleet that was down"

echo "=== 3. a live old-engine worker: stopped, then the fleet is started again ==="
: > "$START_LOG"
( cd "$ROOT" && ENGINE_DIR="$ROOT/old-engine" exec sleep 600 ) >/dev/null 2>&1 & OLD=$!; echo "$OLD" > "$A/run/worker-1.pid"
sleep 0.3   # let it exec, so the roll reads ITS environment
roll "$A"
assert_no "the old-engine worker is stopped" kill -0 "$OLD"
assert_eq "$(started "$A")" "1" "...and the running fleet is started on the new engine"

echo "=== 4. ROLL_RELAUNCH=1: the caller stopped the workers itself, so they come back ==="
: > "$START_LOG"; B="$(fleet b)"
( unset_inherited_config; source "$ENG/scripts/portable.sh"; source "$ENG/scripts/roll.sh"; ROLL_RELAUNCH=1 fleet_roll "$B" "$ENG" "$STUB" 0 ) >/dev/null 2>&1
assert_eq "$(started "$B")" "1" "ROLL_RELAUNCH=1 starts the fleet"

finish
