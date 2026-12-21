#!/usr/bin/env python3
"""tier.py — `harness tier`: the "When to use Harness" check (#619, PRD #587).

    tier.py decide  --criteria N --lines N --files N --subsystems N [--workstreams N] [--pool N]
                    [--minutes N] [--user-around|--unattended] [--wants-review] [--multi-step-plan]
                    [--prefer direct|lane|fleet] [--json]
    tier.py overlap --files a,b,c [-R owner/repo] [--base main] [--repo-dir DIR] [--json]
    tier.py thresholds

`decide` picks the tier for a piece of work from an ESTIMATE the asking session made, against the
thresholds in tier.toml (the one file they live in; provisional until #621):

    direct   fits one session: one subsystem, few criteria, a small diff, and the user around (or a
             quick job) -> do it in the session, on a branch with a PR
    lane     fits one session, but the user wants it unattended or independently reviewed -> a PRD,
             one engine-filed child, then review
    fleet    will not fit one session, or has parallel workstreams, or hours unattended -> the full flow

It names the reason and a rough time and cost for the direct and the fleet path. `--prefer` is the
user's override in either direction; the recommendation stays in the output.

`overlap` is the direct path's guard on a LIVE fleet: it lists the files the open `agent-working`
issues' branches and worktrees, and the open PRs, touch, and exits 1 (route through /harness-issue)
if the direct fix would touch any of them, 0 if none (go ahead). gh and git are the only inputs; if any
call it needs fails, it exits 3 with the failed command on stderr (`--json`: an `error` field, `overlap`
null) — "could not check" is never reported as clear.
"""
import argparse, json, math, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import portable  # noqa: E402  #1108: resolve_argv — a gh script or gh.cmd shim first on a native Windows PATH is the one that runs (#686)
TOML = os.environ.get("HARNESS_TIER_TOML") or os.path.join(HERE, "tier.toml")
TIERS = ("direct", "lane", "fleet")


def _parse(text):
    """tomllib where there is one (3.11+); else the flat [section] / key = number subset tier.toml uses."""
    try:
        import tomllib
        return tomllib.loads(text)
    except ImportError:
        out, sec = {}, None
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            m = re.fullmatch(r"\[(\w+)\]", line)
            if m:
                sec = out.setdefault(m.group(1), {})
                continue
            k, _, v = line.partition("=")
            if sec is not None and v.strip():
                v = v.strip()
                if v[:1] in "\"'":   # a quoted string: kept as one, so the value check below names the key
                    sec[k.strip()] = v.strip("\"'")
                elif v.lower().lstrip("+-") in ("nan", "inf"):
                    sec[k.strip()] = float(v)
                else:
                    sec[k.strip()] = float(v) if "." in v else int(v)
        return out


DEFAULT_TOML = os.path.join(HERE, "tier.toml")   # the shipped thresholds: what a missing key falls back to


class TierConfigError(Exception):
    """tier.toml could not be read or parsed — one line, naming the file (#715), never a traceback."""


def _src(path):
    """How an error names the file it read: HARNESS_TIER_TOML and the quoted path when that variable chose it, else the quoted path (#1003)."""
    import stats
    env = os.environ.get("HARNESS_TIER_TOML")
    return ("HARNESS_TIER_TOML " if env and path == env else "") + stats.vrepr(path)


def _read(path):
    """The parsed file; a leading UTF-8 BOM is dropped, and any failure is a TierConfigError naming `path`."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
        return _parse(text)
    except OSError as e:
        raise TierConfigError(f"{path}: cannot read it: {e.strerror or e}")
    except UnicodeDecodeError as e:
        raise TierConfigError(f"{_src(path)}: not valid UTF-8: {e.reason} at byte {e.start}")
    except ValueError as e:   # tomllib.TOMLDecodeError, or the flat fallback parser's bad number
        huge = _huge_number(text, e)
        # #912: tomllib spells a control character repr-style (\x0c) — "Illegal character" in a value, "Found invalid character" in a comment (#971); the rest of the tools write it as stats.vis does (\u000c)
        why = re.sub(r"((?:Illegal|Found invalid) character '\\)x([0-9a-f]{2})'", r"\1u00\2'", str(e))
        raise TierConfigError(huge and f"{_src(path)}: {huge}" or f"{_src(path)}: cannot parse it: {why}")


def _huge_number(text, err):
    """A one-line reason when `err` is int() refusing a number of more than 4300 digits, else None (#895).
    int()'s own message is advice for Python programmers; this names the table.key instead."""
    limit = getattr(sys, "get_int_max_str_digits", lambda: 4300)() or 4300
    sec = ""
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        m = re.fullmatch(r"\[\s*([^\[\]]+?)\s*\]", line)
        if m:
            sec = m.group(1)
            continue
        k, eq, v = line.partition("=")
        v = v.strip()
        if eq and re.fullmatch(r"[+-]?[0-9][0-9_]*", v) and len(v.replace("_", "").lstrip("+-")) > limit:
            shown = v if len(v) <= 20 else v[:20] + "\u2026"
            return f"{sec + '.' if sec else ''}{k.strip()} = {shown} is too large \u2014 a number may have at most {limit} digits"
    if "max_str_digits" in str(err):   # an inline table or array: the key is not one line away
        return f"a number in it is too large \u2014 at most {limit} digits"
    return None


# Every threshold tier.py reads: (section, key) -> "count" (an integer >= 1: a limit of 0 would be crossed by
# every piece of work, or never) or "amount" (a finite number >= 0: a time or a price, where 0 is a fair base).
COUNTS = {"direct": ("max_criteria", "max_changed_lines", "max_files", "max_subsystems", "max_unattended_minutes"),
          "plain_route": ("max_criteria", "max_changed_lines", "max_files", "max_subsystems"),
          "fleet": ("min_criteria", "min_subsystems", "min_workstreams", "min_pool", "min_unattended_minutes")}
AMOUNTS = {"estimate": ("direct_minutes_base", "direct_minutes_per_criterion", "direct_usd_base",
                        "direct_usd_per_criterion", "fleet_minutes_base", "fleet_minutes_per_criterion",
                        "fleet_usd_base", "fleet_usd_per_criterion")}


def _check(cfg, path):
    """Raise TierConfigError naming `path` and the key if a threshold in `cfg` has the wrong type or range (#749)."""
    for sec, keys, kind in [(s, k, "count") for s, k in COUNTS.items()] + [(s, k, "amount") for s, k in AMOUNTS.items()]:
        vals = cfg.get(sec)
        if vals is None:
            continue
        if not isinstance(vals, dict):
            raise TierConfigError(f"{path}: [{sec}] must be a table of thresholds, not {_vr(vals)}")
        for key in keys:
            if key not in vals:
                continue
            v = vals[key]
            where = f"{path}: {sec}.{key} = {_vr(v)}"
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise TierConfigError(f"{where} is not a number")
            if isinstance(v, float) and not math.isfinite(v):
                raise TierConfigError(f"{where} is not a finite number")
            if kind == "count":
                if isinstance(v, float) and not v.is_integer():
                    raise TierConfigError(f"{where} is not a whole number")
                if v < 1:
                    raise TierConfigError(f"{where} must be 1 or more" if v == 0 else f"{where} is negative — it must be 1 or more")
            elif v < 0:
                raise TierConfigError(f"{where} is negative — it must be 0 or more")


def load(path=None):
    """The thresholds in `path` (default tier.toml), each missing section or key filled from the shipped file."""
    path = path or TOML
    cfg = _read(path)
    _check(cfg, path)
    if os.path.abspath(path) == DEFAULT_TOML:
        return cfg
    out = _read(DEFAULT_TOML)
    for sec, vals in cfg.items():
        if isinstance(vals, dict) and isinstance(out.get(sec), dict):
            out[sec].update(vals)
        else:
            out[sec] = vals
    return out


def estimate(cfg, criteria):
    """Minutes and USD for both paths. Each amount is finite alone (_check), but base + per_criterion * criteria
    can still overflow to inf (1e308 + 1e308), which prints as ~$inf and as `Infinity` in --json: an error (#856)."""
    e = cfg["estimate"]
    raw = {(path, unit): e[f"{path}_{key}_base"] + e[f"{path}_{key}_per_criterion"] * criteria
           for path in ("direct", "fleet") for unit, key in (("minutes", "minutes"), ("usd", "usd"))}
    for (path, unit), v in raw.items():
        if not math.isfinite(v):
            raise TierConfigError(f"estimate.{path}_{unit}_base + estimate.{path}_{unit}_per_criterion * {criteria} "
                                  f"is not a finite number — lower the {path} {unit} amounts in tier.toml")
    return {
        "direct": {"minutes": round(raw["direct", "minutes"]), "usd": round(raw["direct", "usd"], 2)},
        "fleet": {"minutes": round(raw["fleet", "minutes"]), "usd": round(raw["fleet", "usd"], 2)},
    }


def noun(n, one, many=None):
    """'1 criterion', '0 criteria', '2 criteria': the singular for exactly 1, the plural for every other count."""
    return f"{n} {one if n == 1 else (many or one + 's')}"


def plain_route_on():
    """HARNESS_TIER_PLAIN_ROUTE (quota-cost, opt-in): on for 1/true/yes/on; unset, empty, 0 or anything else = off."""
    return os.environ.get("HARNESS_TIER_PLAIN_ROUTE", "").strip().lower() in ("1", "true", "yes", "on")


def decide(cfg, criteria, lines, files, subsystems, workstreams=1, pool=1, minutes=None,
           user_around=True, wants_review=False, multi_step_plan=False, prefer=None, plain_route=None):
    d, f = cfg["direct"], cfg["fleet"]
    plain_route = plain_route_on() if plain_route is None else plain_route
    fleet_why = []
    if criteria >= f["min_criteria"]:
        fleet_why.append(f"{noun(criteria, 'acceptance criterion', 'acceptance criteria')} (>= {f['min_criteria']})")
    if subsystems >= f["min_subsystems"]:
        fleet_why.append(f"{noun(subsystems, 'subsystem')} (>= {f['min_subsystems']})")
    if workstreams >= f["min_workstreams"] and pool >= f["min_pool"]:
        fleet_why.append(f"{noun(workstreams, 'independent workstream')} with POOL={pool}")
    if minutes is not None and not user_around and minutes >= f["min_unattended_minutes"]:
        fleet_why.append(f"~{minutes} min unattended (>= {f['min_unattended_minutes']})")
    if multi_step_plan:
        fleet_why.append("a multi-step plan")
    over = []   # the direct limits crossed
    if criteria > d["max_criteria"]:
        over.append(f"{noun(criteria, 'criterion', 'criteria')} (> {d['max_criteria']})")
    if lines > d["max_changed_lines"]:
        over.append(f"~{noun(lines, 'changed line')} (> {d['max_changed_lines']})")
    if files > d["max_files"]:
        over.append(f"~{noun(files, 'file')} (> {d['max_files']})")
    if subsystems > d["max_subsystems"]:
        over.append(f"{noun(subsystems, 'subsystem')} (> {d['max_subsystems']})")
    quick = user_around or (minutes is not None and minutes < d["max_unattended_minutes"])
    pr = cfg.get("plain_route") or {}
    in_plain = bool(pr) and (criteria <= pr["max_criteria"] and lines <= pr["max_changed_lines"]
                             and files <= pr["max_files"] and subsystems <= pr["max_subsystems"])
    if fleet_why:
        tier, why = "fleet", "will not fit one session: " + "; ".join(fleet_why)
    elif plain_route and in_plain and not wants_review and (over or not quick):
        tier, why = "direct", ("one plain session (HARNESS_TIER_PLAIN_ROUTE): inside the [plain_route] limits, the "
                               "measured size where one session was cheaper than the fleet with the same quality"
                               + ("; over the direct limits: " + "; ".join(over) if over else "; runs unattended"))
    elif over:
        tier, why = "lane", "fits one session but is over the direct limits: " + "; ".join(over)
    elif wants_review:
        tier, why = "lane", "fits one session, but an independent review was asked for"
    elif not quick:
        tier, why = "lane", "fits one session, but runs unattended" + (
            f" (~{minutes} min, direct is for the user around or under {d['max_unattended_minutes']} min)"
            if minutes is not None else " and its length is unknown")
    else:
        tier, why = "direct", (f"fits one session: {noun(criteria, 'criterion', 'criteria')}, ~{noun(lines, 'line')}, "
                               f"~{noun(files, 'file')}, {noun(subsystems, 'subsystem')}, " + ("user around" if user_around else f"~{minutes} min"))
    out = {"tier": tier, "recommended": tier, "reason": why, "override": None,
           "estimate": estimate(cfg, criteria), "provisional": "thresholds are provisional until #621 recalibrates them"}
    if prefer and prefer != tier:
        out["tier"], out["override"] = prefer, f"user chose {prefer}; the check recommended {tier}"
    return out


def render(r):
    e = r["estimate"]
    lines = [f"TIER: {r['tier']}" + ("  (user override)" if r["override"] else ""),
             f"reason: {r['reason']}"]
    if r["override"]:
        lines.append(f"override: {r['override']}")
    lines += [f"direct: ~{e['direct']['minutes']} min, ~${e['direct']['usd']:.2f}",
              f"fleet:  ~{e['fleet']['minutes']} min, ~${e['fleet']['usd']:.2f}",
              "(" + r["provisional"] + ")"]
    return "\n".join(lines)


# ── overlap ──────────────────────────────────────────────────────────────────────────────────────
EXIT_UNCHECKED = 3   # overlap could not be answered: distinct from 0 (clear), 1 (overlap) and 2 (usage)
REPO_RE = re.compile(r"[A-Za-z0-9_][\w.-]*/[\w.][\w.-]*")   # same rule as stats.REPO_RE (#716)


class CheckFailed(Exception):
    """A gh or git call the overlap answer needs failed — the answer is unknown, never "clear"."""


def _first_line(text, default):
    """The first line of a tool's stderr, split on \\n or \\r\\n only: str.splitlines() also breaks at U+2028, U+0085 and \\f, which would cut git's message short (#857)."""
    return (text.strip().split("\n")[0].rstrip("\r")) or default


def _call(argv, cwd=None):
    """(returncode, stdout, stderr); an unrunnable command raises CheckFailed."""
    try:
        p = subprocess.run(portable.resolve_argv(argv), cwd=cwd, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        raise CheckFailed(f"`{' '.join(argv)}` could not run: {e}")
    return p.returncode, p.stdout, p.stderr


def _run(argv, cwd=None):
    rc, out, err = _call(argv, cwd)
    if rc != 0:
        why = _first_line(err, f"exit {rc}")
        raise CheckFailed(f"`{' '.join(argv)}` failed (exit {rc}): {why}")
    return out


def _json_list(text, argv):
    try:
        v = json.loads(text)
    except ValueError:
        v = None
    if not isinstance(v, list):
        raise CheckFailed(f"`{' '.join(argv)}` printed something other than a JSON list")
    return v


def _names(text):
    """gh's one-name-per-line output. Split on \\n only: str.splitlines() also breaks at U+2028, U+0085 and \\f, which a file name may contain (#802)."""
    return [l.rstrip("\r") for l in (text or "").split("\n") if l.rstrip("\r")]


def _zlist(text):
    """NUL-separated git output (-z): paths verbatim, never C-quoted — a non-ASCII or odd name stays the name the user typed."""
    return [x for x in (text or "").split("\0") if x]


def _worktrees(repo_dir):
    """{branch: path} for every checked-out worktree of the repo. Split on \\n only: str.splitlines() also breaks at \\f, U+2028 and U+0085, which a path may contain (#931)."""
    out, cur = {}, {}
    for line in [l.rstrip("\r") for l in _run(["git", "worktree", "list", "--porcelain"], repo_dir).split("\n")] + [""]:
        if not line:
            if cur.get("branch"):
                out[cur["branch"]] = cur["path"]
            cur = {}
        elif line.startswith("worktree "):
            cur["path"] = line[9:]
        elif line.startswith("branch "):
            cur["branch"] = re.sub(r"^refs/heads/", "", line[7:])
    return out


def open_work(slug, base, repo_dir, label):
    """[(who, [files])] — every open agent-working issue (its branch and worktree) and open PR."""
    work = []
    pr_cmd = ["gh", "pr", "list", "-R", slug, "--state", "open", "--json", "number,headRefName"]
    is_cmd = ["gh", "issue", "list", "-R", slug, "--state", "open", "--label", label, "--json", "number"]
    prs = _json_list(_run(pr_cmd), pr_cmd)
    issues = _json_list(_run(is_cmd), is_cmd)
    trees = _worktrees(repo_dir)
    for pr in prs:
        files = _names(_run(["gh", "pr", "diff", str(pr["number"]), "-R", slug, "--name-only"]))
        work.append((f"PR #{pr['number']}", files))
    for it in issues:
        n = it["number"]; br = f"issue/{n}"; files = []
        for ref in (f"origin/{br}", br):
            # a branch that does not exist yet (rev-parse exit 1) owns no files; any other failure is unknown
            rc, _, err = _call(["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], repo_dir)
            if rc == 1:
                continue
            if rc != 0:
                raise CheckFailed(f"`git rev-parse --verify {ref}` failed (exit {rc}): "
                                  f"{_first_line(err, 'no output')}")
            files += _zlist(_run(["git", "diff", "--name-only", "-z", f"{base}...{ref}", "--"], repo_dir)); break
        wt = trees.get(br)
        if wt:   # uncommitted work in the lane's own worktree counts too
            ents = iter(_zlist(_run(["git", "status", "--porcelain", "-z"], wt)))   # not _names: the XY column's leading space is data
            for e in ents:
                files.append(e[3:])
                if "R" in e[:2] or "C" in e[:2]:
                    next(ents, None)   # a rename/copy is followed by its source path, which is not this lane's new file
        work.append((f"issue #{n} ({label})", sorted(set(files))))
    return work


def _norm(path):
    """A path as the user wrote it, minus leading `./` prefixes (a prefix, not a character set: `.env` stays `.env`)."""
    return re.sub(r"^(\./)+", "", path)


def overlap(files, slug, base, repo_dir, label):
    mine = {_norm(f.strip()) for f in files if f.strip()}
    hits = []
    for who, theirs in open_work(slug, base, repo_dir, label):
        both = sorted(mine & {_norm(t) for t in theirs})
        if both:
            hits.append({"owner": who, "files": both})
    return hits


MAX_COUNT = 10**9   # a count above this is a typo, not a task; a huge one overflowed estimate()'s int -> float (#855)


MAX_DIGITS = 1000   # a count written with more digits than this (leading zeros included) is refused before int()


def _vr(v):
    import stats   # #899
    return stats.vrepr(v)


def _choice(choices):
    """argparse type for an option with a fixed set of values (#912): argparse's own `choices` error repr()s the
    value, which spells a form feed \\x0c; this one writes it as stats.vis does."""
    import stats
    return stats.choice_type(choices)


def _short(v, keep=20):
    """repr() of `v` for a usage error, cut to `keep` characters so a multi-KB input is never echoed (#880)."""
    import stats   # #899: stats.vrepr spells a control character the way stats.vis does
    return stats.short_repr(v, keep)


def count(v, floor_msg=None):
    """argparse type for a count option (--criteria, --lines, --pool, …): an integer from 0 to MAX_COUNT.
    `floor_msg` is what a negative value is told when the option's own floor is above 0 (#934)."""
    if not re.fullmatch(r"-?[0-9]+", v):   # ASCII digits only: not 1_1, +5 or full-width digits (#784)
        raise argparse.ArgumentTypeError(f"invalid int value: {_short(v)} (use ASCII digits only)")
    digits = v.lstrip("-")
    if len(digits.lstrip("0")) > len(str(MAX_COUNT)):   # before int(): a 5000-digit string is a ValueError there
        shown = v if len(v) <= 20 else v[:20] + "\u2026"   # the ellipsis only when the echo was cut (#894)
        raise argparse.ArgumentTypeError(f"{shown} is too large \u2014 a count must be at most {MAX_COUNT}")
    if len(digits) > MAX_DIGITS:   # 5000 zeros then 1 is small to int() but still a ValueError past 4300 (#880)
        raise argparse.ArgumentTypeError(f"{_short(v)} is too long \u2014 at most {MAX_DIGITS} digits (drop the leading zeros)")
    n = int(v)
    if n < 0:
        raise argparse.ArgumentTypeError(f"{n} is negative — {floor_msg or 'a count must be 0 or more'}")
    if n > MAX_COUNT:
        raise argparse.ArgumentTypeError(f"{n} is too large — a count must be at most {MAX_COUNT}")
    return n


def pool_size(v):
    """argparse type for --pool: an integer >= 1. A fleet of zero workers is not a real configuration."""
    n = count(v, "--pool must be 1 or more")
    if n < 1:
        raise argparse.ArgumentTypeError(f"{n} workers is not a fleet — --pool must be 1 or more")
    return n


def workstream_count(v):
    """argparse type for --workstreams: an integer >= 1. A PRD with zero workstreams is not a real PRD."""
    n = count(v, "--workstreams must be 1 or more")
    if n < 1:
        raise argparse.ArgumentTypeError(f"{n} workstreams is not a PRD — --workstreams must be 1 or more")
    return n


def _base_problem(v):
    """why `v` is no --base (#748, #862), or None. A revision git could read as an option never reaches git."""
    if not v or v.startswith("-"):
        return f"argument --base: {_short(v)} is not a branch — it must be non-empty and not start with '-'"


def _repo_dir_problem(v):
    """why `v` is no --repo-dir (#881, #898), or None: an empty path is not "."; a missing path or a file is no directory."""
    if not v:
        return "argument --repo-dir: '' is not a directory — it must be non-empty"
    if not os.path.isdir(v):
        return f"argument --repo-dir: {_short(v)} is not a directory — it must be an existing directory"


def _repo_problem(v):
    """why `v` is no -R, or None."""
    if not REPO_RE.fullmatch(v):
        return f"argument -R: {_short(v)} is not a repository — expected owner/name"


def main(argv=None):
    import stats   # #956: its parser names a dash-led stray the missing-subcommand error would hide
    ap = stats.arg_parser(prog="harness tier", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("decide")
    for k in ("criteria", "lines", "files", "subsystems"):
        d.add_argument(f"--{k}", type=count, required=True)
    d.add_argument("--workstreams", type=workstream_count, default=1)
    d.add_argument("--pool", type=pool_size, default=1)
    d.add_argument("--minutes", type=count)
    g = d.add_mutually_exclusive_group()
    g.add_argument("--user-around", action="store_true", default=True)
    g.add_argument("--unattended", action="store_true")
    d.add_argument("--wants-review", action="store_true")
    d.add_argument("--multi-step-plan", action="store_true")
    d.add_argument("--prefer", type=_choice(TIERS), metavar="{" + ",".join(TIERS) + "}")
    d.add_argument("--json", action="store_true")
    o = sub.add_parser("overlap")
    o.add_argument("--files", required=True, help="comma-separated paths the direct fix would touch")
    r_act = o.add_argument("-R", dest="repo", default=None)   # #914: None = not given (fall back to HARNESS_REPO); an explicit '' is a bad value
    b_act = o.add_argument("--base", default=None)   # #1000: None = not given (fall back to HARNESS_DEFAULT_BRANCH, then main), so a bad env value is not blamed on --base
    rd_act = o.add_argument("--repo-dir", default=".")
    o.add_argument("--json", action="store_true")
    t = sub.add_parser("thresholds")
    # #1001: a value that follows its option after a space gets the reason the = form gets, not advice to write the = form
    b_act.dash_reason, rd_act.dash_reason, r_act.dash_reason = _base_problem, _repo_dir_problem, _repo_problem
    a, extra = ap.parse_known_args(argv)
    if extra:   # #936: the subcommand names the stray argument, so the usage shown is its own, as for -R/--base (#809)
        {"decide": d, "overlap": o, "thresholds": t}[a.cmd].error("unrecognized arguments: " + " ".join(extra))
    try:
        cfg = load()
    except TierConfigError as e:
        import stats   # #863: the message names the tier.toml path (HARNESS_TIER_TOML), which can hold U+2028 or a form feed
        print(stats.vis(f"harness tier: {e}"), file=sys.stderr); return 2
    if a.cmd == "thresholds":
        print(json.dumps(cfg, indent=2)); return 0
    if a.cmd == "decide":
        try:
            r = decide(cfg, a.criteria, a.lines, a.files, a.subsystems, a.workstreams, a.pool, a.minutes,
                       user_around=not a.unattended, wants_review=a.wants_review,
                       multi_step_plan=a.multi_step_plan, prefer=a.prefer)
        except TierConfigError as e:   # #856: an estimate that overflows to inf is a config error, not output
            import stats   # #863: as above
            print(stats.vis(f"harness tier: {e}"), file=sys.stderr); return 2
        print(json.dumps(r) if a.json else render(r)); return 0
    base_env = a.base is None
    if base_env:
        a.base = os.environ.get("HARNESS_DEFAULT_BRANCH", "main")
    if not a.base or a.base.startswith("-"):   # #748: a revision git could read as an option (--output=…) never reaches git; #862: an empty one is not "HEAD"
        if base_env:   # #1000: the value came from the environment, so the message names the variable, not an argument the user never gave
            import stats
            print(stats.vis(f"harness tier: HARNESS_DEFAULT_BRANCH={_short(a.base)} is not a branch — it must be non-empty and not start with '-'"), file=sys.stderr); return 2
        o.error(_base_problem(a.base))
    problem = _repo_dir_problem(a.repo_dir)   # #881, #898: a usage error caught before any gh or git call, not exit 3
    if problem:
        o.error(problem)
    repo_env = a.repo is None
    if repo_env:
        a.repo = os.environ.get("HARNESS_REPO", "")
        if not a.repo:
            print("harness tier overlap: no repo — pass -R owner/repo (or set HARNESS_REPO)", file=sys.stderr); return 2
    label = os.environ.get("HARNESS_LABEL_WORKING", "agent-working")
    if not REPO_RE.fullmatch(a.repo):
        if repo_env:   # #1000: as for the branch above, name HARNESS_REPO
            import stats
            print(stats.vis(f"harness tier: HARNESS_REPO={_short(a.repo)} is not a repository — expected owner/name"), file=sys.stderr); return 2
        o.error(_repo_problem(a.repo))
    files = [f for f in a.files.split(",") if f.strip()]
    if not files:
        print("harness tier overlap: no files to check — pass --files a,b,c", file=sys.stderr); return 2
    try:
        hits = overlap(files, a.repo, a.base, a.repo_dir, label)
    except CheckFailed as e:
        msg = f"could not check for overlap: {e}"
        import stats   # #857: the command and git's message can hold U+2028 or a control character from --base; stats.vis escapes them
        print(stats.vis(f"harness tier overlap: {msg}"), file=sys.stderr)
        if a.json:
            print(json.dumps({"overlap": None, "hits": [], "error": msg}))
        return EXIT_UNCHECKED
    if a.json:
        print(json.dumps({"overlap": bool(hits), "hits": hits}))
    elif hits:
        import stats   # #803: stats.vis escapes U+2028, U+0085, form feed and other control characters, as #756 did for stats
        print("OVERLAP: the direct fix touches files an open lane or PR owns:")
        for h in hits:
            print(stats.vis(f"  {h['owner']}: " + ", ".join(h["files"])))
        print("route it through /harness-issue instead of fixing it here")
    else:
        print("no overlap: no open agent-working issue or PR touches these files — the direct path is clear")
    return 1 if hits else 0


if __name__ == "__main__":
    import pipesafe   # #713: a closed stdout ends the command quietly
    sys.exit(pipesafe.run(main))
