#!/usr/bin/env bash
# test_spawn_survives_reap.sh — #1291: a job a lane starts "detached" (setsid/nohup) is killed the moment the lane parks: ending a session
# (proc_sweep_session: tmux_sess_kill, stats_sweep_ended, the headless sweep) kills every process carrying the lane's HARNESS_SESSION and the
# pane's whole process tree — under a `bwrap --unshare-pid` lane wrapper that includes the namespace's init and everything orphaned to it.
# `harness-wait spawn` has the ENGINE (spawn_tick, a worker on the host) start the job: no HARNESS_SESSION, outside the pane tree. This runs a
# simulated lane (plain, and under bwrap --unshare-pid where bwrap works), starts one job each way, ends the session the way the engine does,
# and checks the plain job died (the cause, pinned) and the spawned one finished, rc file and done file written, no HARNESS_SESSION in its env.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
source "$HERE/helpers.sh"; unset_inherited_config
source "$ROOT/scripts/lib.sh"
make_env
WL="$ROOT/scripts/waitlib.py"
command -v setsid >/dev/null || { echo "  skip: no setsid"; exit 0; }
[[ -r /proc/self/environ ]] || { echo "  skip: no /proc"; exit 0; }
unset HARNESS_SESSION HARNESS_WAIT_FILE
export HARNESS_SWEEP_GRACE=1
log(){ echo "$*" >> "$RUN_DIR/engine.log"; }
session_live(){ [[ "$1" == "$LIVE_SESS" ]]; }
T="$(mktemp -d)"; tmp_track "$T"
trap 'for f in "$T"/*.pid; do p="$(cat "$f" 2>/dev/null)"; [[ $p =~ ^[0-9]+$ ]] && (( p > 1 )) && kill -KILL "$p" 2>/dev/null; done; rm -rf "$T"; tmp_cleanup' EXIT

# lane <name> <uuid> [wrapper…] — a simulated lane: a bash that starts a plain setsid/nohup job and `harness-wait spawn`s another, with
# HARNESS_SESSION=<uuid> in its environment, then idles (a pane's claude). Its pid is the "pane pid" (the wrapper's, under bwrap).
lane(){ local name="$1" u="$2"; shift 2
  cat > "$T/$name.lane.sh" <<EOF
#!/usr/bin/env bash
cd "$T"
setsid nohup bash -c 'sleep 4; echo plain > "$T/$name.plain.rc"' >/dev/null 2>&1 </dev/null &
python3 "$WL" spawn --log "$T/$name.job.log" --rc-file "$T/$name.job.rc" --done "$T/$name.job.done" --timeout-s 60 \
  -- bash -c 'sleep 4; echo "SESSION=[\${HARNESS_SESSION:-}] WAITFILE=[\${HARNESS_WAIT_FILE:-}]" > "$T/$name.job.env"' > "$T/$name.spawn.out" 2>&1
echo spawned > "$T/$name.spawned"
exec sleep 600
EOF
  HARNESS_SESSION="$u" HARNESS_WAIT_FILE="$RUN_DIR/$name.wait" "$@" bash "$T/$name.lane.sh" >/dev/null 2>&1 </dev/null &
  echo $! > "$T/$name.pid"; }
# serve <name> — what the worker tick does: spawn_tick, until the lane's spawn has returned
serve(){ local i; for (( i = 0; i < 100; i++ )); do spawn_tick; [[ -e "$T/$1.spawned" ]] && return 0; sleep 0.2; done; return 1; }
# reap <pid> — the engine ends the session: the pane tree collected BEFORE the kill, then proc_sweep_session
reap(){ local u="$1" pane="$2" tree; tree="$(proc_descendants "$pane")"; proc_sweep_session "$u" "$pane" $tree; }
wait_for(){ local i; for (( i = 0; i < 100; i++ )); do [[ -e "$1" ]] && return 0; sleep 0.2; done; return 1; }

run_case(){ local name="$1" label="$2"; shift 2; local u; u="$(new_uuid)"; LIVE_SESS="$name"
  echo "=== $label ==="
  lane "$name" "$u" "$@"
  assert_ok "the lane's spawn is served by the engine tick and returns" serve "$name"
  assert_ok "...the spawn printed a job id and a host pid" grep -q 'spawned job .* host pid [0-9]' "$T/$name.spawn.out"
  sleep 0.5
  reap "$u" "$(cat "$T/$name.pid")"
  assert_no "the lane itself is gone after the sweep" proc_alive "$(cat "$T/$name.pid")"
  sleep 5
  assert_ok "the SPAWNED job survived the session's end: its rc file is written" wait_for "$T/$name.job.rc"
  assert_eq "$(cat "$T/$name.job.rc" 2>/dev/null)" "0" "...with exit code 0"
  assert_ok "...and its done file, after the rc file" test -e "$T/$name.job.done"
  assert_eq "$(cat "$T/$name.job.env" 2>/dev/null)" "SESSION=[] WAITFILE=[]" "...its environment has no HARNESS_SESSION (and none of the lane's wait file)"
  assert_no "a plain setsid nohup job from the same lane (HARNESS_SESSION inherited) WAS killed: the cause, pinned" test -e "$T/$name.plain.rc"
}

run_case plain "1. a lane in the tmux pane's tree, no pid namespace"
if bwrap --dev-bind / / --unshare-pid --proc /proc true >/dev/null 2>&1; then
  run_case bw "2. the lane under bwrap --dev-bind / / --unshare-pid --proc /proc (the host's lane wrapper)" bwrap --dev-bind / / --unshare-pid --proc /proc
else
  echo "  skip: bwrap --unshare-pid does not work here"
fi

echo "=== 3. a request of a session that is not live is refused, not run ==="
LIVE_SESS="other"; rm -rf "$RUN_DIR/spawn"
HARNESS_WAIT_FILE="$RUN_DIR/ghost.wait" python3 "$WL" spawn --log "$T/ghost.log" --timeout-s 15 -- touch "$T/ghost.ran" > "$T/ghost.out" 2>&1 &
gp=$!; for (( i = 0; i < 40; i++ )); do spawn_tick; kill -0 "$gp" 2>/dev/null || break; sleep 0.2; done; wait "$gp"; grc=$?
assert_eq "$([[ $grc -ne 0 ]] && echo refused)" "refused" "spawn fails for a session the engine does not know"
assert_ok "...saying why" grep -q 'not a live lane' "$T/ghost.out"
assert_no "...and the command never ran" test -e "$T/ghost.ran"

echo "=== 4. wired in: the pool's chores run it; docs and prompt name it ==="
assert_ok "worker_chores runs spawn_tick" grep -q 'spawn_tick' "$ROOT/scripts/pool-worker.sh"
finish || rc=1
exit ${rc:-0}
