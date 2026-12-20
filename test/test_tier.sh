#!/usr/bin/env bash
# harness-test-timeout-windows: 1800
# test_tier.sh — #619: "When to use Harness". `harness tier decide` picks direct / lane / fleet from an
# estimate against the ONE thresholds file (scripts/tier.toml, provisional until #621) and prints the
# reason plus a time+cost for direct and fleet; --prefer is the user's override either way.
# `harness tier overlap` guards the direct path on a live fleet: against a stubbed gh and real git
# worktrees it refuses (exit 1) a fix that touches a file an open agent-working issue (committed in its
# branch, or uncommitted in its worktree) or an open PR owns, and clears (exit 0) one that does not.
# The skills (/harness, /harness-prd, /harness-issue, /harness-arc) run the check first.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$HERE/.."
source "$HERE/helpers.sh"
unset_inherited_config; unset HARNESS_REPO HARNESS_DEFAULT_BRANCH
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
H(){ bash "$ROOT/bin/harness" "$@"; }
has(){ grep -qi -- "$1" <<<"$2"; }   # has <pattern> <text>
tp(){ native_path "$1"; }   # a path as a native python3 prints it back (C:/… on Windows, #1108)
jq_(){ python3 -c "import json,sys; d=json.load(sys.stdin); print(eval(sys.argv[1]))" "$1"; }

# ── decide: the three tiers ─────────────────────────────────────────────────────────────────────
d(){ H tier decide --json "$@"; }
assert_eq "$(d --criteria 3 --lines 80 --files 3 --subsystems 1 | jq_ 'd["tier"]')" direct "small, one subsystem, user around -> direct"
assert_eq "$(d --criteria 8 --lines 500 --files 10 --subsystems 1 | jq_ 'd["tier"]')" direct "exactly at every direct limit -> direct"
assert_eq "$(d --criteria 3 --lines 80 --files 3 --subsystems 1 --unattended --minutes 20 | jq_ 'd["tier"]')" direct "unattended but under 45 min -> direct"
assert_eq "$(d --criteria 3 --lines 80 --files 3 --subsystems 1 --unattended --minutes 90 | jq_ 'd["tier"]')" lane "unattended 90 min -> single lane"
assert_eq "$(d --criteria 3 --lines 80 --files 3 --subsystems 1 --wants-review | jq_ 'd["tier"]')" lane "independent review wanted -> single lane"
assert_eq "$(d --criteria 9 --lines 80 --files 3 --subsystems 1 | jq_ 'd["tier"]')" lane "9 criteria: over direct, under fleet -> single lane"
assert_eq "$(d --criteria 4 --lines 501 --files 3 --subsystems 1 | jq_ 'd["tier"]')" lane "501 lines -> single lane"
assert_eq "$(d --criteria 4 --lines 50 --files 11 --subsystems 1 | jq_ 'd["tier"]')" lane "11 files -> single lane"
assert_eq "$(d --criteria 16 --lines 80 --files 3 --subsystems 1 | jq_ 'd["tier"]')" fleet "16 criteria -> fleet"
assert_eq "$(d --criteria 15 --lines 80 --files 3 --subsystems 1 | jq_ 'd["tier"]')" lane "15 criteria -> still one session"
assert_eq "$(d --criteria 5 --lines 80 --files 3 --subsystems 3 | jq_ 'd["tier"]')" fleet "several subsystems -> fleet"
assert_eq "$(d --criteria 5 --lines 80 --files 3 --subsystems 1 --workstreams 2 --pool 3 | jq_ 'd["tier"]')" fleet "2 workstreams with POOL>1 -> fleet"
assert_eq "$(d --criteria 5 --lines 80 --files 3 --subsystems 1 --workstreams 2 --pool 1 | jq_ 'd["tier"]')" direct "2 workstreams but POOL=1 -> not a fleet reason"
assert_eq "$(d --criteria 5 --lines 80 --files 3 --subsystems 1 --multi-step-plan | jq_ 'd["tier"]')" fleet "a multi-step plan -> fleet"
assert_eq "$(d --criteria 5 --lines 80 --files 3 --subsystems 1 --unattended --minutes 240 | jq_ 'd["tier"]')" fleet "hours unattended -> fleet"

# a negative count is a mistake in what was passed, not a small change: usage error, exit 2, no tier (#677)
for opt in criteria lines files subsystems workstreams pool minutes; do
  args=(--criteria 3 --lines 80 --files 3 --subsystems 1); args+=("--$opt" -1)
  out="$(H tier decide "${args[@]}" 2>&1)"; rc=$?
  assert_eq "$rc" 2 "--$opt -1 -> usage error, exit 2"
  assert_ok "--$opt -1 names the negative value" grep -q 'negative' <<<"$out"
  assert_no "--$opt -1 prints no tier" grep -q '^TIER:' <<<"$out"
done
out="$(H tier decide --criteria -1 --lines -5 --files 3 --subsystems 1 2>&1)"; rc=$?
assert_eq "$rc" 2 "--criteria -1 --lines -5 -> exit 2"
assert_no "…and no TIER line" grep -q '^TIER:' <<<"$out"
# a count is ASCII decimal digits: 1_1, +5 and full-width digits are usage errors, not another number (#784)
for opt in criteria lines files subsystems workstreams pool minutes; do
  for bad in 1_1 +5 ２０; do
    args=(--criteria 3 --lines 80 --files 3 --subsystems 1); args+=("--$opt" "$bad")
    out="$(H tier decide "${args[@]}" 2>&1)"; rc=$?
    assert_eq "$rc" 2 "--$opt $bad -> usage error, exit 2"
    assert_ok "--$opt $bad names the option and the value" grep -q -- "--$opt.*$bad" <<<"$out"
    assert_no "--$opt $bad prints no tier" grep -q '^TIER:' <<<"$out"
  done
done
assert_eq "$(d --criteria 0 --lines 0 --files 0 --subsystems 0 | jq_ 'd["tier"]')" direct "zero counts are still fine"
# a count above 10**9 (400 nines overflowed estimate()'s float; 5000 digits tripped int()) is a usage error, exit 2, no traceback (#855)
big400="$(python3 -c "print('9'*400)")"; big5000="$(python3 -c "print('9'*5000)")"
for opt in criteria lines files subsystems workstreams pool minutes; do
  for big in 1000000001 "$big400" "$big5000"; do
    args=(--criteria 3 --lines 80 --files 3 --subsystems 1); args+=("--$opt" "$big")
    out="$(H tier decide "${args[@]}" 2>&1)"; rc=$?
    assert_eq "$rc" 2 "--$opt ${big:0:12}(${#big} digits) -> usage error, exit 2"
    assert_ok "--$opt ${#big} digits says too large" grep -q 'too large' <<<"$out"
    assert_no "--$opt ${#big} digits prints no traceback" grep -q 'Traceback' <<<"$out"
    assert_no "--$opt ${#big} digits prints no tier" grep -q '^TIER:' <<<"$out"
  done
done
# the ellipsis marks a cut echo: a short too-large value is echoed whole with none, a long one is cut and keeps it (#894)
out="$(H tier decide --criteria 99999999999 --lines 1 --files 1 --subsystems 1 2>&1)"
assert_ok "short too-large value is echoed whole" grep -q -- "--criteria: 99999999999 is too large" <<<"$out"
assert_no "...with no ellipsis, nothing was cut" grep -q '…' <<<"$out"
out="$(H tier decide --criteria "$big400" --lines 1 --files 1 --subsystems 1 2>&1)"
assert_ok "long too-large value is cut to 20 digits and keeps the ellipsis" grep -q -- "--criteria: 99999999999999999999… is too large" <<<"$out"
# 5000 zeros then 1 slips past the too-large check (its stripped length is 1) but int() refuses it: a one-line usage error (#880)
zeros5000="$(python3 -c "print('0'*5000+'1')")"
for opt in criteria lines files subsystems workstreams pool minutes; do
  args=(--criteria 3 --lines 80 --files 3 --subsystems 1); args+=("--$opt" "$zeros5000")
  out="$(H tier decide "${args[@]}" 2>&1)"; rc=$?
  assert_eq "$rc" 2 "--$opt 5000 zeros then 1 -> usage error, exit 2"
  assert_ok "--$opt names the option and says too long" grep -q -- "--$opt.*too long" <<<"$out"
  assert_no "--$opt echoes no more than a prefix" grep -q '000000000000000000000000' <<<"$out"
  assert_no "--$opt prints no 'invalid count value'" grep -q 'invalid count' <<<"$out"
done
assert_eq "$(d --criteria 1000000000 --lines 1 --files 1 --subsystems 1 | jq_ 'd["tier"]')" fleet "the largest count, 10**9, is still accepted"
# --pool is a worker count and --workstreams a PRD's stream count: 0 (and -0) is not a fleet / not a PRD
# -> usage error, exit 2, no tier (#719, #840); other counts keep 0
for opt in pool workstreams; do
  for zero in 0 -0 00; do
    out="$(H tier decide --criteria 3 --lines 80 --files 3 --subsystems 1 --"$opt" "$zero" 2>&1)"; rc=$?
    assert_eq "$rc" 2 "--$opt $zero -> usage error, exit 2"
    assert_ok "--$opt $zero says it must be 1 or more" grep -q '1 or more' <<<"$out"
    assert_no "--$opt $zero prints no tier" grep -q '^TIER:' <<<"$out"
  done
  # a negative value gets the same floor as 0, not the generic "0 or more" (#934)
  out="$(H tier decide --criteria 3 --lines 80 --files 3 --subsystems 1 --"$opt"=-1 2>&1)"; rc=$?
  assert_eq "$rc" 2 "--$opt -1 -> usage error, exit 2"
  assert_ok "--$opt -1 says it must be 1 or more" grep -q "$opt must be 1 or more" <<<"$out"
  assert_no "--$opt -1 does not say 0 or more" grep -q '0 or more' <<<"$out"
  assert_eq "$(d --criteria 3 --lines 80 --files 3 --subsystems 1 --"$opt" 1 | jq_ 'd["tier"]')" direct "--$opt 1 is accepted"
done
for opt in criteria lines files subsystems minutes; do
  args=(--criteria 3 --lines 80 --files 3 --subsystems 1); args+=("--$opt" 0)
  H tier decide "${args[@]}" >/dev/null 2>&1; rc=$?
  assert_eq "$rc" 0 "--$opt 0 is still accepted"
done

# reason + both estimates, in the text and JSON output
out="$(H tier decide --criteria 20 --lines 80 --files 3 --subsystems 1)"
assert_ok "text names the tier"            grep -qx 'TIER: fleet' <<<"$out"
assert_ok "text names the reason"          grep -q '^reason: .*20 acceptance criteria' <<<"$out"
assert_ok "text shows the direct estimate" grep -qE '^direct: ~[0-9]+ min, ~\$[0-9.]+' <<<"$out"
assert_ok "text shows the fleet estimate"  grep -qE '^fleet: +~[0-9]+ min, ~\$[0-9.]+' <<<"$out"
assert_ok "text marks the thresholds provisional (#621)" grep -q 'provisional until #621' <<<"$out"
j="$(d --criteria 20 --lines 80 --files 3 --subsystems 1)"
assert_ok "json: direct and fleet each carry minutes and usd" \
  test "$(jq_ 'all(k in d["estimate"][t] for t in ("direct","fleet") for k in ("minutes","usd"))' <<<"$j")" = True
assert_ok "json: fleet costs more than direct" \
  test "$(jq_ 'd["estimate"]["fleet"]["usd"] > d["estimate"]["direct"]["usd"]' <<<"$j")" = True

# the override, in both directions; the recommendation stays visible
j="$(d --criteria 20 --lines 80 --files 3 --subsystems 1 --prefer direct)"
assert_eq "$(jq_ 'd["tier"]' <<<"$j")" direct "override: 'just do it here' on a fleet-sized job -> direct"
assert_eq "$(jq_ 'd["recommended"]' <<<"$j")" fleet "override keeps the recommendation"
assert_ok "override says it was the user's" grep -q 'user override' <<<"$(H tier decide --criteria 20 --lines 80 --files 3 --subsystems 1 --prefer direct)"
j="$(d --criteria 2 --lines 20 --files 1 --subsystems 1 --prefer fleet)"
assert_eq "$(jq_ 'd["tier"]' <<<"$j")" fleet "override: 'use the fleet anyway' on a tiny job -> fleet"
assert_eq "$(jq_ 'd["recommended"]' <<<"$j")" direct "…while the check had recommended direct"
assert_eq "$(jq_ 'd["override"] is None' <<<"$(d --criteria 2 --lines 20 --files 1 --subsystems 1 --prefer direct)")" True "agreeing with the check is no override"

# thresholds live in one file, marked provisional with the pointer to #621
assert_ok "scripts/tier.toml exists" test -f "$ROOT/scripts/tier.toml"
assert_ok "tier.toml is marked provisional" \
  has 'provisional.*#621\|#621.*provisional\|provisional' "$(cat "$ROOT/scripts/tier.toml")"
assert_ok "tier.toml points at #621" has '#621' "$(cat "$ROOT/scripts/tier.toml")"
sed 's/^max_criteria .*/max_criteria     = 2/' "$ROOT/scripts/tier.toml" > "$T/tier.toml"
assert_eq "$(HARNESS_TIER_TOML="$T/tier.toml" H tier decide --json --criteria 3 --lines 10 --files 1 --subsystems 1 | jq_ 'd["tier"]')" lane \
  "a changed number in the one file changes the verdict"

# a hand-edited tier.toml: a BOM, an empty file, a partial file and a broken file never print a traceback (#715)
dd(){ HARNESS_TIER_TOML="$1" H tier decide --json --criteria 3 --lines 10 --files 1 --subsystems 1; }
printf '\xef\xbb\xbf' > "$T/bom.toml"; cat "$ROOT/scripts/tier.toml" >> "$T/bom.toml"
assert_eq "$(dd "$T/bom.toml" | jq_ 'd["tier"]')" direct "a BOM-prefixed tier.toml loads"
printf '\xef\xbb\xbf' > "$T/bom2.toml"; sed 's/^max_criteria .*/max_criteria     = 2/' "$ROOT/scripts/tier.toml" >> "$T/bom2.toml"
assert_eq "$(dd "$T/bom2.toml" | jq_ 'd["tier"]')" lane "…and its numbers are the ones read"
: > "$T/empty.toml"
assert_eq "$(dd "$T/empty.toml" | jq_ 'd["tier"]')" direct "an empty tier.toml uses the defaults"
printf '[direct]\nmax_criteria = 2\n' > "$T/partial.toml"
out="$(dd "$T/partial.toml" 2>&1)"; rc=$?
assert_eq "$rc" 0 "a partial tier.toml exits 0"
assert_eq "$(jq_ 'd["tier"]' <<<"$out")" lane "…the keys it has are used"
assert_eq "$(HARNESS_TIER_TOML="$T/partial.toml" H tier thresholds | jq_ 'd["fleet"]["min_criteria"]')" 16 "…and the keys it lacks fall back to the defaults"
printf '[direct\nmax_criteria = = 2\n' > "$T/bad.toml"
out="$(dd "$T/bad.toml" 2>&1)"; rc=$?
assert_eq "$rc" 2 "an unparsable tier.toml -> exit 2"
assert_eq "$(wc -l <<<"$out" | tr -d ' ')" 1 "…with a one-line error"
assert_ok "…naming the file" grep -qF -- "$(tp "$T/bad.toml")" <<<"$out"
assert_ok "…naming HARNESS_TIER_TOML and quoting the path like a not-found error (#1003)" grep -qF "harness tier: HARNESS_TIER_TOML '$(tp "$T/bad.toml")': cannot parse it: " <<<"$out"
for pair in $'\xe2\x80\xa8:\\u2028' $'\f:\\u000c'; do
  # Windows refuses a control character (a form feed) in a file name: the U+2028 half still runs there (#1108)
  host_is_windows && [ "${pair%%:*}" = $'\f' ] && continue
  ch="${pair%%:*}"; esc="${pair#*:}"
  printf '[direct\n' > "$T/bad${ch}.toml"
  err="$(HARNESS_TIER_TOML="$T/bad${ch}.toml" H tier thresholds 2>&1 >/dev/null)"
  assert_ok "#1003: a parse error quotes the path with ${esc} escaped" grep -qF "HARNESS_TIER_TOML '$(tp "$T/bad")${esc}.toml': cannot parse it: " <<<"$err"
  assert_eq "$(printf %s "$err" | grep -c -- "$ch")" 0 "…no raw ${esc} on stderr"
done
assert_no "…and no traceback" grep -q 'Traceback' <<<"$out"
# #895: a number of more than 4300 digits is one line naming the file and key, not Python's set_int_max_str_digits() advice
python3 -c "print('[direct]\nmax_criteria = ' + '9'*5000)" > "$T/huge.toml"
out="$(dd "$T/huge.toml" 2>&1)"; rc=$?
assert_eq "$rc" 2 "a 5000-digit number in tier.toml -> exit 2"
assert_eq "$(wc -l <<<"$out" | tr -d ' ')" 1 "…with a one-line error"
assert_ok "…naming the file" grep -qF -- "$(tp "$T/huge.toml")" <<<"$out"
assert_ok "…and the key" grep -q "direct.max_criteria" <<<"$out"
assert_ok "…saying it is too large" grep -q "too large" <<<"$out"
assert_no "…without Python's set_int_max_str_digits advice" grep -q 'set_int_max_str_digits' <<<"$out"
assert_no "…or a traceback" grep -q 'Traceback' <<<"$out"
printf '\xff\xfe[direct]\n' > "$T/bin.toml"
out="$(dd "$T/bin.toml" 2>&1)"; rc=$?
assert_eq "$rc" 2 "a tier.toml that is not UTF-8 -> exit 2"
assert_no "…and no traceback" grep -q 'Traceback' <<<"$out"
out="$(dd "$T/missing.toml" 2>&1)"; rc=$?
assert_eq "$rc" 2 "a missing tier.toml -> exit 2"
assert_ok "…naming the file" grep -qF -- "$(tp "$T/missing.toml")" <<<"$out"
assert_no "…and no traceback" grep -q 'Traceback' <<<"$out"
# a bad threshold value: a string, nan, inf, a negative and a zero where zero is meaningless -> exit 2 naming the key (#749)
badval(){   # badval <section> <key> <toml-value> <label>
  printf '[%s]\n%s = %s\n' "$1" "$2" "$3" > "$T/badval.toml"
  out="$(dd "$T/badval.toml" 2>&1)"; rc=$?
  assert_eq "$rc" 2 "$4: $2 = $3 -> exit 2"
  assert_eq "$(wc -l <<<"$out" | tr -d ' ')" 1 "…with a one-line error"
  assert_ok "…naming the key" grep -q "$1.$2" <<<"$out"
  assert_ok "…and the file" grep -qF -- "$(tp "$T/badval.toml")" <<<"$out"
  assert_no "…and no traceback" grep -q 'Traceback' <<<"$out"
}
badval direct max_criteria '"8"' "a string"
badval direct max_criteria nan "nan"
badval direct max_criteria inf "inf"
badval direct max_criteria -inf "-inf"
badval direct max_criteria -5 "a negative"
badval direct max_subsystems 0 "zero"
badval direct max_files 2.5 "a fraction"
badval direct max_files true "a boolean"
badval fleet min_pool 0 "zero"
badval fleet min_criteria '"16"' "a string"
badval fleet min_unattended_minutes nan "nan"
badval estimate fleet_usd_base inf "inf"
badval estimate direct_usd_base -0.5 "a negative"
badval estimate direct_minutes_per_criterion '"1.5"' "a string"
# finite amounts whose estimate overflows to inf: 1e308 + 1e308 * 3 -> exit 2, no ~$inf, no `Infinity` in --json (#856)
for key in direct_usd direct_minutes fleet_usd fleet_minutes; do
  printf '[estimate]\n%s_base = 1e308\n%s_per_criterion = 1e308\n' "$key" "$key" > "$T/overflow.toml"
  for mode in --json ""; do
    out="$(HARNESS_TIER_TOML="$T/overflow.toml" H tier decide $mode --criteria 3 --lines 1 --files 1 --subsystems 1 2>"$T/err")"; rc=$?
    assert_eq "$rc" 2 "$key overflow ${mode:-text} -> exit 2"
    assert_eq "$out" "" "…prints nothing on stdout"
    assert_ok "…one-line error naming the amounts" grep -q "estimate.${key}_base.*not a finite number" "$T/err"
    assert_no "…no traceback" grep -q 'Traceback' "$T/err"
  done
done
# a small config with a huge (but allowed) count overflows too, and a normal run is strict JSON
printf '[estimate]\ndirect_usd_per_criterion = 1e300\n' > "$T/overflow2.toml"
HARNESS_TIER_TOML="$T/overflow2.toml" H tier decide --json --criteria 1000000000 --lines 1 --files 1 --subsystems 1 >/dev/null 2>&1; rc=$?
assert_eq "$rc" 2 "1e300 per criterion x 10**9 criteria -> exit 2"
assert_ok "a normal --json run parses as strict JSON" python3 -c '
import json,sys
def bad(c): raise ValueError(c)
json.loads(sys.argv[1], parse_constant=bad)' "$(d --criteria 3 --lines 10 --files 1 --subsystems 1)"
printf 'direct = 3\n' > "$T/badsec.toml"
out="$(dd "$T/badsec.toml" 2>&1)"; rc=$?
assert_eq "$rc" 2 "a section that is not a table -> exit 2"
assert_ok "…naming the section and the file" grep -qF -- "$(tp "$T/badsec.toml"): [direct]" <<<"$out"
assert_no "…and no traceback" grep -q 'Traceback' <<<"$out"
out="$(HARNESS_TIER_TOML="$T/badval.toml" H tier thresholds 2>&1)"; rc=$?
assert_eq "$rc" 2 "tier thresholds with a bad value -> exit 2 too"
# a tier.toml path holding U+2028 or a form feed is echoed escaped in the error (#863)
for pair in $'\xe2\x80\xa8:\\u2028' $'\f:\\u000c'; do
  # Windows refuses a control character (a form feed) in a file name: the U+2028 half still runs there (#1108)
  host_is_windows && [ "${pair%%:*}" = $'\f' ] && continue
  ch="${pair%%:*}"; esc="${pair#*:}"
  err="$(HARNESS_TIER_TOML="$T/no${ch}pe.toml" H tier thresholds 2>&1 >/dev/null)"; rc=$?
  assert_eq "$rc" 2 "unreadable tier.toml path with ${esc} -> exit 2"
  assert_eq "$(printf %s "$err" | grep -c -- "$ch")" 0 "…no raw ${esc} on stderr"
  assert_ok "…the path shows it as ${esc}" grep -qF "no${esc}pe.toml: cannot read it" <<<"$err"
done
printf '[direct]\nmax_criteria = 8\nmax_files = 0.0\n[estimate]\ndirect_usd_base = 0\n' > "$T/okval.toml"
out="$(dd "$T/okval.toml" 2>&1)"; rc=$?
assert_eq "$rc" 2 "0.0 is zero too"
printf '[direct]\nmax_criteria = 8\nmax_files = 12.0\n[estimate]\ndirect_usd_base = 0\n' > "$T/okval.toml"
out="$(dd "$T/okval.toml" 2>&1)"; rc=$?
assert_eq "$rc" 0 "a whole-number float and a zero base amount are fine"
assert_no "no prompt repeats a threshold number outside the file" \
  grep -rnE 'max_changed_lines|max_criteria' "$ROOT/skill" "$ROOT/prompts"

# ── overlap: stubbed gh + real worktrees ────────────────────────────────────────────────────────
R="$T/repo"; mkdir -p "$R/src" "$R/docs"; cd "$R"
git init -q -b main . && git config user.email t@t && git config user.name t
for f in src/a.py src/b.py src/z.py docs/c.md; do echo base > "$f"; done
git add -A && git commit -qm base
git worktree add -q -b issue/7 "$T/wt7" main
echo lane > "$T/wt7/src/a.py"; echo lane > "$T/wt7/café.py"; git -C "$T/wt7" add café.py; git -C "$T/wt7" commit -qam "lane 7 edits a"
echo lane > "$T/wt7/env"; git -C "$T/wt7" add env; git -C "$T/wt7" commit -qm "lane 7 adds env"
git worktree add -q -b issue/8 "$T/wt8" main
echo wip > "$T/wt8/src/b.py"                       # uncommitted work in lane 8's worktree
echo wip > "$T/wt8/naïve.txt"                      # …and an untracked non-ASCII path
BIN="$T/bin"; mkdir -p "$BIN"
cat > "$BIN/gh" <<'SH'
#!/usr/bin/env bash
echo "$*" >> "$GH_LOG"
case "$1 $2" in
  "issue list") echo '[{"number":7},{"number":8}]';;
  "pr list")    echo '[{"number":3,"headRefName":"other"}]';;
  "pr diff")    [[ "$3" == 3 && "$*" == *--name-only* ]] && echo docs/c.md || exit 1;;
  *) exit 1;;
esac
SH
chmod +x "$BIN/gh"; export GH_LOG="$T/gh.log" PATH="$BIN:$PATH"; : > "$GH_LOG"
ov(){ H tier overlap -R acme/widget --base main --repo-dir "$R" --files "$1"; }

out="$(ov src/z.py)"; rc=$?
assert_eq "$rc" 0 "no lane or PR touches src/z.py -> exit 0"
assert_ok "…and says the direct path is clear" grep -q 'direct path is clear' <<<"$out"
out="$(ov src/a.py)"; rc=$?
assert_eq "$rc" 1 "src/a.py is in open issue #7's branch -> refuses (exit 1)"
assert_ok "…names the owner" has 'issue #7' "$out"
assert_ok "…and routes to /harness-issue" has '/harness-issue' "$out"
out="$(ov src/b.py)"; rc=$?
assert_eq "$rc" 1 "src/b.py is uncommitted in open issue #8's worktree -> refuses"
assert_ok "…names issue #8" grep -q 'issue #8' <<<"$out"
out="$(ov docs/c.md)"; rc=$?
assert_eq "$rc" 1 "docs/c.md is in open PR #3 -> refuses"
assert_ok "…names PR #3" grep -q 'PR #3' <<<"$out"
out="$(ov src/z.py,src/a.py,docs/c.md)"; rc=$?
assert_eq "$rc" 1 "one overlapping file among clear ones still refuses"
assert_ok "…lists the lane owner" has 'issue #7' "$out"
assert_ok "…and the PR owner" has 'PR #3' "$out"
out="$(ov café.py)"; rc=$?
assert_eq "$rc" 1 "café.py (non-ASCII) is in open issue #7's branch diff -> refuses, as for an ASCII path"
assert_ok "…names issue #7" has 'issue #7' "$out"
out="$(ov naïve.txt)"; rc=$?
assert_eq "$rc" 1 "naïve.txt (non-ASCII, untracked) is in open issue #8's worktree -> refuses"
assert_ok "…names issue #8" has 'issue #8' "$out"
out="$(ov ./café.py)"; rc=$?
assert_eq "$rc" 1 "./café.py -> the leading ./ is dropped, still refuses"
out="$(ov .env)"; rc=$?
assert_eq "$rc" 0 "lane 7 owns env, not .env -> .env is clear (lstrip('./') used to equate them)"
out="$(ov env)"; rc=$?
assert_eq "$rc" 1 "env itself is owned by lane 7 -> refuses"
assert_ok "json: overlap flag + hits" \
  test "$(H tier overlap -R acme/widget --base main --repo-dir "$R" --files src/a.py --json | jq_ 'd["overlap"] and d["hits"][0]["files"]==["src/a.py"]')" = True
assert_ok "it asked gh for the agent-working issues" grep -q 'issue list.*--label agent-working' "$GH_LOG"
assert_ok "it read each open PR's files with gh pr diff --name-only" grep -q 'pr diff 3.*--name-only' "$GH_LOG"

# a PR file whose name holds U+2028, U+0085 or a form feed is one file, not several (#802: str.splitlines() split it)
cat > "$BIN/gh" <<'SH'
#!/usr/bin/env bash
case "$1 $2" in
  "issue list") echo '[]';;
  "pr list")    echo '[{"number":3,"headRefName":"other"}]';;
  "pr diff")    printf 'docs/c.md\ndocs/a\xe2\x80\xa8b.md\ndocs/n\xc2\x85l.md\ndocs/f\fg.md\n';;
  *) exit 1;;
esac
SH
for f in $'docs/a b.md' $'docs/n\u0085l.md' $'docs/f\fg.md'; do
  out="$(ov "$f")"; rc=$?
  assert_eq "$rc" 1 "PR #3 changes $(printf %q "$f") -> overlap, not a clear direct path"
  assert_ok "…names PR #3" has 'PR #3' "$out"
done
for f in docs/a b.md docs/n docs/f g.md; do
  out="$(ov "$f")"; rc=$?
  assert_eq "$rc" 0 "$f is only a fragment of a PR file name -> clear"
done

# the text output escapes those names the way stats.vis does, so each overlap stays on one line (#803)
out="$(ov $'docs/a\u2028b.md,docs/f\fg.md')"; rc=$?
assert_eq "$rc" 1 "PR #3 owns both names -> overlap"
assert_eq "$(printf %s "$out" | grep -c $'\xe2\x80\xa8')" 0 "no raw U+2028 in the text output"
assert_eq "$(printf %s "$out" | grep -c $'\f')" 0 "no raw form feed in the text output"
assert_ok "…U+2028 shows as \\u2028" has 'docs/a\\u2028b.md' "$out"
assert_ok "…form feed shows as \\u000c" has 'docs/f\\u000cg.md' "$out"
assert_eq "$(printf '%s\n' "$out" | grep -c '^  PR #3: ')" 1 "…and the overlap is one line"
# a worktree whose path holds a form feed or U+2028 is found at its real path (#931: str.splitlines() cut the path)
cat > "$BIN/gh" <<'SH'
#!/usr/bin/env bash
case "$1 $2" in
  "issue list") echo '[{"number":9},{"number":10}]';;
  "pr list")    echo '[]';;
  *) exit 1;;
esac
SH
# Windows refuses a control character in a file name, so there the form-feed worktree is not made and only U+2028 is checked (#1108)
pairs="9:src/a.py 10:src/b.py"
if host_is_windows; then pairs="10:src/b.py"; else
  git worktree add -q -b issue/9 "$T/wt9"$'\f'"ff" main
  echo wip > "$T/wt9"$'\f'"ff/src/a.py"
fi
git worktree add -q -b issue/10 "$T/wt10"$'\xe2\x80\xa8'"ff" main
echo wip > "$T/wt10"$'\xe2\x80\xa8'"ff/src/b.py"
for pair in $pairs; do
  n="${pair%%:*}"; f="${pair#*:}"
  out="$(ov "$f")"; rc=$?
  assert_eq "$rc" 1 "$f is uncommitted in issue #$n's worktree, whose path holds a control character -> overlap"
  assert_ok "…names issue #$n" has "issue #$n" "$out"
done
out="$(ov src/z.py)"; rc=$?
assert_eq "$rc" 0 "src/z.py is owned by neither odd-path worktree -> clear"
cd "$HERE"
echo '[]' > /dev/null
# no open work at all -> clear
cat > "$BIN/gh" <<'SH'
#!/usr/bin/env bash
echo '[]'
SH
assert_eq "$(H tier overlap -R acme/widget --base main --repo-dir "$R" --files src/a.py >/dev/null; echo $?)" 0 "no open lane or PR -> clear even for a file a closed lane touched"
assert_eq "$(H tier overlap --files src/a.py >/dev/null 2>&1; echo $?)" 2 "no repo -> exit 2, not a silent clear"
# #914: an explicit empty -R is a bad value, not a missing one — same message as stats and forecast, even when HARNESS_REPO is set
err="$(HARNESS_REPO=acme/widget H tier overlap --files src/a.py -R '' 2>&1 >/dev/null)"; rc=$?
assert_eq "$(HARNESS_REPO=acme/widget H tier overlap --files src/a.py -R '' >/dev/null 2>&1; echo $?)" 2 "-R '' with HARNESS_REPO set -> exit 2"
assert_ok "-R '' says it is not a repository" grep -qF "'' is not a repository" <<<"$err"
err="$(env -u HARNESS_REPO bash "$ROOT/bin/harness" tier overlap --files src/a.py 2>&1 >/dev/null)"
assert_ok "no -R, no HARNESS_REPO -> still the 'no repo' message" grep -qF "no repo — pass -R" <<<"$err"
assert_eq "$(HARNESS_REPO=acme/widget H tier overlap --base main --repo-dir "$R" --files src/a.py >/dev/null 2>&1; echo $?)" 0 "no -R still falls back to HARNESS_REPO"

# ── a gh or git call that fails is "could not check" (exit 3), never "clear" (#708) ─────────────
# FAIL names the gh subcommand that fails ("pr list", "issue list", "pr diff", or "all"); the rest answer as before.
cat > "$BIN/gh" <<'SH'
#!/usr/bin/env bash
sub="$1 $2"
if [[ "$FAIL" == all || "$FAIL" == "$sub" ]]; then echo "API rate limit exceeded" >&2; exit 1; fi
case "$sub" in
  "issue list") echo '[{"number":7}]';;
  "pr list")    echo '[{"number":3,"headRefName":"other"}]';;
  "pr diff")    echo docs/c.md;;
  *) exit 1;;
esac
SH
unchecked(){   # unchecked <label> <expected command text> <overlap args…>: text + --json both report "could not check"
  local label="$1" want="$2"; shift 2
  local err rc out
  err="$(H tier overlap "$@" 2>&1 >"$T/out.txt")"; rc=$?; out="$(cat "$T/out.txt")"
  assert_eq "$rc" 3 "$label -> exit 3 (not 0 clear, not 1 overlap)"
  assert_ok "$label: stderr names the failed command" grep -qF -- "$want" <<<"$err"
  assert_no "$label: never says the direct path is clear" grep -qi 'is clear' <<<"$out$err"
  err="$(H tier overlap "$@" --json 2>/dev/null)"; rc=$?
  assert_eq "$rc" 3 "$label --json -> exit 3"
  assert_ok "$label --json: an error field, overlap is not false" \
    test "$(jq_ '("error" in d) and d["overlap"] is not False and d["hits"]==[]' <<<"$err")" = True
}
ovargs=(-R acme/widget --base main --repo-dir "$R" --files src/z.py)
FAIL="pr list"    unchecked "gh pr list fails"    'gh pr list'    "${ovargs[@]}"
FAIL="issue list" unchecked "gh issue list fails" 'gh issue list' "${ovargs[@]}"
FAIL="pr diff"    unchecked "gh pr diff fails"    'gh pr diff'    "${ovargs[@]}"
FAIL=all          unchecked "every gh call fails" 'gh pr list'    "${ovargs[@]}"
FAIL=none         unchecked "git worktree list fails (not a git dir)" 'git worktree list' \
                  -R acme/widget --base main --repo-dir "$T" --files src/z.py
FAIL=none         unchecked "git diff fails (base ref missing)" 'git diff' \
                  -R acme/widget --base nosuchbase --repo-dir "$R" --files src/z.py
FAIL=none assert_eq "$(H tier overlap "${ovargs[@]}" >/dev/null 2>&1; echo $?)" 0 "the same stub, nothing failing -> clear, exit 0"
# a --base holding U+2028 is echoed escaped, and git's first line is not cut at it (#857)
cat > "$BIN/gh" <<'SH'
#!/usr/bin/env bash
case "$1 $2" in "issue list") echo '[{"number":7}]';; "pr list") echo '[]';; *) exit 1;; esac
SH
err="$(H tier overlap -R acme/widget --repo-dir "$R" --files src/z.py --base="$(printf 'ma\xe2\x80\xa8in')" 2>&1 >/dev/null)"; rc=$?
assert_eq "$rc" 3 "--base with U+2028 -> exit 3 (git diff cannot resolve it)"
assert_eq "$(printf %s "$err" | grep -c $'\xe2\x80\xa8')" 0 "…no raw U+2028 on stderr"
assert_ok "…the command shows it as \\u2028" grep -qF 'ma\u2028in...' <<<"$err"
assert_ok "…git's whole first line is kept, past the U+2028" grep -q "bad revision 'ma.*in\.\.\." <<<"$err"
# a lane whose branch does not exist yet owns no files — that is not a failure
cat > "$BIN/gh" <<'SH'
#!/usr/bin/env bash
case "$1 $2" in "issue list") echo '[{"number":99}]';; *) echo '[]';; esac
SH
assert_eq "$(H tier overlap "${ovargs[@]}" >/dev/null 2>&1; echo $?)" 0 "agent-working issue with no branch yet -> clear, not an error"
# -R must be owner/name in every form
for bad in -x =-x x a/ /b a/-x -a/b 'a b/c' 'a/b/c'; do
  assert_eq "$(H tier overlap --files a -R="$bad" >/dev/null 2>&1; echo $?)" 2 "-R=$bad -> usage error, exit 2"
done
assert_eq "$(H tier overlap --files a -R -x >/dev/null 2>&1; echo $?)" 2 "-R -x -> usage error, exit 2"
assert_eq "$(H tier overlap --files a -R nonsense >/dev/null 2>&1; echo $?)" 2 "-R nonsense -> usage error, exit 2"
# #936: an unrecognized trailing argument is reported by the subcommand, so the usage is its own, not `harness tier`'s
for sc in "decide --criteria 3 --lines 50 --files 2 --subsystems 1" "overlap --files a" "thresholds"; do
  for stray in -x -; do
    out="$(H tier $sc "$stray" 2>&1 >/dev/null)"; rc=$?
    assert_eq "$rc" 2 "tier ${sc%% *} $stray -> exit 2"
    assert_eq "$(grep -c "^usage: harness tier ${sc%% *} " <<<"$out")" 1 "tier ${sc%% *} $stray -> its own usage"
    assert_eq "$(grep -cx "harness tier ${sc%% *}: error: unrecognized arguments: $stray" <<<"$out")" 1 "tier ${sc%% *} $stray -> its own error"
  done
done
assert_eq "$(HARNESS_REPO=nonsense H tier overlap --files a >/dev/null 2>&1; echo $?)" 2 "HARNESS_REPO=nonsense -> exit 2"
# #1000: a bad value from the environment is reported under the variable's name, not as an -R/--base the user never gave
err="$(HARNESS_REPO=bad H tier overlap --files a 2>&1 >/dev/null)"; rc=$?
assert_eq "$rc" 2 "HARNESS_REPO=bad, no -R -> exit 2"
assert_eq "$err" "harness tier: HARNESS_REPO='bad' is not a repository — expected owner/name" "HARNESS_REPO=bad -> blames the variable"
assert_eq "$(grep -c 'argument -R' <<<"$err")" 0 "HARNESS_REPO=bad -> no 'argument -R' in the message"
err="$(HARNESS_REPO=bad H tier overlap --files a -R nope 2>&1 >/dev/null)"
assert_ok "explicit -R keeps its message even with HARNESS_REPO set" grep -qF "argument -R: 'nope' is not a repository" <<<"$err"
err="$(HARNESS_DEFAULT_BRANCH=-x H tier overlap --files a -R o/r 2>&1 >/dev/null)"; rc=$?
assert_eq "$rc" 2 "HARNESS_DEFAULT_BRANCH=-x, no --base -> exit 2"
assert_eq "$err" "harness tier: HARNESS_DEFAULT_BRANCH='-x' is not a branch — it must be non-empty and not start with '-'" "HARNESS_DEFAULT_BRANCH=-x -> blames the variable"
assert_eq "$(grep -c 'argument --base' <<<"$err")" 0 "HARNESS_DEFAULT_BRANCH=-x -> no 'argument --base' in the message"
err="$(HARNESS_DEFAULT_BRANCH= H tier overlap --files a -R o/r 2>&1 >/dev/null)"
assert_ok "empty HARNESS_DEFAULT_BRANCH blames the variable" grep -qF "HARNESS_DEFAULT_BRANCH='' is not a branch" <<<"$err"
err="$(HARNESS_DEFAULT_BRANCH=-x H tier overlap --files a -R o/r --base=-y 2>&1 >/dev/null)"
assert_ok "explicit --base keeps its message even with HARNESS_DEFAULT_BRANCH set" grep -qF "argument --base: '-y' is not a branch" <<<"$err"
# --base must not start with '-': git would read it as an option (#748); git is never run
GBIN="$T/gitbin"; mkdir -p "$GBIN"; REAL_GIT="$(real_git)"
printf '#!/usr/bin/env bash\necho "$*" >> "$GIT_LOG"\nexec "%s" "$@"\n' "$REAL_GIT" > "$GBIN/git"; chmod +x "$GBIN/git"
cat > "$BIN/gh" <<'SH'
#!/usr/bin/env bash
case "$1 $2" in "issue list") echo '[{"number":5}]';; *) echo '[]';; esac
SH
export GIT_LOG="$T/git.log"; : > "$GIT_LOG"; rm -f "$T/x"
for bad in "--output=$T/x" -x - ""; do   # "" (#862): not HEAD
  err="$(PATH="$GBIN:$PATH" H tier overlap --files a -R a/b --repo-dir "$R" --base="$bad" 2>&1 >/dev/null)"; rc=$?
  assert_eq "$rc" 2 "--base=$bad -> usage error, exit 2"
  assert_ok "--base=$bad: names --base" grep -qF -- '--base' <<<"$err"
done
# an empty --repo-dir is a usage error naming --repo-dir, both spellings; git is never run (#881)
for form in sep eq; do
  : > "$GIT_LOG"
  if [ "$form" = sep ]; then
    err="$(PATH="$GBIN:$PATH" H tier overlap --files a -R a/b --base main --repo-dir '' 2>&1 >/dev/null)"; rc=$?
  else
    err="$(PATH="$GBIN:$PATH" H tier overlap --files a -R a/b --base main --repo-dir= 2>&1 >/dev/null)"; rc=$?
  fi
  assert_eq "$rc" 2 "overlap --repo-dir ($form) empty -> usage error, exit 2"
  assert_ok "overlap --repo-dir ($form) empty: names --repo-dir" grep -qF -- '--repo-dir' <<<"$err"
  assert_eq "$(wc -c < "$GIT_LOG" | tr -d ' ')" 0 "overlap --repo-dir ($form) empty never runs git"
done
# a missing --repo-dir, or one that is a file, is a usage error naming --repo-dir and the path; neither gh nor git runs (#898)
cat > "$BIN/gh" <<'SH'
#!/usr/bin/env bash
echo "$*" >> "$GH_LOG"
echo '[]'
SH
printf 'x' > "$T/afile"
for p in "$T/nonexistent-dir" "$T/afile"; do
  for form in sep eq; do
    : > "$GIT_LOG"; : > "$GH_LOG"
    if [ "$form" = sep ]; then
      err="$(PATH="$GBIN:$PATH" H tier overlap --files a -R a/b --base main --repo-dir "$p" 2>&1 >/dev/null)"; rc=$?
    else
      err="$(PATH="$GBIN:$PATH" H tier overlap --files a -R a/b --base main --repo-dir="$p" 2>&1 >/dev/null)"; rc=$?
    fi
    assert_eq "$rc" 2 "overlap --repo-dir ($form) $p not a directory -> usage error, exit 2"
    assert_ok "overlap --repo-dir ($form) $p: names --repo-dir" grep -qF -- '--repo-dir' <<<"$err"
    assert_ok "overlap --repo-dir ($form) $p: names the path (its first 20 characters, #911)" grep -qF -- "$(tp "$p" | cut -c1-20)" <<<"$err"
    assert_eq "$(grep -c "error:" <<<"$err")" 1 "overlap --repo-dir ($form) $p: one error line"
    assert_eq "$(wc -c < "$GH_LOG" | tr -d ' ')" 0 "overlap --repo-dir ($form) $p never runs gh"
    assert_eq "$(wc -c < "$GIT_LOG" | tr -d ' ')" 0 "overlap --repo-dir ($form) $p never runs git"
  done
done
# …and every form prints the overlap usage, not the top-level `harness tier` one (#809)
for form in "--base=-x" "-R=-x" "--base -x" "-R -x"; do
  # shellcheck disable=SC2086
  err="$(PATH="$GBIN:$PATH" H tier overlap --files a -R a/b --repo-dir "$R" $form 2>&1 >/dev/null)"; rc=$?
  assert_eq "$rc" 2 "overlap $form -> exit 2"
  assert_ok "overlap $form: prints the overlap usage" grep -qF 'usage: harness tier overlap' <<<"$err"
  assert_ok "overlap $form: error names the option" grep -qE 'argument (--base|-R)' <<<"$err"
done
PATH="$GBIN:$PATH" H tier overlap --files a -R a/b --repo-dir "$R" --base - >/dev/null 2>&1; rc=$?
assert_eq "$rc" 2 "--base - -> usage error, exit 2"
assert_eq "$(wc -c < "$GIT_LOG" | tr -d ' ')" 0 "a dash-leading --base never runs git"
assert_no "…and git never wrote the --output path" test -e "$T/x"
PATH="$GBIN:$PATH" H tier overlap --files a -R a/b --repo-dir "$R" --base main >/dev/null 2>&1
assert_ok "a good --base still runs git (the shim is live)" test -s "$GIT_LOG"
# an empty or blank --files list checks nothing -> usage error, never "clear"
for blank in '' ' ' ',' ' , '; do
  err="$(H tier overlap -R acme/widget --base main --repo-dir "$R" --files "$blank" 2>&1 >"$T/out.txt")"; rc=$?
  assert_eq "$rc" 2 "--files '$blank' -> usage error, exit 2"
  assert_ok "--files '$blank': says no files to check, never 'clear'" \
    bash -c '[[ "$1" == *"no files to check"* && "$2" != *clear* ]]' _ "$err" "$(cat "$T/out.txt")"
done

# ── the skills run the check first ──────────────────────────────────────────────────────────────
S="$ROOT/skill/SKILL.md"
SEC="$(awk '/^## When to use Harness/{f=1;next} f&&/^## /{exit} f' "$S")"
assert_ok "/harness has a 'When to use Harness' section"       test -n "$SEC"
assert_ok "/harness has a 'When to use Harness' section" test -n "$SEC"
assert_ok "…names direct"      has 'direct' "$SEC"
assert_ok "…names single lane" has 'single lane' "$SEC"
assert_ok "…names fleet"       has 'fleet' "$SEC"
assert_ok "…it shows the estimate for both direct and fleet" has 'time and cost' "$SEC"
assert_ok "…user can override: use the fleet anyway" has 'use the fleet anyway' "$SEC"
assert_ok "…user can override: just do it here"      has 'just do it here' "$SEC"
assert_ok "…it runs harness tier decide"             has 'harness tier decide' "$SEC"
assert_ok "…direct on a live fleet checks overlap"   has 'harness tier overlap' "$SEC"
assert_ok "…and routes an overlap to /harness-issue" has 'instead' "$SEC"
assert_ok "…direct records 'Direct fix: fits one session' in the PR body" has 'Direct fix: fits one session' "$SEC"
assert_ok "…direct runs rtdd which, not the full suite" has 'rtdd which' "$SEC"
assert_ok "…thresholds point at tier.toml"           has 'tier.toml' "$SEC"
assert_ok "…and at #621, marked provisional"         has '#621' "$SEC"
assert_ok "…direct needs no harness init and no PRD" has 'No `harness init`, no PRD' "$SEC"
IDEA_LN="$(grep -n '^## On `/harness <idea>`' "$S" | cut -d: -f1)"; TIER_LN="$(grep -n '^## When to use Harness' "$S" | cut -d: -f1)"
assert_ok "the tier section comes before the idea flow" test "$TIER_LN" -lt "$IDEA_LN"
IDEA="$(awk '/^## On `\/harness <idea>`/{f=1;next} f&&/^## /{exit} f' "$S")"
assert_ok "idea flow: step 0 is the tier check" has 'Step 0 is the tier check' "$IDEA"
assert_ok "idea flow: …before the install and harness init" has 'before the install and before `harness init`' "$(tr '\n' ' ' <<<"$IDEA")"
NOT="$(awk '/^## When NOT to touch/{f=1;next} f&&/^## /{exit} f' "$S")"
assert_ok "'When NOT to touch' allows a direct fix"          has 'direct fix' "$NOT"
assert_ok "…that overlaps no lane (harness tier overlap)"    has 'harness tier overlap' "$NOT"
assert_no "…and no longer forbids all by-hand unit work"     grep -q "Don't do a unit's work" "$S"
for sk in harness-prd harness-issue harness-arc; do
  F="$ROOT/skill/$sk/SKILL.md"; B="$(cat "$F")"
  assert_ok "$sk: step 0 runs the tier check"        grep -q '^## 0\. Tier check' "$F"
  assert_ok "$sk: runs harness tier decide"          has 'harness tier decide' "$B"
  assert_ok "$sk: offers the direct path"            has 'direct' "$B"
  assert_ok "$sk: overlap routes to /harness-issue"  has 'harness tier overlap' "$B"
  t="$(grep -n '^## 0\. Tier' "$F" | cut -d: -f1)"; g="$(grep -n '^## 1\.' "$F" | head -1 | cut -d: -f1)"
  assert_ok "$sk: step 0 precedes step 1"            test "$t" -lt "$g"
done
# a --base / -R / --repo-dir value with U+2028 or a form feed is echoed escaped, in the same \uXXXX style as every other tool (#899)
for pair in $'\xe2\x80\xa8:\\u2028' $'\f:\\u000c'; do
  # Windows refuses a control character (a form feed) in a file name: the U+2028 half still runs there (#1108)
  host_is_windows && [ "${pair%%:*}" = $'\f' ] && continue
  ch="${pair%%:*}"; esc="${pair#*:}"
  err="$(H tier overlap --files a --base="-a${ch}b" 2>&1 >/dev/null)"; rc=$?
  assert_eq "$rc" 2 "tier overlap --base with ${esc} -> exit 2"
  assert_ok "…--base shows '-a${esc}b'" grep -qF -- "'-a${esc}b' is not a branch" <<<"$err"
  assert_eq "$(printf %s "$err" | grep -c -- "$ch")" 0 "…no raw ${esc} on stderr"
  err="$(H tier overlap --files a --repo-dir "no${ch}pe" 2>&1 >/dev/null)"
  assert_ok "…--repo-dir shows 'no${esc}pe'" grep -qF "'no${esc}pe' is not a directory" <<<"$err"
  err="$(H tier overlap --files a -R "a${ch}b" 2>&1 >/dev/null)"
  assert_ok "…-R shows 'a${esc}b'" grep -qF "'a${esc}b' is not a repository" <<<"$err"
  assert_eq "$(printf %s "$err" | grep -c 'x0c')" 0 "…no repr-style \\x0c"
done
# an unknown subcommand name is echoed escaped, as vis does, not repr-style \x0c (#970)
for pair in $'\f:\\u000c' $'\xe2\x80\xa8:\\u2028' $'\x01:\\u0001'; do
  ch="${pair%%:*}"; esc="${pair#*:}"
  err="$(H tier "de${ch}cide " 2>&1 >/dev/null)"; rc=$?
  assert_eq "$rc" 2 "tier with an unknown subcommand holding ${esc} -> exit 2"
  assert_ok "…it shows 'de${esc}cide '" grep -qF "invalid choice: 'de${esc}cide ' (choose from decide, overlap, thresholds)" <<<"$err"
  assert_eq "$(printf %s "$err" | grep -c -- "$ch")" 0 "…no raw ${esc} on stderr (subcommand)"
  assert_eq "$(printf %s "$err" | grep -c 'x0c\|x01')" 0 "…no repr-style escape (subcommand)"
done
# --prefer's choice error, a tier.toml string value and a tier.toml parse error echo U+2028 / a form feed escaped, as vis does (#912)
for pair in $'\xe2\x80\xa8:\\u2028' $'\f:\\u000c'; do
  # Windows refuses a control character (a form feed) in a file name: the U+2028 half still runs there (#1108)
  host_is_windows && [ "${pair%%:*}" = $'\f' ] && continue
  ch="${pair%%:*}"; esc="${pair#*:}"
  err="$(H tier decide --criteria 1 --lines 1 --files 1 --subsystems 1 --prefer "p${ch}" 2>&1 >/dev/null)"; rc=$?
  assert_eq "$rc" 2 "tier decide --prefer with ${esc} -> exit 2"
  assert_ok "…--prefer shows 'p${esc}'" grep -qF "invalid choice: 'p${esc}' (choose from direct, lane, fleet)" <<<"$err"
  assert_eq "$(printf %s "$err" | grep -c -- "$ch")" 0 "…no raw ${esc} on stderr"
  assert_eq "$(printf %s "$err" | grep -c 'x0c')" 0 "…no repr-style \\x0c (--prefer)"
  printf '[direct]\nmax_criteria = "x\\%sy"\n' "${esc#\\}" > "$T/ctlval.toml"   # the TOML escape \u2028 / \u000c: a value holding the character
  err="$(HARNESS_TIER_TOML="$T/ctlval.toml" H tier thresholds 2>&1 >/dev/null)"; rc=$?
  assert_eq "$rc" 2 "tier.toml string value with ${esc} -> exit 2"
  assert_ok "…the value shows as 'x${esc}y'" grep -qF "'x${esc}y' is not a number" <<<"$err"
  assert_eq "$(printf %s "$err" | grep -c 'x0c')" 0 "…no repr-style \\x0c (value)"
done
printf '[direct]\nmax_criteria = "x\fy"\n' > "$T/ctlparse.toml"
err="$(HARNESS_TIER_TOML="$T/ctlparse.toml" H tier thresholds 2>&1 >/dev/null)"; rc=$?
assert_eq "$rc" 2 "tier.toml with a raw form feed in a string -> exit 2"
assert_ok "…the parse error spells it \\u000c" grep -qF "Illegal character '\\u000c'" <<<"$err"
assert_eq "$(printf %s "$err" | grep -c $'\f')" 0 "…no raw form feed on stderr"
assert_eq "$(printf %s "$err" | grep -c 'x0c')" 0 "…no repr-style \\x0c (parse error)"
# the same in a comment: tomllib says "Found invalid character", not "Illegal character" (#971)
printf '[direct]\n# a\fb\nmax_criteria = 8\n' > "$T/ctlcomment.toml"
err="$(HARNESS_TIER_TOML="$T/ctlcomment.toml" H tier thresholds 2>&1 >/dev/null)"; rc=$?
assert_eq "$rc" 2 "tier.toml with a raw form feed in a comment -> exit 2"
assert_ok "…the parse error spells it \\u000c" grep -qF "invalid character '\\u000c'" <<<"$err"
assert_eq "$(printf %s "$err" | grep -c $'\f')" 0 "…no raw form feed on stderr (comment)"
assert_eq "$(printf %s "$err" | grep -c 'x0c')" 0 "…no repr-style \\x0c (comment)"
H tier decide --help | grep -qF -- '--prefer {direct,lane,fleet}'; assert_eq "$?" 0 "--prefer still lists its choices in --help"
assert_eq "$(d --criteria 1 --lines 1 --files 1 --subsystems 1 --prefer fleet | jq_ 'd["tier"]')" fleet "--prefer fleet still overrides"
# a 5000-character string option is echoed as 20 characters and an ellipsis, on one short line (#911)
x5000="$(python3 -c "print('a'*5000)")"
for spec in "overlap --files a -R $x5000|'aaaaaaaaaaaaaaaaaaaa'…" "overlap --files a --repo-dir $x5000|'aaaaaaaaaaaaaaaaaaaa'…" \
            "overlap --files a --base=-$x5000|'-aaaaaaaaaaaaaaaaaaa'…" \
            "decide --criteria 1 --lines 1 --files 1 --subsystems 1 --prefer $x5000|'aaaaaaaaaaaaaaaaaaaa'…"; do
  want="${spec##*|}"; read -ra targs <<<"${spec%|*}"
  out="$(H tier "${targs[@]}" 2>&1)"; rc=$?
  line="$(tail -n 1 <<<"$out")"
  assert_eq "$rc" 2 "${targs[*]:0:3}: 5000-character value -> usage error, exit 2"
  assert_ok "…echoes ${want}" grep -qF -- "$want" <<<"$line"
  assert_ok "…the error line is short" test "${#line}" -lt 200
  assert_no "…no 21 a's" grep -q 'aaaaaaaaaaaaaaaaaaaaa' <<<"$out"
done
out="$(H tier decide --criteria 1 --lines 1 --files 1 --subsystems 1 --prefer zz 2>&1)"
assert_ok "--prefer zz still says which values are valid" grep -qF "invalid choice: 'zz' (choose from direct, lane, fleet)" <<<"$out"
# the reason line matches singular and plural to each count: 1 is singular, 0 and 2 are plural (#949)
reason_of(){ H tier decide "$@" | sed -n 's/^reason: //p'; }
assert_eq "$(reason_of --criteria 1 --lines 1 --files 1 --subsystems 1)" "fits one session: 1 criterion, ~1 line, ~1 file, 1 subsystem, user around" "counts of 1 -> singular"
assert_eq "$(reason_of --criteria 0 --lines 0 --files 0 --subsystems 0)" "fits one session: 0 criteria, ~0 lines, ~0 files, 0 subsystems, user around" "counts of 0 -> plural"
assert_eq "$(reason_of --criteria 2 --lines 2 --files 2 --subsystems 1)" "fits one session: 2 criteria, ~2 lines, ~2 files, 1 subsystem, user around" "counts of 2 -> plural"
assert_eq "$(reason_of --criteria 2 --lines 2 --files 2 --subsystems 2)" "fits one session but is over the direct limits: 2 subsystems (> 1)" "2 subsystems over the limit -> plural"
# a dash-led non-number as the only argument is named, not hidden behind "arguments are required" (#956)
for stray in -x --nope; do
  out="$(H tier "$stray" 2>&1)"; rc=$?
  assert_eq "$rc" 2 "tier $stray -> usage error, exit 2"
  assert_ok "…names $stray" grep -qF -- "unrecognized arguments: $stray" <<<"$out"
done
out="$(H tier 2>&1)"; assert_no "tier with no argument names no stray" grep -q unrecognized <<<"$out"
# a dash-led option value after a space is named, with the = form suggested (#973)
for spec in "overlap --files -x"; do   # a value the = form takes keeps the advice
  read -r sub opt val <<<"$spec"
  out="$(H tier "$sub" "$opt" "$val" 2>&1)"; rc=$?
  assert_eq "$rc" 2 "tier $spec -> usage error, exit 2"
  assert_ok "…names $val and suggests $opt=$val" grep -qF -- "'$val' looks like an option; write $opt=$val" <<<"$out"
done
# a value an option can never take gets the = form's reason, not advice to write the = form (#1001)
for spec in "decide --criteria" "decide --lines" "decide --prefer" "overlap --files=a --base" "overlap --files=a --repo-dir" "overlap --files=a -R"; do
  opt="${spec##* }"; pre="${spec% *}"
  # shellcheck disable=SC2086
  space="$(H tier $pre "$opt" -x 2>&1)"; rc=$?
  # shellcheck disable=SC2086
  equals="$(H tier $pre "$opt=-x" 2>&1)"
  assert_eq "$rc" 2 "tier $pre $opt -x -> usage error, exit 2"
  assert_no "…gives no write-$opt=-x advice" grep -qF "looks like an option" <<<"$space"
  assert_eq "$space" "$equals" "…and the = form's own message"
done

# ── quota-cost: opt-in plain route (HARNESS_TIER_PLAIN_ROUTE) ─────────────────────────────────────
# Off by default: every case above ran with it unset. On, a job inside [plain_route] (the measured medium bench size)
# that is not a fleet job and asks for no review goes to one plain session ("direct") even when unattended.
unset HARNESS_TIER_PLAIN_ROUTE
assert_eq "$(d --criteria 3 --lines 80 --files 3 --subsystems 1 --unattended | jq_ 'd["tier"]')" lane "plain route OFF: small unattended job of unknown length -> lane (unchanged)"
pr(){ HARNESS_TIER_PLAIN_ROUTE=1 H tier decide --json "$@"; }
assert_eq "$(pr --criteria 3 --lines 80 --files 3 --subsystems 1 --unattended | jq_ 'd["tier"]')" direct "plain route ON: small unattended job -> direct"
assert_eq "$(pr --criteria 3 --lines 80 --files 3 --subsystems 1 --unattended --minutes 90 | jq_ 'd["tier"]')" direct "plain route ON: unattended 90 min -> direct"
assert_eq "$(pr --criteria 15 --lines 650 --files 13 --subsystems 2 --unattended | jq_ 'd["tier"]')" direct "plain route ON: exactly at every plain_route limit -> direct"
assert_eq "$(pr --criteria 9 --lines 600 --files 12 --subsystems 2 | jq_ 'd["tier"]')" direct "plain route ON: over direct limits, user around, within plain_route -> direct"
assert_eq "$(pr --criteria 4 --lines 651 --files 3 --subsystems 1 --unattended | jq_ 'd["tier"]')" lane "plain route ON: 651 lines -> lane"
assert_eq "$(pr --criteria 4 --lines 80 --files 14 --subsystems 1 --unattended | jq_ 'd["tier"]')" lane "plain route ON: 14 files -> lane"
assert_eq "$(pr --criteria 3 --lines 80 --files 3 --subsystems 1 --unattended --wants-review | jq_ 'd["tier"]')" lane "plain route ON: review wanted still -> lane"
assert_eq "$(pr --criteria 16 --lines 80 --files 3 --subsystems 1 | jq_ 'd["tier"]')" fleet "plain route ON: 16 criteria still -> fleet"
assert_eq "$(pr --criteria 5 --lines 80 --files 3 --subsystems 1 --unattended --minutes 240 | jq_ 'd["tier"]')" fleet "plain route ON: hours unattended still -> fleet"
assert_ok "plain route ON: the reason names the switch" has 'HARNESS_TIER_PLAIN_ROUTE' "$(pr --criteria 3 --lines 80 --files 3 --subsystems 1 --unattended | jq_ 'd["reason"]')"
assert_eq "$(HARNESS_TIER_PLAIN_ROUTE=0 H tier decide --json --criteria 3 --lines 80 --files 3 --subsystems 1 --unattended | jq_ 'd["tier"]')" lane "HARNESS_TIER_PLAIN_ROUTE=0 is off (the one-step rollback)"
assert_eq "$(H tier thresholds | jq_ 'd["plain_route"]["max_changed_lines"]')" 650 "tier.toml ships [plain_route] max_changed_lines = 650"

finish
