#!/usr/bin/env bash
# lock.sh — the C:\hx-lock lock (#479, PRD #475 "The winsma lock"). Sourced by winsma.sh; needs common.sh.
#   WS_POLL         seconds between polls while someone else holds it (default 300, the rule)
#   WS_STALE_SEC    heartbeat age past which a lock MAY be broken (default 1800)
#   WS_LOCK_TIMEOUT seconds to wait at most (default 0 = as long as it takes)
#   WS_HOLD_MAX     seconds one acquisition may run commands while another lane is queued (default 5400): past it
#                   `exec` refuses to START a command, so the holder releases and re-queues (#1033)
#   WS_HOLD_HARD    seconds past which the queue's first lane may break even a LIVE holder (default 3x WS_HOLD_MAX, 0 = never)
#   WS_POLL_MIN     the lowest poll honoured (default 300, the rule): a lane's WS_POLL below it is clamped to it (#1040). A TEST SEAM:
#                   only the unit tests lower it
#   WS_IDLE_MAX     seconds a holder's lane may sit idle (its turn ended, its session gone) before a queued waiter releases the lock (default 600, #1040)
#   WS_PROTO        the lock protocol this client speaks (default 2 = the FIFO queue, #1033); a test seam for an older client (#1041)
#   WS_OWNER_LIVE_CMD  test seam: `<session> <host_pid>` exits 0 while the owner lane is live on this host
#   WS_OWNER_ACTIVE_CMD test seam: `<session> <host_pid>` exits 0 while the owner lane's session is WORKING (mid-turn)
# A lane that finds the lock held WAITS. It never labels itself agent-paused (that trips the #417 self-park
# nudge and checkpoint churn): the winsma-heavy tasks are chained with `Blocked by` to keep waits rare.
# A long wait does not have to hold a pool slot: `winsma.sh park` (park.sh, #1034) keeps the ticket, labels the issue waiting-winsma and ends
# the session; the engine re-dispatches it as a resume once the ticket is next.
ws_owner_live(){ local session="$1" pid="$2"
  if [[ -n "${WS_OWNER_LIVE_CMD:-}" ]]; then $WS_OWNER_LIVE_CMD "$session" "$pid"; return; fi
  # pid 0 and 1 never identify a lane (#1273): inside a lane's pid namespace (bwrap --unshare-pid) pid 1 is the sandbox init, so kill -0 1 always
  # succeeds; a pid recorded in another namespace means nothing. Unknown, not live: fall through to the session check.
  [[ "$pid" =~ ^[0-9]+$ ]] && (( 10#$pid > 1 )) && kill -0 "$pid" 2>/dev/null && return 0
  [[ -n "$session" && "$session" != - ]] && command -v tmux >/dev/null 2>&1 && tmux has-session -t "$session" 2>/dev/null && return 0
  return 1; }
# ws_owner_active <session> <host_pid> — the lane's session is mid-turn (#1040). A lane that cannot be read (no tmux, no pane, no busy pattern)
# counts as active: the check may only ever release a lock when it KNOWS the session is idle or gone.
ws_owner_active(){ local session="$1" pid="$2" pane
  if [[ -n "${WS_OWNER_ACTIVE_CMD:-}" ]]; then $WS_OWNER_ACTIVE_CMD "$session" "$pid"; return; fi
  ws_owner_live "$session" "$pid" || return 1
  [[ -n "$session" && "$session" != - ]] && command -v tmux >/dev/null 2>&1 && tmux has-session -t "$session" 2>/dev/null || return 0
  pane="$(tmux capture-pane -p -t "$session" 2>/dev/null)" || return 0
  ( set +u; source "$WS_DIR/../../../scripts/lib.sh" >/dev/null 2>&1; declare -F cli_pane_busy >/dev/null 2>&1 || exit 0
    cli_pane_busy "$pane" || { cli_pane_prompt "$pane" && exit 1; exit 0; } ); }
# ws_poll_clamp <poll> — a poll lower than WS_POLL_MIN (the rule: 300) is raised to it, so a lane polling every 15 s cannot win every race (#1040).
ws_poll_clamp(){ local min="${WS_POLL_MIN:-300}"
  awk -v p="$1" -v m="$min" 'BEGIN{ exit !(p+0 < m+0) }' && { ws_log "lock: WS_POLL=$1 is below the rule ($min); using $min" >&2; echo "$min"; return 0; }
  echo "$1"; }
# ws_clock_ms — milliseconds on a monotonic-enough wall clock (test seam: a test redefines it). EPOCHREALTIME is bash 5+;
# without it only whole seconds are known, so ws_lock_expired demands a whole extra second rather than risk giving up early.
ws_clock_ms(){ if [[ -n "${EPOCHREALTIME:-}" ]]; then local t="${EPOCHREALTIME/[.,]/}"; echo $(( 10#$t / 1000 ))
  else echo $(( SECONDS * 1000 )); fi; }
# ws_lock_expired <started_ms> — has WS_LOCK_TIMEOUT real seconds passed since <started_ms>? Never true early (#682): a whole-second
# clock reads 1s after as little as a few ms, so on one the elapsed time must EXCEED the timeout, which makes it at least that long.
ws_lock_expired(){ local to="${WS_LOCK_TIMEOUT:-0}" slack=0 now; (( to > 0 )) || return 1
  [[ -n "${EPOCHREALTIME:-}" ]] || slack=1000; now="$(ws_clock_ms)"; (( now - $1 >= to * 1000 + slack )); }
# ws_issue_repo — the repo the fleet's issues live in (WS_REPO, set by the engine; else HARNESS_REPO), or empty. Tickets carry no repo, so an
# issue is only looked up when the repo is known (#1172).
ws_issue_repo(){ printf %s "${WS_REPO:-${HARNESS_REPO:-}}"; }
# ws_issue_closed <issue> — 0 only when the issue is known to be CLOSED in the fleet's repo. Unknown (no repo, gh fails) is never closed.
ws_issue_closed(){ local repo; repo="$(ws_issue_repo)"; [[ -n "$repo" ]] || return 1
  [[ "$(gh issue view "$1" -R "$repo" --json state -q .state </dev/null 2>/dev/null)" == CLOSED ]]; }
# ws_ticket_parked <issue> <session> — 0 when the ticket belongs to an issue that is still PARKED in the queue (#1172). A parked ticket has no
# lane (ws_owner_live says gone) and stays fresh only while the engine's turn refreshes it: after an outage or a run of timeouts every parked
# ticket is stale, and dropping one as dead would lose its place. Judged by: WS_PARKED_ISSUES (the wake tick's parked set, when set), else the
# issue's live waiting label (when the repo is known and gh answers), else the ticket's own `parked-<n>` session.
ws_ticket_parked(){ local issue="$1" session="$2" repo labels
  if [[ -n "${WS_PARKED_ISSUES+x}" ]]; then [[ " ${WS_PARKED_ISSUES//[$'\t\n']/ } " == *" $issue "* ]]; return; fi
  repo="$(ws_issue_repo)"
  if [[ -n "$repo" ]] && labels="$(gh issue view "$issue" -R "$repo" --json labels -q '.labels[].name' </dev/null 2>/dev/null)"; then
    grep -qxF "${HARNESS_LABEL_WAITING_WINSMA:-waiting-winsma}" <<<"$labels"; return; fi
  [[ "$session" == "parked-$issue" ]]; }
# ws_proto_check — refuse at once, with the reason, when the host's lock is at a newer protocol than this client's code (#1041): a lane
# on an old branch can neither queue nor be seen by the queue, so waiting only starves it. An unreachable host is not a protocol error.
ws_proto_check(){ local msg rc
  msg="$(ws_call r_proto_check "${WS_PROTO:-2}" 2>&1)"; rc=$?
  (( rc == 0 )) && return 0
  if (( rc == 4 )); then echo "$msg" >&2; return 1; fi
  ws_die "could not check the lock protocol (exit $rc)"; }
# ws_lock <issue> [session] [host_pid] — take the lock in FIFO order (#1033): a lane that finds it held, or finds a lane queued
# ahead of it, takes a ticket in C:\hx-queue and waits its turn; a stale break or a hard-ceiling break clears the way.
# Then start the heartbeat loop. Releasing and asking again sends the lane to the back of the queue.
ws_lock(){ local issue="$1" session="${2:-${WS_LANE_SESSION:-lane-$1}}" pid="${3:-${WS_LANE_PID:-$PPID}}"
  ws_need_host >/dev/null || return 1
  local stale="${WS_STALE_SEC:-1800}" poll="$(ws_poll_clamp "${WS_POLL:-300}")" hmax="${WS_HOLD_MAX:-5400}" hard started rc info line o oi os op age hold
  local q qn qi qs qp qw qa pos total dead cap idle imax="${WS_IDLE_MAX:-600}"; hard="${WS_HOLD_HARD:-$(( hmax * 3 ))}"; started="$(ws_clock_ms)"
  ws_proto_check || return 1
  while :; do
    info="$(ws_call r_lock_info)" || { ws_die "could not read the lock"; return 1; }
    dead=0
    while read -r q qn qi qs qp qw qa; do   # a dead waiter must not block the line: refresh stale AND its lane gone
      [[ "$q" == q ]] || continue
      [[ "$qi" != "$issue" ]] || continue
      if ws_issue_closed "$qi"; then   # #1273: a closed issue's ticket goes whatever its age or its lane's state (as turn does, #1172)
        ws_log "lock: queue ticket of #$qi ($qs): its issue is closed; dropping it"; ws_call r_queue_drop "$qn" -1 && dead=1
      elif (( qa > stale )) && ! ws_owner_live "$qs" "$qp" && ! ws_ticket_parked "$qi" "$qs"; then
        ws_log "lock: queue ticket of #$qi ($qs) is ${qa}s stale and its lane is gone; dropping it"; ws_call r_queue_drop "$qn" "$stale" && dead=1
      fi
    done <<<"$info"
    (( dead )) && { info="$(ws_call r_lock_info)" || { ws_die "could not read the lock"; return 1; }; }
    ws_call r_lock_take "$issue" "$session" "$pid"; rc=$?
    if (( rc == 0 )); then
      cap="$hmax"; [[ -n "${WS_LOCK_RUN:-}" ]] && { (( hard > 0 )) && cap="$hard" || cap=off; }   # a `run` is one command: only the hard ceiling cuts it short
      ws_call r_hb_start "$issue" "$cap" "$stale" >/dev/null || { ws_die "taken, but the heartbeat loop did not start"; return 1; }
      [[ -z "${WS_LOCK_RUN:-}" ]] || ws_call r_lock_mark_run "$issue" >/dev/null   # #1062: a run is not released as idle
      ws_log "lock: hx-lock taken by #$issue ($session)"; return 0
    fi
    (( rc == 1 )) || { ws_die "could not reach the lock (exit $rc)"; return 1; }
    ws_call r_queue_join "$issue" "$session" "$pid" >/dev/null || { ws_die "could not take a place in the queue"; return 1; }
    info="$(ws_call r_lock_info)" || { ws_die "could not read the lock"; return 1; }
    pos=0; total=0
    while read -r q qn qi _; do [[ "$q" == q ]] || continue; total=$((total+1)); [[ "$qi" == "$issue" ]] && pos=$total; done <<<"$info"
    line="$(head -1 <<<"$info")"; read -r o oi os op age hold <<<"$line"
    if [[ "$o" == free ]]; then   # free, but a lane queued earlier is ahead: wait for its poll, no spinning
      ws_log "lock: free, but #$(awk '$1=="q"{print $3; exit}' <<<"$info") is first in the queue; queue position $pos of $total; waiting ${poll}s"
    else
      if (( age > stale )); then
        if [[ "$oi" == - ]]; then
          ws_call r_lock_drop_orphan "$stale" && { ws_log "lock: dropped an ownerless stale hx-lock"; continue; }
        elif ! ws_owner_live "$os" "$op"; then
          ws_log "lock: #$oi ($os) heartbeat is ${age}s old and its lane is gone; breaking it"
          ws_call r_lock_break "$oi" "$stale" && continue
        fi
      fi
      # The hard ceiling: a runaway command can hold a live lane's lock for ever. Only the first in line may break it.
      if (( hard > 0 && hold > hard && pos == 1 )) && [[ "$oi" != - && "$oi" != "$issue" ]]; then
        ws_log "lock: #$oi ($os) has held hx-lock ${hold}s, past WS_HOLD_HARD ${hard}s, and #$issue is first in the queue; breaking it"
        ws_call r_lock_break_hold "$oi" "$hard" && continue
      fi
      # A holder whose session is not working (its turn ended, or it exited) is not using the lock: it is a background driver left
      # holding it (#1040). Note it; once it has sat idle past WS_IDLE_MAX the first in line releases it.
      if [[ "$oi" != - && "$oi" != "$issue" ]]; then
        if ws_owner_active "$os" "$op"; then ws_call r_lock_idle "$oi" active >/dev/null
        else
          idle="$(ws_call r_lock_idle "$oi" idle)" || idle=0
          if (( idle > imax && pos == 1 )); then
            ws_log "lock: #$oi ($os) has held hx-lock with its session idle for ${idle}s, past WS_IDLE_MAX ${imax}s, and #$issue is first in the queue; releasing it"
            ws_call r_lock_break_idle "$oi" "$imax" && continue
          fi
        fi
      fi
      # Say who holds it BEFORE the timeout check (#682): every waiter that finds a held lock tells the operator at least once.
      ws_log "lock: held by #$oi ($os), heartbeat ${age}s old, held ${hold}s; queue position $pos of $total; waiting ${poll}s"
    fi
    if ws_lock_expired "$started"; then
      ws_call r_queue_leave "$issue" >/dev/null
      { ws_die "hx-lock still held by #${oi:--} after ${WS_LOCK_TIMEOUT}s"; return 1; }
    fi
    sleep "$poll"
  done; }
ws_unlock(){ ws_call r_lock_release "$1"; }
# ws_hold_gate <issue> — refuse to START a command once the issue has held the lock past WS_HOLD_MAX while another lane is queued
# (#1033). Exits 3 with the reason; a host that cannot be asked does not stop the command (the command would fail itself).
ws_hold_gate(){ local msg rc
  msg="$(ws_call r_hold_gate "$1" "${WS_HOLD_MAX:-5400}" "${WS_STALE_SEC:-1800}" 2>&1)"; rc=$?
  (( rc == 3 )) || return 0
  ws_die "$msg"; return 3; }
# ws_status — the lock and its queue, for `harness status` and operators (#1033).
ws_status(){ local info line o oi os op age hold q qn qi qs qp qw qa n=0
  info="$(ws_call r_lock_info 2>/dev/null)" || { echo "winsma: unreachable"; return 1; }
  line="$(head -1 <<<"$info")"; [[ -n "$line" ]] || { echo "winsma: unreachable"; return 1; }
  read -r o oi os op age hold <<<"$line"
  if [[ "$o" == free ]]; then echo "  winsma lock: free"
  else echo "  winsma lock: held by #$oi ($os) for $(ws_dur "$hold"), heartbeat ${age}s old"; fi
  while read -r q qn qi qs qp qw qa; do [[ "$q" == q ]] || continue; n=$((n+1))
    printf '    queue %d: #%s (%s) waiting %s\n' "$n" "$qi" "$qs" "$(ws_dur "$qw")"; done <<<"$info"
  (( n )) || echo "    queue: empty"; return 0; }
ws_dur(){ local s="${1:-0}"; if (( s >= 3600 )); then printf '%dh%02dm' $((s/3600)) $((s%3600/60)); elif (( s >= 60 )); then printf '%dm%02ds' $((s/60)) $((s%60)); else printf '%ds' "$s"; fi; }
