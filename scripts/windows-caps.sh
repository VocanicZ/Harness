#!/usr/bin/env bash
# windows-caps.sh — #1298: compare every `# harness-test-timeout-windows: N` marker with the time the file took in a
# full-suite run. Input: a log holding run.sh's `TIME: <file> <seconds>s rc=<n>` lines (a winsma suite log has them since
# #1297/#1298; a `| `-prefixed HX_VERBOSE=1 line is read too). One row per file that needs a decision:
#   RAISE  the file took more than half its cap (a marker holds twice the slowest run, #1297), or a file with no marker
#          took more than half the default cap: a marker of twice the time is proposed
#   LOWER  the marker is more than 6x the file's time (and above the default cap): a marker of twice the time is proposed
#   HANG   rc=124 on a file with no marker: not a cap to raise, something held the file (run.sh printed what: its
#          `HELD:` lines, git lock files and processes under the file's scratch dir)
# Usage: scripts/windows-caps.sh [--tests DIR] [--default SECONDS] LOG
# Exit 0 when no row needs a decision, 1 when one does, 2 on a usage error (a log with no TIME line included).
set -uo pipefail
tests="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/test"; def=600; log=""
while (( $# )); do
  case "$1" in
    --tests) tests="${2:-}"; shift 2;;
    --default) def="${2:-}"; shift 2;;
    -h|--help) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0;;
    -*) echo "windows-caps: unknown option $1" >&2; exit 2;;
    *) log="$1"; shift;;
  esac
done
[[ -n $log && -r $log ]] || { echo "usage: windows-caps.sh [--tests DIR] [--default SECONDS] LOG" >&2; exit 2; }
[[ $def =~ ^[1-9][0-9]*$ && -d $tests ]] || { echo "windows-caps: bad --default or --tests" >&2; exit 2; }
times="$(tr -d '\r' < "$log" | sed -n 's/^\(| \)\{0,1\}TIME: \([^ ]*\) \([0-9][0-9]*\)s rc=\([0-9][0-9]*\)$/\2 \3 \4/p')"
[[ -n $times ]] || { echo "windows-caps: no TIME lines in $log (a log from before #1297 has none; run.sh prints them, suite.sh lists them)" >&2; exit 2; }
rows=0
while read -r f secs rc; do
  m=""; [[ -f $tests/$f ]] && m="$(sed -n 's/^# harness-test-timeout-windows: *\([1-9][0-9]*\).*$/\1/p' "$tests/$f" | head -1)"
  cap="${m:-$def}"; want=$(( (2 * secs + 99) / 100 * 100 )); (( want < def )) && want="$def"
  verdict=""
  if [[ -z $m ]] && (( rc == 124 )); then verdict="HANG"
  elif (( secs * 2 > cap )); then verdict="RAISE"
  elif [[ -n $m ]] && (( m > def && m > 6 * secs )); then verdict="LOWER"; fi
  [[ -n $verdict ]] || continue
  rows=$((rows+1))
  printf '%-6s %-40s marker=%s time=%ss rc=%s -> %s\n' "$verdict" "$f" "${m:-none}" "$secs" "$rc" \
    "$([[ $verdict == HANG ]] && echo 'find what held it, add no marker' || echo "marker $want")"
done <<<"$times"
(( rows )) && exit 1
echo "windows-caps: every marker holds 2x its file's time and none is above 6x (default ${def}s)"; exit 0
