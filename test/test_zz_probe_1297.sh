#!/usr/bin/env bash
# TEMPORARY probe (#1297): why does the attach under ignored INT/HUP/QUIT exit 0 without "detached" on Git Bash
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/helpers.sh"
T="$(mktemp -d)"; tmp_track "$T"
IGN=(env --ignore-signal=INT,HUP,QUIT)
cat > "$T/al.sh" <<'AL'
#!/usr/bin/env bash
echo "al pid=$$ ppid=$PPID"
sleep 100 & wp=$!
trap 'kill "$wp" 2>/dev/null; echo; echo "detached"; exit 0' INT TERM
buf=""
while :; do IFS= read -r -t 2 line; rc=$?; (( rc == 0 )) && continue; (( rc > 128 )) && continue; break; done
while kill -0 "$wp" 2>/dev/null; do sleep 2; done
wait "$wp"
AL
probe(){ # label, wrapper words…
  local label="$1"; shift
  mkfifo "$T/in.$label"; exec 7<>"$T/in.$label"
  default_signals_prefix
  set -m
  "$@" bash "$T/al.sh" <&7 >"$T/out.$label" 2>&1 & local ap=$!
  set +m
  sleep 8
  echo "[$label] APID=$ap alive-before=$(kill -0 $ap 2>/dev/null && echo y || echo n) out-so-far: $(tr '\r\n' '  ' < "$T/out.$label")"
  kill -TERM "$ap"; sleep 5
  wait "$ap"; echo "[$label] rc=$? out: $(tr '\r\n' '  ' < "$T/out.$label")"
  exec 7<&-
}
default_signals_prefix
echo "DEFSIG: ${DEFSIG[*]}"
echo "-- A: ignored INT/HUP/QUIT outside, DEFSIG, set -m (the real shape)"
"${IGN[@]}" bash -c "source '$HERE/helpers.sh'; T='$T'; $(declare -f probe); probe A \"\${DEFSIG[@]}\"" 2>&1 || true
echo "-- B: same, but no DEFSIG wrapper"
"${IGN[@]}" bash -c "source '$HERE/helpers.sh'; T='$T'; $(declare -f probe); probe B env" 2>&1 || true
echo "-- C: no ignore at all, DEFSIG"
bash -c "source '$HERE/helpers.sh'; T='$T'; $(declare -f probe); default_signals_prefix; probe C \"\${DEFSIG[@]}\"" 2>&1 || true
echo "-- D: ignore only INT"
env --ignore-signal=INT bash -c "source '$HERE/helpers.sh'; T='$T'; $(declare -f probe); default_signals_prefix; probe D \"\${DEFSIG[@]}\"" 2>&1 || true
finish
