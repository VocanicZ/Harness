#!/usr/bin/env bash
# run.sh — run every test_*.sh in this dir; non-zero exit if any fails.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE" || exit 1
# Blanket hermeticity guard. lib.sh takes STATE_DIR from the environment, and a pool worker exports
# its project's STATE_DIR to every child — so running this suite from inside a live agent session
# used to point every test's CONFIG / WORKTREES_DIR / CHECKOUTS_DIR at a REAL project's .harness/.
# Hand each test its own throwaway one BEFORE it can source lib.sh. Individual tests re-pin too
# (helpers.sh make_env) so a direct `bash test_foo.sh` is safe as well; test_hermetic.sh guards both.
TMPROOT="$(mktemp -d)"
trap 'rm -rf "$TMPROOT"' EXIT
# Same blanket guard, second seam: config lines are `: "${VAR:=…}"`, so an inherited HARNESS_* from
# the live fleet running this suite BEATS the fixture's own value. Pinning paths was not enough —
# drop the config vars too, before any test can read them. (helpers.sh only defines functions at
# top level, so sourcing it here has no other effect. Tests re-drop them via make_env.)
# By its absolute path (#333): release.sh gates with `cd <tree> && bash test/run.sh`, and a
# BASH_SOURCE-relative path, read after the cd above, named test/test/helpers.sh — the guard was
# never defined, so every fleet variable reached every test. A guard that cannot load stops the run.
source "$HERE/helpers.sh" || { echo "run.sh: cannot load $HERE/helpers.sh — not running the suite unguarded" >&2; exit 1; }
unset_inherited_config
# The fleet's own tmux server is no test's (#333): a bare `tmux` in a test must never reach the
# server every co-resident fleet runs on.
unset TMUX TMUX_PANE
# …and no test may reach the host's DEFAULT server by a back door either (#649): tmux silently falls back to /tmp/tmux-$UID/ when
# TMUX_TMPDIR names a directory that no longer exists, so a test that wiped its own private home then ran `tmux kill-server` ended
# every lane on the host. A guard first on PATH refuses (exit 97) any tmux call whose TMUX_TMPDIR is unset, missing or /tmp.
tmux_guard_install || exit 1
# One locale for every run (#333): a fleet worker runs under LANG=C, where grep reads the adapters'
# multibyte pane regexes as bytes. The suite's expectations are UTF-8's; test_cli_locale.sh covers C.
unset LC_ALL; export LANG=C.UTF-8 LC_CTYPE=C.UTF-8
export HARNESS_GH_RATE_GUARD=0   # #183: no test probes the real GitHub budget; test_ghrate.sh opts in
export HARNESS_INIT_SEED=0       # #432: no non-interactive init seeds real labels; test_init.sh opts in against a stub gh
# Default INT/HUP/QUIT for every test (#553): run from a background or nohup context (the auto-release
# gate) this shell has them IGNORED, and an ignored-at-start signal is inherited by every test and cannot
# be trapped by it — test_headless_attach.sh's Ctrl-C detach hung forever on exactly that. DEFSIG restores
# the defaults a foreground run has; test_signal_defaults.sh covers it.
default_signals_prefix
# Real-Windows side effects (#492): on a Windows host a test that registers a supervise/web unit reaches the REAL Task
# Scheduler (schtasks.exe), and an install test the real winget — the first full-suite run on winsma left five
# `Harness\harness-*-<hash>` tasks behind and tripped the before/after guard. Point both at recording stubs for the whole run;
# a test that fakes either itself sets its own, as before. Not on Linux, where neither tool exists and the doctor tests
# rely on an unset HARNESS_SCHTASKS to see a missing one. host_is_windows honours HARNESS_PLATFORM=windows|posix.
if host_is_windows; then
  mkdir -p "$TMPROOT/stubs"
  printf '#!/usr/bin/env bash\necho "schtasks $*" >> "%s/stubs/schtasks.log"\ncase "$1" in /Query|//Query) exit 1;; esac\nexit 0\n' "$TMPROOT" > "$TMPROOT/stubs/schtasks"
  printf '#!/usr/bin/env bash\necho "winget $*" >> "%s/stubs/winget.log"\nexit 0\n' "$TMPROOT" > "$TMPROOT/stubs/winget"
  chmod +x "$TMPROOT/stubs/schtasks" "$TMPROOT/stubs/winget"
  export HARNESS_SCHTASKS="$TMPROOT/stubs/schtasks" HARNESS_WINGET="$TMPROOT/stubs/winget"
fi
# Per-test wall-clock cap (#492): HARNESS_TEST_TIMEOUT=<seconds> ends a test that hangs (rc 124, reported as TIMEOUT)
# instead of blocking the whole run — on a Windows host a hung child can otherwise stall the suite for hours. Unset or 0:
# no cap, as before. The run ends with one summary line per failing test and a count, so a long Windows run reads in
# one place which tests were red (the lane compares that list against the same commit on Linux).
TCAP=(); if [[ "${HARNESS_TEST_TIMEOUT:-0}" =~ ^[1-9][0-9]*$ ]] && command -v timeout >/dev/null 2>&1; then TCAP=(timeout -k 10 "$HARNESS_TEST_TIMEOUT"); fi
# isolate_for <name> — the throwaway state, host root and temp root one test (or the matrix prefetch) runs in; <name> is its folder under $TMPROOT.
isolate_for(){ local t="$1"
  export HARNESS_TEST_FILE="$t"   # the tmux guard names the test it refuses
  export STATE_DIR="$TMPROOT/$t/.harness"
  mkdir -p "$STATE_DIR/worktrees" "$STATE_DIR/checkouts" "$STATE_DIR/run/claims"
  # Host root too (lib.sh:86): it is NOT derived from STATE_DIR, and its poller registry is SHARED by
  # every co-resident fleet — a fixture entry left there aborts a real `harness start` on a bogus
  # prefix collision. Give each test its own host root as well.
  # All four: lib.sh:87-88 and :99 prefer an INHERITED HARNESS_POLLER_DIR / HARNESS_SNAPSHOTS_DIR /
  # HARNESS_FLEETS_DIR over the HARNESS_HOME a test sets for itself, and :89/:100 export them from
  # every fleet process — so pinning HARNESS_HOME alone leaves a test's own isolation defeated.
  # HARNESS_FLEETS_DIR is the same hazard one notch worse: the host fleet registry is not merely READ
  # by a co-resident fleet, its entries are DELETED by `doctor --fix` (test_doctor.sh runs exactly
  # that), so an unpinned suite can strip a live sibling fleet's prefix reservation off the real host.
  # One helper, one list (helpers.sh pin_host_home, #541): HARNESS_HOME, the fleet/poller/snapshot dirs,
  # the user-service unit dirs and tools, and the user bus — also what each test's own HARNESS_HOME goes through.
  pin_host_home "$TMPROOT/$t/host"
  mkdir -p "$HARNESS_POLLER_DIR/registry" "$HARNESS_SNAPSHOTS_DIR"
  # Temp root too (#294): every bare mktemp / tempfile.mkdtemp() a test makes lands here rather than
  # in the host's /tmp, and the whole per-test subtree goes as soon as the test ends — so a test that
  # forgets its own cleanup leaks into nothing, and peak use is one test's worth, not the suite's.
  export TMPDIR="$TMPROOT/$t/tmp"; mkdir -p "$TMPDIR"
  export HARNESS_TMP_ROOT="$TMPDIR"   # #610: the lane TMPDIR a launch makes (lane_tmpdir) goes with the test too
}
rc=0; ran=0; FAILED=()
# `run.sh test_a.sh test_b.sh` runs just those files (#493: the winsma run of the headless twins), each under the same guards.
if (( $# )); then TESTS=("$@"); else TESTS=(test_*.sh test_*.py); fi
# One CLI's matrix cells are the dearest thing the suite computes (#1024: over 25 minutes on a Windows host, where a process start costs ten
# times a Linux one), and eight files want them: test_cli_<cli>.sh for the five adapters whose own file closes on that CLI's cells,
# test_cli_matrix.sh and test_cli_readme.sh for every CLI's. HARNESS_MATRIX_CACHE is where test_cli_matrix.sh keeps a finished CLI's cells for
# the rest of this run, so they are computed once. With two CLIs or more wanted they are computed first, together, as a step of their own (the
# matrix runs its CLIs in parallel, HARNESS_MATRIX_JOBS) under the cap test_cli_matrix.sh itself has: no one of the files then waits out the
# others' cells under its own cap. A prefetch that fails changes nothing: the files run their cells live, as they did.
export HARNESS_MATRIX_CACHE="$TMPROOT/matrix-cache"
pf_all=0; pf_clis=" "
for t in "${TESTS[@]}"; do
  case "$t" in
    test_cli_matrix.sh|test_cli_readme.sh) pf_all=1;;
    test_cli_*.sh) [[ -f $t ]] || continue
      c="$(sed -n 's/.*HARNESS_MATRIX_CLIS=\([a-z0-9-]*\) bash "[^"]*test_cli_matrix\.sh" --tsv.*/\1/p' "$t" | head -1)"
      [[ -z $c || $pf_clis == *" $c "* ]] || pf_clis+="$c ";;
  esac
done
if (( pf_all )) || (( $(wc -w <<<"$pf_clis") > 1 )); then
  echo "== matrix cells: $( (( pf_all )) && echo 'every CLI' || echo "$pf_clis") (computed once for the files that read them) =="
  isolate_for matrix-prefetch
  pcap=("${TCAP[@]}")
  if (( ${#TCAP[@]} )) && host_is_windows; then
    tw="$(sed -n 's/^# harness-test-timeout-windows: *\([1-9][0-9]*\).*$/\1/p' test_cli_matrix.sh | head -1)"
    if [[ -n $tw ]] && (( tw > HARNESS_TEST_TIMEOUT )); then pcap=(timeout -k 10 "$tw"); fi
  fi
  ( (( pf_all )) || export HARNESS_MATRIX_CLIS="$(echo $pf_clis)"; "${pcap[@]}" "${DEFSIG[@]}" bash test_cli_matrix.sh --tsv >/dev/null )
  prc=$?; (( prc == 0 )) || echo "matrix cells: prefetch ended rc=$prc; the files run their cells themselves"
  rm -rf "${TMPROOT:?}/matrix-prefetch"
fi
# #1298: a file ended by the cap is a hang to explain, not a cap to raise. Read-only: the git lock files and the processes
# whose command line names the file's scratch dir are what an earlier file (or this one) left holding it.
held_by() {
  local d="$1" l c
  while IFS= read -r l; do echo "HELD: lock file $l"; done < <(find "$d" -name '*.lock' -path '*.git*' 2>/dev/null | head -20)
  # /proc/<pid>/cmdline, not `ps -ef`: under Git Bash ps shows only the program name, not the arguments that name the dir.
  for c in /proc/[0-9]*/cmdline; do
    l="$(tr '\0' ' ' < "$c" 2>/dev/null)"
    [[ $l == *"$d"* ]] && { c="${c#/proc/}"; echo "HELD: process ${c%%/*} ${l:0:300}"; }
  done
  return 0
}
for t in "${TESTS[@]}"; do
  [[ -e "$t" ]] || { [[ $# -gt 0 ]] && { echo "== $t =="; echo "FAIL: $t: no such test file"; rc=1; ran=$((ran+1)); FAILED+=("$t"); }; continue; }
  echo "== $t =="
  isolate_for "$t"
  ran=$((ran+1))
  # A fork-heavy test runs several times slower under Git Bash (#607: test_pool_lanes.sh is ~2 min on Linux, ~16 on winsma),
  # so a file may carry `# harness-test-timeout-windows: <seconds>`: on a Windows host, with a cap set, that is its cap when
  # it is longer than HARNESS_TEST_TIMEOUT. It only lengthens a cap that exists; no cap stays no cap.
  tcap=("${TCAP[@]}"); tlim="${HARNESS_TEST_TIMEOUT:-}"
  if (( ${#TCAP[@]} )) && host_is_windows; then
    tw="$(sed -n 's/^# harness-test-timeout-windows: *\([1-9][0-9]*\).*$/\1/p' "$t" | head -1)"
    if [[ -n $tw ]] && (( tw > HARNESS_TEST_TIMEOUT )); then tcap=(timeout -k 10 "$tw"); tlim="$tw"; fi
  fi
  # #892: `python3 <file>` on a Python test file with test_ functions but no `__main__` runner only defines them and exits 0 —
  # zero tests run, reported as passed. Refuse it by name rather than pass silently.
  if [[ $t == *.py ]] && grep -qE '^[[:space:]]*def test_' "$t" && ! grep -q '__main__' "$t"; then
    echo "FAIL: $t defines test_ functions but has no if __name__ == \"__main__\": runner, so python3 would run none of them"
    FAILED+=("$t"); rc=1; rm -rf "${TMPROOT:?}/$t"; continue
  fi
  # #917: the runner walks globals() when it executes, so a top-level test_ function defined BELOW the `if __name__ == "__main__":`
  # line is not registered yet and never runs, while the file still reports "all pass". Refuse it by name, with the first such test.
  if [[ $t == *.py ]] && late="$(awk '/^if __name__ == "__main__":/ {m=1; next} m && /^(async )?def test_/ {sub(/\(.*/, ""); print $NF; exit}' "$t")" && [[ -n $late ]]; then
    echo "FAIL: $t defines $late after its if __name__ == \"__main__\": runner, so python3 would never run it: move the runner to the end of the file"
    FAILED+=("$t"); rc=1; rm -rf "${TMPROOT:?}/$t"; continue
  fi
  t0=$SECONDS
  case "$t" in *.py) "${tcap[@]}" "${DEFSIG[@]}" python3 "$t";; *) "${tcap[@]}" "${DEFSIG[@]}" bash "$t";; esac
  trc=$?
  # #1297: how long each file took, so a `# harness-test-timeout-windows:` marker is set from a measurement (grep '^TIME:').
  echo "TIME: $t $((SECONDS - t0))s rc=$trc"
  if (( trc != 0 )); then rc=1; FAILED+=("$t"); (( trc == 124 )) && { echo "TIMEOUT: $t ran past HARNESS_TEST_TIMEOUT=${tlim}s"; held_by "$TMPROOT/$t"; }; fi
  rm -rf "${TMPROOT:?}/$t"
done
echo "== run.sh: $((ran-${#FAILED[@]}))/$ran test files passed =="
for t in "${FAILED[@]}"; do echo "FAILED: $t"; done
exit $rc
