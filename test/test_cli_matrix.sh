#!/usr/bin/env bash
# harness-test-timeout-windows: 14400
# test_cli_matrix.sh — #188 / PRD #189: every feature row for every CLI that has an adapter, run
# against fixtures captured from the real CLI (test/fixtures/cli/<cli>/, see each README.md). One
# cell per row, each driving Harness's own code path for the feature (launch_agent, inject.sh, the
# drive.sh lanes, pause.sh, supervise.sh, stats.py, init.sh) through the adapter (#254). The headless-*
# rows run the same features on the headless session backend (#353): a CLI with no headless lane
# runner is n/a there, tmux-only. The README's support table is checked against these cells
# (test_cli_readme.sh).
# --tsv prints `<cli>\t<row>\tok|FAIL|n/a:<reason>` per cell instead of asserting.
# test_cli_matrix_guard.sh reruns it on a cut-down fixture tree (HARNESS_MATRIX_FIX), for some CLIs
# (HARNESS_MATRIX_CLIS), with adapter functions stubbed to `:` (HARNESS_MATRIX_STUB="trust trusted").
set -uo pipefail
# The PATH the run was given (a child run of matrix_parallel is handed its parent's, not the one make_env changed): make_env puts the run's own
# stub dir on PATH, which is not part of the cache key (mcache_key).
: "${MATRIX_START_PATH:=$PATH}"; export MATRIX_START_PATH
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/../scripts/lib.sh"
source "$HERE/helpers.sh"
make_env
export HARNESS_EVENTS_FILE="$RUN_DIR/events.jsonl"
FIX="${HARNESS_MATRIX_FIX:-$HERE/fixtures/cli}"
# Every pane below runs the CLI's fake (fixtures/cli/<cli>/fake-cli) from PATH, under its plain name.
unset CLAUDE_BIN AGY_BIN; export HARNESS_CLAUDE_BIN=claude HARNESS_AGY_BIN=agy HARNESS_CODEX_BIN=codex HARNESS_COPILOT_BIN=copilot HARNESS_OPENCODE_BIN=opencode HARNESS_HERMES_BIN=hermes HARNESS_OPENCLAW_BIN=openclaw FIX
TSV=0; [[ "${1:-}" == --tsv ]] && TSV=1
# HARNESS_MATRIX_ROWS=<ERE> runs only the rows it matches (a headless-only run: '^headless-'), for a slow or
# platform-specific run; the headless-* rows alone take HARNESS_MATRIX_HEADLESS_PLATFORM=windows to run on
# the Windows code paths (hl_env), on Linux or on a Windows host.
# HARNESS_MATRIX_TIMING=1 prints each cell's seconds on stderr (`matrix-timing <cli> <row> <n>s`): how a lane reads where a slow host
# (a Windows one, where every process start costs ten times a Linux one) spends the matrix (#605).
# HARNESS_MATRIX_CACHE=<dir> (#1024: run.sh sets it) shares a CLI's finished cells between the runs of one suite run: the five adapter tests, this
# test, test_cli_readme.sh and the run.sh prefetch all want the same CLI's cells, and on a Windows host one CLI's cells take over 25 minutes.
# A CLI that ran to its end publishes its cells (<key>.<cli>.tsv: the TSV lines, whichever mode ran them); a later run with the same key
# (this script, fixtures, PATH and every HARNESS_MATRIX_* but the knobs below) reads them instead of running a cell: --tsv prints them, an
# assertion run replays its `ok:` lines. A CLI with a red cell is never replayed by an assertion run: it runs live, so the failure comes with
# the cell's own output. No cache variable: every run is live, as before.
# mcache_path — the starting PATH without the entries under this run's TMPDIR. Every adapter test prepends scratch stub dirs of its own
# (mktemp, a new name each run) to PATH before it asks for its CLI's cells; with them in the key none of the five files ever hit the
# entry the prefetch published, and on a Windows host each recomputed its CLI's cells (#1028: 106 timing lines for codex's 53 cells).
mcache_path(){ local p out="" IFS=:; for p in $MATRIX_START_PATH; do [[ -n "${TMPDIR:-}" && "$p" == "${TMPDIR%/}"/* ]] && continue; out+="${out:+:}$p"; done; printf '%s' "$out"; }
mcache_key(){ local v s="$HERE|$FIX|$(mcache_path)|${HARNESS_PLATFORM:-}|${_HARNESS_OS:-}"
  for v in $(compgen -v HARNESS_MATRIX_); do case $v in HARNESS_MATRIX_JOBS|HARNESS_MATRIX_TRACE|HARNESS_MATRIX_TIMING|HARNESS_MATRIX_CACHE|HARNESS_MATRIX_CLIS) continue;; esac; s+="|$v=${!v}"; done
  printf '%s' "$s" | cksum | cut -d' ' -f1; }
MCACHE=""; [[ -n "${HARNESS_MATRIX_CACHE:-}" ]] && { MCACHE="$HARNESS_MATRIX_CACHE"; mkdir -p "$MCACHE" 2>/dev/null && MKEY="$(mcache_key)" || MCACHE=""; }
# mcache_record <cli> <row> <result> — one finished cell, into the CLI's cell log (CELLS, set per CLI below).
mcache_record(){ [[ -z "${CELLS:-}" ]] || printf '%s\t%s\t%s\n' "$1" "$2" "$3" >> "$CELLS"; }
# mcache_publish <cli> — the CLI ran to its end: its cells become the cache entry (atomically: a run that reads it sees all or none).
mcache_publish(){ [[ -n "${CELLS:-}" && -n $MCACHE ]] || return 0
  cp "$CELLS" "$MCACHE/$MKEY.$1.tsv.$$" 2>/dev/null && mv -f "$MCACHE/$MKEY.$1.tsv.$$" "$MCACHE/$MKEY.$1.tsv"; }
# mcache_hit <cli> — whether this run can take the CLI's cells from the cache (it prints them, or replays them as passed assertions).
mcache_hit(){ local f="$MCACHE/$MKEY.$1.tsv" c r s; [[ -n $MCACHE && -s $f ]] || return 1
  if (( TSV )); then cat "$f"; return 0; fi
  grep -q "$(printf '\tFAIL$')" "$f" && return 1
  while IFS=$'\t' read -r c r s; do
    if [[ $s == ok ]]; then TESTS_RUN=$((TESTS_RUN+1)); echo "  ok: $c: $r"; else echo "  n/a: $c: $r — ${s#n/a:}"; fi
  done < "$f"
  finish; }
cell(){ local cli="$1" row="$2" t0=$SECONDS f0=$TESTS_FAIL res=ok; shift 2
  [[ -z "${HARNESS_MATRIX_ROWS:-}" || $row =~ $HARNESS_MATRIX_ROWS ]] || return 0
  if (( TSV )); then
    if "$@" >/dev/null 2>&1; then res=ok; else res=FAIL; fi; printf '%s\t%s\t%s\n' "$cli" "$row" "$res"
  else assert_ok "$cli: $row" "$@"; (( TESTS_FAIL == f0 )) || res=FAIL; fi
  mcache_record "$cli" "$row" "$res"
  [[ -z "${HARNESS_MATRIX_TIMING:-}" ]] || echo "matrix-timing $cli $row $((SECONDS - t0))s" >&2; }
# na <cli> <row> <reason> — a row that cannot exist for this CLI; the README cell shows the reason.
na(){ [[ -z "${HARNESS_MATRIX_ROWS:-}" || $2 =~ $HARNESS_MATRIX_ROWS ]] || return 0
  if (( TSV )); then printf '%s\t%s\tn/a:%s\n' "$1" "$2" "$3"; else echo "  n/a: $1: $2 — $3"; fi
  mcache_record "$1" "$2" "n/a:$3"; }
# want <row…> — whether any of those rows is selected (HARNESS_MATRIX_ROWS). A cell's arguments are expanded before `cell` can skip
# it, so a row with an expensive argument ($(cli_launch …), a lane launch, a transcript parse) is guarded `want <row> && cell …`:
# a run on a few rows (test_cli_matrix_guard.sh's) then pays for those rows alone (#943).
want(){ local r; [[ -z "${HARNESS_MATRIX_ROWS:-}" ]] && return 0; for r; do [[ $r =~ $HARNESS_MATRIX_ROWS ]] && return 0; done; return 1; }
pane(){ cat "$FIX/$1/$2.txt"; }
has(){ grep -qF -- "$1" <<<"$2"; }
lacks(){ ! grep -qF -- "$1" <<<"$2"; }
not(){ ! "$@"; }
every_busy_is_busy(){ local f; for f in "$FIX/$1"/busy*.txt; do cli_pane_busy "$(cat "$f")" || return 1; done; }
# A running turn whose own output shows the CLI's transient-error line (a 500 in a log tail, the
# agent quoting it) is still a running turn: the watchdog must never nudge or kill it.
no_busy_stalls(){ local f err; err="$(grep -vxF -f "$FIX/$1/idle.txt" "$FIX/$1/transient.txt" | grep -v '^$')"
  [[ -n "$err" ]] || return 1
  for f in "$FIX/$1"/busy*.txt; do session_stalled "$err"$'\n'"$(cat "$f")" && return 1; done; return 0; }
same(){ [[ "$1" == "$2" ]]; }

# plant_cli_home <cli> <wd> — put the fixture's own transcript and session map where the adapter
# looks for them (the stats.py / agy-home seams make_env pinned into RUN_DIR).
plant_cli_home(){ local cli="$1" wd="$2" sid; sid="$(cat "$FIX/$cli/session")"
  mkdir -p "$HARNESS_CLAUDE_CONFIG_DIRS/projects/fixture" "$HARNESS_AGY_HOME/cache" "$HARNESS_AGY_HOME/conversations"
  case "$cli" in
    claude) cp "$FIX/claude/transcript.jsonl" "$HARNESS_CLAUDE_CONFIG_DIRS/projects/fixture/$sid.jsonl" ;;
    agy)    sed "s#@WD@#$(native_path "$wd")#" "$FIX/agy/last_conversations.json" > "$HARNESS_AGY_HOME/cache/last_conversations.json"
            cp "$FIX/agy/transcript.db" "$HARNESS_AGY_HOME/conversations/$sid.db" ;;
    codex)  mkdir -p "$CODEX_HOME/sessions/2026/10/27"
            sed "s#@CWD@#$(native_path "$wd")#" "$FIX/codex/transcript.jsonl" > "$CODEX_HOME/sessions/2026/10/27/rollout-2026-10-27T22-47-16-$sid.jsonl" ;;
    copilot) mkdir -p "$COPILOT_HOME/session-state/$sid"
            sed "s#@CWD@#$wd#" "$FIX/copilot/transcript.jsonl" > "$COPILOT_HOME/session-state/$sid/events.jsonl" ;;
    opencode) mkdir -p "$XDG_DATA_HOME/opencode"; cp "$FIX/opencode/transcript.db" "$XDG_DATA_HOME/opencode/opencode.db"
            python3 -c 'import sqlite3, sys
c = sqlite3.connect(sys.argv[1]); c.execute("UPDATE session SET directory = ?", (sys.argv[2],)); c.commit()' "$XDG_DATA_HOME/opencode/opencode.db" "$wd" ;;
    hermes) mkdir -p "$(_hermes_home "$wd")"; cp "$FIX/hermes/transcript.db" "$(_hermes_db "$wd")" ;;
    openclaw) mkdir -p "$wd/.harness-openclaw/runs"; cp "$FIX/openclaw/transcript.jsonl" "$(_openclaw_runs "$wd" "$sid")" ;;
  esac; }
# usage_windows_ok <cli> — the CLI's usage windows, read through the adapter from the fixture's real
# source, report the expected <account> <window> <pct used>.
usage_windows_ok(){ ( local cli="$1" got bin
  rm -rf "$(_usage_dir)"; mkdir -p "$(_usage_dir)"
  case "$cli" in
    claude) python3 - "$FIX/claude/usage-drop.json" "$(_usage_dir)/main.json" <<'PY'
import json, sys, time
d = json.load(open(sys.argv[1]))
for w in d["rate_limits"].values():
    w["resets_at"] = int(time.time()) + 3600      # a passed reset is (correctly) skipped
json.dump(d, open(sys.argv[2], "w"))
PY
      ;;
    agy) bin="$RUN_DIR/bin/agy"; mkdir -p "${bin%/*}"
      printf '#!/bin/sh\n[ "$1 $2 $3 $4" = "-p /usage --output-format json" ] && exec cat %q\nexit 2\n' "$FIX/agy/usage-windows.json" > "$bin"
      chmod +x "$bin"; export HARNESS_AGY_BIN="$bin" ;;
    codex) export CODEX_HOME="$RUN_DIR/codex-usage"; mkdir -p "$CODEX_HOME/sessions/2026/10/27"
      python3 - "$FIX/codex/transcript.jsonl" "$CODEX_HOME/sessions/2026/10/27/rollout-2026-10-27T22-47-16-$(cat "$FIX/codex/session").jsonl" <<'PY'
import json, sys, time
with open(sys.argv[2], "w") as out:
    for line in open(sys.argv[1]):
        d = json.loads(line)
        for w in ((d.get("payload") or {}).get("rate_limits") or {}).values():
            if isinstance(w, dict) and "resets_at" in w:
                w["resets_at"] = int(time.time()) + 3600      # a passed reset is (correctly) skipped
        print(json.dumps(d), file=out)
PY
      ;;
    copilot) export COPILOT_HOME="$RUN_DIR/copilot-usage"; mkdir -p "$COPILOT_HOME/session-state/$(cat "$FIX/copilot/session")"
      python3 - "$FIX/copilot/transcript.jsonl" "$COPILOT_HOME/session-state/$(cat "$FIX/copilot/session")/events.jsonl" <<'PY'
import json, sys, time
reset = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600))   # a passed reset is (correctly) skipped
with open(sys.argv[2], "w") as out:
    for line in open(sys.argv[1]):
        d = json.loads(line)
        for q in ((d.get("data") or {}).get("quotaSnapshots") or {}).values():
            q["resetDate"] = reset
        print(json.dumps(d), file=out)
PY
      ;;
    hermes|openclaw) bin="$RUN_DIR/bin/$cli"; mkdir -p "${bin%/*}"
      python3 - "$FIX/$cli/usage-windows.json" "$RUN_DIR/$cli-usage.json" <<'PY'
import json, sys, time
from datetime import datetime, timezone
d = json.load(open(sys.argv[1]))
reset = time.time() + 3600                     # a passed reset is (correctly) skipped
for w in d.get("windows") or []:               # hermes usage --json
    w["resets_at"] = datetime.fromtimestamp(reset, timezone.utc).isoformat()
for p in (d.get("usage") or {}).get("providers") or []:   # openclaw status --usage --json
    for w in p["windows"]:
        w["resetAt"] = int(reset * 1000)
json.dump(d, open(sys.argv[2], "w"))
PY
      if [[ $cli == hermes ]]; then printf '#!/bin/sh\n[ "$1 $2" = "usage --json" ] && exec cat %q\nexit 2\n' "$RUN_DIR/$cli-usage.json" > "$bin"
      else printf '#!/bin/sh\n[ "$1 $2 $3" = "status --usage --json" ] && exec cat %q\nexit 2\n' "$RUN_DIR/$cli-usage.json" > "$bin"; fi
      chmod +x "$bin"; export "HARNESS_${cli^^}_BIN=$bin" ;;
  esac
  got="$(unset HARNESS_USAGE_CMD; cli_limit_usage | cut -f1-3 | sort)"
  [[ -n "$got" && "$got" == "$(sort "$FIX/$cli/usage-windows.expected")" ]] ); }
# send_and_kill_ok — cli_send delivers the text then Enter to the session; cli_kill ends it.
send_and_kill_ok(){ local log="$RUN_DIR/tmux.calls"; : > "$log"
  ( tmux(){ echo "$*" >> "$log"; }
    cli_send hz-x-i1 "$RUN_DIR" "Please continue — hello"; cli_kill hz-x-i1 "$RUN_DIR" )
  grep -qxF 'send-keys -t hz-x-i1 -l Please continue — hello' "$log" && grep -qxF 'send-keys -t hz-x-i1 Enter' "$log" \
    && grep -qxF 'kill-session -t hz-x-i1' "$log"; }
# session_end_usage_ok <wd> <session> — #185 through the seam: a session_end event for a session of
# this CLI carries the per-model usage its own transcripts hold.
session_end_usage_ok(){ local ctx="$RUN_DIR/ctx.json"
  printf '{"worktree": "%s", "session": "%s", "kind": "impl"}' "$1" "$2" > "$ctx"
  rm -f "$HARNESS_EVENTS_FILE"
  harness_event session_end --ctx "$ctx" usage_tsv="$(_stats_cli_usage "$ctx")"
  python3 - "$HARNESS_EVENTS_FILE" "$FIX/$(cli_name)/usage.expected" "$FIX/$(cli_name)/usage-1h.expected" <<'PY'
import json, os, sys
ev = [json.loads(l) for l in open(sys.argv[1])][-1]
want = {}
for line in open(sys.argv[2]):
    m, i, o, cr, cw = line.rstrip("\n").split("\t")
    want[m] = {"input": int(i), "output": int(o), "cache_read": int(cr), "cache_create": int(cw)}
# #710: a CLI whose transcript has 1h cache writes (usage-1h.expected: model<TAB>cache_create_1h) carries that share
# under cache_create_1h; one without the file must carry no such key.
if os.path.exists(sys.argv[3]):
    for line in open(sys.argv[3]):
        m, w1 = line.rstrip("\n").split("\t")
        want[m]["cache_create_1h"] = int(w1)
sys.exit(0 if ev.get("usage") == want else 1)
PY
}
# launch_event_ok <model> <effort> — #307: the `launch` event launch_agent logs for a lane pinned to
# <model>/<effort> (.harness-lane, as launch-model pins it) carries both, read through the adapter
# (cli_model_effort) off the CLI's own launch line and lane config.
launch_event_ok(){ ( fake_tmux; local wd="$RUN_DIR/launch-ev-$HARNESS_CLI"; new_wd "$wd"; GOAL=ISSUE:6
  export HARNESS_EVENTS_FILE="$RUN_DIR/launch-ev-$HARNESS_CLI.jsonl"; rm -f "$HARNESS_EVENTS_FILE"
  printf 'model=%s\neffort=%s\n' "$1" "$2" > "$wd/$HARNESS_LANE_FILE"
  launch_agent hz-ev-i6 "$wd" >/dev/null 2>&1
  python3 - "$HARNESS_EVENTS_FILE" "$1" "$2" <<'PY'
import json, sys
ev = [e for e in map(json.loads, open(sys.argv[1])) if e.get("event") == "launch"]
sys.exit(0 if ev and ev[-1].get("model") == sys.argv[2] and ev[-1].get("effort") == sys.argv[3] else 1)
PY
) }
# role_launch_ok <model> <effort> — #375: a lane whose worktree hook pinned nothing launches with its
# role's model and effort: an issue lane (-i) with HARNESS_MODEL/EFFORT_IMPLEMENTER, an orchestration
# lane (-p) with _MANAGER, each read back off the launch event (cli_model_effort over the CLI's own line
# and lane config). The other role's keys name another model, so a lane that took the wrong role FAILs.
role_launch_ok(){ ( fake_tmux; local s wd role other ev="$RUN_DIR/role-ev-$HARNESS_CLI.jsonl"; GOAL=ISSUE:7
  export HARNESS_EVENTS_FILE="$ev"; rm -f "$ev"
  for s in hz-role-i7 hz-role-p7; do
    wd="$RUN_DIR/role-$HARNESS_CLI-$s"; new_wd "$wd"
    if [[ $s == *-i7 ]]; then role=IMPLEMENTER other=MANAGER; else role=MANAGER other=IMPLEMENTER; fi
    printf -v "HARNESS_MODEL_$role" '%s' "$1"; printf -v "HARNESS_EFFORT_$role" '%s' "$2"
    printf -v "HARNESS_MODEL_$other" '%s' "not-$1"; printf -v "HARNESS_EFFORT_$other" '%s' high
    launch_agent "$s" "$wd" >/dev/null 2>&1
  done
  python3 - "$ev" "$1" "$2" <<'PY2'
import json, sys
ev = {e.get("tmux"): e for e in map(json.loads, open(sys.argv[1])) if e.get("event") == "launch"}
ok = all((ev.get(s) or {}).get("model") == sys.argv[2] and (ev.get(s) or {}).get("effort") == sys.argv[3] for s in ("hz-role-i7", "hz-role-p7"))
sys.exit(0 if ok else 1)
PY2
) }
# done_signal_ok <wd> — the goal loop is running while its state file exists, ended once it is gone.
done_signal_ok(){ local wd="$1"
  write_state "$wd" "ISSUE 1 DONE" 5 x
  cli_done "$wd" && return 1
  rm -f "$wd/.claude/ralph-loop.local.md"
  cli_done "$wd"; }

# --- the real code paths, with tmux and GitHub faked ----------------------------------------------
# fake_tmux — tmux as Harness drives it, each call one line of $TMUXLOG (its args tab-separated): no
# session is live yet, a pane shows the CLI's idle prompt, `ls` lists $FAKE_LIVE. Exported, so a
# script Harness runs as a child (pause.sh) drives it too. launch_agent's sleeps are skipped.
fake_tmux(){ export TMUXLOG="$RUN_DIR/tmux.$BASHPID"; : > "$TMUXLOG"
  tmux(){ local IFS=$'\t'; printf '%s\n' "$*" >> "$TMUXLOG"
    case "$1" in has-session) return 1;; capture-pane) cat "$FIX/$HARNESS_CLI/idle.txt";; ls) printf '%s\n' ${FAKE_LIVE:-};; esac
    return 0; }
  sleep(){ :; }; export -f tmux; }
# typed_line <sess> — the line Harness typed into <sess> to start the agent.
# The lane-bin PATH prefix lane_path_line puts in front is dropped (test_lane_git.sh covers it).
typed_line(){ awk -F'\t' -v s="$1" '$1 == "send-keys" && $3 == s && $4 != "-l" && $5 == "Enter" && NF == 5 { print $4; exit }' "$TMUXLOG" | sed 's/^export PATH=[^;]*lane-bin:"\$PATH"; //'; }
# sent_text <sess> — each line delivered to <sess> through cli_send.
sent_text(){ awk -F'\t' -v s="$1" '$1 == "send-keys" && $3 == s && $4 == "-l" { print $5 }' "$TMUXLOG"; }
# session_env_of <sess> — the -e K=V pairs <sess> was created with.
session_env_of(){ awk -F'\t' -v s="$1" '$1 == "new-session" { n = ""; for (i = 1; i < NF; i++) if ($i == "-s") n = $(i + 1)
  if (n == s) for (i = 1; i < NF; i++) if ($i == "-e") print $(i + 1) }' "$TMUXLOG"; }
state_uuid(){ sed -n 's/^session_id: //p' "$1/.claude/ralph-loop.local.md" 2>/dev/null; }
# run_pane <sess> <wd> — run the typed line as the pane's shell would (in <wd>, with the session's
# env) against the CLI's fake, which leaves on disk what the real CLI leaves (fake-cli). The fake runs
# $FAKE_CLI_TURN as the turn's tool call; rtdd there is fake_rtdd.
# #642: the session's own PATH pair (lane-bin) must not hide the fakes, so the fakes' dir is put first again inside the pane.
run_pane(){ local line bin d="$RUN_DIR/bin-$HARNESS_CLI" envs=()
  line="$(typed_line "$1")"; [[ -n $line ]] || return 1
  mapfile -t envs < <(session_env_of "$1")
  bin="$(cli_bin)"; mkdir -p "$d"
  printf '#!/usr/bin/env bash\nexec bash %q "$@"\n' "$FIX/$HARNESS_CLI/fake-cli" > "$d/${bin##*/}"
  # rtdd's v1 event line (VocanicZ/rtdd#503): one per call, its ctx every HARNESS_* var it ran with.
  cat > "$d/rtdd" <<'RTDD'
#!/usr/bin/env bash
[[ -n ${RTDD_EVENT_LOG:-} ]] || exit 0
python3 -c 'import json, os, sys
ctx = {k: v for k, v in os.environ.items() if k.startswith("HARNESS_")}
print(json.dumps({"v": 1, "ts": "2026-10-27T00:00:00Z", "cmd": sys.argv[1], "argv": sys.argv[1:], "exit": 0,
                  "duration_ms": 5, "changed_nodes": 2, "round1": 1, "round2": 0, "ctx": ctx}))' "$@" >> "$RTDD_EVENT_LOG"
RTDD
  chmod +x "$d/${bin##*/}" "$d/rtdd"
  ( cd "$2" && env -u RTDD_EVENT_LOG -u HARNESS_SESSION -u HARNESS_ISSUE -u HARNESS_PRD -u HARNESS_KIND -u HARNESS_PREFIX \
      -u HARNESS_REPO PATH="$d:$PATH" "${envs[@]}" bash -c 'PATH="$1:$PATH"; eval "$2"' _ "$d" "$line" ) </dev/null >/dev/null 2>&1; }
# new_wd <wd> — a fresh worktree with a task file.
new_wd(){ mkdir -p "$1" && git -C "$1" init -q && printf 'GOAL: UNIQUE_TASK_MARKER\n' > "$1/.harness-task.md"; }

# lane_ok <sess> <wd> <promise> — a lane Harness set up was launched through this CLI's adapter: the
# line typed is the CLI's own launch line for that worktree and lane, carrying the bootstrap and not
# the task; the worktree is trusted and bypassed and its goal loop armed on the lane's promise; and
# once the line runs, the session id Harness resolves finds the transcript the CLI wrote.
lane_ok(){ local line uuid sid model effort
  line="$(typed_line "$1")"; uuid="$(state_uuid "$2")"; [[ -n $line && -n $uuid ]] || return 1
  model="$(lane_model_effort "$1" "$2")"; effort="${model#*$'\t'}"; model="${model%%$'\t'*}"
  same "$line" "$(cli_launch "$2" "$uuid" "$model" "$effort")" || return 1
  has "$HARNESS_BOOTSTRAP_PROMPT" "$line$(cli_first_input "$effort")" && lacks "$3" "$line" || return 1
  grep -qF -- "$3" "$2/.harness-task.md" && grep -qF -- "$3" "$2/.claude/ralph-loop.local.md" || return 1
  cli_trusted "$2" && cli_bypassed "$2" && not cli_done "$2" || return 1
  run_pane "$1" "$2" || return 1
  sid="$(cli_session_id "$2" "$uuid")"; [[ -n $sid ]] && test -n "$(cli_transcripts "$2" "$sid")"; }
# lane_env — one unit (acme/widget, single topology) with fake_tmux, GitHub answering from FAKE_LABELS
# / FAKE_HANDOFF, a pushed branch iff FAKE_REMOTE_BRANCH, and `worktree add` making a fresh repo.
# Call it AFTER sourcing drive.sh, whose own default_branch it replaces.
lane_env(){ fake_tmux
  UNIT=main PROJECT=main DESC=widget SLUG=acme/widget
  export HARNESS_OWNER=acme HARNESS_REPO=acme/widget HARNESS_SESS_PREFIX=hz HARNESS_PAUSE_GRACE=2
  CHECKOUT="$RUN_DIR/checkout-$HARNESS_CLI"; mkdir -p "$CHECKOUT" "$WORKTREES_DIR"; git -C "$CHECKOUT" init -q
  ensure_checkout(){ :; }; unit_checkout(){ echo "$CHECKOUT"; }; default_branch(){ echo main; }; pool_live(){ return 0; }
  ensure_safe(){ :; }; run_worktree_hook(){ :; }; remove_worktree(){ :; }; log(){ :; }
  gh(){ case "$1 $2" in
      "api user") echo fleetbot;;
      "issue view") case "$*" in
          *"--json labels"*) echo "${FAKE_LABELS:-[]}";;
          *length*) echo 0;;
          *"--json comments"*) printf '%s\n' "${FAKE_HANDOFF:-}";;
        esac;;
    esac; return 0; }
  git(){ local a wt=
    case " $* " in
      *" worktree add "*) for a; do [[ $a == "$WORKTREES_DIR"/* ]] && wt="$a"; done
        mkdir -p "$wt" && command git -C "$wt" init -q; return;;
      *" ls-remote "*) [[ -z ${FAKE_REMOTE_BRANCH:-} ]] || printf 'abc\trefs/heads/%s\n' "$FAKE_REMOTE_BRANCH"; return 0;;
      *" fetch "*|*" checkout "*|*" reset "*) return 0;;
    esac; command git "$@"; }
  export -f gh; }

# lane_launch <wd> <model> <effort> — launch_agent a lane whose worktree hook pinned <model> and
# <effort> (.harness-lane); prints the line typed, the CLI's lane settings and its first input.
lane_launch(){ ( fake_tmux; new_wd "$1"; GOAL=ISSUE:4
  printf 'model=%s\neffort=%s\n' "$2" "$3" > "$1/$HARNESS_LANE_FILE"
  launch_agent hz-lane-i4 "$1" >/dev/null 2>&1; typed_line hz-lane-i4; cli_lane_settings "$1"; cli_first_input "$3" ) }
# effort_once_ok <launch> <effort> — the lane's effort, and no other, reaches the launch exactly once,
# in the CLI's own spelling (fixtures/cli/<cli>/effort-flag: `--effort `, or codex's config override).
effort_once_ok(){ local f; f="$(cat "$FIX/$HARNESS_CLI/effort-flag")"
  same "$(grep -oF -- "$f" <<<"$1" | wc -l)" 1 && has "$f$2" "$1"; }
# session_id_ok — the id Harness resolves for a launch is the one the CLI wrote its session under: the
# typed line runs against the CLI's fake in a fresh worktree (no planted fixture answers for it).
session_id_ok(){ ( fake_tmux; local wd="$RUN_DIR/sid-$HARNESS_CLI" uuid sid; new_wd "$wd"; GOAL=ISSUE:3
  launch_agent hz-sid-i3 "$wd" >/dev/null 2>&1 && run_pane hz-sid-i3 "$wd" || exit 1
  uuid="$(state_uuid "$wd")"; sid="$(cli_session_id "$wd" "$uuid")"
  [[ -n $sid ]] && test -n "$(cli_transcripts "$wd" "$sid")" ); }
# trust_ok — a fresh worktree is not trusted until cli_trust trusts it. trust_noop — it already is:
# the CLI has no gate to pre-accept, so the row is n/a (#305), never a ✓ no test could fail.
trust_ok(){ local wd="$RUN_DIR/trust-$HARNESS_CLI"; new_wd "$wd"; not cli_trusted "$wd" && cli_trust "$wd" && cli_trusted "$wd"; }
trust_noop(){ local wd="$RUN_DIR/untrusted-$HARNESS_CLI"; new_wd "$wd"; cli_trusted "$wd"; }
# bypass_ok — after launch_agent, the worktree reads as bypassed, the line cli_bypassed judges is the
# line typed, and the CLI's own capture of a sub-agent run under that bypass shows it ran (subagent_ok).
bypass_ok(){ ( fake_tmux; local wd="$RUN_DIR/bypass-$HARNESS_CLI"; new_wd "$wd"; GOAL=ISSUE:5
  launch_agent hz-byp-i5 "$wd" >/dev/null 2>&1
  local me; me="$(lane_model_effort hz-byp-i5 "$wd")"
  cli_bypassed "$wd" && same "$(typed_line hz-byp-i5)" "$(cli_launch "$wd" "$(state_uuid "$wd")" "${me%%$'\t'*}" "${me#*$'\t'}")" ) &&
    subagent_ok "$HARNESS_CLI"; }
# subagent_ok <cli> — #305: the real CLI, launched with the lane's bypass, had a sub-agent run a shell
# command, and its own record (fixtures/cli/<cli>/bypass-subagent.*, see each README.md) shows that
# sub-agent's call ran to success; where a control capture without the bypass exists, it shows the
# approval prompt the bypass capture lacks. claude has no capture: its README row says what is checked.
subagent_ok(){ [[ $1 == claude ]] && return 0
  python3 - "$1" "$FIX/$1" <<'PY'
import json, sqlite3, sys
cli, d = sys.argv[1], sys.argv[2]
rows = lambda f: [json.loads(l) for l in open(f"{d}/{f}") if l.strip()]
text = lambda f: open(f"{d}/{f}").read()
def prompt_only_in(control, marker):  # the control shows the prompt; the bypass capture does not
    return marker in text(control) and marker not in text("bypass-subagent.txt")
ok = False
if cli == "agy":
    r = rows("bypass-subagent.jsonl")
    ok = (any("Created the following subagent" in x["content"] for x in r if x["conversation"] == "parent")
          and any("Command exited with code 0." in x["content"] for x in r if x["conversation"] == "subagent")
          and prompt_only_in("permission.txt", "Requesting permission for:"))
elif cli == "codex":
    r = rows("bypass-subagent.jsonl")
    meta = {x["conversation"]: x["payload"] for x in r if x["type"] == "session_meta"}
    sub = [x["payload"] for x in r if x["conversation"] == "subagent"]
    calls = {p["call_id"] for p in sub if p.get("type") == "custom_tool_call" and p.get("status") == "completed"
             and "touch subagent-proof.txt" in p.get("input", "")}
    outs = {p["call_id"] for p in sub if p.get("type") == "custom_tool_call_output"}
    ok = bool(calls & outs) and meta["subagent"].get("parent_thread_id") == meta["parent"]["id"]
elif cli == "copilot":
    r = [x for x in rows("bypass-subagent.jsonl") if x.get("agentId")]
    started = {x["data"]["toolCallId"] for x in r if x["type"] == "tool.execution_start"
               and x["data"]["toolName"] == "bash" and x["data"]["arguments"].get("command") == "touch subagent-proof.txt"}
    done = {x["data"]["toolCallId"] for x in r if x["type"] == "tool.execution_complete"
            and x["data"].get("success") and (x["data"].get("shellExecution") or {}).get("exitCode") == 0}
    ok = bool(started & done)
elif cli == "opencode":
    c = sqlite3.connect(f"file:{d}/bypass-subagent.db?mode=ro", uri=True)
    lane = open(f"{d}/session").read().strip()
    kids = [k for (k,) in c.execute("SELECT id FROM session WHERE parent_id = ?", (lane,))]
    msgs = [json.loads(m) for k in kids for (m,) in c.execute("SELECT data FROM message WHERE session_id = ?", (k,))]
    ok = (any(m.get("role") == "assistant" and m.get("time", {}).get("completed") and not m.get("error") for m in msgs)
          and "✓ General Task" in text("bypass-subagent.txt")
          and prompt_only_in("busy-permission.txt", "Permission required"))
elif cli == "hermes":
    c = sqlite3.connect(f"file:{d}/bypass-subagent.db?mode=ro", uri=True)
    kid = c.execute("SELECT id FROM sessions WHERE parent_session_id IS NOT NULL").fetchone() or ("",)
    asked = [m for (m,) in c.execute("SELECT content FROM messages WHERE session_id = ? AND role = 'user'", kid)]
    ran = [json.loads(m) for (m,) in c.execute(
        "SELECT content FROM messages WHERE session_id = ? AND role = 'tool' AND tool_name = 'terminal'", kid)]
    ok = any("rm -r junk-dir" in m for m in asked) and any(r.get("exit_code") == 0 and "approval" not in r for r in ran)
sys.exit(0 if ok else 1)
PY
}
# loop_ok — the goal loop as this CLI runs it (cli_loop). `hook`: the Stop hook of the plugin Harness
# installs for it (fixtures/cli/<cli>/stop-hook) re-feeds the task after a turn without the promise,
# and ends the loop — which cli_done sees — after a turn that outputs it. `driven`: driven_loop_ok.
loop_ok(){ ( local wd="$RUN_DIR/loop-$HARNESS_CLI" sid=loop-session out
  [[ "$(cli_loop)" == driven ]] && { driven_loop_ok; exit; }
  [[ "$(cli_loop)" == hook ]] || exit 1
  new_wd "$wd"; write_state "$wd" "LOOP DONE" 5 "$sid"
  out="$("$FIX/$HARNESS_CLI/stop-hook" "$wd" "$sid" 2>/dev/null)"
  has UNIQUE_TASK_MARKER "$out" && not cli_done "$wd" || exit 1
  "$FIX/$HARNESS_CLI/stop-hook" "$wd" "$sid" "all done <promise>LOOP DONE</promise>" >/dev/null 2>&1; cli_done "$wd" ); }

# driven_loop_ok — #259: the Harness-driven goal loop, through the watchdog every lane's poll runs
# (watchdog_session). The CLI records a turn that ends without the promise (fixtures/cli/<cli>/turn-end)
# and its pane sits idle: the watchdog types the next iteration — the promise to output and the
# bootstrap, never the task — once, however many polls see that same idle pane. A turn that outputs
# the promise ends the loop, which cli_done sees.
driven_loop_ok(){ ( fake_tmux; session_live(){ return 0; }
  local wd="$RUN_DIR/driven-$HARNESS_CLI" sess=hz-loop-i6 uuid=66666666-7777-8888-9999-000000000000 sid msg
  new_wd "$wd"; write_state "$wd" "LOOP DONE" 5 "$uuid"; echo "$wd" > "$RUN_DIR/$sess.wd"
  sid="$(cli_session_id "$wd" "$uuid")"
  watchdog_session "$sess"; [[ -z "$(sent_text "$sess")" ]] || exit 1          # no turn has ended yet
  "$FIX/$HARNESS_CLI/turn-end" "$wd" "$sid" "STILL WORKING" || exit 1
  watchdog_session "$sess"; watchdog_session "$sess"
  msg="$(sent_text "$sess")"
  same "$(wc -l <<<"$msg")" 1 && has "<promise>LOOP DONE</promise>" "$msg" && has "$HARNESS_BOOTSTRAP_PROMPT" "$msg" &&
    lacks UNIQUE_TASK_MARKER "$msg" && grep -qx 'iteration: 2' "$wd/.claude/ralph-loop.local.md" && not cli_done "$wd" || exit 1
  "$FIX/$HARNESS_CLI/turn-end" "$wd" "$sid" "all done <promise>LOOP DONE</promise>" || exit 1
  watchdog_session "$sess"; cli_done "$wd" && same "$(sent_text "$sess" | wc -l)" 1 ); }
# inject_ok — `/harness-issue|prd|plan` (inject.sh): each altitude's injector is launched on the
# unit's checkout through the adapter.
inject_ok(){ ( lane_env; local alt
  for alt in issue prd plan; do
    ( source "$HERE/../scripts/inject.sh" "$alt" "add a rate limiter" ) >/dev/null 2>&1 || exit 1
    lane_ok "$(sess_inject main)" "$CHECKOUT" "INJECT DONE" || exit 1
    : > "$TMUXLOG"
  done ); }
# bug_lane_ok — the bug lane (drive.sh spawn_bug): triage, then fix, each its own session through the adapter.
bug_lane_ok(){ ( source "$HERE/../scripts/drive.sh"; lane_env
  spawn_bug 9 triage >/dev/null 2>&1 && lane_ok "$(sess_bug acme/widget 9 triage)" "$(triage_worktree acme/widget 9)" "BUG 9 triage DONE" || exit 1
  names_handoff_skill "$(triage_worktree acme/widget 9)/.harness-task.md" || exit 1
  spawn_bug 9 fix >/dev/null 2>&1 && lane_ok "$(sess_bug acme/widget 9 fix)" "$(bug_worktree acme/widget 9)" "BUG 9 fix DONE" &&
    names_handoff_skill "$(bug_worktree acme/widget 9)/.harness-task.md" ); }
# review_ok — the PRD review (drive.sh spawn_orch REVIEW) with its gauntlet round, through the adapter;
# its prompt starts each sub-agent the way this CLI can run one (subagent_named).
review_ok(){ ( source "$HERE/../scripts/drive.sh"; lane_env; local wd
  spawn_orch REVIEW 7 "REVIEW DONE" >/dev/null 2>&1 || exit 1
  wd="$(orch_worktree acme/widget 7)"
  lane_ok "$(sess_orch main 7)" "$wd" "REVIEW DONE" &&
    grep -qF "Gauntlet: round 1 of $HARNESS_GAUNTLET_ROUNDS   Evidence dir: $STATE_DIR/gauntlet/main/p7" "$wd/.harness-task.md" &&
    subagent_named "$(sess_orch main 7)" "$wd" ); }
# subagent_named <sess> <wd> — #314: review.md's two sub-agents (the review pass, in the worktree; the
# gauntlet critic, in the round's evidence dir) are started by a mechanism this CLI can run. A CLI whose
# own sub-agents ran under the lane's bypass (subagent_ok) spawns them; one whose cannot
# (bypass-subagent.na) is handed the substitute command instead (subagent_substitute_ok), and the real
# CLI's capture shows that substitute's critic run and answer (subagent_capture_ok).
subagent_named(){ local t g="$STATE_DIR/gauntlet/main/p7/r1"; t="$(cat "$2/.harness-task.md")"
  lacks "{{REVIEW_SUBAGENT}}" "$t" && lacks "{{CRITIC_SUBAGENT}}" "$t" || return 1
  if [[ -s "$FIX/$HARNESS_CLI/bypass-subagent.na" ]]; then
    lacks "your own sub-agent tool" "$t" && lacks "Spawn" "$t" &&
      subagent_substitute_ok "$1" "$t" "$2" "$STATE_DIR/review/main/p7/subagent.md" &&
      subagent_substitute_ok "$1" "$t" "$g" "$g-critic.md" && subagent_capture_ok
  else
    has "To start it, spawn it with your own sub-agent tool (a fresh context that sees none of yours), working in \`$2\`." "$t" &&
      has "To start it, spawn it with your own sub-agent tool (a fresh context that sees none of yours), working in \`$g\`." "$t" &&
      subagent_ok "$HARNESS_CLI"
  fi; }
# subagent_substitute_ok <sess> <task text> <dir> <brief> — the prompt says to write the brief to
# <brief>, then run one command; that command, run against the CLI's fake, reaches the CLI with the
# lane's config, a cwd of <dir>, a new empty state dir and the brief, and prints what the real critic
# answered (fake-cli, subagent-critic.out).
subagent_substitute_ok(){ ( local cmd d="$RUN_DIR/bin-$HARNESS_CLI" args="$RUN_DIR/subagent-args" bin cfg
  # The prompt names the brief as the lane's STATE_DIR spells it (/c/x on Git Bash); a native spelling is tried second (#969).
  # (An argument with MSYS2_ARG_CONV_EXCL, not an env var: a native Python is handed /c/x as C:\x in its environment.)
  cmd="$(for b in "$4" "$(native_path "$4")"; do MSYS2_ARG_CONV_EXCL='*' python3 -c 'import sys
t, b = sys.stdin.read(), "write its whole brief to `%s`, then run `" % sys.argv[1]
i = t.find(b)
sys.exit(1) if i < 0 else print(t[i + len(b):].split("`", 1)[0])' "$b" <<<"$2" && break; done)" || exit 1
  [[ -n $cmd ]] || exit 1
  cfg="$(_cli_line_opt "$(typed_line "$1")" '--config ')"
  # <dir> as the prompt leaves it (5c makes the round's evidence dirs); the brief's dir is already there.
  bin="$(cli_bin)"; mkdir -p "$d" "$3"; test -d "${4%/*}" || exit 1; printf 'brief\n' > "$4"
  printf '#!/usr/bin/env bash\nexec bash %q "$@"\n' "$FIX/$HARNESS_CLI/fake-cli" > "$d/${bin##*/}"; chmod +x "$d/${bin##*/}"
  # Its fresh state dir comes from mktemp: keep it in this run's own dir.
  mkdir -p "$RUN_DIR/subagent-tmp"
  same "$(cd "$RUN_DIR" && TMPDIR="$RUN_DIR/subagent-tmp" FAKE_CLI_ARGS="$args" PATH="$d:$PATH" bash -c "$cmd")" "$(cat "$FIX/$HARNESS_CLI/subagent-critic.out")" &&
    has $'--cwd\n'"$3"$'\n' "$(cat "$args")" && has $'--message-file\n'"$4"$'\n' "$(cat "$args")" &&
    has $'--config\n'"$cfg"$'\n' "$(cat "$args")" && grep -qx 'state-dir: empty' "$args" ); }
# subagent_capture_ok — the real CLI ran the substitute from a lane (fixtures/cli/<cli>/subagent-*, see
# its README.md): the task named the substitute command; the critic was its own session, in the round
# dir, its one message the brief alone, and it answered in the two lines; the lane replied with them.
subagent_capture_ok(){ python3 - "$FIX/$HARNESS_CLI" <<'PY'
import json, sys
d = sys.argv[1]
task = open(f"{d}/subagent-task.md").read()
rows = lambda f: [json.loads(l) for l in open(f"{d}/{f}") if l.strip()]
said = lambda r, role: ["".join(c["text"] for c in x["message"]["content"]) if isinstance(x["message"]["content"], list)
                        else x["message"]["content"] for x in r if x.get("type") == "message" and x["message"]["role"] == role]
critic, lane = rows("subagent-critic.jsonl"), rows("subagent-lane.jsonl")
asked, answer = said(critic, "user"), said(critic, "assistant")
ok = ('agent exec --config <scratch>/wt/.harness-openclaw/openclaw.json --cwd <scratch>/gauntlet/r1 --state-dir "$(mktemp -d)"' in task
      and critic[0]["cwd"] == "<scratch>/gauntlet/r1" and critic[0]["id"] != lane[0]["id"]
      and len(asked) == 1 and "Read nothing outside those two directories" in asked[0] and ".harness-task.md" not in asked[0]
      and len(answer) == 1 and answer[0].splitlines()[0].startswith("winner: ") and answer[0].splitlines()[1].startswith("gap: ")
      and all(l in said(lane, "assistant")[-1] for l in answer[0].splitlines()))
sys.exit(0 if ok else 1)
PY
}
# checkpoint_ok — host A: an impl lane (spawn_impl) runs issue 7 through this CLI, its prompt's
# CHECKPOINT PROTOCOL naming the handoff skill as the CLI invokes a skill (handoff-skill, #303);
# `pause --force` types the checkpoint into it through the adapter — naming that skill the same way,
# and the handoff marker — and marks the fleet paused, killing nothing.
checkpoint_ok(){ local sess msg
  spawn_impl 7 "ISSUE 7 DONE" >/dev/null 2>&1 || return 1
  sess="$(sess_impl main 7)"; lane_ok "$sess" "$WORKTREES_DIR/main-i7" "ISSUE 7 DONE" || return 1
  names_handoff_skill "$WORKTREES_DIR/main-i7/.harness-task.md" || return 1
  FAKE_LIVE="$sess" FAKE_LABELS='["agent-paused"]' RUN_DIR="$RUN_DIR" bash "$HERE/../scripts/pause.sh" --force >/dev/null 2>&1 || return 1
  msg="$(sent_text "$sess")"
  has "HARNESS CHECKPOINT" "$msg" && has "run the $(cat "$FIX/$HARNESS_CLI/handoff-skill") skill" "$msg" &&
    has '<!-- harness-handoff issue=7 branch=issue/7 -->' "$msg" && test -f "$RUN_DIR/PAUSED" && not grep -q '^kill-session' "$TMUXLOG"; }
# names_handoff_skill <task file> — the rendered prompt names the CLI's handoff skill (handoff-skill)
# and no other CLI's spelling of it: `/handoff` is a built-in that fails on hermes (handoff.txt).
names_handoff_skill(){ local want; want="$(cat "$FIX/$HARNESS_CLI/handoff-skill")"
  grep -qF "run the $want skill and post the handoff" "$1" && lacks "{{HANDOFF_SKILL}}" "$(cat "$1")" &&
    { [[ $want == /handoff ]] || lacks "/handoff" "$(cat "$1")"; }; }
host_a(){ RUN_DIR="$RUN_DIR/host-a-$HARNESS_CLI"; PAUSE_FLAG="$RUN_DIR/PAUSED"; mkdir -p "$RUN_DIR"
  source "$HERE/../scripts/drive.sh"; lane_env; }
checkpoint_skill_ok(){ ( host_a; checkpoint_ok ); }
# pause_resume_ok — host A checkpoints (checkpoint_ok); host B, with none of A's local state (its own
# state dir, run dir, worktrees), resumes issue 7 from GitHub alone — the agent-paused label, the
# pushed branch, the handoff comment — rendering resume.md with the handoff, through the adapter.
pause_resume_ok(){ ( host_a; checkpoint_ok || exit 1
  local b="${RUN_DIR%/*}/host-b-$HARNESS_CLI"; mkdir -p "$b"
  RUN_DIR="$b/run" STATE_DIR="$b/state" WORKTREES_DIR="$b/worktrees"; PAUSE_FLAG="$RUN_DIR/PAUSED"; mkdir -p "$RUN_DIR"
  lane_env
  FAKE_LABELS='["agent-paused"]' FAKE_REMOTE_BRANCH=issue/7
  FAKE_HANDOFF=$'<!-- harness-handoff issue=7 branch=issue/7 -->\nHOST A LEFT OFF HERE'
  spawn_impl 7 "ISSUE 7 DONE" >/dev/null 2>&1 || exit 1
  lane_ok "$(sess_impl main 7)" "$WORKTREES_DIR/main-i7" "ISSUE 7 DONE" &&
    grep -qF "HOST A LEFT OFF HERE" "$WORKTREES_DIR/main-i7/.harness-task.md" &&
    grep -qF "BEGIN HANDOFF" "$WORKTREES_DIR/main-i7/.harness-task.md" ); }
# frozen_ok <kind> — #180: the CLI's idle pane and its <kind> pane (trust dialog, limit), drawn in
# real tmux panes (a private server) and gone quiet. supervise.sh nudges the idle prompt and never
# types into the other (a trust dialog is logged as stuck, #660; a limit pane is left alone). A missing fixture fails the cell: no half of it is skipped (#305).
# On a host with no tmux (Windows, #493) the cell is its headless twin: the same supervisor rules on the CLI's headless
# lanes (headless_supervisor_ok — an idle lane is nudged, a limit-parked one is never typed into); a lane's CLI is
# trusted at launch (headless_launch_ok), so the trust dialog the pane would show never appears there.
frozen_ok(){ ( if ! command -v tmux >/dev/null; then
    [[ -f $FIX/$HARNESS_CLI/idle.txt && -f $FIX/$HARNESS_CLI/$1.txt ]] || exit 1   # the same fixture check: no half skipped
    headless_supervisor_ok && { [[ $1 != trust ]] || headless_launch_ok; }; exit; fi
  local cli="$HARNESS_CLI" other="$1" k i
  tmux_short_dir   # #1077: not under $RUN_DIR — the gate's TMPDIR made that socket path longer than tmux accepts
  export HARNESS_SUPERVISE_CONF=/dev/null HARNESS_SUPERVISE_STATE="$RUN_DIR/sup-$cli" HARNESS_SUPERVISE_LOG="$RUN_DIR/sup-$cli.log"
  source "$HERE/../scripts/supervise.sh"; SUP_DRY=1 CPU_ACTIVE_S=0
  trap 'tmux kill-server 2>/dev/null; tmp_cleanup' EXIT
  for k in idle "$other"; do [[ -f $FIX/$cli/$k.txt ]] || exit 1
    tmux new-session -d -s "$cli-$k" -x 160 -y 45 "cat '$FIX/$cli/$k.txt'; exec sleep 600"; done
  for (( i = 0; i < 50; i++ )); do tmux capture-pane -p -t "$cli-idle" 2>/dev/null | grep -qE "$(cli_idle_re)" && break; command sleep 0.1; done
  command sleep 0.3
  for i in 1 2; do for k in idle "$other"; do
    sup_watch_pane "$cli-$k" "$SUP_STATE/panes/$cli-$k" 0 0 "nudge-$k" "$cli"; done; done
  grep -qF "send-keys -t $cli-idle -l nudge-idle" "$SUP_LOG" || exit 1
  # #660: the quiet trust dialog is a stuck lane — logged by name, and no key is ever sent to it; a limit-parked pane is left alone.
  if [[ $other == trust ]]; then grep -qF "dialog: $cli-$other " "$SUP_LOG" && not grep -qE "send-keys -t $cli-$other|nudge-$other" "$SUP_LOG"
  else not grep -qF "$cli-$other" "$SUP_LOG"; fi ); }
# rtdd_event_ok — #186: a lane launched through this CLI calls `rtdd which` from its turn; rtdd sees
# the session's env through the CLI and logs it, and `harness stats` joins the call to the lane's
# session and issue. A CLI whose turns do not run in the pane's env has its fake drop what it would
# not pass on (hermes: every lane variable its seeded config leaves out of client_env_passthrough).
rtdd_event_ok(){ ( lane_env; local wd="$RUN_DIR/rtdd-$HARNESS_CLI" sess uuid
  export HARNESS_EVENTS_FILE="$RUN_DIR/rtdd-$HARNESS_CLI.events" HARNESS_RTDD_EVENTS_FILE="$RUN_DIR/rtdd-$HARNESS_CLI.jsonl"
  rm -f "$HARNESS_EVENTS_FILE" "$HARNESS_RTDD_EVENTS_FILE"; new_wd "$wd"
  GOAL=ISSUE:11 PROMISE="ISSUE 11 DONE" MAXITER=5 STAT_PRD=5; sess="$(sess_impl main 11)"
  launch_agent "$sess" "$wd" >/dev/null 2>&1
  FAKE_CLI_TURN='rtdd which --base origin/main' run_pane "$sess" "$wd" || exit 1
  uuid="$(state_uuid "$wd")"
  python3 "$HERE/../scripts/stats.py" report --issue 11 -R acme/widget --json 2>/dev/null | python3 -c 'import json, sys
d = json.load(sys.stdin); by = {s["session"]: s["rtdd"] for s in d["sessions"]}
sys.exit(0 if d["rtdd"].get("which") == 1 and by.get(sys.argv[1], {}).get("which") == 1 else 1)' "$uuid" ); }
# init_choice_ok — `harness init` answered with this CLI (its non-interactive answer: the config key
# in the environment) writes it to the config, and a fleet that loads that config (lib.sh) drives it.
init_choice_ok(){ local cli="$HARNESS_CLI" d="$RUN_DIR/init-$HARNESS_CLI" out
  mkdir -p "$d"
  ( cd "$d" && env -u HARNESS_CLI STATE_DIR="$d/.harness" HARNESS_INIT_NONINTERACTIVE=1 "$CLI_CONFIG_VAR=$cli" \
      HARNESS_SESS_PREFIX=hzinit bash "$HERE/../scripts/init.sh" ) </dev/null >/dev/null 2>&1 || return 1
  out="$(cd "$d" && env -u HARNESS_CLI STATE_DIR="$d/.harness" bash -c 'source "$1"; cli_name; cli_launch /wd uuid "" ""' _ \
    "$HERE/../scripts/lib.sh" 2>/dev/null)"
  grep -qxF ": \"\${$CLI_CONFIG_VAR:=$cli}\"" "$d/.harness/config" &&
    same "$(sed -n 1p <<<"$out")" "$cli" && same "$(sed -n 2p <<<"$out")" "$(cli_launch /wd uuid "" "")"; }
# prereqs_ok — `harness setup` through the adapter: with no binary it names the binary's install command
# and fails, and --install installs the binary by that command (#316); with the binary but none of its plugins it names each missing one and fails; --install installs each
# through the binary, by the command it named, and then passes. A CLI Harness installs nothing into
# (copilot: its goal loop is Harness's own; opencode: its loop plugin loads from the engine,
# fixtures/cli/<cli>/installs-nothing) passes on the binary alone, naming nothing missing. The binary
# answers --version with the fixtures' (opencode refuses any but a 1.x).
prereqs_ok(){ ( local d="$RUN_DIR/prereqs-$HARNESS_CLI" bin out missing p
  export HOME="$d/home"; mkdir -p "$HOME" "$d/bin" "$d/none"
  unset CLAUDE_CONFIG_DIR COPILOT_HOME HARNESS_USER_SKILLS HARNESS_AGY_USER_SKILLS HARNESS_CODEX_USER_SKILLS \
    HARNESS_COPILOT_USER_SKILLS   # every skill dir under this HOME: one CLI's --install never feeds the next
  bin="$(cli_bin)"
  out="$(PATH="$d/none" cli_prereqs 2>&1)" && exit 1
  grep -qF "MISSING $HARNESS_CLI binary ($bin)" <<<"$out" || exit 1
  printf '#!/bin/sh\necho "$*" >> %q\n[ "$1" = --version ] && head -1 %q\nexit 0\n' "$d/calls" "$FIX/$HARNESS_CLI/VERSION" > "$d/stub"
  chmod +x "$d/stub"
  # #316: every vendor ships a non-interactive install (an npm package or a curl release script), so
  # --install runs the command it named. This PATH holds stubs of both that log the call: npm puts
  # the binary in, curl serves the script that does.
  fetch="$(sed -n "s/^MISSING $HARNESS_CLI binary ($bin): //p" <<<"$out")"; fetch="${fetch%% |*}"
  mkdir -p "$d/fetch"; for p in bash sh grep head; do ln -sf "$(command -v $p)" "$d/fetch/$p"; done
  printf '#!/bin/sh\necho "npm $*" >> %q\n%q %q %q\n' "$d/fetched" "$(command -v cp)" "$d/stub" "$d/fetch/$bin" > "$d/fetch/npm"
  printf '#!/bin/sh\necho "curl $*" >> %q\necho "%q %q %q"\n' "$d/fetched" "$(command -v cp)" "$d/stub" "$d/fetch/$bin" > "$d/fetch/curl"
  chmod +x "$d/fetch/npm" "$d/fetch/curl"
  fp="$d/fetch"; host_is_windows && fp="$d/fetch:/usr/bin"   # ln -s COPIES an exe in Git Bash, and a copied bash lacks msys-2.0.dll: use the real tools (#606)
  out="$(PATH="$fp" HARNESS_INSTALL_CLI_BIN=1 _cli_call prereqs --install 2>&1)"
  grep -qxF "ok      $HARNESS_CLI binary ($bin)" <<<"$out" || grep -qF "ok      $HARNESS_CLI binary ($bin," <<<"$out" || exit 1
  grep -qF -- "${fetch##* }" "$d/fetched" && [[ $(cut -d' ' -f1 "$d/fetched" | sort -u) == "${fetch%% *}" ]] || exit 1
  rm -f "$d/fetch/$bin"; : > "$d/calls"; cp "$d/stub" "$d/bin/$bin"; export PATH="$d/bin:$PATH"
  # The handoff skill is missing on this empty HOME too (#303): handoff_skill_ok is its cell.
  out="$(cli_prereqs 2>&1)" && exit 1
  missing="$(sed -n "s/^MISSING [^:]*: $bin //p" <<<"$out")"
  if [[ -z $missing ]]; then [[ $(cli_loop) == driven || -s "$FIX/$HARNESS_CLI/installs-nothing" ]] || exit 1; fi
  cli_prereqs --install >/dev/null 2>&1 || exit 1
  [[ -z $missing ]] || while read -r p; do grep -qF -- "$p" "$d/calls" || exit 1; done <<<"$missing" ); }
# handoff_skill_ok — #303: the handoff skill every checkpoint names (checkpoint_ok). On a host without
# it `harness setup` (cli_prereqs) names it missing for this CLI; then each install path — `harness
# setup`'s --install and install.sh (install_harness_skills) — puts Harness's own skill/handoff where
# the CLI loads user skills from: fixtures/cli/<cli>/skills-dir, under HOME (docs/cli-capabilities.md).
# hermes and openclaw read that dir only as one their lane's config names (_hermes_seed,
# _openclaw_config), so their lane config must name it too. An operator's own handoff skill there is
# kept, never overwritten.
handoff_skill_ok(){ ( local d="$RUN_DIR/handoff-$HARNESS_CLI" bin out want src="$HERE/../skill/handoff/SKILL.md" wd
  export HOME="$d/home"; mkdir -p "$HOME" "$d/bin"
  unset CLAUDE_CONFIG_DIR COPILOT_HOME HARNESS_USER_SKILLS HARNESS_AGY_USER_SKILLS HARNESS_CODEX_USER_SKILLS \
    HARNESS_COPILOT_USER_SKILLS HARNESS_OPENCLAW_AGENTS_SKILLS HARNESS_HERMES_HOME
  bin="$(cli_bin)"; want="$HOME/$(cat "$FIX/$HARNESS_CLI/skills-dir")/handoff"
  printf '#!/bin/sh\n[ "$1" = --version ] && head -1 %q\nexit 0\n' "$FIX/$HARNESS_CLI/VERSION" > "$d/bin/$bin"
  chmod +x "$d/bin/$bin"; export PATH="$d/bin:$PATH"
  out="$(cli_prereqs 2>&1)" && exit 1
  grep -qF "MISSING $HARNESS_CLI skill handoff ($want)" <<<"$out" || exit 1
  cli_prereqs --install >/dev/null 2>&1
  cmp -s "$src" "$want/SKILL.md" || exit 1
  grep -qF "ok      $HARNESS_CLI skill handoff ($want)" <<<"$(cli_prereqs 2>&1)" || exit 1
  rm -rf "$HOME"; mkdir -p "$HOME"
  ( HARNESS_INSTALL_NOMAIN=1 source "$HERE/../install.sh"; HARNESS_SKILL_SRC="$HERE/../skill" install_harness_skills ) >/dev/null 2>&1
  cmp -s "$src" "$want/SKILL.md" || exit 1
  wd="$d/wd"; mkdir -p "$wd"; git -C "$wd" init -q
  case "$HARNESS_CLI" in
    hermes) _hermes_seed "$wd" >/dev/null 2>&1; { grep -qF "${want%/handoff}" "$(_hermes_home "$wd")/config.yaml" || grep -qF "$(native_path "${want%/handoff}")" "$(_hermes_home "$wd")/config.yaml"; } || exit 1 ;;   # (a native Python writes the path as C:/x, #606)
    openclaw) _openclaw_config "$wd" >/dev/null 2>&1; WANT="${want%/handoff}" python3 -c 'import json, os, sys
sys.exit(0 if os.environ["WANT"] in json.load(open(sys.argv[1]))["skills"]["load"]["extraDirs"] else 1)' "$(_openclaw_cfg "$wd")" || exit 1 ;;
  esac
  rm -rf "$want"; mkdir -p "$want"; printf 'operator own\n' > "$want/SKILL.md"   # never through Harness's link (#439)
  cli_prereqs --install >/dev/null 2>&1
  ( HARNESS_INSTALL_NOMAIN=1 source "$HERE/../install.sh"; HARNESS_SKILL_SRC="$HERE/../skill" install_harness_skills ) >/dev/null 2>&1
  [[ $(cat "$want/SKILL.md") == "operator own" ]] ); }
# prompt_skills — every skill prompts/*.md name, read off the prompts themselves: each {{skill:<name>}}.
# A skill named any other way ("`x` skill", "the x skill", "skill `x`") fails: render() would hand it
# to the CLI verbatim, and cli_prereqs would never check it. So does a bare backticked skill-like
# name (#321: "`subagent-driven-development`"), a kebab-case word that is none of Harness's labels.
prompt_skills(){ local raw
  raw="$(grep -ohE '[^ ]+ skill\b|skill `[^`]+`' "$HERE"/../prompts/*.md | grep -vE '^\{\{skill:[A-Za-z0-9_.-]+\}\} skill$|^the skill$'
    prompt_kebab_leaks "$HERE/../scripts/lib.sh" "$HERE"/../prompts/*.md)"
  [[ -z $raw ]] || { echo "a prompt names a skill outside {{skill:<name>}}: $raw" >&2; return 1; }
  grep -ohE '\{\{skill:[A-Za-z0-9_.-]+\}\}' "$HERE"/../prompts/*.md | sed -E 's/^\{\{skill:(.*)\}\}$/\1/' | sort -u; }
# prompt_skills_ok — #315: each skill a lane prompt names (prompt_skills) is one `harness setup`
# (cli_prereqs) lists for this CLI, MISSING on a host without it; --install and install.sh
# (install_harness_skills) place the engine's skill/<name> where the CLI loads user skills from
# (fixtures/cli/<cli>/skills-dir); every rendered prompt names it as this CLI invokes a skill
# (handoff-skill: `$handoff` on codex, `handoff` on hermes); an operator's own same-named skill is kept.
# rtdd's skill is rtdd's own (rtdd skill install): listed, a warning when absent, never Harness's copy.
prompt_skills_ok(){ ( local d="$RUN_DIR/prompt-skills-$HARNESS_CLI" bin out names n dir t r
  names="$(prompt_skills)" || exit 1; [[ -n $names ]] || exit 1
  export HOME="$d/home"; mkdir -p "$HOME" "$d/bin"
  unset CLAUDE_CONFIG_DIR COPILOT_HOME HARNESS_USER_SKILLS HARNESS_AGY_USER_SKILLS HARNESS_CODEX_USER_SKILLS \
    HARNESS_COPILOT_USER_SKILLS HARNESS_OPENCLAW_AGENTS_SKILLS HARNESS_HERMES_HOME
  bin="$(cli_bin)"; dir="$HOME/$(cat "$FIX/$HARNESS_CLI/skills-dir")"
  printf '#!/bin/sh\n[ "$1" = --version ] && head -1 %q\nexit 0\n' "$FIX/$HARNESS_CLI/VERSION" > "$d/bin/$bin"
  chmod +x "$d/bin/$bin"; export PATH="$d/bin:$PATH"
  out="$(cli_prereqs 2>&1)" && exit 1
  for n in $names; do
    if [[ $n == rtdd ]]; then grep -qF "WARN    $HARNESS_CLI skill rtdd ($dir/rtdd)" <<<"$out" || exit 1; continue; fi
    grep -qF "MISSING $HARNESS_CLI skill $n ($dir/$n)" <<<"$out" || exit 1
  done
  cli_prereqs --install >/dev/null 2>&1; out="$(cli_prereqs 2>&1)"
  for n in $names; do [[ $n == rtdd ]] && continue
    grep -qF "ok      $HARNESS_CLI skill $n ($dir/$n)" <<<"$out" && diff -rq "$HERE/../skill/$n" "$dir/$n" >/dev/null || exit 1
  done
  rm -rf "$HOME"; mkdir -p "$HOME"
  ( HARNESS_INSTALL_NOMAIN=1 source "$HERE/../install.sh"; HARNESS_SKILL_SRC="$HERE/../skill" install_harness_skills ) >/dev/null 2>&1
  for n in $names; do [[ $n == rtdd ]] || diff -rq "$HERE/../skill/$n" "$dir/$n" >/dev/null || exit 1; done
  for t in "$HERE"/../prompts/[a-z]*.md; do
    r="$(render "$t")"; lacks "{{skill:" "$r" || exit 1
    for n in $(grep -ohE '\{\{skill:[A-Za-z0-9_.-]+\}\}' "$t" $(grep -oE '\{\{> *[A-Za-z0-9_.-]+' "$t" |
        sed -E "s#^\{\{> *#$HERE/../prompts/#") | sed -E 's/^\{\{skill:(.*)\}\}$/\1/' | sort -u); do
      has " $(sed "s/handoff/$n/" "$FIX/$HARNESS_CLI/handoff-skill") skill" "$r" || exit 1
    done
  done
  for n in $names; do [[ $n == rtdd ]] && continue; rm -rf "$dir/$n"; mkdir -p "$dir/$n"; printf 'operator own\n' > "$dir/$n/SKILL.md"; done
  cli_prereqs --install >/dev/null 2>&1
  ( HARNESS_INSTALL_NOMAIN=1 source "$HERE/../install.sh"; HARNESS_SKILL_SRC="$HERE/../skill" install_harness_skills ) >/dev/null 2>&1
  for n in $names; do [[ $n == rtdd ]] || [[ $(cat "$dir/$n/SKILL.md") == "operator own" ]] || exit 1; done ); }

# operator_skills_ok — #439: with the CLI installed (its binary on PATH), install.sh's
# install_harness_skills links every engine skill — the umbrella as harness/SKILL.md, each skill/<name>
# whole — into the dir the operator's own CLI reads user skills from (fixtures/cli/<cli>/skills-dir,
# under HOME), each a symlink resolving into the engine's skill/; a link removed is back on the next run.
operator_skills_ok(){ ( local d="$RUN_DIR/operator-skills-$HARNESS_CLI" bin dir n sk
  export HOME="$d/home"; rm -rf "$HOME"; mkdir -p "$HOME" "$d/bin"
  unset CLAUDE_CONFIG_DIR COPILOT_HOME HARNESS_USER_SKILLS HARNESS_AGY_USER_SKILLS HARNESS_CODEX_USER_SKILLS \
    HARNESS_COPILOT_USER_SKILLS HARNESS_OPENCLAW_AGENTS_SKILLS HARNESS_HERMES_HOME
  bin="$(cli_exe)"; dir="$HOME/$(cat "$FIX/$HARNESS_CLI/skills-dir")"; sk="$(cd "$HERE/../skill" && pwd -P)"
  printf '#!/bin/sh\nexit 0\n' > "$d/bin/$bin"; chmod +x "$d/bin/$bin"; export PATH="$d/bin:$PATH"
  links(){ [[ -L "$dir/harness/SKILL.md" && "$(realpath "$dir/harness/SKILL.md")" == "$sk/SKILL.md" ]] || return 1
    for n in "$sk"/*/; do n="$(basename "$n")"
      [[ -L "$dir/$n" && "$(realpath "$dir/$n")" == "$sk/$n" && -f "$dir/$n/SKILL.md" ]] || return 1; done; }
  inst(){ ( HARNESS_INSTALL_NOMAIN=1 source "$HERE/../install.sh"; HARNESS_SKILL_SRC="$HERE/../skill" install_harness_skills ) >/dev/null 2>&1; }
  inst; links || exit 1
  rm "$dir/harness-start"; inst; links ); }
# matrix_stub — the adapter functions HARNESS_MATRIX_STUB names, stubbed to `:` (test_cli_matrix_guard.sh);
# again after sourcing a script that re-sources lib.sh, which reloads the adapter.
matrix_stub(){ local f; for f in ${HARNESS_MATRIX_STUB:-}; do eval "$(cli_name)_$f(){ :; }"; done; }

# --- the headless session backend (#353, PRD #344) -------------------------------------------------
# Each headless-* row runs the CLI with HARNESS_SESSION_BACKEND=headless through the code path the
# row names — launch_agent, cli_send, the watchdog, the driven goal loop, turn_interrupt, pause.sh,
# spawn_impl, supervise.sh, cli_limit_usage, the stats sweep, stop.sh — on the CLI's own headless lane
# runner (cli_headless), a real detached process, whose CLI is the fake replaying the stream-json the
# real CLI printed (fixtures/cli/<cli>/stream-json/, see its README.md). A CLI with no runner
# (cli_headless_list) is refused on that backend (cli_backend_check): its rows are n/a, tmux-only.
HEADLESS_ROWS="launch send busy-idle limit-parks transient-stalls loop-mode interrupt checkpoint resume supervisor-frozen-session usage-windows stats-session-end-usage stop sweep-detached-jobs"
# hl_fixdir — the dir of the CLI's captured turns: claude's stream-json (stream-json/), opencode's
# `run --format json` (run-json/, #482), openclaw's `agent exec --json` envelopes (agent-json/, #485).
hl_fixdir(){ local d; for d in run-json agent-json; do [[ -d "$FIX/$HARNESS_CLI/$d" ]] && { echo "$d"; return; }; done; echo stream-json; }
# hl_first_turn_ok <argv json> <uuid> — a new session's first turn: claude is handed the lane's id
# (--session-id); opencode picks its own, so it is handed none. hl_resumes <argv json> <session> — a later
# turn (or a relaunched lane's first) continues that session: claude --resume, opencode --session, hermes -c <title>,
# copilot --session-id=<id> again, openclaw (no resume id) the lane's --state-dir again, agy --conversation (agy names its own
# conversations, as opencode does its sessions).
hl_first_turn_ok(){ case $HARNESS_CLI in
  codex) has '"exec"' "$1" && lacks '"resume"' "$1" ;;   # codex (#481) names its own thread: handed none
  opencode) has '"run", "--format", "json"' "$1" && lacks '"--session"' "$1" ;;
  agy) has '"--input-format", "stream-json", "--output-format", "stream-json", "-p="' "$1" && lacks '"--conversation"' "$1" ;;   # agy picks its own conversation id (#486)
  hermes) has "\"-c\", \"$2\", \"--create-if-missing\"" "$1" && has '"--format", "stream-json"' "$1" ;;
  openclaw) has '"agent", "exec", "--json", "--message-file", "-"' "$1" && lacks '"--session-id"' "$1" ;;   # agent exec has no session id (#485)
  copilot) has "\"--session-id=$2\"" "$1" ;;   # copilot names its session on every turn: it creates it, then resumes it (#483)
  *) has "\"--session-id\", \"$2\"" "$1" ;; esac; }
hl_resumes(){ case $HARNESS_CLI in
  codex) has '"exec", "resume"' "$1" && has "\"$2\"" "$1" ;;   # `codex exec resume … <thread id> -`
  opencode) has "\"--session\", \"$2\"" "$1" ;;
  agy) has "\"--conversation\", \"$2\"" "$1" ;;
  hermes) has "\"-c\", \"$2\"" "$1" && lacks '"--session-id"' "$1" ;;
  openclaw) has '"--state-dir", "' "$1" && has '/.harness-openclaw"' "$1" && lacks '"--session-id"' "$1" && lacks '"--resume"' "$1" ;;   # no resume id: a turn is the lane's state dir again (#485)
  copilot) has "\"--session-id=$2\"" "$1" ;;
  *) has "\"--resume\", \"$2\"" "$1" && lacks '"--session-id"' "$1" ;; esac; }
hl_started(){ [[ "$(hl_field "$1" session_started)" == true ]]; }
# hl_env — this (sub)shell on the headless backend: lanes in a dir of its own, the CLI the fake (a copy
# of the stream-json dir whose rate-limit windows reset an hour from now: a passed reset is skipped),
# no status-line drop or usage command. Every process it starts is killed on exit, by pid — never a
# pattern: the host runs other lanes.
hl_env(){ HL="$RUN_DIR/hl-$HARNESS_CLI-$BASHPID"; mkdir -p "$HL/lanes" "$HL/fake" "$HL/run"
  # Its own run dir and worktrees too: the stats sweep ends every .stats session of its run dir.
  export RUN_DIR="$HL/run" WORKTREES_DIR="$HL/worktrees" HARNESS_USAGE_DIR="$HL/usage"; PAUSE_FLAG="$RUN_DIR/PAUSED"
  export HARNESS_SESSION_BACKEND=headless HARNESS_HEADLESS_DIR="$HL/lanes" HARNESS_SESS_PREFIX=hz HARNESS_INTERRUPT_WAIT=10
  export HARNESS_STALL_RETRIES=3 HARNESS_LIMIT_NUDGE_EVERY=1 HARNESS_EVENTS_FILE="$HL/events.jsonl" HARNESS_CLAUDE_CONFIG_DIRS="$HL/no-config"
  unset HARNESS_USAGE_CMD CLAUDE_CONFIG_DIR
  if [[ -n "${HARNESS_MATRIX_HEADLESS_PLATFORM:-}" ]]; then export HARNESS_PLATFORM="$HARNESS_MATRIX_HEADLESS_PLATFORM"
    # forced onto the Windows paths on a host that is not Windows, portable.py wants an msvcrt: a flock-backed one
    [[ $HARNESS_PLATFORM == windows && "$(uname -s)" != MINGW* && "$(uname -s)" != MSYS* ]] &&
      export PYTHONPATH="$HERE/fixtures/windows-on-linux${PYTHONPATH:+:$PYTHONPATH}"
  fi
  export XDG_DATA_HOME="$HL/xdg-data"   # where an opencode lane's sessions and usage are read from (#482)
  export HARNESS_HERMES_HOME="$HL/hermes-op"   # the operator home a hermes lane's profile is made from and read in (#484)
  export CODEX_HOME="$HL/codex-home"    # where a codex lane's rollouts (usage windows, stats) are read from (#481)
  export HARNESS_AGY_HOME="$HL/agy-home"   # where an agy lane's turns leave its conversation, cache and brain (#486)
  export COPILOT_HOME="$HL/copilot-home"   # what a copilot lane's turns leave (session-state/<id>/events.jsonl, #483)
  cp -r "$FIX/$HARNESS_CLI/$(hl_fixdir)/"* "$HL/fake/" || return 1
  [[ -f "$FIX/$HARNESS_CLI/transcript.db" ]] && cp "$FIX/$HARNESS_CLI/transcript.db" "$HL/fake/"
  [[ $HARNESS_CLI == hermes ]] && cp "$FIX/hermes/usage-windows.json" "$HL/fake/"   # what the fake's `usage --json` prints
  export HARNESS_OPENCLAW_CONFIG="$HL/openclaw-op/openclaw.json"   # the operator config an openclaw lane's own includes (#485)
  [[ $HARNESS_CLI == openclaw ]] && cp "$FIX/openclaw/usage-windows.json" "$HL/fake/"   # what the fake's `status --usage --json` prints
  [[ $HARNESS_CLI == agy ]] && cp "$FIX/agy/usage-windows.json" "$HL/fake/"   # …and the fake's `-p /usage`
  python3 - "$HL/fake" <<'PY' || return 1
import glob, json, sys, time
for f in glob.glob(sys.argv[1] + "/*.jsonl"):
    rows = [json.loads(l) for l in open(f) if l.strip()]
    for r in rows:
        info = r.get("rate_limit_info") or {}
        for w in [info] + list((info.get("unifiedWindows") or {}).values()):
            if "resetsAt" in w:
                w["resetsAt"] = int(time.time()) + 3600
    open(f, "w").write("".join(json.dumps(r) + "\n" for r in rows))
PY
  export "HARNESS_${HARNESS_CLI^^}_BIN=python3 $(native_path "$HL/fake/fake-$HARNESS_CLI")"   # a native Python cannot open /c/...
  log(){ printf '%s\n' "$*" >> "$HL/harness.log"; }; limit_checkpoint_once(){ :; }
  trap hl_cleanup EXIT; }
hl_cleanup(){ local d p; shopt -s nullglob
  for d in "$HL"/lanes/*/; do p="$(cat "$d/pid" 2>/dev/null)"; [[ $p =~ ^[0-9]+$ ]] && kill -KILL "$p" 2>/dev/null; done
  for d in "$HL"/fake-*/; do
    for p in $(python3 -c 'import json, sys; [print(json.loads(l)["pid"]) for l in open(sys.argv[1])]' "$d/calls.jsonl" 2>/dev/null) \
        $(cat "$d/pids" 2>/dev/null); do [[ $p =~ ^[0-9]+$ ]] || continue
      # a fake agent's pids are the native ones it printed (os.getpid()): only taskkill reaches them on Windows (#606)
      kill -KILL "$p" 2>/dev/null; host_is_windows && [[ $p -gt 1 ]] && winpid_kill_tree "$p"; done
  done; shopt -u nullglob; }
# hl_lane <name> <plan…> — a fresh worktree $WD and the fake's dir for the lane on it, replaying <plan>
# (one stream-json fixture per turn: normal, tool-use, limit, transient, hang; text after it replaces
# the reply).
hl_lane(){ WD="$HL/wd-$1"; new_wd "$WD"; export FAKE_CLAUDE_DIR="$HL/fake-$1"; mkdir -p "$FAKE_CLAUDE_DIR"; shift
  printf '%s\n' "$@" > "$FAKE_CLAUDE_DIR/plan"; }
# A Windows host forks ~10x slower and the matrix runs its CLIs side by side there, so a headless lane's turn can take far longer than
# the Linux timings below (#969): every wait is scaled up. It returns as soon as its condition holds, so a green cell pays nothing.
# hl_wait <seconds> <command…> — #1280: the budget is WALL CLOCK ($SECONDS, no fork), scaled 8x on Windows. It used to be <seconds> x 10 tries
# of `sleep 0.1`, and on Git Bash those tries go by in well under half the time (#969, scripts/session/headless.sh _hl_start_tries), so a
# 15 s wait could end after ~6 s while a native Python runner was still starting: `copilot supervisor-frozen-session` FAILed on a loaded host.
hl_wait(){ local t="$1" end; shift; host_is_windows && t=$(( t * 8 )); end=$(( SECONDS + t ))
  while :; do "$@" && return 0; (( SECONDS >= end )) && return 1; command sleep 0.1; done; }
hl_alive(){ alive_any "$1"; }   # by its MSYS pid or (Windows) the native one a fake agent records (#606)
# hl_calls <field> — that field of each turn the fake ran (argv, prompt), one JSON value per line.
hl_calls(){ python3 -c 'import json, sys; [print(json.dumps(json.loads(l)[sys.argv[2]])) for l in open(sys.argv[1])]' \
  "$FAKE_CLAUDE_DIR/calls.jsonl" "$1" 2>/dev/null; }
hl_field(){ python3 "$HERE/../scripts/cli/headless_core.py" state --lane "$(headless_lane_dir "$1")" --field "$2" 2>/dev/null; }
hl_busy(){ cli_pane_busy "$(sess_capture "$1")"; }
hl_idle(){ local p; p="$(sess_capture "$1")" && cli_pane_prompt "$p" && not cli_pane_busy "$p"; }
# hl_turn <sess> <n> — the lane has ended its <n>th turn and sits at its prompt.
hl_turn(){ [[ "$(hl_field "$1" turn)" == "$2" && "$(hl_field "$1" state)" != busy ]] && hl_idle "$1"; }
hl_launch(){ local s="$1"; shift; env_launch "$@" launch_agent "$s" "$WD" >/dev/null 2>&1; }
env_launch(){ local kv=(); while [[ $1 == *=* ]]; do kv+=("$1"); shift; done; ( for a in "${kv[@]}"; do export "$a"; done; "$@" ); }

# headless_launch_ok — launch_agent prepares the worktree as for a pane (trusted, bypassed, the goal loop
# armed) and starts the CLI's runner on it, not a typed launch line: the lane is live and listed, its
# first turn's prompt is the bootstrap on stdin under the loop's session id, and no argv carries the task.
headless_launch_ok(){ ( hl_env; local s=hz-main-i21 uuid; hl_lane launch normal
  hl_launch "$s" GOAL=ISSUE:21 PROMISE="ISSUE 21 DONE" || exit 1
  sess_live "$s" && same "$(sess_list)" "$s" && cli_trusted "$WD" && cli_bypassed "$WD" || exit 1
  uuid="$(state_uuid "$WD")"; [[ -n $uuid ]] && hl_wait 10 hl_turn "$s" 1 || exit 1
  same "$(hl_calls prompt)" "\"$HARNESS_BOOTSTRAP_PROMPT\"" && hl_first_turn_ok "$(hl_calls argv)" "$uuid" &&
    lacks UNIQUE_TASK_MARKER "$(hl_calls argv)" && grep -qF "ISSUE 21 DONE" "$WD/.claude/ralph-loop.local.md" ); }
# headless_send_ok — cli_send mid-turn waits in the lane's input box and is the next turn, carrying on
# the same session (--resume).
headless_send_ok(){ ( hl_env; local s=hz-main-i22 uuid; hl_lane send normal "normal sent"; touch "$FAKE_CLAUDE_DIR/hold"
  hl_launch "$s" GOAL=ISSUE:22 || exit 1; uuid="$(state_uuid "$WD")"
  hl_wait 10 hl_busy "$s" && cli_send "$s" "$WD" "a later message" || exit 1
  grep -qxF "❯ a later message" <<<"$(sess_capture "$s")" || exit 1
  rm -f "$FAKE_CLAUDE_DIR/hold"; hl_wait 15 hl_turn "$s" 2 || exit 1
  same "$(hl_calls prompt | sed -n 2p)" '"a later message"' && hl_resumes "$(hl_calls argv | sed -n 2p)" "$(hl_field "$s" session_id)" ); }
# headless_busy_idle_ok — a running turn reads busy (its input box drawn below, as the TUI's is), never
# a stall; once it ends the lane reads as the idle prompt, not busy, not a stall and not a limit.
headless_busy_idle_ok(){ ( hl_env; local s=hz-main-i23 p; hl_lane busy normal; touch "$FAKE_CLAUDE_DIR/hold"
  hl_launch "$s" GOAL=ISSUE:23 && hl_wait 10 hl_busy "$s" || exit 1
  p="$(sess_capture "$s")"; not session_stalled "$p" && same "$(sess_state "$s")" busy || exit 1
  rm -f "$FAKE_CLAUDE_DIR/hold"; hl_wait 15 hl_turn "$s" 1 || exit 1
  p="$(sess_capture "$s")"; not session_stalled "$p" && not session_limit_idle "$p" && same "$(sess_state "$s")" idle ); }
# headless_limit_ok — a turn the usage limit ends parks the lane (with the CLI's reset time), not a
# stall; the watchdog parks it on a limit wait spec (#1066: no nudge, whatever the CLI) and, once the reset time has passed and no
# usage hold stands, the engine resumes it once: the wake-up message is the lane's next turn.
headless_limit_ok(){ ( hl_env; local s=hz-main-i24 p; hl_lane limit limit normal
  hl_launch "$s" GOAL=ISSUE:24 && hl_wait 15 hl_turn "$s" 1 || exit 1
  p="$(sess_capture "$s")"; session_limit_idle "$p" && not session_stalled "$p" && same "$(sess_state "$s")" limit &&
    { [[ -s "$FIX/$HARNESS_CLI/stream-json/limit-reset.na" ]] || [[ -n "$(limit_reset "$p")" ]]; } || exit 1
  watchdog_session "$s"; grep -qF "watchdog: $s parked at its idle prompt by the usage limit" "$HL/harness.log" &&
    grep -qF '"cond":"limit"' "$RUN_DIR/$s.wait" || exit 1
  wait_tend "$s"; same "$(hl_calls prompt | wc -l | tr -d ' ')" 1 || exit 1   # parked: the reset time is not here yet, no turn
  python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); d["not_before"]=1; json.dump(d, open(sys.argv[1],"w"))' "$RUN_DIR/$s.wait"
  wait_tend "$s"; hl_wait 15 hl_turn "$s" 2 && has "wait done: usage limit cleared" "$(hl_calls prompt | sed -n 2p)" ); }
# headless_transient_ok — a turn a transient API error ends is the #115 wedge, not a limit; the
# watchdog nudges it and the nudge runs a healthy turn.
headless_transient_ok(){ ( hl_env; local s=hz-main-i25 p; hl_lane transient transient normal
  hl_launch "$s" GOAL=ISSUE:25 && hl_wait 15 hl_turn "$s" 1 || exit 1
  p="$(sess_capture "$s")"; session_stalled "$p" && not session_limit_idle "$p" && same "$(sess_state "$s")" transient || exit 1
  watchdog_session "$s"; grep -qF "watchdog: $s wedged at its idle prompt after a transient API error" "$HL/harness.log" &&
    hl_wait 15 hl_turn "$s" 2 && has "the transient API error has cleared" "$(hl_calls prompt | sed -n 2p)" &&
    not session_stalled "$(sess_capture "$s")" ); }
# headless_loop_ok — the goal loop a headless lane runs is the driven one: the watchdog re-prompts a
# turn that ended without the promise (the promise and the bootstrap, never the task), once, and the
# turn that outputs it ends the loop, which cli_done sees.
headless_loop_ok(){ ( hl_env; local s=hz-main-i26 i; hl_lane loop "normal not yet" "normal all done <promise>LOOP DONE</promise>" normal
  same "$(cli_loop)" driven || exit 1
  hl_launch "$s" GOAL=ISSUE:26 PROMISE="LOOP DONE" MAXITER=5 || exit 1
  # 100 passes (~20 s) on Linux; a Windows host gets 10 minutes of wall clock, each pass there forking for seconds (#969).
  local win=0 end=$(( SECONDS + 600 )); host_is_windows && win=1
  for (( i = 0; i < 100 || (win && SECONDS < end); i++ )); do cli_done "$WD" && break; watchdog_session "$s"; command sleep 0.2; done
  cli_done "$WD" && same "$(hl_calls prompt | wc -l)" 2 || exit 1
  local p; p="$(hl_calls prompt | sed -n 2p)"
  has "<promise>LOOP DONE</promise>" "$p" && has "$HARNESS_BOOTSTRAP_PROMPT" "$p" && lacks UNIQUE_TASK_MARKER "$p" &&
    grep -qF "goal loop: $s ended its loop" "$HL/harness.log" ); }
# headless_interrupt_ok — turn_interrupt ends a running turn's whole process tree, the runner lives on,
# and the message queued behind the turn runs next.
headless_interrupt_ok(){ ( hl_env; local s=hz-main-i27 fpid gpid rpid; hl_lane interrupt hang normal
  hl_launch "$s" GOAL=ISSUE:27 && hl_wait 10 test -s "$FAKE_CLAUDE_DIR/pids" || exit 1
  read -r fpid gpid < "$FAKE_CLAUDE_DIR/pids"; rpid="$(sess_pane_pid "$s")"
  sess_type "$s" "Please continue — after the interrupt"; sess_enter "$s"
  touch "$FAKE_CLAUDE_DIR/hold"   # the queued turn is held: turn_interrupt reads `Interrupted` while it runs
  turn_interrupt "$s" || exit 1
  hl_wait 10 all_gone "$fpid" "$gpid" && hl_alive "$rpid" &&
    hl_wait 10 grep -qF "after the interrupt" "$FAKE_CLAUDE_DIR/calls.jsonl" ); }
# hl_checkpoint — an impl lane (spawn_impl) on issue 17 mid-turn; `pause --force` sends it the
# checkpoint, which waits behind the turn, then waits on the lane's state for the checkpoint turn and
# ends the lane. Leaves $S, $UUID (the lane's), $SID (the agent session it ran), $PAUSE_OUT.
hl_checkpoint(){ local ppid
  source "$HERE/../scripts/drive.sh"; matrix_stub; hl_env; lane_env; export HARNESS_PAUSE_GRACE=30; host_is_windows && HARNESS_PAUSE_GRACE=240   # (#969)
  log(){ printf '%s\n' "$*" >> "$HL/harness.log"; }
  hl_lane cp "normal working on it" "normal checkpointed" "normal resumed"; touch "$FAKE_CLAUDE_DIR/hold"
  spawn_impl 17 "ISSUE 17 DONE" >"$HL/spawn.out" 2>&1 || return 1
  S="$(sess_impl main 17)"; WD="$WORKTREES_DIR/main-i17"; UUID="$(state_uuid "$WD")"
  sess_live "$S" && hl_wait 10 hl_busy "$S" || return 1
  PAUSE_OUT="$HL/pause.out"
  FAKE_LABELS='["agent-paused"]' RUN_DIR="$RUN_DIR" bash "$HERE/../scripts/pause.sh" --force > "$PAUSE_OUT" 2>&1 & ppid=$!
  hl_wait 10 bash -c "grep -qF '❯ HARNESS CHECKPOINT' <<<\"\$(python3 '$HERE/../scripts/cli/claude_headless.py' pane --lane '$(headless_lane_dir "$S")')\"" || return 1
  rm -f "$FAKE_CLAUDE_DIR/hold"; wait "$ppid"; SID="$(hl_field "$S" session_id)"; }   # the agent session the lane ran
headless_checkpoint_ok(){ ( hl_checkpoint || exit 1; local msg
  msg="$(hl_calls prompt | sed -n 2p)"
  has "HARNESS CHECKPOINT" "$msg" && has "run the $(cat "$FIX/$HARNESS_CLI/handoff-skill") skill" "$msg" &&
    has '<!-- harness-handoff issue=17 branch=issue/17 -->' "$msg" && hl_resumes "$(hl_calls argv | sed -n 2p)" "$SID" &&
    grep -qF "lane ended after its checkpoint: $S" "$PAUSE_OUT" && not sess_live "$S" && same "$(hl_field "$S" state)" ended &&
    test -f "$PAUSE_FLAG" ); }
# headless_resume_ok — that checkpointed lane, re-dispatched once the pause is cleared (the agent-paused
# issue, its pushed branch, its handoff comment), relaunches in its worktree on the resume prompt and
# carries on the same claude session: its first turn resumes it, no new session is started.
headless_resume_ok(){ ( hl_checkpoint || exit 1
  rm -f "$PAUSE_FLAG"; same "$(sess_resume_id "$S" "$WD")" "$SID" || exit 1
  FAKE_LABELS='["agent-paused"]' FAKE_REMOTE_BRANCH=issue/17 FAKE_HANDOFF=$'<!-- harness-handoff issue=17 branch=issue/17 -->\nLEFT OFF HERE'
  spawn_impl 17 "ISSUE 17 DONE" >"$HL/spawn.out" 2>&1 && sess_live "$S" && hl_wait 15 hl_turn "$S" 1 || exit 1
  grep -qF "LEFT OFF HERE" "$WD/.harness-task.md" && same "$(state_uuid "$WD")" "$SID" &&
    same "$(hl_calls prompt | sed -n 3p)" "\"$HARNESS_BOOTSTRAP_PROMPT\"" &&
    hl_resumes "$(hl_calls argv | sed -n 3p)" "$SID" ); }
# headless_supervisor_ok — #351: `harness supervise` nudges a quiet idle lane through its inbox (the
# nudge is the lane's next turn) and leaves a limit-parked lane alone.
headless_supervisor_ok(){ ( hl_env; local idle=hz-main-i28 lim=hz-main-i29 iwd t
  export HARNESS_SUPERVISE_CONF=/dev/null HARNESS_SUPERVISE_STATE="$HL/sup" HARNESS_SUPERVISE_LOG="$HL/sup.log"
  source "$HERE/../scripts/supervise.sh"; matrix_stub; SUP_DRY=0
  hl_lane sup-idle normal normal; iwd="$WD"; hl_launch "$idle" GOAL=ISSUE:28 || exit 1; local ifake="$FAKE_CLAUDE_DIR"
  hl_lane sup-limit limit; hl_launch "$lim" GOAL=ISSUE:29 || exit 1
  hl_wait 15 hl_turn "$idle" 1 && hl_wait 15 hl_turn "$lim" 1 || exit 1
  for t in 1 2; do for s in "$idle" "$lim"; do sup_watch_pane "$s" "$SUP_STATE/panes/$s" 0 0 "nudge-$s" "$HARNESS_CLI"; done; done
  FAKE_CLAUDE_DIR="$ifake"; hl_wait 15 hl_turn "$idle" 2 && same "$(hl_calls prompt | sed -n 2p)" "\"nudge-$idle\"" &&
    not grep -qF "$lim" "$SUP_LOG" && same "$(hl_field "$lim" turn)" 1 ); }
# headless_usage_windows_ok — #352: no status line runs headless; the CLI's usage windows are read off
# the rate_limit_event its turn printed (the runner keeps it in state.json), each window's utilization
# as a percent, under the lane's account (`default`: no CLAUDE_CONFIG_DIR). A copilot lane's are the
# quotaSnapshots its turn left in the session-state file (cli_limit_usage reads the newest), the same source
# a pane's are read from (#483).
headless_usage_windows_ok(){ ( hl_env; local s=hz-main-i30; hl_lane usage tool-use
  hl_launch "$s" GOAL=ISSUE:30 && hl_wait 15 hl_turn "$s" 1 || exit 1
  same "$(cli_limit_usage | cut -f1-3 | sort)" "$(sort "$(hl_usage_expected)")" ); }
# hl_usage_expected — the usage windows the CLI's adapter reports for the lane: claude's own, folded from the
# stream's rate_limit_event (stream-json/); hermes's, the provider's `hermes usage --json`, openclaw's, its `status --usage --json`, and
# agy's, its `-p /usage` (the tmux rows').
hl_usage_expected(){ case $HARNESS_CLI in hermes|openclaw|agy) echo "$FIX/$HARNESS_CLI/usage-windows.expected" ;; *) echo "$FIX/$HARNESS_CLI/stream-json/usage-windows.expected" ;; esac; }
# hl_stats_want — the files the stats row's expected usage is folded from: claude's two turns' own stream-json
# `result` usage; opencode's session lives in its database (the fake wrote transcript.db there), which
# its adapter folds (usage.expected); copilot's turns leave their usage_records in its session-state file, which
# its adapter folds the same way (stream-json/usage.expected: the two turns' disk/ records); openclaw's turns' envelopes
# are recorded in the lane's runs/<id>.jsonl (agent-json/usage.expected: the two captured turns' usage, #485).
hl_stats_want(){ case $HARNESS_CLI in
  opencode|hermes|agy) echo "$FIX/$HARNESS_CLI/usage.expected" ;;   # agy: the fold of the conversation db its fake left (#486)
  codex) echo "$FIX/codex/stream-json/stats.expected" ;;   # (#481) the two turns' rollout token_count lines, folded
  openclaw) echo "$FIX/openclaw/agent-json/usage.expected" ;;
  copilot) echo "$FIX/copilot/stream-json/usage.expected" ;;   # the usage_records the fake leaves in session-state (#483)
  *) echo "$HL/fake/tool-use.jsonl $HL/fake/normal.jsonl" ;; esac; }
# headless_stats_ok — #352: once the lane's runner has exited, the stats sweep emits its session_end
# once, its usage the sum of its turns' own stream-json `result` usage (no transcript; #426: a `--resume`d
# turn's modelUsage is the session's running total, its model_usage_since_last_result the turn's), its
# session the lane's own. A copilot lane's usage is the sum of the usage_records its turns left in the
# session-state file (#483), read through the adapter (cli_transcripts, cli_usage) as a pane's is.
headless_stats_ok(){ ( hl_env; local s=hz-main-i31 uuid; hl_lane stats tool-use normal
  hl_launch "$s" GOAL=ISSUE:31 && hl_wait 15 hl_turn "$s" 1 || exit 1; uuid="$(state_uuid "$WD")"
  cli_send "$s" "$WD" "next" && hl_wait 15 hl_turn "$s" 2 || exit 1
  stats_sweep_ended; [[ -z "$(grep session_end "$HARNESS_EVENTS_FILE")" ]] || exit 1   # still live: no session_end yet
  sess_kill "$s" >/dev/null; stats_sweep_ended; stats_sweep_ended
  python3 - "$HARNESS_EVENTS_FILE" "$uuid" $(hl_stats_want) <<'PY'
import json, sys
want = {}
for f in sys.argv[3:]:
    if f.endswith(".expected"):   # opencode (#482), hermes (#484), openclaw (#485): the fold of the CLI's own record; codex (#481): of its rollouts; the model's usage.expected line
        for line in open(f):
            m, i, o, cr, cw = line.rstrip("\n").split("\t")
            want[m] = {"input": int(i), "output": int(o), "cache_read": int(cr), "cache_create": int(cw)}
        continue
    for r in map(json.loads, open(f)):
        for m, u in (r.get("model_usage_since_last_result") or {}).items() if r.get("type") == "result" else ():
            t = want.setdefault(m, {"input": 0, "output": 0, "cache_read": 0, "cache_create": 0})
            for k, d in (("inputTokens", "input"), ("outputTokens", "output"),
                         ("cacheReadInputTokens", "cache_read"), ("cacheCreationInputTokens", "cache_create")):
                t[d] += u[k]
ends = [e for e in map(json.loads, open(sys.argv[1])) if e.get("event") == "session_end"]
sys.exit(0 if want and len(ends) == 1 and ends[0].get("session") == sys.argv[2] and ends[0].get("usage") == want else 1)
PY
) }
# headless_stop_ok — `harness stop` ends a lane mid-turn: its runner, the CLI's turn and that turn's
# own child are all gone, nothing is listed, and the lane's state reads ended.
headless_stop_ok(){ ( hl_env; local s=hz-main-i32 rpid fpid gpid out p; hl_lane stop hang
  hl_launch "$s" GOAL=ISSUE:32 && hl_wait 10 test -s "$FAKE_CLAUDE_DIR/pids" || exit 1
  read -r fpid gpid < "$FAKE_CLAUDE_DIR/pids"; rpid="$(sess_pane_pid "$s")"; [[ -n $rpid ]] || exit 1
  out="$(bash "$HERE/../scripts/stop.sh" 2>&1)"; has "killed headless $s" "$out" || exit 1
  for p in "$rpid" "$fpid" "$gpid"; do hl_wait 5 not hl_alive "$p" || exit 1; done
  same "$(sess_list)" "" && not sess_live "$s" && same "$(hl_field "$s" state)" ended ); }
# hl_bg_hook — the lane's turn-hook: each turn leaves two background jobs behind and ends normally — a
# plain `sleep &` (re-parented, in the turn's old process group) and a setsid'd one (a session of its
# own); their pids land in $FAKE_CLAUDE_DIR/bg.pids.
hl_bg_hook(){ cat > "$FAKE_CLAUDE_DIR/turn-hook" <<EOF
#!/usr/bin/env bash
sleep 777 </dev/null >/dev/null 2>&1 & echo \$! >> "$FAKE_CLAUDE_DIR/bg.pids"
setsid sleep 778 </dev/null >/dev/null 2>&1 & echo \$! >> "$FAKE_CLAUDE_DIR/bg.pids"
EOF
  chmod +x "$FAKE_CLAUDE_DIR/turn-hook"; }
# hl_session_left <uuid> — the processes still carrying HARNESS_SESSION=<uuid>.
hl_session_left(){ local p; for p in $(proc_session_pids "$1"); do hl_alive "$p" && echo "$p"; done; return 0; }
# headless_sweep_ok — #427: a lane whose turn ended normally with detached jobs behind it — idle, then
# sess_kill; and a lane that exits on its own (its runner stopped), then the stats sweep — leaves no
# process carrying its HARNESS_SESSION; a decoy carrying another uuid is never touched, and the live
# lane's jobs are left alone until it ends.
headless_sweep_ok(){ ( hl_env; export HARNESS_SWEEP_GRACE=1; local s=hz-main-i33 t=hz-main-i34 u v decoy p
  command -v setsid >/dev/null && [[ -r /proc/self/environ ]] || exit 0   # no setsid / no /proc: nothing to run
  HARNESS_SESSION="$(new_uuid)" setsid sleep 779 </dev/null >/dev/null 2>&1 & decoy=$!; echo "$decoy" > "$HL/decoy.pid"
  trap '{ kill -KILL "$decoy"; wait "$decoy"; } 2>/dev/null; for p in $(cat "$HL"/fake-*/bg.pids 2>/dev/null); do kill -KILL "$p" 2>/dev/null; done; hl_cleanup' EXIT
  hl_lane sweep-kill normal; hl_bg_hook
  hl_launch "$s" GOAL=ISSUE:33 && hl_wait 15 hl_turn "$s" 1 || exit 1; u="$(state_uuid "$WD")"
  [[ -n $u && "$(wc -l < "$FAKE_CLAUDE_DIR/bg.pids")" == 2 && -n "$(hl_session_left "$u")" ]] || exit 1
  for p in $(cat "$FAKE_CLAUDE_DIR/bg.pids"); do hl_alive "$p" || exit 1; done
  sess_sweep "$u"; for p in $(cat "$FAKE_CLAUDE_DIR/bg.pids"); do hl_alive "$p" || exit 1; done   # live: left alone
  sess_kill "$s" >/dev/null || exit 1
  [[ -z "$(hl_session_left "$u")" ]] || exit 1
  for p in $(cat "$FAKE_CLAUDE_DIR/bg.pids"); do not hl_alive "$p" || exit 1; done
  hl_lane sweep-self normal; hl_bg_hook
  hl_launch "$t" GOAL=ISSUE:34 && hl_wait 15 hl_turn "$t" 1 || exit 1; v="$(state_uuid "$WD")"
  python3 "$HERE/../scripts/cli/headless_core.py" stop --lane "$(headless_lane_dir "$t")" >/dev/null 2>&1
  hl_wait 10 not sess_live "$t" && [[ -n "$(hl_session_left "$v")" ]] || exit 1   # ended on its own: jobs outlive it
  stats_sweep_ended
  [[ -z "$(hl_session_left "$v")" ]] && hl_alive "$decoy" ); }
# headless_rows <cli> — every headless-* cell for <cli>: run where it has a headless runner; n/a where
# the headless backend refuses it as tmux-only (cli_backend_check); FAIL where it is neither.
headless_rows(){ local cli="$1" r
  if [[ -z "$(cli_headless_list | grep -xF "$cli")" ]]; then
    if not env_launch HARNESS_SESSION_BACKEND=headless cli_backend_check 2>/dev/null; then
      for r in $HEADLESS_ROWS; do na "$cli" "headless-$r" "tmux-only"; done
    else for r in $HEADLESS_ROWS; do cell "$cli" "headless-$r" false; done; fi
    return
  fi
  cell "$cli" headless-launch                  headless_launch_ok
  cell "$cli" headless-send                    headless_send_ok
  cell "$cli" headless-busy-idle               headless_busy_idle_ok
  cell "$cli" headless-limit-parks             headless_limit_ok
  cell "$cli" headless-transient-stalls        headless_transient_ok
  cell "$cli" headless-loop-mode               headless_loop_ok
  cell "$cli" headless-interrupt               headless_interrupt_ok
  cell "$cli" headless-checkpoint              headless_checkpoint_ok
  cell "$cli" headless-resume                  headless_resume_ok
  cell "$cli" headless-supervisor-frozen-session headless_supervisor_ok
  if [[ -s "$FIX/$cli/usage-windows.na" ]]; then na "$cli" headless-usage-windows "$(cat "$FIX/$cli/usage-windows.na")"
  else cell "$cli" headless-usage-windows headless_usage_windows_ok; fi
  cell "$cli" headless-stats-session-end-usage headless_stats_ok
  cell "$cli" headless-stop                    headless_stop_ok
  cell "$cli" headless-sweep-detached-jobs     headless_sweep_ok; }

# matrix_jobs — how many CLIs run at once (#943). Each CLI's cells touch nothing of another's, so a run over several CLIs is one child
# run per CLI, each with a RUN_DIR of its own, up to HARNESS_MATRIX_JOBS at a time (default: the host's cores, at most 4; 1 = one
# after the other, in this shell). Git Bash forks ~10x slower than Linux, so the matrix is ~100 min there, and the cores are what it can use.
matrix_jobs(){ local n="${HARNESS_MATRIX_JOBS:-}"
  [[ $n =~ ^[1-9][0-9]*$ ]] || { n="$(nproc 2>/dev/null)"; [[ $n =~ ^[1-9][0-9]*$ ]] || n=1; (( n > 4 )) && n=4; }
  echo "$n"; }
# matrix_child <cli> <out> — one CLI's run, as a child of this script: its stdout, stderr and status land in <out>.{out,err,rc}.
# HARNESS_MATRIX_TRACE=<file> gets a `start <cli>` and an `end <cli>` line per child (test_cli_matrix_guard.sh: the runs overlap).
matrix_child(){ local cli="$1" o="$2" t="${HARNESS_MATRIX_TRACE:-/dev/null}"
  echo "start $cli" >> "$t"
  HARNESS_MATRIX_CLIS="$cli" HARNESS_MATRIX_JOBS=1 bash "${BASH_SOURCE[0]}" "${@:3}" > "$o.out" 2> "$o.err"; echo $? > "$o.rc"
  echo "end $cli" >> "$t"; }
# matrix_parallel <n> <flags…> — the CLIs of HARNESS_MATRIX_CLIS (else every CLI) as child runs, <n> at a time; then each CLI's
# output in the CLIs' order, so the result reads as the one-after-the-other run would: a --tsv's cells in order, an assertion run's
# `ok:` lines and its `── n/m passed` per CLI. Status 1 if any child's was.
matrix_parallel(){ local par="$1" cli o running=0 rc=0; shift
  o="$RUN_DIR/par"; mkdir -p "$o"
  for cli in ${HARNESS_MATRIX_CLIS:-$(cli_list)}; do
    (( running < par )) || { wait -n; running=$((running - 1)); }
    matrix_child "$cli" "$o/$cli" "$@" & running=$((running + 1))
  done
  wait
  for cli in ${HARNESS_MATRIX_CLIS:-$(cli_list)}; do
    cat "$o/$cli.out"; cat "$o/$cli.err" >&2
    [[ "$(cat "$o/$cli.rc" 2>/dev/null)" == 0 ]] || rc=1
  done
  return "$rc"; }

rc=0
clis=(${HARNESS_MATRIX_CLIS:-$(cli_list)}); par="$(matrix_jobs)"
if (( ${#clis[@]} > 1 && par > 1 )); then matrix_parallel "$par" "$@"; exit; fi
for cli in ${HARNESS_MATRIX_CLIS:-$(cli_list)}; do
  if [[ -n $MCACHE ]] && ( mcache_hit "$cli" ); then continue; fi   # #1024: this CLI's cells were already run by this suite run
  ( cli_load "$cli" || exit 1
    [[ -z $MCACHE ]] || { CELLS="$RUN_DIR/$cli.cells"; : > "$CELLS"; }
    matrix_stub
    F="$FIX/$cli"; WD="$RUN_DIR/$cli-wd"; mkdir -p "$WD"; git -C "$WD" init -q
    printf 'GOAL: UNIQUE_TASK_MARKER\n' > "$WD/.harness-task.md"
    SID="$(cat "$F/session")"; MODEL="$(cat "$F/model")"
    plant_cli_home "$cli" "$WD"
    cell "$cli" fixtures-recorded          test -s "$F/VERSION"
    line=""; lane=""
    want launch-bootstrap-prompt launch-no-task-text && line="$(cli_launch "$WD" "$SID" "$MODEL" high)"
    want launch-bootstrap-prompt && cell "$cli" launch-bootstrap-prompt has "$HARNESS_BOOTSTRAP_PROMPT" "$line$(cli_first_input high)"
    cell "$cli" launch-no-task-text        lacks UNIQUE_TASK_MARKER "$line"
    want launch-model launch-effort-once && lane="$(lane_launch "$RUN_DIR/$cli-lane" "$MODEL" low)"
    cell "$cli" launch-model               has "$MODEL" "$lane"
    cell "$cli" launch-effort-once         effort_once_ok "$lane" low
    cell "$cli" launch-role-model          role_launch_ok "$MODEL" low
    cell "$cli" session-id                 session_id_ok
    cell "$cli" idle-is-prompt             cli_pane_prompt "$(pane "$cli" idle)"
    cell "$cli" idle-is-not-busy           not cli_pane_busy "$(pane "$cli" idle)"
    cell "$cli" busy-is-busy               every_busy_is_busy "$cli"
    if [[ -f "$F/trust.txt" ]]; then cell "$cli" trust-dialog-is-not-prompt not cli_pane_prompt "$(pane "$cli" trust)"
    elif [[ -s "$F/trust.na" ]]; then na "$cli" trust-dialog-is-not-prompt "$(cat "$F/trust.na")"
    else cell "$cli" trust-dialog-is-not-prompt false; fi
    cell "$cli" transient-stalls           session_stalled "$(pane "$cli" transient)"
    cell "$cli" idle-never-stalls          not session_stalled "$(pane "$cli" idle)"
    cell "$cli" busy-never-stalls          no_busy_stalls "$cli"
    cell "$cli" limit-parks                session_limit_idle "$(pane "$cli" limit)"
    cell "$cli" transient-is-not-limit     not session_limit_idle "$(pane "$cli" transient)"
    if [[ -s "$F/trust.na" ]] && trust_noop; then na "$cli" trust-pre-accepted "$(cat "$F/trust.na")"
    else cell "$cli" trust-pre-accepted       trust_ok; fi
    cli_trust "$WD"
    if [[ -s "$F/bypass-subagent.na" ]]; then na "$cli" bypass-covers-subagents "$(cat "$F/bypass-subagent.na")"
    else cell "$cli" bypass-covers-subagents    bypass_ok; fi
    cell "$cli" done-signal                done_signal_ok "$WD"
    cell "$cli" loop-mode                  loop_ok
    want transcripts-found && cell "$cli" transcripts-found test -n "$(cli_transcripts "$WD" "$(cli_session_id "$WD" "$SID")")"
    want usage-from-transcript && cell "$cli" usage-from-transcript same "$(cli_usage "$(cli_transcripts "$WD" "$(cli_session_id "$WD" "$SID")" | head -1)" | sort)" "$(sort "$F/usage.expected")"
    cell "$cli" stats-launch-model-effort  launch_event_ok "$MODEL" low
    cell "$cli" stats-session-end-usage    session_end_usage_ok "$WD" "$SID"
    if [[ -s "$F/usage-windows.na" ]]; then na "$cli" usage-windows "$(cat "$F/usage-windows.na")"
    else cell "$cli" usage-windows              usage_windows_ok "$cli"; fi
    cell "$cli" checkpoint-skill           checkpoint_skill_ok
    cell "$cli" handoff-skill-installed    handoff_skill_ok
    cell "$cli" prompt-skills-installed    prompt_skills_ok
    cell "$cli" operator-skills            operator_skills_ok
    cell "$cli" pause-force-resume-other-host pause_resume_ok
    cell "$cli" send-and-kill              send_and_kill_ok
    cell "$cli" inject-sessions            inject_ok
    cell "$cli" bug-lane-triage-fix        bug_lane_ok
    cell "$cli" review-gauntlet            review_ok
    cell "$cli" supervisor-frozen-session  frozen_ok limit
    if [[ -f "$F/trust.txt" ]]; then cell "$cli" supervisor-skips-trust-dialog frozen_ok trust
    elif [[ -s "$F/trust.na" ]]; then na "$cli" supervisor-skips-trust-dialog "$(cat "$F/trust.na")"
    else cell "$cli" supervisor-skips-trust-dialog false; fi
    cell "$cli" rtdd-event-context         rtdd_event_ok
    cell "$cli" prereqs-named              prereqs_ok
    cell "$cli" init-wizard-choice         init_choice_ok
    headless_rows "$cli"
    mcache_publish "$cli"
    (( TSV )) || finish ) || rc=1
done
exit "$rc"
