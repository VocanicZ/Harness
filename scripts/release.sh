#!/usr/bin/env bash
# release.sh [--dry-run] [--ref <rev>] [--reviewed-sha <sha> [--reviewed-prd <n>]] — `harness release` (#278, PRD #274): cut the next Harness
# release from this checkout, on this host, with this host's `gh`. Harness runs no GitHub Actions
# (#245), so this is the one way a release is made.
#
# In order:
#   1. idempotency — a vX.Y.Z tag already on <rev> with a published release is a no-op; a tag with
#      no release is finished (published), never superseded by a new version
#   2. gate        — never the whole suite (#1148: the full suite runs once per PRD, at PRD review). It is
#      one of: the PRD review's recorded full-suite result when --reviewed-sha is <rev> itself (no test
#      runs); else rtdd Rounds 1+2 for `rtdd which --base <reviewed sha | last vX.Y.Z tag>` plus
#      test/guards.sh, run through test/run.sh on a `git archive` of <rev>, the exact tree that ships,
#      so a dirty working tree can neither pass nor fail it. It runs under `env -i` (PATH, HOME, LANG,
#      TMPDIR and a private TMUX_TMPDIR only), and a red file is re-run once, alone: one that passes
#      alone is a flake (gate-flake-<sha> in $HARNESS_AUTORELEASE_DIR) and does not stop the release (#1060)
#   3. version     — the next semver from Conventional Commits since the last vX.Y.Z tag: a breaking
#      change (`type!:` / `BREAKING CHANGE:`) bumps minor while 0.x and major from 1.0, any `feat`
#      bumps minor, anything else patch. No prior tag → v0.1.0
#   4. tag + push  — an annotated tag, pushed to origin
#   5. build       — harness-vX.Y.Z.tar.gz (top dir harness-vX.Y.Z/, plus VERSION: tag, then commit)
#      and SHA256SUMS, reproducibly
#   6. publish     — gh release create … --latest --verify-tag, notes grouped by commit type
#
# Exit codes (Task 7's auto-release trigger reads these):
#   0  released, or already released     2  configuration (not a git checkout, bad --ref, gh not
#   3  environment (git/tar/gh/rtdd failed;  authenticated, an unparseable last tag)
#      safe to re-run)                   4  the gate failed (log at $HARNESS_AUTORELEASE_DIR/gate-<sha>.log)
set -uo pipefail

REPO="${HARNESS_RELEASE_REPO:-VocanicZ/Harness}"
AUTORELEASE_DIR="${HARNESS_AUTORELEASE_DIR:-${HARNESS_HOME:-$HOME/.harness}/autorelease}"
TAG_GLOB='v[0-9]*.[0-9]*.[0-9]*'

die(){ local rc="$1"; shift; echo "harness release: $*" >&2; exit "$rc"; }

DRY=0; REF=HEAD; REVIEWED=""; REVIEWED_PRD=""
while (($#)); do
  case "$1" in
    --dry-run) DRY=1;;
    --ref) [[ $# -ge 2 ]] || die 2 "--ref needs a revision"; REF="$2"; shift;;
    --ref=*) REF="${1#--ref=}";;
    --reviewed-sha) [[ $# -ge 2 ]] || die 2 "--reviewed-sha needs a commit"; REVIEWED="$2"; shift;;
    --reviewed-sha=*) REVIEWED="${1#--reviewed-sha=}";;
    --reviewed-prd) [[ $# -ge 2 ]] || die 2 "--reviewed-prd needs a PRD number"; REVIEWED_PRD="$2"; shift;;
    --reviewed-prd=*) REVIEWED_PRD="${1#--reviewed-prd=}";;
    -h|--help) echo "usage: harness release [--dry-run] [--ref <rev>] [--reviewed-sha <sha> [--reviewed-prd <n>]]"; exit 0;;
    -*) echo "harness release: unknown option '${1//[[:cntrl:]]/?}'" >&2
        echo "usage: harness release [--dry-run] [--ref <rev>] [--reviewed-sha <sha> [--reviewed-prd <n>]]" >&2; exit 2;;
    *) echo "harness release: unknown argument '${1//[[:cntrl:]]/?}'" >&2
       echo "usage: harness release [--dry-run] [--ref <rev>] [--reviewed-sha <sha> [--reviewed-prd <n>]]" >&2; exit 2;;
  esac
  shift
done

git rev-parse --git-dir >/dev/null 2>&1 || die 2 "not inside a git checkout of $REPO"
# Tags cut on another host must be seen, or the version computed here collides with theirs.
git fetch -q --tags origin 2>/dev/null || true
sha="$(git rev-parse -q --verify "$REF^{commit}" 2>/dev/null)" || die 2 "cannot resolve --ref $REF to a commit"
short="$(git rev-parse --short "$sha")"

# last_tag <rev> — the newest vX.Y.Z tag reachable from <rev>; empty when there is none.
last_tag(){ git describe --tags --abbrev=0 --match "$TAG_GLOB" "$1" 2>/dev/null; }
# tag_at <sha> — the highest vX.Y.Z tag pointing exactly at <sha>; empty when there is none.
tag_at(){ git tag --points-at "$1" -l "$TAG_GLOB" | sort -V | tail -n1; }
released(){ gh release view "$1" --repo "$REPO" >/dev/null 2>&1; }

# next_version <prev tag> <commit records> — the semver after <prev>, bumped by the commit types.
next_version(){
  local prev="$1" recs="$2" level=1 h s b
  [[ -z "$prev" ]] && { echo v0.1.0; return 0; }
  [[ "$prev" =~ ^v([0-9]+)\.([0-9]+)\.([0-9]+)$ ]] || die 2 "last tag $prev is not vMAJOR.MINOR.PATCH"
  local ma="${BASH_REMATCH[1]}" mi="${BASH_REMATCH[2]}" pa="${BASH_REMATCH[3]}"
  while IFS=$'\x1f' read -r -d $'\x1e' h s b; do
    if [[ "$s" =~ ^[a-z]+(\([^\)]*\))?!: ]] || grep -qE '^BREAKING[ -]CHANGE:' <<<"$b"; then level=3
    elif [[ "$s" =~ ^feat(\([^\)]*\))?: ]] && ((level < 2)); then level=2
    fi
  done <<<"$recs"
  if ((level == 3 && ma > 0)); then echo "v$((ma + 1)).0.0"
  elif ((level >= 2)); then echo "v$ma.$((mi + 1)).0"
  else echo "v$ma.$mi.$((pa + 1))"
  fi
}

# commits <prev tag> <sha> — one record per non-merge commit: sha \x1f subject \x1f body \x1e.
commits(){ git log --no-merges --format='%H%x1f%s%x1f%b%x1e' "${1:+$1..}$2"; }

CLOSE_RE='(close[sd]?|fix(e[sd])?|resolve[sd]?):?[[:space:]]+#([0-9]+)'
# link_closing — every `closes #N` (and fix/resolve forms) becomes a link to issue N.
link_closing(){ sed -E "s~((close[sd]?|fix(e[sd])?|resolve[sd]?):?[[:space:]]+)#([0-9]+)~\1[#\4](https://github.com/$REPO/issues/\4)~Ig"; }

# release_notes <tag> <prev tag> <commit records> — markdown notes grouped by commit type.
release_notes(){
  local tag="$1" prev="$2" recs="$3" h s b line extra n
  local -a brk=() feat=() fix=() other=()
  while IFS=$'\x1f' read -r -d $'\x1e' h s b; do
    h="${h//$'\n'/}"; [[ -n "$h" ]] || continue
    line="${s#*: }"; [[ "$s" =~ ^[a-z]+(\([^\)]*\))?!?:\  ]] || line="$s"
    extra=""
    # A closing ref only in the body (a squash merge's description) is linked after the subject.
    for n in $(grep -oiE "$CLOSE_RE" <<<"$b" | grep -oE '[0-9]+$' | sort -un); do
      grep -qiE "(close[sd]?|fix(e[sd])?|resolve[sd]?):?[[:space:]]+#$n\b" <<<"$s" || extra+="${extra:+, }closes #$n"
    done
    line="- $(link_closing <<<"$line${extra:+ ($extra)}") (${h:0:7})"
    if [[ "$s" =~ ^[a-z]+(\([^\)]*\))?!: ]] || grep -qE '^BREAKING[ -]CHANGE:' <<<"$b"; then brk+=("$line")
    elif [[ "$s" =~ ^feat(\([^\)]*\))?: ]]; then feat+=("$line")
    elif [[ "$s" =~ ^fix(\([^\)]*\))?: ]]; then fix+=("$line")
    else other+=("$line")
    fi
  done <<<"$recs"
  echo "## Harness $tag"
  section(){ local title="$1"; shift; (($#)) || return 0; printf '\n### %s\n\n' "$title"; printf '%s\n' "$@"; }
  section "Breaking changes" "${brk[@]}"
  section "Features" "${feat[@]}"
  section "Fixes" "${fix[@]}"
  section "Other" "${other[@]}"
  [[ -n "$prev" ]] && printf '\n**Full changelog:** https://github.com/%s/compare/%s...%s\n' "$REPO" "$prev" "$tag"
  return 0
}

# ── 1. idempotency: a tag already on this commit is released, or finished ──
tag="$(tag_at "$sha")"
if [[ -n "$tag" ]]; then
  prev="$(git rev-parse -q --verify "$sha^" >/dev/null && last_tag "$sha^")"
  if released "$tag"; then echo "Harness $tag is already released."; exit 0; fi
  finishing=1
else
  prev="$(last_tag "$sha")"
  finishing=0
fi
recs="$(commits "$prev" "$sha")" || die 3 "git log failed"
[[ -n "$tag" ]] || tag="$(next_version "$prev" "$recs")"

tmp="$(mktemp -d)" || die 3 "mktemp failed"
gate_tmp=""
trap '[[ -d "$tmp/sel" ]] && { git worktree remove --force "$tmp/sel" >/dev/null 2>&1; git worktree prune >/dev/null 2>&1; }; rm -rf "$tmp" ${gate_tmp:+"$gate_tmp"}' EXIT
release_notes "$tag" "$prev" "$recs" > "$tmp/notes.md"

if ((DRY)); then
  if ((finishing)); then echo "would publish existing tag $tag ($short)"; else echo "would release $tag ($short)"; fi
  echo; cat "$tmp/notes.md"; exit 0
fi

gh auth status >/dev/null 2>&1 || die 2 "gh is not authenticated (run: gh auth login)"

# gate_base — what the gate's rtdd selection is measured from (#1148): the PRD review's tested sha when it is an ancestor of <rev>
# (the PRD's work and anything merged since), else the last vX.Y.Z tag; with no tag at all (the bootstrap release) the root commit.
gate_base(){
  if [[ -n "$REVIEWED" ]] && rs="$(git rev-parse -q --verify "$REVIEWED^{commit}" 2>/dev/null)" && git merge-base --is-ancestor "$rs" "$sha" 2>/dev/null; then
    echo "$rs"; return 0; fi
  if [[ -n "$prev" ]]; then echo "$prev"; return 0; fi
  git rev-list --max-parents=0 "$sha" | tail -n1; }

# gate_select <base> — the test files of rtdd Rounds 1 and 2 for <base>..<rev>, into sel[] as run.sh names (relative to test/). rtdd
# runs on a detached worktree of <rev> (it needs the history and `.rtdd/config.yaml`; the gate's `git archive` tree has no .git). Round 3 is
# "the full suite": never read. Only test/test_*.sh|py files run: helpers and smokes rtdd names are not tests. rc 1: rtdd absent or broken.
# The JSON read: each file of rounds 1 and 2, once, in order.
read -r -d '' GATE_PY <<'PY'
import json, sys
sys.stdout.reconfigure(newline="\n")  # native Windows python writes "\r\n" (#1278); lib.sh does the same
seen = set()
for r in json.load(sys.stdin)["rounds"]:
    if r.get("round") in (1, 2):
        for f in r.get("files", []):
            if f not in seen:
                seen.add(f)
                print(f)
PY
gate_select(){ local out f files
  command -v rtdd >/dev/null 2>&1 || { echo "harness release: rtdd is not on PATH; the gate selects its tests with rtdd" >&2; return 1; }
  git worktree add -q --detach "$tmp/sel" "$sha" >/dev/null 2>&1 || { echo "harness release: git worktree add for rtdd failed" >&2; return 1; }
  out="$( cd "$tmp/sel" && env -i PATH="$PATH" HOME="${HOME:-/}" LANG="${LANG:-C.UTF-8}" rtdd which --json --base "$1" 2>"$tmp/rtdd.err" )" \
    || { cat "$tmp/rtdd.err" >&2; echo "harness release: rtdd which --base $1 failed" >&2; return 1; }
  sel=()
  files="$(python3 -I -c "$GATE_PY" <<<"$out")" || { echo "harness release: cannot read rtdd's JSON" >&2; return 1; }
  while IFS= read -r f; do
    f="${f%"${f##*[!$'\r']}"}"   # every trailing CR (#1278): a python that writes CRLF, even doubled; the "$" of the regex below must see the bare name
    [[ -n "$f" ]] || continue
    n="${f#test/}"
    if [[ "$n" =~ ^test_[^/]+\.(sh|py)$ && -f "$tmp/gate/test/$n" ]]; then sel+=("$n")
    # Fail closed (#1278): a name that exists in the <rev> tree and looks like test/test_*.sh|py but was not taken in is a parse or
    # spelling bug, never a helper or a smoke. Dropping it would shrink the gate to the guard set and tag a red tree.
    elif [[ "$f" != /* && "$f" =~ (^|/)test/test_[^/]+\.(sh|py)$ && -f "$tmp/sel/$f" ]]; then
      echo "harness release: rtdd named the test file '$f' and the gate cannot map it to a test/run.sh name" >&2; return 1
    fi
  done <<<"$files"
  return 0; }

if ((finishing == 0)); then
  # ── 2. the gate (#1148): a recorded PRD review result, or rtdd Rounds 1+2 plus the guard set — never the whole suite ──
  grc=0
  if [[ -n "$REVIEWED" ]] && [[ "$(git rev-parse -q --verify "$REVIEWED^{commit}" 2>/dev/null)" == "$sha" ]]; then
    echo "harness release: gate reused the${REVIEWED_PRD:+ PRD #$REVIEWED_PRD} review full-suite result (green at $short) — no tests run" >&2
  else
    mkdir -p "$tmp/gate"
    git archive --format=tar "$sha" | tar -x -C "$tmp/gate" || die 3 "git archive $short failed"
    base="$(gate_base)"; [[ -n "$base" ]] || die 3 "no base commit for the gate's rtdd selection"
    sel=(); gate_select "$base" || die 3 "cannot select the gate's tests with rtdd (safe to re-run)"
    log="$tmp/gate.log"
    echo "harness release: gate = rtdd Rounds 1+2 for $(git rev-parse --short "$base")..$short (${#sel[@]} test files) plus test/guards.sh" >&2
    # The gate runs under a scrubbed environment (#1060): `env -i` with an explicit allowlist, so no HARNESS_*, CLAUDE_*, STATE_DIR,
    # ENGINE_DIR or other worker variable reaches test/run.sh or any child of it. The old `env -u` list named leaks one red gate at a
    # time (#325 the release variables, #333 the fleet's, #682 HARNESS_ENGINE_STAMP) and every new worker export was the next red gate;
    # an allowlist cannot miss one. TMUX_TMPDIR is private, so no test reaches the fleet's tmux server (#649); a test that starts a real
    # tmux server does not use it: a socket path past ~107 bytes breaks tmux, so it makes its own short dir (tmux_short_dir, #1077). The gate's TMPDIR is a short dir directly under /tmp (#1080), not $tmp/gate-tmp: run.sh nests every test under it, and headless Chrome's
    # SingletonSocket needs TMPDIR + 45 bytes (web_cdp.mjs gives the browser its own short dir too; this keeps margin for every other socket
    # maker). The EXIT trap removes it with $tmp.
    mkdir -p "$tmp/tx"
    gate_tmp="$(mktemp -d /tmp/hg.XXXXXX 2>/dev/null)" || gate_tmp="$(mktemp -d)" || die 3 "mktemp failed"
    gate_env=(env -i PATH="$PATH" HOME="${HOME:-/}" LANG="${LANG:-C.UTF-8}" TMPDIR="$gate_tmp" TMUX_TMPDIR="$tmp/tx")
    : > "$log"
    # run.sh with NO file argument is the whole suite: the selection is passed by name, and an empty one runs only the guard set.
    if ((${#sel[@]})); then ( cd "$tmp/gate" && "${gate_env[@]}" bash test/run.sh "${sel[@]}" ) >>"$log" 2>&1 || grc=$?; fi
    if [[ -f "$tmp/gate/test/guards.sh" ]]; then ( cd "$tmp/gate" && "${gate_env[@]}" bash test/guards.sh ) >>"$log" 2>&1 || grc=$?; fi
    if ((grc != 0)); then
      # A red file is re-run once, alone, before the gate is declared failed (#1060): the gate runs while a dozen lanes keep the host at
      # load 15-55, and a race that loses once (#337, #339, #571) is not a product defect. A file that passes alone is a flake: it is
      # recorded in gate-flake-<sha> (autorelease comments it on the one tracking issue) and the release goes on. Any file that fails
      # again, or a red run that names no file (the runner itself broke), fails the gate as before. More than $GATE_RERUN_MAX red files
      # is a broken tree, not load, and is not re-run.
      mapfile -t red < <(tr -d '\r' < "$log" | sed -n 's/^FAILED: //p' | sort -u)
      flaky=(); still=()
      if ((${#red[@]} > 0 && ${#red[@]} <= ${HARNESS_GATE_RERUN_MAX:-5})); then
        for f in "${red[@]}"; do
          echo "== gate re-run alone: $f ==" >> "$log"
          if ( cd "$tmp/gate" && "${gate_env[@]}" bash test/run.sh "$f" ) >>"$log" 2>&1; then flaky+=("$f"); else still+=("$f"); fi
        done
      fi
      if ((${#red[@]} > 0 && ${#still[@]} == 0 && ${#flaky[@]} == ${#red[@]})); then
        mkdir -p "$AUTORELEASE_DIR" && { printf '%s\n' "${flaky[@]}" > "$AUTORELEASE_DIR/gate-flake-$sha"; cp "$log" "$AUTORELEASE_DIR/gate-$sha.log"; }
        echo "harness release: gate flaked at $short (${flaky[*]}) — each passed alone; releasing $tag" >&2
      else
        mkdir -p "$AUTORELEASE_DIR" && cp "$log" "$AUTORELEASE_DIR/gate-$sha.log"
        tail -n 40 "$log" >&2
        die 4 "gate failed: the rtdd selection and guard set exited $grc at $short; not releasing $tag (log: $AUTORELEASE_DIR/gate-$sha.log)"
      fi
    fi
  fi
  # ── 4. tag + push ──
  git tag -a "$tag" "$sha" -m "Harness $tag" || die 3 "git tag $tag failed"
  if ! git push -q origin "refs/tags/$tag"; then
    git tag -d "$tag" >/dev/null 2>&1
    die 3 "git push origin $tag failed; local tag removed"
  fi
elif [[ -z "$(git ls-remote --tags origin "refs/tags/$tag" 2>/dev/null)" ]]; then
  git push -q origin "refs/tags/$tag" || die 3 "git push origin $tag failed"
fi

# ── 5. build: a second, clean extract (the gate's tree grew caches) plus VERSION ──
name="harness-$tag"
mkdir -p "$tmp/pkg" "$tmp/out"
git archive --format=tar --prefix="$name/" "$sha" | tar -x -C "$tmp/pkg" || die 3 "git archive $short failed"
printf '%s\n%s\n' "$tag" "$sha" > "$tmp/pkg/$name/VERSION"
mtime="$(git log -1 --format=%ct "$sha")"
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$mtime" -C "$tmp/pkg" -cf - "$name" \
  | gzip -n > "$tmp/out/$name.tar.gz" || die 3 "building $name.tar.gz failed"
( cd "$tmp/out" && sha256sum "$name.tar.gz" > SHA256SUMS ) || die 3 "sha256sum failed"

# ── 6. publish ──
gh release create "$tag" "$tmp/out/$name.tar.gz" "$tmp/out/SHA256SUMS" --repo "$REPO" \
  --title "Harness $tag" --notes-file "$tmp/notes.md" --latest --verify-tag \
  || die 3 "gh release create $tag failed; tag $tag is pushed, re-run to finish publishing it"
echo "released $tag"
