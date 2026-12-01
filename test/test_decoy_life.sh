#!/usr/bin/env bash
# test_decoy_life.sh — #1279: the live-fleet decoy of the hermetic slices (hermetic_lib.sh make_live_fleet) must outlive the test it guards, and a
# decoy that is gone must say whether it exited on its own (its sleep ran out) or was killed. It was `sleep 3000`: on Windows
# test_supervise_autoupdate_headless.sh alone runs past that (cap 5400 s), so `kill -0` failed with no worker ever touched.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/helpers.sh"; source "$HERE/hermetic_lib.sh"
PRIVATE_TMP="$(mktemp -d)"; tmp_track "$PRIVATE_TMP"; export TMPDIR="$PRIVATE_TMP"

echo "=== 1. the default life outlasts every Windows cap a guarded test can carry ==="
maxcap=0; while read -r n; do (( n > maxcap )) && maxcap="$n"; done < <(sed -n 's/^# harness-test-timeout-windows: *\([1-9][0-9]*\).*$/\1/p' "$HERE"/test_*.sh)
assert_ok "the decoy lives longer than the longest harness-test-timeout-windows marker ($maxcap s)" test "$DECOY_LIFE" -gt "$maxcap"
make_live_fleet
assert_ok "a fresh decoy is alive" decoy_alive
assert_ok "...and its sleep is the full life" grep -aq "sleep.$DECOY_LIFE" "/proc/$DECOY_PID/cmdline"
kill "$DECOY_PID" 2>/dev/null; wait "$DECOY_PID" 2>/dev/null

echo "=== 2. a decoy that is gone says why, with its age ==="
( export HARNESS_DECOY_LIFE_S=1; source "$HERE/hermetic_lib.sh"
  make_live_fleet; sleep 2; wait "$DECOY_PID" 2>/dev/null
  decoy_alive 2>"$PRIVATE_TMP/why1"; echo "rc=$?" >> "$PRIVATE_TMP/why1" )
assert_ok "a decoy whose sleep ran out: 'exited on its own after N s'" grep -qE 'exited on its own after [0-9]+s' "$PRIVATE_TMP/why1"
assert_ok "...and it is a failure (rc 1)" grep -q '^rc=1$' "$PRIVATE_TMP/why1"
( make_live_fleet; kill "$DECOY_PID"; wait "$DECOY_PID" 2>/dev/null
  decoy_alive 2>"$PRIVATE_TMP/why2"; echo "rc=$?" >> "$PRIVATE_TMP/why2" )
assert_ok "a decoy that died early: 'killed after N s'" grep -qE 'was killed after [0-9]+s' "$PRIVATE_TMP/why2"
assert_ok "...and it is a failure (rc 1)" grep -q '^rc=1$' "$PRIVATE_TMP/why2"
finish
