#!/usr/bin/env bash
# test_windows_caps.sh — #1298: scripts/windows-caps.sh compares each `# harness-test-timeout-windows:` marker with the file's
# time in a full-suite log's `TIME:` lines: RAISE when the time is over half the cap, LOWER when the marker is over 6x the
# time, HANG for a marker-less file the cap ended, and nothing for a marker that holds twice the time.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/helpers.sh"; unset_inherited_config
S="$HERE/../scripts/windows-caps.sh"
T="$(mktemp -d)"; tmp_track "$T"; mkdir "$T/t"
mk(){ printf '#!/usr/bin/env bash\n%s\n' "$2" > "$T/t/$1"; }
mk test_ok.sh '# harness-test-timeout-windows: 1800'
mk test_near.sh '# harness-test-timeout-windows: 1000'
mk test_far.sh '# harness-test-timeout-windows: 7200'
mk test_hang.sh 'true'
mk test_slow.sh 'true'
mk test_fine.sh 'true'
printf 'noise\nTIME: test_ok.sh 700s rc=0\nTIME: test_near.sh 600s rc=0\nTIME: test_far.sh 100s rc=0\r\nTIME: test_hang.sh 600s rc=124\nTIME: test_slow.sh 400s rc=0\n| TIME: test_fine.sh 20s rc=0\nTIME: test_gone.sh 5s rc=0\n' > "$T/log"
out="$(bash "$S" --tests "$T/t" "$T/log" 2>&1)"; rc=$?
assert_eq "$rc" 1 "a log with rows to decide exits 1"
assert_ok "a marker that holds twice the time is not listed" bash -c '! grep -q test_ok.sh <<<"$1"' _ "$out"
assert_ok "a time over half the cap: RAISE with twice the time" grep -qE '^RAISE +test_near.sh +marker=1000 time=600s rc=0 -> marker 1200$' <<<"$out"
assert_ok "a marker over 6x the time: LOWER" grep -qE '^LOWER +test_far.sh +marker=7200 time=100s rc=0 -> marker 600$' <<<"$out"
assert_ok "a marker-less file the cap ended: HANG, no marker" grep -qE '^HANG +test_hang.sh +marker=none time=600s rc=124 -> find what held it, add no marker$' <<<"$out"
assert_ok "a marker-less file over half the default cap: RAISE" grep -qE '^RAISE +test_slow.sh +marker=none time=400s rc=0 -> marker 800$' <<<"$out"
assert_ok "a quick marker-less file, with a | prefix, is not listed; an unknown file does not fail" bash -c '! grep -qE "test_fine|test_gone" <<<"$1"' _ "$out"
printf 'TIME: test_ok.sh 700s rc=0\nTIME: test_fine.sh 20s rc=0\n' > "$T/good"
out="$(bash "$S" --tests "$T/t" "$T/good" 2>&1)"; rc=$?
assert_eq "$rc" 0 "a log where every marker holds exits 0"
assert_ok "… and says so" grep -q 'every marker holds' <<<"$out"
printf 'no times here\n' > "$T/none"
bash "$S" --tests "$T/t" "$T/none" >/dev/null 2>&1; assert_eq "$?" 2 "a log with no TIME line exits 2"
bash "$S" --tests "$T/t" "$T/missing" >/dev/null 2>&1; assert_eq "$?" 2 "a missing log exits 2"
bash "$S" --default -5 "$T/good" >/dev/null 2>&1; assert_eq "$?" 2 "a bad --default exits 2"
assert_ok "suite.sh lists the TIME lines in its log, not only under HX_VERBOSE" grep -qE "grep '\^TIME: '" "$HERE/smoke/winsma/suite.sh"
finish
