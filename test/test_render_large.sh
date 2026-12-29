#!/usr/bin/env bash
# test_render_large.sh — #1306: render() hands its values to python3 in a temp file, not on the command line (native Windows
# caps a command line at 32,767 characters, Linux one argument at 128 KiB), and a failed render is logged and stops the launch.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export ENGINE_DIR="$(cd "$HERE/.." && pwd)"   # a lane exports ENGINE_DIR = the installed release; this tests THIS tree
source "$HERE/../scripts/lib.sh"; source "$HERE/../scripts/drive.sh"; source "$HERE/helpers.sh"
make_env
T="$RUN_DIR/render"; mkdir -p "$T/tmp"

echo "-- values far over a command line's limit arrive unchanged"
big(){ local s="$1"; while (( ${#s} < $2 )); do s+="$s"; done; printf '%s' "${s:0:$2}"; }
PRD="$(big $'PRD line = \u00e9\u2028 {{B}} \\n "q" %s $x\n' 200000)end"   # one value over Linux's 128 KiB per argument
ISSUE="$(big $'--issue\tbody\r\n' 40000)end"
printf '{{A}}|{{B}}|{{P}}|{{E}}|{{UNSET}}\n' > "$T/t.md"
TMPDIR="$T/tmp" render "$T/t.md" A="$PRD" B="$ISSUE" P=/c/posix/path E= > "$T/out"
assert_eq "$?" 0 "render succeeds"
printf '%s|%s|/c/posix/path||{{UNSET}}\n' "$PRD" "$ISSUE" > "$T/want"
assert_ok "the output holds every value unchanged" cmp "$T/want" "$T/out"
assert_eq "$(ls -A "$T/tmp")" "" "the values file is removed"
printf 'plain\n' > "$T/p.md"
assert_eq "$(render "$T/p.md")" plain "a render with no values works"

echo "-- a failed render is visible"
out="$(TMPDIR="$T/tmp" render "$T/missing.md" A=1 2>"$T/err")"; rc=$?
assert_no "render returns non-zero" test "$rc" -eq 0
assert_eq "$out" "" "nothing of the error lands in the rendered text"
assert_ok "python's error is kept" grep -q 'missing.md' "$T/err"
assert_ok "the failure is logged" grep -q 'render .*missing.md failed' "$T/err"
assert_eq "$(ls -A "$T/tmp")" "" "the values file is removed after a failure too"

echo "-- no lane is launched on a failed render, and the log says why"
UNIT=main; SLUG=acme/widget; PROJECT=w; DESC=d; HARNESS_SPEC=""; PROMPTS_DIR="$T/no-prompts"
CHECKOUT="$RUN_DIR/co"; git init -q "$CHECKOUT"
git -C "$CHECKOUT" config user.email t@t; git -C "$CHECKOUT" config user.name t
git -C "$CHECKOUT" commit -q --allow-empty -m init
git -C "$CHECKOUT" update-ref refs/remotes/origin/main HEAD
mkdir -p "$WORKTREES_DIR"
ensure_safe(){ :; }; run_worktree_hook(){ :; }; default_branch(){ echo main; }; resume_handoff(){ :; }
launch_claude(){ echo launched >> "$T/launched"; }
GHL="$T/gh.log"; gh(){ echo "gh $*" >> "$GHL"; return 0; }
# the winsma notice appends to the task file after the render: a non-empty file must not pass for a rendered one
winsma_prelaunch_notice(){ echo notice >> "$1/.harness-task.md"; }
for row in "spawn_impl 7 DONE|7" "spawn_bug 8 fix|8" "spawn_bug 9 triage|9" "spawn_orch REVIEW 5 DONE|"; do
  call="${row%|*}"; n="${row#*|}"; : > "$GHL"; rm -f "$T/launched"
  $call > "$T/log" 2>&1; rc=$?
  assert_eq "$rc" 1 "$call fails"
  assert_no "$call launches nothing" test -e "$T/launched"
  assert_ok "$call logs the render error" grep -q 'render .*no-prompts.* failed' "$T/log"
  [[ -z "$n" ]] || assert_ok "$call releases the claim" grep -q "issue edit $n .*--remove-label agent-working" "$GHL"
done

echo "-- a large issue answer is still read (the live state check before a launch)"
assert_eq "$(issue_json_state "{\"state\":\"closed\",\"body\":\"$(big x 200000)\"}")" CLOSED "state of a 200000-character issue"
finish
