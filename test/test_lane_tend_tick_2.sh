#!/usr/bin/env bash
# test_lane_tend_tick_2.sh — second half of test_lane_tend_tick.sh (#1283: split out of it so each file finishes under the per-test cap on
# Windows, where process starts are ~20x slower than on Linux): the sections for the backoff and the tick knobs.
#   9. #721: an idle lane whose goal stays pending backs the goal check off
#  10. #782: a HARNESS_TEND_TICK / HARNESS_TEND_IDLE_TICKS that is not a number falls back to the default and warns once
#  11. #799: TEND_TICK=0 is 'tend every POLL'
#  12. #883: a reap found by the FULL step does not sleep POLL before the next step
# Real worker_step / worker_tend over a stubbed tmux, gh and clock; its setup helpers are copied from test_lane_tend_tick.sh.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/../scripts/lib.sh"; source "$HERE/../scripts/drive.sh"
_HARNESS_LIB_SOURCED=1 _HARNESS_DRIVE_SOURCED=1
source "$HERE/../scripts/pool-worker.sh"; source "$HERE/helpers.sh"
FIX="$HERE/fixtures/cli/claude"

restore(){ source "$HERE/../scripts/lib.sh"; source "$HERE/../scripts/drive.sh"; source "$HERE/../scripts/pool-worker.sh"; }
setup(){  # [poll]
  restore; make_env
  HARNESS_REPO="acme/widget"; HARNESS_OWNER=acme; HARNESS_SESS_PREFIX=hz; HARNESS_UNIT=""
  POOL=1; POLL="${1:-300}"; HARNESS_TEND_TICK=15; HARNESS_TEND_IDLE_TICKS=3; HARNESS_USE_POLLER=0
  HARNESS_DISPATCH_WAKE=0   # #1183: this file pins the POLL / short-tick cadence (one `sleep <POLL>` per idle step); test_dispatch_wake.sh covers the interruptible nap
  HARNESS_CHECKOUT="$RUN_DIR/co"; mkdir -p "$HARNESS_CHECKOUT"
  export HARNESS_AUTONOMOUS=true HARNESS_MODE=issue-only HARNESS_POOL_TAKES_BUGS=0 HARNESS_CLI=claude HARNESS_CI_GATE=0
  WORKTREES_DIR="$RUN_DIR/wt"; mkdir -p "$WORKTREES_DIR"
  CALLS="$RUN_DIR/calls"; : > "$CALLS"; LIVE="$RUN_DIR/live"; : > "$LIVE"; PANE="$RUN_DIR/pane"; GH_RUNNING="$RUN_DIR/gh_running"; rm -f "$GH_RUNNING"
  export CALLS LIVE; NOW=1000; _LAST_FULL=
  log(){ :; }; stats_sess_event(){ echo "event $1 $2" >> "$CALLS"; }
  sess_live(){ grep -qxF "$1" "$LIVE"; }; session_live(){ sess_live "$1"; }
  sess_capture(){ cat "$PANE"; }
  sess_pane_pid(){ echo 4242; }
  lane_has_gh(){ [[ -f "$GH_RUNNING" ]]; }
  cli_kill(){ echo "kill $1" >> "$CALLS"; grep -vxF "$1" "$LIVE" > "$LIVE.n"; mv "$LIVE.n" "$LIVE"; }
  check_session_goal(){ echo "goal $1" >> "$CALLS"; if [[ -f "$RUN_DIR/$1.satisfied" ]]; then
      stats_sess_event "$1" goal_satisfied; cli_kill "$1"; rm -f "$RUN_DIR/$1.goal"; fi; }
  watchdog_session(){ echo "watchdog $1" >> "$CALLS"; }
  reap_impl_lane(){ session_live "$(sess_impl "$UNIT" "$1")" && return 1; echo "reap impl-$1" >> "$CALLS"; return 0; }
  reap_orch_lane(){ session_live "$(sess_orch "$UNIT" "$1")" && return 1; echo "reap orch-$1" >> "$CALLS"; return 0; }
  # the step's other parts: counted, not run
  roots_check(){ :; }; gc_orphan_goals(){ :; }; gh_rate_wait(){ :; }; usage_watch(){ :; }; snapshot_gate(){ return 0; }
  worker_chores(){ echo "chores@$NOW" >> "$CALLS"; }
  worker_tick(){ echo "tick@$NOW" >> "$CALLS"; return 1; }
  sleep(){ echo "sleep $1" >> "$CALLS"; NOW=$(( NOW + $1 )); }
  date(){ if [[ "${1:-}" == +%s ]]; then echo "$NOW"; else command date "$@"; fi; }
  cli_done(){ [[ ! -f "$1/.loop" ]]; }
  fleet_ctx; mkdir -p "$CLAIMS_DIR"
}
own(){ # <key> <session> <goal> — the worker W1 holds a claim on a live lane
  echo "$2" >> "$LIVE"; echo "$3" > "$RUN_DIR/$2.goal"; mkdir -p "$RUN_DIR/$2.d/"; echo "$RUN_DIR/$2.d" > "$RUN_DIR/$2.wd"
  lane_claim_write "$1" W1 "${3/#/}" "$2" "-"; }
count(){ grep -c "^$1" "$CALLS"; }
# Real captures, unmodified (#668): every Claude Code pane shows `← 1 agent` in its footer, a sub-agent running or not.
busy(){ cp "$FIX/busy-spinner.txt" "$PANE"; }; idle(){ cp "$FIX/idle.txt" "$PANE"; }
idle_agent(){ cp "$FIX/idle-subagent-running.txt" "$PANE"; }   # at its prompt, a background sub-agent running
idle_agent_done(){ cp "$FIX/idle-subagent-done.txt" "$PANE"; }   # the same lane after the sub-agent ended (its old Waiting line is in the scrollback)


echo "=== 9. #721: an idle lane whose goal stays pending backs the goal check off ==="
setup 300; S=hz-main-i5; own impl-5 "$S" IMPL:5; idle   # the goal never lands: check_session_goal is only counted
for i in 1 2 3 4; do TEND_FAST=1 worker_tend W1; [[ $i == 1 ]] && assert_eq "$(count goal)" "1" "the first idle tick still checks (goal_satisfied within 30s)"; done
assert_eq "$(count goal)" "3" "ticks 1-4 idle: checks on ticks 1, 2 and 4 (doubling gap)"
for i in $(seq 5 40); do TEND_FAST=1 worker_tend W1; done   # 40 ticks of 15s = 10 minutes idle
G="$(count goal)"
assert_ok "10 idle minutes, goal pending: at most 8 checks, not 40 ($G)" test "$G" -le 8
assert_ok "... but not starved: at least 5 ($G)" test "$G" -ge 5
for i in $(seq 41 100); do TEND_FAST=1 worker_tend W1; done
assert_ok "the gap is capped at POLL: 100 ticks never wait more than 20 ticks between checks" test "$(( $(count goal) - G ))" -ge 3
echo "-- a busy pane resets the backoff: the next idle tick checks at once"
G="$(count goal)"; busy; TEND_FAST=1 worker_tend W1; idle; TEND_FAST=1 worker_tend W1
assert_eq "$(( $(count goal) - G ))" "1" "busy then idle: first idle tick checks again"
TEND_FAST=1 worker_tend W1; assert_eq "$(( $(count goal) - G ))" "2" "... and the second one, the gap restarting at one tick"
echo "-- DECOMPOSE backs off too, from its first eligible tick"
setup 300; S=hz-main-p41; own orch-41 "$S" DECOMPOSE:41; touch "$RUN_DIR/$S.d/.loop"; idle
for i in $(seq 1 12); do TEND_FAST=1 worker_tend W1; done
assert_eq "$(count goal)" "4" "12 idle ticks: checks on ticks 3, 4, 6, 10 (idle guard, then doubling)"
echo "-- POLL at the short tick: no backoff room, every tick checks"
setup 15; S=hz-main-i5; own impl-5 "$S" IMPL:5; idle
for i in 1 2 3 4; do TEND_FAST=1 worker_tend W1; done
assert_eq "$(count goal)" "4" "cap is 1 tick when POLL <= the tick"
echo "-- the backoff state is one file, removed with the idle count"
setup; S=hz-main-i5; own impl-5 "$S" IMPL:5; idle; TEND_FAST=1 worker_tend W1; busy; TEND_FAST=1 worker_tend W1
assert_ok "busy tick removes .idleticks (and the backoff with it)" test ! -f "$RUN_DIR/$S.idleticks"

echo "=== 10. #782: a HARNESS_TEND_TICK / HARNESS_TEND_IDLE_TICKS that is not a number falls back to the default and warns once ==="
for bad in abc 15s -5 ""; do
  setup 300; S=hz-main-i5; own impl-5 "$S" IMPL:5; busy
  log(){ echo "log $*" >> "$CALLS"; }
  HARNESS_TEND_TICK="$bad"; worker_step W1 >/dev/null 2>&1; rc=$?; worker_step W1 >/dev/null 2>&1
  assert_eq "$rc" "1" "TEND_TICK='$bad': the first step runs through to the (stubbed idle) claim step — the worker survives"
  assert_eq "$HARNESS_TEND_TICK" "15" "TEND_TICK='$bad': falls back to 15"
  assert_eq "$(grep -c "^log WARN HARNESS_TEND_TICK='$bad' is not a non-negative integer" "$CALLS")" "1" "TEND_TICK='$bad': one warning naming knob and value"
  assert_eq "$(grep -c "^sleep 15$" "$CALLS")" "2" "TEND_TICK='$bad': an owner of a live lane tends on the 15s tick"
  setup; S=hz-main-p41; own orch-41 "$S" DECOMPOSE:41; touch "$RUN_DIR/$S.satisfied" "$RUN_DIR/$S.d/.loop"; idle
  log(){ echo "log $*" >> "$CALLS"; }
  HARNESS_TEND_IDLE_TICKS="$bad"; worker_step W1 >/dev/null 2>&1; worker_step W1 >/dev/null 2>&1
  assert_eq "$HARNESS_TEND_IDLE_TICKS" "3" "IDLE_TICKS='$bad': falls back to 3"
  assert_eq "$(grep -c "^log WARN HARNESS_TEND_IDLE_TICKS='$bad' is not a non-negative integer" "$CALLS")" "1" "IDLE_TICKS='$bad': one warning naming knob and value"
done
echo "-- 0 and valid values are kept, silently"
setup; log(){ echo "log $*" >> "$CALLS"; }
HARNESS_TEND_TICK=0; HARNESS_TEND_IDLE_TICKS=0; tend_knobs
assert_eq "$HARNESS_TEND_TICK/$HARNESS_TEND_IDLE_TICKS" "0/0" "0 keeps its meaning"
HARNESS_TEND_TICK=007; HARNESS_TEND_IDLE_TICKS=20; tend_knobs
assert_eq "$HARNESS_TEND_TICK/$HARNESS_TEND_IDLE_TICKS" "7/20" "valid values kept (leading zeros read as decimal)"
assert_eq "$(count log)" "0" "...no warning"
for big in 9223372036854775807 9223372036854775808 99999999999999999999 18446744073709551616 86401; do
  setup; S=hz-main-p41; own orch-41 "$S" DECOMPOSE:41; touch "$RUN_DIR/$S.satisfied" "$RUN_DIR/$S.d/.loop"; idle
  log(){ echo "log $*" >> "$CALLS"; }
  HARNESS_TEND_IDLE_TICKS="$big"; tend_knobs
  assert_eq "$HARNESS_TEND_IDLE_TICKS" "3" "#800: IDLE_TICKS='$big' is too large: falls back to 3 (no wrap to 0 / negative)"
  assert_eq "$(grep -c "^log WARN HARNESS_TEND_IDLE_TICKS='$big' is not a non-negative integer" "$CALLS")" "1" "#800: IDLE_TICKS='$big': one warning naming knob and value"
done
HARNESS_TEND_IDLE_TICKS=86400; tend_knobs; assert_eq "$HARNESS_TEND_IDLE_TICKS" "86400" "#800: the cap itself is kept"

echo "=== 11. #799: TEND_TICK=0 (or an overflow to <= 0) is 'tend every POLL': an owner of a live lane sleeps POLL, never sleep 0 ==="
for v in 0 18446744073709551616; do
  setup 300; S=hz-main-i5; own impl-5 "$S" IMPL:5; busy
  HARNESS_TEND_TICK="$v"; for i in 1 2 3; do worker_step W1 >/dev/null 2>&1; done
  assert_eq "$(grep -c "^sleep 300$" "$CALLS")" "3" "TEND_TICK=$v: three idle steps sleep POLL each"
  assert_eq "$(grep -Ec "^sleep (0|-)" "$CALLS")" "0" "TEND_TICK=$v: no sleep 0 / negative sleep"
  assert_eq "$(count chores)" "3" "TEND_TICK=$v: full steps, one per POLL"
  assert_eq "$NOW" "1900" "TEND_TICK=$v: the clock advances POLL per step"
done
echo "-- an overflow to a negative: the first step sleeps POLL (no failing negative sleep); #782 then replaces it with 15"
setup 300; S=hz-main-i5; own impl-5 "$S" IMPL:5; busy
HARNESS_TEND_TICK=9223372036854775808; worker_step W1 >/dev/null 2>&1
assert_eq "$(tail -1 "$CALLS")" "sleep 300" "TEND_TICK=2^63: sleeps POLL, not a negative number"

echo "=== 12. #883: a reap found by the FULL step does not sleep POLL before the next step ==="
# The full step runs chores, then tend: a lane its tend reaps frees a slotless chore (CLOSE_PRD) that those chores already missed.
setup 300; S=hz-main-i5; own impl-5 "$S" IMPL:5; idle; touch "$RUN_DIR/$S.satisfied"
worker_step W1 >/dev/null   # first step is full: chores, tend reaps (the goal check is not idle-gated), tick finds nothing (rc 1)
assert_ok "the full step's tend reaped the lane" grep -q "^reap impl-5" "$CALLS"
assert_eq "$(grep -c "^sleep 300$" "$CALLS")" "0" "no POLL sleep after the reap"
REAP_AT="$NOW"; C0="$(count chores)"
worker_step W1 >/dev/null   # the follow-up: a full step at once, running the chores again
assert_eq "$(( $(count chores) - C0 ))" "1" "the follow-up step ran the chores again"
LAST_CH="$(grep '^chores@' "$CALLS" | tail -1)"; LAST_CH="${LAST_CH#chores@}"
assert_ok "... within 30s of the reap, so a slotless CLOSE_PRD lands in time ($((LAST_CH - REAP_AT))s after)" test "$((LAST_CH - REAP_AT))" -le 30
assert_eq "$(tail -1 "$CALLS")" "sleep 300" "nothing to do after the follow-up: an idle worker sleeps POLL as before"
C1="$(count chores)"; worker_step W1 >/dev/null
assert_eq "$(grep -c "^sleep 300$" "$CALLS")" "2" "no back-to-back loop: each further idle step sleeps POLL"
assert_eq "$(( $(count chores) - C1 ))" "1" "... one full step each"
echo "-- a reap while the worker still owns another lane keeps the short tick"
setup 300; S=hz-main-i5; own impl-5 "$S" IMPL:5; idle; touch "$RUN_DIR/$S.satisfied"
S2=hz-main-i6; own impl-6 "$S2" IMPL:6; busy_one(){ :; }
worker_step W1 >/dev/null
assert_eq "$(tail -1 "$CALLS")" "sleep 15" "another lane live: tends it on the short tick, no POLL"

finish
