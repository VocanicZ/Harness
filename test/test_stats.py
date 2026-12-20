import contextlib, importlib.util, io, json, os, shutil, subprocess, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "scripts")))
import portable  # bash_exe / is_windows for the cases that run Git's bash or differ on NTFS (#605)
spec = importlib.util.spec_from_file_location("stats", os.path.normpath(os.path.join(HERE, "..", "scripts", "stats.py")))
st = importlib.util.module_from_spec(spec); spec.loader.exec_module(st)

# Recorded transcript fixture: a main session (a streamed message written twice under one id, a
# <synthetic> line, a torn line) plus one subagent transcript on another model.
FIXTURE_CFG = os.path.join(HERE, "fixtures", "stats", "claude")
FIXTURE_SID = "11111111-2222-3333-4444-555555555555"
WANT_USAGE = {
    "claude-opus-5-5":   {"input": 15, "output": 150, "cache_create": 1000, "cache_read": 30000},
    "claude-sonnet-5-5": {"input": 3,  "output": 10,  "cache_create": 300,  "cache_read": 1000},
}

@contextlib.contextmanager
def host():
    """A throwaway HARNESS_HOME with the fixture as the only Claude config dir."""
    d = tempfile.mkdtemp()
    saved = {k: os.environ.get(k) for k in ("HARNESS_HOME", "HARNESS_CLAUDE_CONFIG_DIRS", "HARNESS_FLEETS_DIR")}
    # Pin the fleet registry under the throwaway home BEFORE moving HARNESS_HOME: an inherited one (every
    # fleet process exports it) would beat the HARNESS_HOME below and point stats at the real host (#541).
    os.environ["HARNESS_FLEETS_DIR"] = os.path.join(d, "fleets")
    os.environ["HARNESS_HOME"] = d
    os.environ["HARNESS_CLAUDE_CONFIG_DIRS"] = FIXTURE_CFG
    try:
        yield d
    finally:
        for k, v in saved.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
        shutil.rmtree(d, ignore_errors=True)

def events(d):
    with open(os.path.join(d, "events.jsonl")) as fh:
        return [json.loads(l) for l in fh]

def run(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = st.main(argv)
    return rc, buf.getvalue()


def run_usage_error(argv):
    """run(), for a command line argparse refuses (#1005): it exits 2 itself, so (rc, stdout) as run() gives them."""
    try:
        return run(argv)
    except SystemExit as e:
        return e.code, ""


def test_session_usage_sums_main_and_subagents_once_per_message():
    tr = st.find_transcript(FIXTURE_SID, [FIXTURE_CFG])
    assert tr and tr.endswith(FIXTURE_SID + ".jsonl"), tr
    usage, first, last = st.session_usage(tr)
    assert usage == WANT_USAGE, usage
    assert last - first == 630, (first, last)   # 00:00:00 → 00:10:30, across both transcripts

def test_launch_then_session_end_writes_usage_totals_including_subagents():
    with host() as d:
        ctx = os.path.join(d, "hz-main-i7.stats")
        wt = os.path.join(d, "wt"); os.makedirs(os.path.join(wt, ".claude"))
        with open(os.path.join(wt, ".claude", "ralph-loop.local.md"), "w") as fh:
            fh.write("---\nactive: true\niteration: 4\n---\n")
        assert st.main(["emit", "launch", "--write-ctx", ctx, "-c", "prefix=hz", "-c", "repo=acme/widget",
                        "-c", "unit=main", f"session={FIXTURE_SID}", "goal=ISSUE:7", "prd=5",
                        f"worktree={wt}", "model=opus", "effort=high"]) == 0
        saved = json.load(open(ctx))
        assert saved["session"] == FIXTURE_SID and saved["issue"] == 7 and saved["prd"] == 5, saved
        assert saved["model"] == "opus" and saved["effort"] == "high" and saved["kind"] == "impl", saved
        assert st.main(["emit", "session_end", "--ctx", ctx, "-c", "unit=worker-1"]) == 0
        launch, end = events(d)
        assert launch["event"] == "launch" and "usage" not in launch, launch
        assert end["event"] == "session_end" and end["usage"] == WANT_USAGE, end
        # the session's own context beats the sweeping lane's common fields
        assert end["unit"] == "main" and end["issue"] == 7 and end["prd"] == 5 and end["repo"] == "acme/widget", end
        assert end["ralph_iter"] == 4 and isinstance(end["wall_s"], int), end
        assert "launched" not in end and "flags" not in end, end

def test_launch_model_and_effort_are_the_callers_never_parsed_from_flags():
    # #307: the CLI adapter reads them (cli_model_effort; test_cli_seam.sh, the matrix's
    # stats-launch-model-effort row). A claude-spelled flag line is not parsed here any more.
    with host() as d:
        assert st.main(["emit", "launch", "session=s1", "flags=--model opus --effort high"]) == 0
        assert st.main(["emit", "launch", "session=s2", "model=gpt-5.6-luna", "effort=low"]) == 0
        a, b = events(d)
        assert "model" not in a and "effort" not in a, a
        assert b["model"] == "gpt-5.6-luna" and b["effort"] == "low", b

def test_goal_fields():
    assert st.goal_fields("ISSUE:23") == {"kind": "impl", "issue": 23}
    assert st.goal_fields("BUG:9:fix") == {"kind": "bug-fix", "issue": 9}
    assert st.goal_fields("BUG:9:triage") == {"kind": "bug-triage", "issue": 9}
    assert st.goal_fields("REVIEW:5") == {"kind": "review", "prd": 5}
    assert st.goal_fields("DECOMPOSE:5") == {"kind": "orch", "prd": 5}
    assert st.goal_fields("PLAN") == {"kind": "orch"}
    assert st.goal_fields("INJECT") == {"kind": "inject"}
    assert st.goal_fields("") == {}

def test_emit_failure_returns_nonzero_and_never_raises():
    with host() as d:
        open(os.path.join(d, "blocker"), "w").close()
        os.environ["HARNESS_HOME"] = os.path.join(d, "blocker")   # a FILE: events.jsonl cannot be created
        assert st.main(["emit", "claim", "unit=main"]) == 1
        assert st.main(["emit"]) == 2
        assert st.append_event({"a": 1}, os.path.join(d, "blocker", "x.jsonl")) is False

def test_events_file_override_and_line_shape():
    with host() as d:
        alt = os.path.join(d, "alt", "ev.jsonl")
        os.environ["HARNESS_EVENTS_FILE"] = alt
        try:
            assert st.main(["emit", "usage_checkpoint", "account=acctA", "-c", "prefix=hz"]) == 0
        finally:
            os.environ.pop("HARNESS_EVENTS_FILE")
        line = open(alt).read()
        assert line.startswith('{"ts": "') and '"event": "usage_checkpoint", "prefix": "hz", "account": "acctA"' in line, line
        assert not os.path.exists(os.path.join(d, "events.jsonl"))

def test_emit_drops_event_when_lock_is_held():
    import portable   # the engine's own lock (fcntl on POSIX, msvcrt on Windows, where fcntl does not exist, #605)
    with host() as d:
        p = os.path.join(d, "events.jsonl")
        holder = open(p, "a"); portable.lock_nb(holder)
        real = st.LOCK_WAIT_S; st.LOCK_WAIT_S = 0.1
        try:
            assert st.append_event({"event": "x"}, p) is False
        finally:
            st.LOCK_WAIT_S = real; holder.close()
        assert st.append_event({"event": "y"}, p) is True

def _ev(event, **kw):
    kw.setdefault("ts", "2026-10-01T00:00:00Z"); kw.setdefault("prefix", "hz"); kw.setdefault("repo", "acme/widget")
    return dict(kw, event=event)

def _u(out, model="claude-opus-5-5"):
    return {model: {"input": 1, "output": out, "cache_create": 10, "cache_read": 100}}

PRD_EVENTS = [
    _ev("launch", session="s1", issue=11, prd=5, kind="impl", model="sonnet", effort="high", ts="2026-10-01T01:00:00Z"),
    _ev("watchdog_kill", session="s1", issue=11, prd=5, kind="impl"),
    _ev("session_end", session="s1", issue=11, prd=5, kind="impl", wall_s=600, usage=_u(100, "claude-sonnet-5-5")),
    _ev("launch", session="s2", issue=11, prd=5, kind="impl", model="sonnet", ts="2026-10-01T02:00:00Z"),
    _ev("session_end", session="s2", issue=11, prd=5, kind="impl", wall_s=300, usage=_u(40, "claude-sonnet-5-5")),
    _ev("launch", session="s3", issue=12, prd=5, kind="impl", model="opus"),
    _ev("session_end", session="s3", issue=12, prd=5, kind="impl", wall_s=100, usage=_u(7)),
    _ev("launch", session="s4", prd=5, kind="review", model="opus"),
    _ev("session_end", session="s4", prd=5, kind="review", wall_s=50, usage=_u(3)),
    # not PRD #5: another PRD's child, and the same number in another repo
    _ev("launch", session="s5", issue=13, prd=6, kind="impl"),
    _ev("session_end", session="s5", issue=13, prd=6, kind="impl", wall_s=999, usage=_u(999)),
    _ev("session_end", session="s6", issue=11, prd=5, kind="impl", repo="other/repo", wall_s=1, usage=_u(1)),
]

def test_prd_rollup_equals_sum_of_children_sessions():
    evs = st.filter_events(PRD_EVENTS, repo="acme/widget")
    r = st.prd_rollup(evs, 5)
    assert [c["issue"] for c in r["children"]] == [None, 11, 12], r["children"]
    child_sessions = [s for c in r["children"] for s in c["sessions"]]
    assert sorted(s["session"] for s in child_sessions) == ["s1", "s2", "s3", "s4"]
    want = {}
    for s in child_sessions: st.add_usage(want, s["usage"])
    assert r["total"]["tokens"] == want, (r["total"], want)
    assert r["total"]["sessions"] == len(child_sessions) == 4
    assert r["total"]["wall_s"] == sum(s["wall_s"] for s in child_sessions) == 1050
    i11 = next(c for c in r["children"] if c["issue"] == 11)
    assert i11["retries"] == 2 and r["total"]["retries"] == 2, i11   # 1 watchdog kill + 1 re-dispatch
    assert i11["sessions"][0]["model"] == "sonnet" and i11["sessions"][0]["effort"] == "high"
    only = st.prd_rollup(evs, 5, model="sonnet")
    assert set(only["total"]["tokens"]) == {"claude-sonnet-5-5"} and only["total"]["sessions"] == 2

def test_fleet_summary():
    evs = PRD_EVENTS + [
        _ev("merged", issue=11, kind="impl"), _ev("merged", issue=11, kind="impl"),
        _ev("prd_closed", prd=5, kind="orch"),
        _ev("hold", reason="rate_limit", secs=300), _ev("hold", reason="other", secs=60),
        _ev("launch", session="z1", prefix="bw", issue=1, kind="impl"),
    ]
    f = st.fleet_summary(evs)
    hz = f["hz"]
    assert hz["sessions"] == 6 and hz["issues_closed"] == 1 and hz["prds_closed"] == 1, hz
    assert hz["hold_minutes"] == 6.0 and hz["retries"] == 2, hz
    assert hz["tokens"]["claude-opus-5-5"]["output"] == 7 + 3 + 999 + 1, hz
    assert f["bw"]["sessions"] == 1
    assert st.fleet_summary(evs, model="sonnet")["hz"]["sessions"] == 2

def test_launch_failed_lane_is_not_a_session():
    # #596: a lane that was gone within seconds of its launch never ran; harness stats must not count it
    evs = [
        _ev("launch", session="ok1", prefix="hz", issue=1, kind="impl"),
        _ev("launch", session="dead1", prefix="hz", issue=2, kind="impl"),
        _ev("launch_failed", session="dead1", prefix="hz", issue=2, kind="impl", reason="session_gone"),
        _ev("session_end", session="dead1", prefix="hz", issue=2, kind="impl", wall_s=1),
        _ev("launch_failed", session="dead2", prefix="hz", issue=3, kind="impl", reason="start_failed"),
    ]
    assert [x["session"] for x in st.sessions(evs)] == ["ok1"]
    assert st.fleet_summary(evs)["hz"]["sessions"] == 1

def test_launch_giveup_is_no_session():
    # #1183: the event that records three launch failures in a row is no launch and no session_end
    evs = [
        _ev("launch", session="ok1", prefix="hz", issue=1, kind="impl"),
        _ev("launch_failed", session="d1", prefix="hz", issue=2, kind="impl", reason="start_failed"),
        _ev("launch_failed", session="d2", prefix="hz", issue=2, kind="impl", reason="start_failed"),
        _ev("launch_failed", session="d3", prefix="hz", issue=2, kind="impl", reason="start_failed"),
        _ev("launch_giveup", prefix="hz", key="impl-2", count=3, reason="start_failed", issue=2),
    ]
    assert [x["session"] for x in st.sessions(evs)] == ["ok1"]
    assert st.fleet_summary(evs)["hz"]["sessions"] == 1

def test_launch_failed_lane_that_reported_usage_is_still_a_session():
    # #720: a lane gone within 30s of its launch logs launch_failed before its session_end; when that
    # session_end reports usage the lane ran, and its spend stays in the stats
    real = _u(1_000_000)
    evs = [
        _ev("launch", session="short1", prefix="hz", issue=4, kind="impl"),
        _ev("launch_failed", session="short1", prefix="hz", issue=4, kind="impl", reason="session_gone"),
        _ev("session_end", session="short1", prefix="hz", issue=4, kind="impl", wall_s=9, usage=real),
        _ev("launch", session="dead3", prefix="hz", issue=5, kind="impl"),
        _ev("launch_failed", session="dead3", prefix="hz", issue=5, kind="impl", reason="session_gone"),
        _ev("session_end", session="dead3", prefix="hz", issue=5, kind="impl", wall_s=1, usage={}),
    ]
    out = st.sessions(evs)
    assert [x["session"] for x in out] == ["short1"], out
    assert out[0]["usage"]["claude-opus-5-5"]["output"] == 1_000_000, out
    assert st.fleet_summary(evs)["hz"]["sessions"] == 1
    assert st.fleet_summary(evs)["hz"]["tokens"]["claude-opus-5-5"]["output"] == 1_000_000

def test_launch_failed_after_the_sweeps_empty_session_end_is_still_not_a_session():
    # #743: another worker's sweep logs the empty session_end before the owner's launch_gone_check logs launch_failed
    real = _u(5)
    dead = [
        _ev("launch", session="u1", prefix="hz", issue=3, kind="impl"),
        _ev("session_end", session="u1", prefix="hz", issue=3, kind="impl", wall_s=1, usage={}),
        _ev("launch_failed", session="u1", prefix="hz", issue=3, kind="impl", reason="session_gone"),
    ]
    assert st.sessions(dead) == [] and st.fleet_summary(dead)["hz"]["sessions"] == 0
    # ...whichever order the two are logged in
    assert st.sessions([dead[0], dead[2], dead[1]]) == []
    # a real earlier run under the same id (#679) stays, with the failed relaunch dropped whichever order its events came in
    first = [_ev("launch", session="u2", prefix="hz", issue=4, kind="impl"),
             _ev("session_end", session="u2", prefix="hz", issue=4, kind="impl", wall_s=600, usage=real)]
    again = [_ev("launch", session="u2", prefix="hz", issue=4, kind="impl"),
             _ev("session_end", session="u2", prefix="hz", issue=4, kind="impl", wall_s=1, usage={}),
             _ev("launch_failed", session="u2", prefix="hz", issue=4, kind="impl", reason="session_gone")]
    out = st.sessions(first + again)
    assert len(out) == 1 and out[0]["wall_s"] == 600 and out[0]["usage"]["claude-opus-5-5"]["output"] == 5, out
    # a failed segment whose session_end reports usage (#720) is a session: here the launch_failed is a start_failed of
    # a later attempt, which is its own segment and drops alone
    ran = [first[0], first[1], _ev("launch_failed", session="u2", prefix="hz", issue=4, kind="impl", reason="start_failed")]
    assert len(st.sessions(ran)) == 1 and st.sessions(ran)[0]["usage"]["claude-opus-5-5"]["output"] == 5
    # a start_failed after an earlier real run with an empty session_end does not take that run with it
    quiet = [first[0], _ev("session_end", session="u2", prefix="hz", issue=4, kind="impl", wall_s=600, usage={}),
             _ev("launch_failed", session="u2", prefix="hz", issue=4, kind="impl", reason="start_failed")]
    assert [x["session"] for x in st.sessions(quiet)] == ["u2"]

def test_ran_command_reads_logged_usage():
    # #720: `stats.py ran <session>` is rc 0 only for a session whose logged session_end holds tokens
    # (no pytest fixtures: the file's own __main__ runner calls every test with no arguments, #744)
    with host() as d:
        p = os.path.join(d, "events.jsonl")
        with open(p, "w") as fh:
            fh.write("\n".join(json.dumps(e) for e in [
                _ev("session_end", session="a", usage=_u(5)), _ev("session_end", session="b", usage={})]) + "\n")
        saved = os.environ.get("HARNESS_EVENTS_FILE")
        os.environ["HARNESS_EVENTS_FILE"] = p
        try:
            assert st.main(["ran", "a"]) == 0 and st.main(["ran", "b"]) == 1 and st.main(["ran", "zz"]) == 1
        finally:
            if saved is None: os.environ.pop("HARNESS_EVENTS_FILE", None)
            else: os.environ["HARNESS_EVENTS_FILE"] = saved

def test_ran_command_reads_events_like_load_events():
    # #752: `stats.py ran` shares load_events' line parser: a BOM or a raw form feed in a field still reads as ran
    with host() as d:
        p = os.path.join(d, "events.jsonl")
        ff = json.dumps(_ev("session_end", session="ff", usage=_u(5), note="x@@y")).replace("@@", "\x0c")
        assert "\x0c" in ff
        bom = json.dumps(_ev("session_end", session="bom", usage=_u(5)))
        with open(p, "wb") as fh:
            fh.write(b"\xef\xbb\xbf" + bom.encode() + b"\r\n" + ff.encode() + b"\n")
        assert st.parse_event_line("\ufeff" + bom)["session"] == "bom" and st.parse_event_line(ff)["session"] == "ff"
        assert st.parse_event_line("{torn") is None and st.parse_event_line("[1]") is None and st.parse_event_line("\n") is None
        assert [e["session"] for e in st.load_events(p)] == ["bom", "ff"]
        saved = os.environ.get("HARNESS_EVENTS_FILE")
        os.environ["HARNESS_EVENTS_FILE"] = p
        try:
            assert st.main(["ran", "bom"]) == 0 and st.main(["ran", "ff"]) == 0 and st.main(["ran", "zz"]) == 1
        finally:
            if saved is None: os.environ.pop("HARNESS_EVENTS_FILE", None)
            else: os.environ["HARNESS_EVENTS_FILE"] = saved

MALFORMED_USAGES = [{"m": "x"}, [1, 2], "str", 7, None, {"m": None}, {"m": [1]}, {"m": {"output": "x"}},
                    {"m": {"output": [1], "input": {"a": 1}, "cache_read": True}}, {"m": {"output": -3}}]

def test_malformed_usage_gives_no_traceback_in_report_and_ran():
    # #753: a non-dict usage, a non-numeric token count, a list or a string usage is skipped: report and ran
    # exit cleanly, and the good session beside it still counts
    with host() as d:
        p = os.path.join(d, "events.jsonl")
        evs = [_ev("session_end", session="good", usage=_u(5), kind="impl")]
        for i, bad in enumerate(MALFORMED_USAGES):
            evs += [_ev("session_end", session=f"bad{i}", usage=bad, kind="impl", resumed=bool(i % 2)),
                    _ev("session_end", session=f"bad{i}", usage=bad, kind="impl", resumed=True)]
        with open(p, "w") as fh:
            fh.write("\n".join(json.dumps(e) for e in evs) + "\n")
        for argv in (["report"], ["report", "--json"]):
            r = subprocess.run([sys.executable, os.path.join(HERE, "..", "scripts", "stats.py"), *argv,
                                "--events", p, "--since", "2026-09-01"], capture_output=True, text=True,
                               env=dict(os.environ, HARNESS_HOME=d))
            assert r.returncode == 0 and "Traceback" not in r.stderr, (argv, r.returncode, r.stderr)
        assert st.clean_usage(MALFORMED_USAGES[0]) == {} and st.clean_usage(_u(5)) == _u(5)
        saved = os.environ.get("HARNESS_EVENTS_FILE")
        os.environ["HARNESS_EVENTS_FILE"] = p
        try:
            assert st.main(["ran", "good"]) == 0
            for i in range(len(MALFORMED_USAGES)):
                assert st.main(["ran", f"bad{i}"]) == 1, i
        finally:
            if saved is None: os.environ.pop("HARNESS_EVENTS_FILE", None)
            else: os.environ["HARNESS_EVENTS_FILE"] = saved

def test_failed_relaunch_under_same_session_keeps_the_earlier_run():
    # #679: a relaunch under a session id that already ran, dead within 30s, drops only itself
    real = _u(5)
    evs = [
        _ev("launch", session="s1", prefix="hz", issue=7, kind="impl"),
        _ev("session_end", session="s1", prefix="hz", issue=7, kind="impl", wall_s=600, usage=real),
        _ev("launch", session="s1", prefix="hz", issue=7, kind="impl"),
        _ev("launch_failed", session="s1", prefix="hz", issue=7, kind="impl", reason="session_gone"),
        _ev("session_end", session="s1", prefix="hz", issue=7, kind="impl", wall_s=1),
    ]
    out = st.sessions(evs)
    assert [x["session"] for x in out] == ["s1"], out
    assert out[0]["wall_s"] == 600 and out[0]["usage"]["claude-opus-5-5"]["output"] == 5, out
    # a start_failed relaunch emits no launch event of its own: still only itself is dropped
    evs2 = evs[:2] + [_ev("launch_failed", session="s1", prefix="hz", issue=7, kind="impl", reason="start_failed")]
    out2 = st.sessions(evs2)
    assert len(out2) == 1 and out2[0]["usage"]["claude-opus-5-5"]["output"] == 5, out2
    assert st.fleet_summary(evs)["hz"]["sessions"] == 1

def test_fleet_summary_reads_old_unit_and_new_repo_worker_events():
    """#472: old claim/release events carry `unit`, new lane_* events carry `repo` + `worker`. The old
    totals do not move; the lanes block attributes a new claim by its repo and an old one by its repo
    when it has one, else by its unit."""
    old = [_ev("claim", unit="u1", worker="W1", repo=None), _ev("release", unit="u1", repo=None),
           _ev("claim", unit="main", worker="W2"),
           _ev("launch", session="o1", issue=11, prd=5, kind="impl"),
           _ev("merged", issue=11, kind="impl"), _ev("hold", reason="other", secs=120)]
    for e in old:
        if e.get("repo") is None: e.pop("repo")
    new = [_ev("lane_claim", repo="acme/other", worker="1", kind="impl", action="IMPL", payload="3"),
           _ev("lane_claim", repo="acme/other", worker="2", kind="impl", action="IMPL", payload="4"),
           _ev("lane_adopt", repo="acme/other", worker="1", lane="impl-3"),
           _ev("lane_release", repo="acme/other", worker="1", lane="impl-3")]
    before = st.fleet_summary(old)["hz"]
    both = st.fleet_summary(old + new)["hz"]
    for k in ("sessions", "tokens", "issues_closed", "prds_closed", "retries", "hold_minutes"):
        assert both[k] == before[k], (k, both[k], before[k])
    lanes = both["lanes"]
    assert lanes["acme/other"] == {"claims": 2, "workers": ["1", "2"]}, lanes
    assert lanes["u1"] == {"claims": 1, "workers": ["W1"]}, lanes          # old, no repo: by unit
    assert lanes["acme/widget"] == {"claims": 1, "workers": ["W2"]}, lanes  # old, has a repo: by repo
    assert "lanes" in before and "acme/other" not in before["lanes"], before["lanes"]
    assert "acme/other" in st.render_text("fleet", st.fleet_summary(old + new))


def test_filters():
    evs = [_ev("claim", ts="2026-09-01T00:00:00Z"), _ev("claim", ts="2026-10-02T00:00:00Z", prefix="bw")]
    assert len(st.filter_events(evs, since=st.parse_since("2026-10-01"))) == 1
    assert len(st.filter_events(evs, fleet="bw")) == 1
    assert len(st.filter_events(evs, repo="ACME/Widget")) == 2
    assert st.parse_since("2d", now=1000000) == 1000000 - 2 * 86400
    assert st.parse_since("3h", now=100000) == 100000 - 3 * 3600
    try: st.parse_since("soon"); assert False, "bad --since accepted"
    except ValueError: pass

def test_events_log_leading_bom_is_read_and_unparseable_lines_are_counted():
    """#672: a BOM-led first line lost its event with no word; now it is read, and a line that still fails is counted."""
    with host() as d:
        p = os.path.join(d, "events.jsonl")
        lines = [_ev("launch", session="s1"), _ev("session_end", session="s1", usage=_u(1000)),
                 _ev("launch", session="s2"), _ev("session_end", session="s2", usage=_u(1000))]
        raw = "\r\n".join(json.dumps(e) for e in lines[:2]) + "\r\n" + "{torn\n[1]\n" + "\n".join(json.dumps(e) for e in lines[2:]) + "\n"
        with open(p, "wb") as fh:
            fh.write(b"\xef\xbb\xbf" + raw.encode())
        bad = [0]
        evs = st.load_events(p, bad)
        assert [e["event"] for e in evs] == ["launch", "session_end", "launch", "session_end"], evs
        assert bad == [2], bad       # "{torn" and the non-object "[1]"; the blank-free BOM line is NOT skipped
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc, out = run(["report", "--since", "2026-01-01", "--json"])
        assert rc == 0 and json.loads(out)["hz"]["tokens"]["claude-opus-5-5"]["output"] == 2000, out
        assert "skipped 2 event line(s)" in err.getvalue(), err.getvalue()
        with open(p, "w") as fh:
            fh.write("".join(json.dumps(e) + "\n" for e in lines))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            run(["report", "--since", "2026-01-01"])
        assert err.getvalue() == "", err.getvalue()

def test_report_cli_text_and_json():
    with host() as d:
        p = os.path.join(d, "events.jsonl")
        for e in PRD_EVENTS + [_ev("hold", secs=120, reason="network")]:
            st.append_event(e, p)
        rc, out = run(["report", "--prd", "5", "-R", "acme/widget"])
        assert rc == 0 and "PRD #5: sessions 4" in out and "#11: sessions 2" in out and "(PRD orchestration)" in out, out
        rc, out = run(["report", "--prd", "5", "-R", "acme/widget", "--json"])
        assert json.loads(out)["total"]["sessions"] == 4
        rc, out = run(["report", "--issue", "11", "-R", "acme/widget"])
        assert rc == 0 and "issue #11: 2 session(s)" in out and "watchdog_kill" in out and "claude-sonnet-5-5" in out, out
        rc, out = run(["report", "--since", "2026-01-01"])
        assert rc == 0 and "fleet hz: sessions 6" in out and "HOLD 2.0m" in out, out
        rc, out = run(["report", "--since", "1d"])
        assert rc == 0 and "no events in range" in out, out
        rc, out = run(["--fleet", "nope", "--since", "2026-01-01", "--json"])
        assert rc == 0 and json.loads(out) == {}
        with contextlib.redirect_stderr(io.StringIO()):
            assert run_usage_error(["report", "--since", "whenever"])[0] == 2

def test_report_explicit_events_path_missing_or_directory_is_exit_2():
    """#758: --events at a missing file or a directory is an error naming the path, exit 2; the default
    events file being absent (a fresh install) stays "no events in range", exit 0."""
    with host() as d:
        assert not os.path.exists(os.path.join(d, "events.jsonl"))
        rc, out = run(["report", "--since", "2026-01-01"])
        assert rc == 0 and "no events in range" in out, (rc, out)
        script = os.path.join(HERE, "..", "scripts", "stats.py")
        for flag in ("--events", "--rtdd-events"):
            for bad in (os.path.join(d, "does", "not", "exist"), d):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    rc, out = run_usage_error(["report", flag, bad])
                assert rc == 2 and out == "" and bad in err.getvalue() and flag in err.getvalue(), (flag, bad, rc, out, err.getvalue())
        r = subprocess.run([sys.executable, script, "report", "--events", os.path.join(d, "typo.jsonl")],
                           capture_output=True, text=True)
        assert r.returncode == 2 and r.stdout == "" and "typo.jsonl" in r.stderr, (r.returncode, r.stdout, r.stderr)
        p = os.path.join(d, "empty.jsonl")
        open(p, "w").close()   # an existing, empty file is a real (empty) log
        rc, out = run(["report", "--events", p, "--since", "2026-01-01"])
        assert rc == 0 and "no events in range" in out, (rc, out)


def test_report_issue_below_one_is_a_usage_error():
    """#675: no issue is numbered 0 or below -> exit 2 with a message, not a report headed "issue #-5"."""
    with host() as d:
        p = os.path.join(d, "events.jsonl")
        st.append_event(_ev("claim", issue=11), p)
        for bad in ("-5", "0", "-1"):
            for argv in (["report", "--issue", bad], ["report", f"--issue={bad}"]):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    rc, out = run_usage_error(argv)
                assert rc == 2 and out == "" and "--issue" in err.getvalue(), (argv, rc, out, err.getvalue())
        rc, out = run(["report", "--issue", "1", "-R", "acme/widget"])
        assert rc == 0 and "issue #1:" in out, out


def test_report_repo_must_be_owner_name_with_no_leading_dash():
    """#716: --repo=-x (and owner/-x, -x/name) -> exit 2, like forecast.py; not "no events in range", exit 0."""
    with host() as d:
        p = os.path.join(d, "events.jsonl")
        st.append_event(_ev("claim", issue=11), p)
        for bad in ("-x", "owner/-x", "-x/name", "x", "", "a/", "/b", "a b/c", "a/b/c"):
            for argv in (["report", f"--repo={bad}"], ["report", "-R", bad], ["report", f"-R={bad}"]):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    try:
                        rc, out = run(argv)
                    except SystemExit as e:   # argparse: a usage error ends the command with exit 2
                        rc, out = e.code, ""
                # `-R -x` (two words): argparse reads -x as a flag, so its own "expected one argument" fires
                assert rc == 2 and out == "" and ("expected owner/name" in err.getvalue() or argv[1:2] == ["-R"]), (argv, rc, out, err.getvalue())
        r = subprocess.run([sys.executable, os.path.join(HERE, "..", "scripts", "stats.py"), "report", "--repo=-x",
                            "--events", p], capture_output=True, text=True)
        assert r.returncode == 2 and r.stdout == "" and "expected owner/name" in r.stderr, (r.returncode, r.stdout, r.stderr)
        for ok in ("acme/widget", "a/b", "my-org/my.repo_1", "acme/.github", "a_b/c-d"):
            rc, out = run(["report", f"--repo={ok}"])
            assert rc == 0, (ok, rc, out)


def test_report_fleet_must_be_non_empty_with_no_leading_dash():
    """#839: --fleet=-x and --fleet= -> exit 2, like --repo=-x (#716); not "no events in range", exit 0."""
    with host() as d:
        p = os.path.join(d, "events.jsonl")
        st.append_event(_ev("claim", issue=11), p)
        for bad in ("-x", "-", "--x", ""):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                try:
                    rc, out = run(["report", f"--fleet={bad}"])
                except SystemExit as e:
                    rc, out = e.code, ""
            assert rc == 2 and out == "" and "not a fleet prefix" in err.getvalue(), (bad, rc, out, err.getvalue())
        r = subprocess.run([sys.executable, os.path.join(HERE, "..", "scripts", "stats.py"), "report", "--fleet=-x",
                            "--events", p], capture_output=True, text=True)
        assert r.returncode == 2 and r.stdout == "" and "not a fleet prefix" in r.stderr, (r.returncode, r.stdout, r.stderr)
        rc, out = run(["report", "--fleet=acme"])
        assert rc == 0, (rc, out)


def test_report_prd_below_one_is_a_usage_error():
    """#711: --prd 0 or below -> exit 2 with a message (like --issue), not "PRD #-5" or a silent 7d default."""
    with host() as d:
        p = os.path.join(d, "events.jsonl")
        st.append_event(_ev("claim", issue=11), p)
        for bad in ("-5", "0", "-1"):
            for argv in (["report", "--prd", bad], ["report", f"--prd={bad}"], ["report", "--by-role", "--prd", bad]):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    try:
                        rc, out = run(argv)
                    except SystemExit as e:   # #1005: reported through argparse, which exits 2
                        rc, out = e.code, ""
                assert rc == 2 and out == "" and f"--prd must be 1 or greater, got {bad}" in err.getvalue(), (argv, rc, out, err.getvalue())
        rc, out = run(["report", "--prd", "1", "-R", "acme/widget"])
        assert rc == 0 and "PRD #1:" in out, out

def test_report_issue_and_prd_are_ascii_digits_only():
    """#784: 1_1, +5 and full-width digits are a usage error (exit 2) naming the option and the value, not issue #11."""
    with host() as d:
        p = os.path.join(d, "events.jsonl")
        st.append_event(_ev("claim", issue=11), p)
        for flag in ("--issue", "--prd"):
            for bad in ("1_1", "+5", "\uff12\uff10"):
                for argv in (["report", flag, bad], ["report", f"{flag}={bad}"]):
                    err = io.StringIO()
                    with contextlib.redirect_stderr(err):
                        try:
                            rc, out = run(argv)
                        except SystemExit as e:
                            rc, out = e.code, ""
                    assert rc == 2 and out == "" and flag in err.getvalue() and repr(bad) in err.getvalue(), (argv, rc, out, err.getvalue())


def test_report_issue_and_prd_over_long_number_is_a_one_line_usage_error():
    """#880: 5000 digits (past int()'s 4300 limit) is a usage error naming the option, 'too large', a truncated echo."""
    with host():
        for flag in ("--issue", "--prd"):
            for bad, word in (("9" * 5000, "too large"), ("0" * 5000 + "1", "too long")):
                for argv in (["report", flag, bad], ["report", f"{flag}={bad}"]):
                    err = io.StringIO()
                    with contextlib.redirect_stderr(err):
                        try:
                            rc, out = run(argv)
                        except SystemExit as e:
                            rc, out = e.code, ""
                    msg = err.getvalue()
                    assert rc == 2 and out == "" and flag in msg and word in msg, (flag, word, rc, msg[:300])
                    assert "invalid int_arg" not in msg and len(msg) < 400 and bad not in msg, (flag, len(msg))


def test_report_since_is_ascii_digits_only():
    """#804: --since \uff17d (full-width) and \u0663h (Arabic-Indic) are a usage error (exit 2), not 7 days / 3 hours."""
    for bad in ("\uff17d", "\u0663h"):
        try: st.parse_since(bad); assert False, f"{bad!r} accepted"
        except ValueError as e: assert "ASCII digits only" in str(e), e
        for argv in (["report", "--since", bad], ["report", f"--since={bad}"]):
            err = io.StringIO()
            with host(), contextlib.redirect_stderr(err):
                rc, out = run_usage_error(argv)
            assert rc == 2 and out == "" and "ASCII digits only" in err.getvalue() and repr(bad) in err.getvalue(), (argv, rc, out, err.getvalue())
    assert st.parse_since("7d", now=1000000) == 1000000 - 7 * 86400


def test_report_since_count_too_large_for_a_date_is_a_usage_error():
    """#879: a 307-digit and a 5000-digit --since count are a usage error (exit 2), one line naming --since, no traceback, no digits echoed."""
    for n in (307, 5000):
        for unit in "dhm":
            bad = "9" * n + unit
            try: st.parse_since(bad); assert False, f"{n} digits accepted"
            except ValueError as e: assert "--since" in str(e) and "9999" not in str(e), e
            err = io.StringIO()
            with host(), contextlib.redirect_stderr(err):
                rc, out = run_usage_error(["report", "--since", bad])
            msg = err.getvalue().rstrip("\n").rsplit("\n", 1)[-1]   # #1005: the error is the last line, after the usage block
            assert rc == 2 and out == "" and "--since" in msg and len(msg) < 200 and "Traceback" not in msg, (n, rc, out, msg)
    assert st.parse_since("0" * 5000 + "7d", now=1000000) == 1000000 - 7 * 86400
    assert st.parse_since("719162d", now=0) == -719162 * 86400   # #974: the last count that still lands on a date


def test_report_since_one_rule_for_every_count_that_is_not_a_date():
    """#974: a 20-digit count, a count just past year 1, and one over 4300 digits are all the same usage error (exit 2), for d and h."""
    assert st.parse_since("719162d", now=0) == -62135596800 and st.parse_since("17259888h", now=0) == -62135596800
    for bad in ("719163d", "17259889h"):   # one unit past year 1 at now=0
        try: st.parse_since(bad, now=0); assert False, f"{bad!r} accepted"
        except ValueError as e: assert "too large to turn into a date" in str(e), e
    span = int(time.time() - st.EARLIEST_DATE_EPOCH)   # the same edge against the clock the CLI reads
    assert st.parse_since(f"{span // 86400 - 1}d") < 0 and st.parse_since(f"{span // 3600 - 1}h") < 0
    for bad in ("9" * 20 + "d", "9" * 20 + "h", f"{span // 86400 + 1}d", f"{span // 3600 + 1}h", "1000000000d", "9" * 4400 + "d", "9" * 4400 + "h"):
        try: st.parse_since(bad); assert False, f"{bad[:30]!r} accepted"
        except ValueError as e: assert "too large to turn into a date" in str(e) and "9999" not in str(e), e
        err = io.StringIO()
        with host(), contextlib.redirect_stderr(err):
            rc, out = run_usage_error(["report", "--since", bad])
        msg = err.getvalue().rstrip("\n").rsplit("\n", 1)[-1]   # #1005: the error is the last line, after the usage block
        assert rc == 2 and out == "" and "too large to turn into a date" in msg and "Traceback" not in msg, (bad[:30], rc, out, msg)


def test_backfill_attributes_transcripts_and_is_idempotent():
    with host() as d:
        fleets = os.path.join(d, "fleets"); os.makedirs(fleets)
        proj = os.path.join(d, "projstate")
        os.makedirs(proj)
        with open(os.path.join(proj, "config"), "w") as fh:
            fh.write(': "${HARNESS_OWNER:=acme}"\n: "${HARNESS_REPO:=widget}"\n: "${HARNESS_UNIT:=main}"\n')
        json.dump({"prefix": "hz", "project": "/tmp/proj/.harness", "slugs": ["acme/widget", "acme/other"]},
                  open(os.path.join(fleets, "a.json"), "w"))
        os.environ["HARNESS_FLEETS_DIR"] = fleets
        # the fleet's project is /tmp/proj; point its config lookup at our temp copy
        real = st._unit_repo
        st._unit_repo = lambda _p, unit, slugs: real(proj, unit, slugs)
        try:
            rc, out = run(["backfill"])
            assert rc == 0 and "backfilled 1 session" in out, out
            (e,) = events(d)
            assert e["event"] == "session_end" and e["backfill"] is True and e["session"] == FIXTURE_SID, e
            assert e["usage"] == WANT_USAGE and e["wall_s"] == 630, e
            assert e["kind"] == "impl" and e["issue"] == 7 and e["unit"] == "main" and e["repo"] == "acme/widget", e
            assert e["prefix"] == "hz" and e["project"] == "/tmp/proj", e
            assert run(["backfill"])[1].startswith("backfilled 0"), "backfill is not idempotent"
        finally:
            st._unit_repo = real

def test_explicit_events_backfill_stays_in_its_fleets_and_ignores_the_default_rtdd_log():
    """#1007: --events X --backfill adds only the sessions of the fleet(s) X describes, never touches the
    host's default rtdd log, and the report on X reads no rtdd block unless --rtdd-events names one."""
    with host() as d:
        fleets = os.path.join(d, "fleets"); os.makedirs(fleets)
        json.dump({"prefix": "hz", "project": "/tmp/proj/.harness", "slugs": ["acme/widget"]},
                  open(os.path.join(fleets, "a.json"), "w"))
        os.environ["HARNESS_FLEETS_DIR"] = fleets
        default_rtdd = os.path.join(d, "rtdd-events.jsonl")
        _write(default_rtdd, [_which("elsewhere", ctx={"HARNESS_PREFIX": "hz"})])
        before = open(default_rtdd).read()
        other = os.path.join(d, "other.jsonl")      # describes fleet zz: the fixture transcript is fleet hz's
        _write(other, [_ev("launch", session="z1", prefix="zz", issue=1, kind="impl", ts="2026-10-01T01:00:00Z")])
        rc, out = run(["backfill", "--events", other])
        assert rc == 0 and out.strip() == "backfilled 0 session(s), 0 rtdd call(s)", out
        assert len(open(other).readlines()) == 1, "a foreign fleet's session was written into the explicit log"
        assert not os.path.exists(os.path.join(d, "events.jsonl")), "the default events log was written"
        assert open(default_rtdd).read() == before, "the default rtdd log was written"
        mine = os.path.join(d, "mine.jsonl")        # describes fleet hz: its session is added
        _write(mine, [_ev("launch", session="h1", prefix="hz", issue=1, kind="impl", ts="2026-10-01T01:00:00Z")])
        rc, out = run(["backfill", "--events", mine])
        assert rc == 0 and out.startswith("backfilled 1 session(s), 0 rtdd call(s)"), out
        assert [json.loads(l).get("session") for l in open(mine)][-1] == FIXTURE_SID
        assert open(default_rtdd).read() == before
        # the report: the default rtdd log has no part in a report on an explicit --events file
        _write(mine, PRD_EVENTS)
        rc, out = run(["report", "--events", mine, "--since", "2020-01-01", "--json"])
        assert rc == 0, out
        assert all(f["rtdd"] == {} for f in json.loads(out).values()), out
        rc, out = run(["report", "--since", "2020-01-01", "--json"])      # the default events log still reads it
        assert rc == 0
        _write(os.path.join(d, "events.jsonl"), [_ev("launch", session="elsewhere", prefix="hz", ts="2026-10-01T01:00:00Z")])
        rc, out = run(["report", "--since", "2020-01-01", "--json"])
        assert json.loads(out)["hz"]["rtdd"].get("which") == 1, out
        # an explicit --rtdd-events still opts in
        rc, out = run(["report", "--events", os.path.join(d, "events.jsonl"), "--rtdd-events", default_rtdd,
                       "--since", "2020-01-01", "--json"])
        assert json.loads(out)["hz"]["rtdd"].get("which") == 1, out

def test_classify_dir():
    fl = [{"prefix": "hz", "project": "/home/u/proj/.harness", "slugs": ["Org/my-repo"]}]
    lead = "-home-u-proj--harness-worktrees-"
    assert st.classify_dir(lead + "orch-Org-my-repo-p24", fl) == \
        {"prefix": "hz", "project": "/home/u/proj", "kind": "orch", "prd": 24, "repo": "Org/my-repo"}
    assert st.classify_dir(lead + "bug-Org-my-repo-i3", fl)["kind"] == "bug-fix"
    assert st.classify_dir(lead + "triage-Org-my-repo-i3", fl)["kind"] == "bug-triage"
    r = st.classify_dir(lead + "core-i9", fl)
    assert r["kind"] == "impl" and r["issue"] == 9 and r["repo"] == "Org/my-repo", r   # the fleet's only slug
    assert st.classify_dir(lead + "weird", fl) == {"prefix": "hz", "project": "/home/u/proj"}
    assert st.classify_dir("-x--harness-worktrees-orch-a-b-p2", []) == {"kind": "orch", "prd": 2}
    assert st.classify_dir("-x--harness-worktrees-u-i4", []) == {"kind": "impl", "unit": "u", "issue": 4}
    assert st.classify_dir("-home-u-elsewhere", fl) is None

def test_parent_prd_cli():
    for body, want in (("x\n## Parent\n#5\n", "5"), ("Part of #8", "8"), ("## Parent\nother/repo#3\n", ""), ("", "")):
        real = sys.stdin; sys.stdin = io.StringIO(body)
        try:
            rc, out = run(["parent-prd", "acme/widget"])
        finally:
            sys.stdin = real
        assert rc == 0 and out.strip() == want, (body, out)

def test_events_log_raw_control_char_in_a_field_is_counted():
    """#673: a raw form feed / tab / VT inside a field value made strict json.loads drop the line with no word."""
    with host() as d:
        p = os.path.join(d, "events.jsonl")
        with open(p, "wb") as fh:
            for ch in ("\x0c", "\t", "\x0b"):
                line = json.dumps(_ev("note", session="s" + str(ord(ch)), msg="a#b")).replace("a#b", "a" + ch + "b")
                assert ch in line
                fh.write(line.encode() + b"\n")
        bad = [0]
        evs = st.load_events(p, bad)
        assert [e["msg"] for e in evs] == ["a\x0cb", "a\tb", "a\x0bb"], evs
        assert bad == [0], bad

def test_edge_paths_degrade_quietly():
    d = tempfile.mkdtemp()
    try:
        assert st.parse_ts("") is None and st.parse_ts("nope") is None
        assert st.ralph_iter(os.path.join(d, "missing")) is None
        assert st.find_transcript("no-such-session", [FIXTURE_CFG]) is None
        acc, span = {}, [None, None]
        st._file_usage(os.path.join(d, "missing.jsonl"), acc, span)
        assert acc == {} and span == [None, None]
        assert st.read_ctx(os.path.join(d, "missing")) == {}
        st.write_ctx(os.path.join(d, "no", "such", "dir", "ctx"), {"a": 1})   # swallowed
        ev = os.path.join(d, "ev.jsonl")
        with open(ev, "w") as fh:
            fh.write('{"event":"a"}\ntorn\n[1]\n{"event":"b"}\n')
        assert [e["event"] for e in st.load_events(ev)] == ["a", "b"]
        both = {"claude-opus-5-5": {"input": 1, "output": 2, "cache_create": 3, "cache_read": 4},
                "claude-sonnet-5-5": {"input": 1, "output": 1, "cache_create": 1, "cache_read": 1}}
        assert list(st.add_usage({}, both, "sonnet")) == ["claude-sonnet-5-5"]
        s = st.sessions([_ev("launch", session="n"), _ev("nudge", session="n"), _ev("nudge", session="n")])
        assert s[0]["nudges"] == 2, s
        s = st.sessions([_ev("launch", session="t"), _ev("turn_interrupted", session="t", turn_s=18003)])
        assert s[0]["turn_interrupts"] == 1, s   # #207
        out = st.render_text("issue", st.issue_timeline(
            [_ev("turn_interrupted", issue=9, turn_s=18003, queued_nudges=3)], 9))
        assert "turn_interrupted  turn_s=18003 queued_nudges=3" in out, out
        fl = os.path.join(d, "fleets"); os.makedirs(fl)
        open(os.path.join(fl, "bad.json"), "w").write("{not json")
        json.dump({"prefix": "hz", "project": "/tmp/proj/.harness", "slugs": ["acme/widget"]},
                  open(os.path.join(fl, "ok.json"), "w"))
        os.environ["HARNESS_FLEETS_DIR"] = fl
        try:
            assert [f["prefix"] for f in st._fleets()] == ["hz"]
        finally:
            os.environ.pop("HARNESS_FLEETS_DIR")
        # backfill skips a non-Harness project dir and a transcript with no usage
        cfg = os.path.join(d, "cfg", "projects")
        os.makedirs(os.path.join(cfg, "-home-u-random"))
        open(os.path.join(cfg, "-home-u-random", "x.jsonl"), "w").write("{}\n")
        os.makedirs(os.path.join(cfg, "-x--harness-worktrees-u-i1"))
        open(os.path.join(cfg, "-x--harness-worktrees-u-i1", "y.jsonl"), "w").write('{"type":"user"}\n')
        real = os.environ.get("HARNESS_CLAUDE_CONFIG_DIRS")
        os.environ["HARNESS_CLAUDE_CONFIG_DIRS"] = os.path.join(d, "cfg")
        try:
            assert st.backfill(ev) == 0
        finally:
            if real is None: os.environ.pop("HARNESS_CLAUDE_CONFIG_DIRS")
            else: os.environ["HARNESS_CLAUDE_CONFIG_DIRS"] = real
    finally:
        shutil.rmtree(d)

# --- #186: rtdd events (VocanicZ/rtdd#503 v1 lines) -----------------------------
def _rt(cmd="which", session=None, ts="2026-10-01T02:00:00Z", ctx=None, **kw):
    c = dict(ctx or {})
    if session:
        c["HARNESS_SESSION"] = session
    return dict({"v": 1, "ts": ts, "cmd": cmd, "argv": [cmd], "exit": 0, "duration_ms": 400, "ctx": c}, **kw)

def _which(session, **kw):
    kw.setdefault("changed_nodes", 6); kw.setdefault("round1", 31); kw.setdefault("round2", 12)
    kw.setdefault("graph", {"source": "scanner", "built_at": "abc", "stale_files": 0, "nodes": 10, "edges": 20})
    return _rt("which", session, **kw)

def _write(path, lines):
    with open(path, "w") as fh:
        for l in lines:
            fh.write(json.dumps(l) + "\n")

def test_rtdd_event_joins_to_its_issue_and_session_in_issue_json():
    with host() as d:
        _write(os.path.join(d, "events.jsonl"), PRD_EVENTS)
        _write(os.path.join(d, "rtdd-events.jsonl"), [
            # the session's own launch record wins over a ctx that names another issue
            _which("s1", ctx={"HARNESS_ISSUE": "99", "HARNESS_REPO": "acme/widget"},
                   graph={"source": "graphify", "stale_files": 3}),
            _rt("init", "s2", duration_ms=1000),
            _which("s3", changed_nodes=100),                        # issue 12: not ours
            # a session the events log no longer has: attributed by its own ctx
            _which("gone", ctx={"HARNESS_ISSUE": "11", "HARNESS_REPO": "acme/widget", "HARNESS_PRD": "5"},
                   round1=0, round2=0),
            _which("s6", changed_nodes=1000),                       # issue 11, but other/repo
        ])
        rc, out = run(["report", "--issue", "11", "-R", "acme/widget", "--json"])
        assert rc == 0, out
        data = json.loads(out)
        r = data["rtdd"]
        assert r["calls"] == {"which": 2, "init": 1} and r["which"] == 2, r
        assert (r["changed_nodes"], r["round1"], r["round2"]) == (12, 31, 12), r
        assert r["stale_graph"] == 1 and r["graph_sources"] == {"graphify": 1, "scanner": 1}, r
        assert (r["selective"], r["full_suite"], r["wall_ms"]) == (1, 1, 1800), r
        by = {s["session"]: s["rtdd"] for s in data["sessions"]}
        assert by["s1"]["which"] == 1 and by["s1"]["changed_nodes"] == 6 and by["s1"]["stale_graph"] == 1, by
        assert by["s2"]["calls"] == {"init": 1} and by["s2"]["which"] == 0, by
        rc, out = run(["report", "--issue", "11", "-R", "acme/widget"])
        assert "rtdd  which 2  changed nodes 12  round1 31  round2 12  stale graph 1  selective 1/2  init 1  1.8s" in out, out
        rc, out = run(["report", "--prd", "5", "-R", "acme/widget", "--json"])
        p = json.loads(out)
        assert p["total"]["rtdd"]["calls"] == {"which": 3, "init": 1}, p["total"]   # #11 (2 + init) + #12 (1)
        i11 = next(c for c in p["children"] if c["issue"] == 11)
        assert i11["rtdd"]["which"] == 2 and next(c for c in p["children"] if c["issue"] == 12)["rtdd"]["which"] == 1, p
        assert next(c for c in p["children"] if c["issue"] is None)["rtdd"] == {}, p
        assert json.loads(run(["report", "--prd", "5", "-R", "acme/widget", "--model", "sonnet", "--json"])[1]) \
            ["total"]["rtdd"]["calls"] == {"which": 1, "init": 1}, "--model keeps only the kept sessions' rtdd calls"
        rc, out = run(["report", "--prd", "5", "-R", "acme/widget"])
        assert "#11: sessions 2" in out and "rtdd which 2" in out and "rtdd -" in out, out

def test_no_rtdd_events_still_render_with_empty_rtdd_columns():
    with host() as d:
        _write(os.path.join(d, "events.jsonl"), PRD_EVENTS)
        data = json.loads(run(["report", "--issue", "11", "-R", "acme/widget", "--json"])[1])
        assert data["rtdd"] == {} and all(s["rtdd"] == {} for s in data["sessions"]) and len(data["sessions"]) == 2, data
        rc, out = run(["report", "--issue", "11", "-R", "acme/widget"])
        assert rc == 0 and "issue #11: 2 session(s)" in out and "rtdd  -" in out, out
        p = json.loads(run(["report", "--prd", "5", "-R", "acme/widget", "--json"])[1])
        assert p["total"]["sessions"] == 4 and p["total"]["rtdd"] == {} and all(c["rtdd"] == {} for c in p["children"])
        f = json.loads(run(["report", "--since", "2026-01-01", "--json"])[1])
        assert f["hz"]["sessions"] == 6 and f["hz"]["rtdd"] == {}, f
        rc, out = run(["report", "--since", "2026-01-01"])
        assert "fleet hz: sessions 6" in out and "rtdd    -" in out, out

def test_text_output_escapes_line_separators_and_controls_in_names():   # #756
    """A fleet prefix, repo or session name with U+2028 / U+2029 / U+0085 / form feed / a C0 control is printed as
    \\uXXXX, so one record stays on one line; --json (json.dumps) already did."""
    bad = "bn4e\u202853c\u2029\x85\x0c\x01\x7f"
    want = "bn4e\\u202853c\\u2029\\u0085\\u000c\\u0001\\u007f"
    f = st.fleet_summary([_ev("session_start", prefix=bad), _ev("claim", prefix=bad, repo="o/r\u2028x", worker="w")])
    text = st.render_text("fleet", f)
    assert text.startswith("fleet " + want + ":"), text
    assert "o/r\\u2028x" in text, text
    assert not any(c in text for c in "\u2028\u2029\x85\x0c\x01\x7f"), repr(text)
    mm = {"event": "model_mismatch", "repo": "o/r\u2028x", "issue": 1, "session": "s\x0c1", "intended": "a", "actual": "b"}
    line = st._mismatch_line(mm)
    assert "o/r\\u2028x" in line and "s\\u000c1" in line and "\u2028" not in line and "\x0c" not in line, repr(line)
    assert st.vis("plain ⚠ é — name") == "plain ⚠ é — name"


def test_fleet_rtdd_selective_share_and_rtdd_missing():
    rtdd = st.join_rtdd([
        _which("s1"), _which("s2"),
        _which("s3", round1=0, round2=0),                  # empty selection → the full-suite bar
        _which("s4", exit=2),                              # rtdd refused / failed
        _which("s5", tier="T2"),                           # rtdd chose the whole suite itself
        _which("s1", backfill=True, round1=None, round2=None),   # a transcript count: unclassified
        _rt("doctor", "s1"),
        _which("z1", ctx={"HARNESS_PREFIX": "bw"}, selection_fidelity="none"),
    ], PRD_EVENTS)
    evs = PRD_EVENTS + [_ev("rtdd_missing"), _ev("rtdd_missing")]
    f = st.fleet_summary(evs, rtdd=rtdd)
    r = f["hz"]["rtdd"]
    assert (r["selective"], r["full_suite"], r["selective_share"], r["missing"]) == (2, 3, 0.4, 2), r
    assert r["which"] == 6 and r["backfilled"] == 1 and r["calls"] == {"which": 6, "doctor": 1}, r
    assert f["bw"]["rtdd"]["full_suite"] == 1 and f["bw"]["rtdd"]["selective_share"] == 0.0 and f["bw"]["sessions"] == 0, f
    text = st.render_text("fleet", f)
    assert "40% selective" in text and "rtdd missing at 2 start(s)" in text and "backfilled 1" in text, text
    only_missing = st.fleet_summary([_ev("rtdd_missing")])
    assert only_missing["hz"]["rtdd"] == {"missing": 1}, only_missing
    assert st.render_text("fleet", only_missing).endswith("rtdd    rtdd missing at 1 start(s)")

def test_goal_env_matches_the_launch_parse():
    assert st.goal_env("ISSUE:7", "5") == ["KIND=impl", "ISSUE=7", "PRD=5"]
    assert st.goal_env("BUG:3:fix") == ["KIND=bug-fix", "ISSUE=3"]
    assert st.goal_env("REVIEW:9", "") == ["KIND=review", "PRD=9"]
    assert st.goal_env("", "") == []
    rc, out = run(["goal-env", "ISSUE:12"])
    assert rc == 0 and out == "KIND=impl\nISSUE=12\n", repr(out)

def test_backfill_rtdd_counts_bash_calls_once_and_is_idempotent():
    with host() as d:
        cfg = os.path.join(d, "cfg")
        pdir = os.path.join(cfg, "projects", "-x--harness-worktrees-main-i8")
        os.makedirs(os.path.join(pdir, "sid-8", "subagents"))
        def bash(i, cmd, name="Bash", ts="2026-09-01T00:00:00Z"):
            return {"type": "assistant", "timestamp": ts, "message": {"id": f"m{i}", "content": [
                {"type": "tool_use", "id": f"t{i}", "name": name, "input": {"command": cmd}}]}}
        _write(os.path.join(pdir, "sid-8.jsonl"), [
            bash(1, "rtdd which --base origin/main"),
            bash(1, "rtdd which --base origin/main"),         # the same block, streamed again
            bash(2, "cd x && rtdd run --base origin/main; rtdd seed"),
            bash(3, "echo rtdd which", name="Read"),          # not a Bash call
            bash(4, "grep -n rtdd README.md"),                # mentions rtdd, runs none of its commands
            {"type": "user", "message": {"content": "rtdd which"}},
        ])
        open(os.path.join(pdir, "sid-8.jsonl"), "a").write("torn\n")
        _write(os.path.join(pdir, "sid-8", "subagents", "agent-a.jsonl"), [bash(9, "rtdd init")])
        _write(os.path.join(pdir, "sid-live.jsonl"), [bash(1, "rtdd which")])   # already has live events
        rp = os.path.join(d, "rtdd-events.jsonl")
        _write(rp, [_which("sid-live")])
        os.environ["HARNESS_CLAUDE_CONFIG_DIRS"] = cfg
        assert st.backfill_rtdd() == 4
        lines = [json.loads(l) for l in open(rp)]
        got = [(l["cmd"], l["ctx"]["HARNESS_SESSION"]) for l in lines[1:]]
        assert sorted(got) == sorted([("which", "sid-8"), ("run", "sid-8"), ("seed", "sid-8"), ("init", "sid-8")]), got
        assert all(l["backfill"] is True and l["v"] == 1 for l in lines[1:])
        assert lines[1]["ctx"] == {"HARNESS_KIND": "impl", "HARNESS_ISSUE": "8", "HARNESS_SESSION": "sid-8"}, lines[1]
        assert st.backfill_rtdd() == 0, "rtdd backfill is not idempotent"
        rc, out = run(["backfill"])
        assert rc == 0 and out.strip() == "backfilled 0 session(s), 0 rtdd call(s)", out
        r = st.rtdd_summary(st.join_rtdd(st.load_events(rp), []))
        assert r["calls"] == {"which": 2, "run": 1, "seed": 1, "init": 1} and r["backfilled"] == 4, r
        assert r["selective"] == 1 and r["full_suite"] == 0, "a backfilled which is never classified"
        assert st.rtdd_calls(os.path.join(pdir, "missing.jsonl")) == []


def test_emit_swallows_unexpected_errors_and_runs_as_a_script():
    real = st.build_event
    st.build_event = lambda *a, **k: 1 / 0
    try:
        assert st.main(["emit", "claim"]) == 1
    finally:
        st.build_event = real
    import runpy
    saved = sys.argv
    sys.argv = [st.__file__, "emit"]
    try:
        runpy.run_path(st.__file__, run_name="__main__")
        assert False, "no SystemExit"
    except SystemExit as e:
        assert e.code == 2
    finally:
        sys.argv = saved


def test_headless_lane_events_fold_result_model_usage_when_no_transcript():
    """#352: a headless lane's claude may keep no transcript; its events.jsonl is found by the session id
    its state.json names, and folded from each turn's stream-json `result` usage (the turn's own: #426,
    tool-use.jsonl's modelUsage is the session's running total — its model_usage_since_last_result is
    the turn's), the assistant events' partial usage ignored."""
    fix = os.path.join(HERE, "fixtures", "cli", "claude", "stream-json")
    with host() as d:
        os.environ["HARNESS_CLAUDE_CONFIG_DIRS"] = os.path.join(d, "none")
        lane = os.path.join(d, "lanes", "hz-main-i9"); os.makedirs(lane)
        sid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        with open(os.path.join(lane, "state.json"), "w") as fh:
            json.dump({"session_id": sid, "state": "ended"}, fh)
        with open(os.path.join(lane, "events.jsonl"), "w") as out:
            for f in ("tool-use.jsonl", "normal.jsonl"):
                out.write(open(os.path.join(fix, f)).read())
        assert st.lane_events(sid) == os.path.join(lane, "events.jsonl")
        assert st.lane_events("no-such-session") is None
        assert st.find_transcript(sid) is None, "a lane's events are no transcript (forecast reads its path)"
        usage, _, _ = st.session_usage(st.lane_events(sid))
        assert usage == {"claude-haiku-5-5": {"input": 6, "output": 177, "cache_create": 43982, "cache_read": 63243}}, usage
        rec = st.build_event("session_end", {}, {"session": sid, "launched": 1}, {}, now=100)
        assert rec["usage"] == usage, rec
        # A turn cut off before its result (an interrupt, a kill) still counts what its messages carried;
        # a streamed message repeats its usage per block and is counted once.
        msg = {"type": "assistant", "message": {"id": "m1", "model": "claude-opus-5-5",
               "usage": {"input_tokens": 3, "output_tokens": 40, "cache_read_input_tokens": 7}}}
        with open(os.path.join(lane, "events.jsonl"), "a") as out:
            for ev in ({"type": "harness", "subtype": "turn_start", "turn": 3}, msg, msg,
                       {"type": "harness", "subtype": "turn_end", "turn": 3, "state": "idle"}):
                out.write(json.dumps(ev) + "\n")
        usage, _, _ = st.session_usage(st.lane_events(sid))
        assert usage["claude-opus-5-5"] == {"input": 3, "output": 40, "cache_create": 0, "cache_read": 7}, usage
        assert usage["claude-haiku-5-5"]["output"] == 177, usage   # the turns with a result: their totals only
        # #485: a lane of another CLI whose id is its session (openclaw) is no claude lane: its events hold no
        # stream-json result, and reading them as claude's would report empty usage over the adapter's own.
        with open(os.path.join(lane, "state.json"), "w") as fh:
            json.dump({"session_id": sid, "state": "ended", "adapter": "openclaw"}, fh)
        assert st.lane_events(sid) is None
        rec = st.build_event("session_end", {}, {"session": sid, "launched": 1},
                             {"usage_tsv": "claude-cli/claude-haiku-5-5\t4\t10\t41826\t41933\n"}, now=100)
        assert rec["usage"] == {"claude-cli/claude-haiku-5-5": {"input": 4, "output": 10, "cache_create": 41933,
                                                                  "cache_read": 41826}}, rec
        with open(os.path.join(lane, "state.json"), "w") as fh:
            json.dump({"session_id": sid, "state": "ended", "adapter": "claude"}, fh)
        assert st.lane_events(sid) == os.path.join(lane, "events.jsonl")
        os.environ["HARNESS_HEADLESS_DIR"] = os.path.join(d, "elsewhere")
        try:
            assert st.lane_events(sid) is None   # the lanes root is HARNESS_HEADLESS_DIR when set
        finally:
            os.environ.pop("HARNESS_HEADLESS_DIR")


# --- #426: no double count across --resume'd turns and resumed runs ----------------------------------
STREAM_FIX = os.path.join(HERE, "fixtures", "cli", "claude", "stream-json")
# normal.jsonl then tool-use.jsonl: two real turns of ONE claude session, the second `--resume`d. Its
# result's modelUsage is the session's running total (2+4 input, 5+172 output, 22305+21677 cache
# writes, 11382+51861 cache reads), so the two turns' real total is tool-use's modelUsage.
RESUMED_TOTAL = {"claude-haiku-5-5": {"input": 6, "output": 177, "cache_create": 43982, "cache_read": 63243}}

def _stream(path, strip_since=False):
    """normal.jsonl and tool-use.jsonl as one headless lane's events.jsonl, each turn behind the runner's
    turn_start marker; strip_since drops model_usage_since_last_result (a claude that prints none)."""
    with open(path, "w") as out:
        for n, f in enumerate(("normal.jsonl", "tool-use.jsonl"), 1):
            out.write(json.dumps({"type": "harness", "subtype": "turn_start", "turn": n}) + "\n")
            for l in open(os.path.join(STREAM_FIX, f)):
                r = json.loads(l)
                if strip_since:
                    r.pop("model_usage_since_last_result", None)
                out.write(json.dumps(r) + "\n")

def test_file_usage_over_resumed_turns_with_cumulative_model_usage_is_the_real_total():
    d = tempfile.mkdtemp()
    try:
        last = [json.loads(l) for l in open(os.path.join(STREAM_FIX, "tool-use.jsonl"))
                if json.loads(l).get("type") == "result"][-1]
        mu = last["modelUsage"]["claude-haiku-5-5"]
        assert (mu["inputTokens"], mu["outputTokens"]) == (6, 177), "the fixture's modelUsage is cumulative"
        for strip in (False, True):
            ev = os.path.join(d, f"events-{strip}.jsonl"); _stream(ev, strip)
            acc, span = {}, [None, None]
            st._file_usage(ev, acc, span)
            assert acc == RESUMED_TOTAL, (strip, acc)
        # A stream whose modelUsage is per turn (it falls below the previous result's) is summed as is.
        ev = os.path.join(d, "per-turn.jsonl")
        with open(ev, "w") as out:
            for o in (5, 3):
                out.write(json.dumps({"type": "result", "modelUsage": {"m": {"inputTokens": 1, "outputTokens": o}}}) + "\n")
        acc = {}; st._file_usage(ev, acc, [None, None])
        assert acc == {"m": {"input": 2, "output": 8, "cache_create": 0, "cache_read": 0}}, acc
    finally:
        shutil.rmtree(d, ignore_errors=True)

def _assistant(mid, out, ts):
    return {"type": "assistant", "timestamp": ts, "message": {"id": mid, "model": "claude-opus-5-5",
            "usage": {"input_tokens": 1, "output_tokens": out, "cache_read_input_tokens": 10 * out}}}

def test_checkpointed_and_resumed_lane_session_ends_sum_to_the_transcript_total():
    """A headless lane checkpointed, then relaunched on the same claude session: `claude -p --resume`
    appends to the same transcript, so the resumed run's session_end reports only what it added, and
    the two session_ends (and `harness stats`) sum to the transcript's total, never more."""
    sid = "99999999-8888-7777-6666-555555555555"
    with host() as d:
        cfg = os.path.join(d, "claude"); proj = os.path.join(cfg, "projects", "-wt"); os.makedirs(proj)
        os.environ["HARNESS_CLAUDE_CONFIG_DIRS"] = cfg
        tr = os.path.join(proj, f"{sid}.jsonl")
        ctx = os.path.join(d, "hz-main-i9.stats")
        launch = ["emit", "launch", "--write-ctx", ctx, "-c", "prefix=hz", "-c", "repo=acme/widget",
                  f"session={sid}", "goal=ISSUE:9", "model=opus"]
        def run_turns(*msgs):
            with open(tr, "a") as fh:
                for m in msgs:
                    fh.write(json.dumps(m) + "\n")
        assert st.main(launch) == 0                                   # the first run
        run_turns(_assistant("a1", 100, "2026-10-01T00:00:00Z"), _assistant("a2", 50, "2026-10-01T00:01:00Z"))
        assert st.main(["emit", "session_end", "--ctx", ctx]) == 0    # checkpointed: the lane ends
        assert st.main(launch) == 0                                   # relaunched, resuming the session
        run_turns(_assistant("b1", 30, "2026-10-01T01:00:00Z"))
        assert st.main(["emit", "session_end", "--ctx", ctx]) == 0
        ends = [e for e in events(d) if e["event"] == "session_end"]
        assert len(ends) == 2, ends
        assert ends[0]["usage"] == {"claude-opus-5-5": {"input": 2, "output": 150, "cache_create": 0, "cache_read": 1500}}, ends[0]
        assert "resumed" not in ends[0], ends[0]
        assert ends[1]["usage"] == {"claude-opus-5-5": {"input": 1, "output": 30, "cache_create": 0, "cache_read": 300}}, ends[1]
        assert ends[1]["resumed"] is True, ends[1]
        whole, _, _ = st.session_usage(tr)
        assert st.add_usage(st.add_usage({}, ends[0]["usage"]), ends[1]["usage"]) == whole, whole
        (s,) = st.sessions(st.load_events())
        assert s["usage"] == whole, s
        rc, out = run(["report", "--issue", "9", "--json"])
        assert rc == 0 and json.loads(out)["sessions"][0]["usage"]["claude-opus-5-5"]["output"] == 180, out
        # A third run that added nothing reports nothing new.
        assert st.main(launch) == 0 and st.main(["emit", "session_end", "--ctx", ctx]) == 0
        assert events(d)[-1]["usage"] == {} and events(d)[-1]["resumed"] is True, events(d)[-1]
        assert st.sessions(st.load_events())[0]["usage"] == whole

def test_session_end_without_resumed_replaces_and_a_tmux_lane_is_unchanged():
    """A session_end logged before #426 (no `resumed`) held the transcript's whole total: it replaces
    what came before, and a later resumed run subtracts it. One session_end per session (every tmux
    lane: it never resumes a session id) reads as before."""
    u = lambda o: {"m": {"input": 0, "output": o, "cache_create": 0, "cache_read": 0}}
    legacy = [_ev("session_end", session="s1", usage=u(10)), _ev("session_end", session="s1", usage=u(25))]
    (s,) = st.sessions(legacy)
    assert s["usage"] == u(25), s
    (s,) = st.sessions(legacy + [_ev("session_end", session="s1", usage=u(5), resumed=True, wall_s=7)])
    assert s["usage"] == u(30), s
    with host() as d:
        p = os.path.join(d, "events.jsonl")
        for e in legacy:
            st.append_event(e, p)
        assert st.logged_session_usage("s1", p) == u(25)
        assert st.logged_session_usage("s2", p) is None
        assert st.usage_minus(u(40), u(25)) == u(15) and st.usage_minus(u(20), u(25)) == {}
    with host() as d:   # a fresh session (tmux, or a headless lane's first run): its whole transcript
        _launch_end(d, model="opus")
        end = [e for e in events(d) if e["event"] == "session_end"][0]
        assert end["usage"] == WANT_USAGE and "resumed" not in end, end


# --- #376: verify what ran -----------------------------------------------------------------------
def _launch_end(d, model=None, issue=7):
    """launch (model=<model>, or none) → session_end on the recorded fixture: claude-opus-5-5 dominant
    by output (150), plus a small sub-agent side call on claude-sonnet-5-5 (10)."""
    ctx = os.path.join(d, f"hz-main-i{issue}.stats")
    argv = ["emit", "launch", "--write-ctx", ctx, "-c", "prefix=hz", "-c", "repo=acme/widget",
            f"session={FIXTURE_SID}", f"goal=ISSUE:{issue}", "prd=5"] + ([f"model={model}"] if model else [])
    assert st.main(argv) == 0
    assert st.main(["emit", "session_end", "--ctx", ctx]) == 0
    return events(d)

def test_model_family_alias_vs_full_id():
    for a, b in (("sonnet", "claude-sonnet-5-5"), ("opus", "claude-opus-5-5"), ("opus[1m]", "claude-opus-5-5"),
                 ("claude-opus-5-5", "anthropic/claude-opus-5-5-20261001"), ("haiku", "claude-haiku-5-5"),
                 ("fable", "claude-fable-5-1"), ("claude-3-5-sonnet-20241022", "sonnet"),
                 ("gpt-5.6-luna", "openai/gpt-5.6-luna"), ("gpt-5.6", "gpt-5.6-codex")):
        assert st.same_family(a, b) and st.same_family(b, a), (a, b)
    for a, b in (("sonnet", "claude-opus-5-5"), ("opus", "claude-sonnet-5-5"), ("haiku", "claude-opus-5-5"),
                 ("gpt-5.6", "gpt-5.60"), ("gpt-5.6", "claude-sonnet-5-5"), ("sonnet", "o3")):
        assert not st.same_family(a, b), (a, b)
    assert st.model_family("claude-sonnet-5-5") == "sonnet" and st.model_family("") == ""

def test_dominant_model_is_by_output_tokens():
    u = {"claude-opus-5-5": {"input": 900000, "output": 5}, "claude-sonnet-5-5": {"input": 1, "output": 400},
         "claude-haiku-5-5": {"input": 3, "output": 20}}
    assert st.dominant_model(u) == "claude-sonnet-5-5", "input/cache must not decide — only output"
    assert st.dominant_model({}) is None and st.dominant_model(None) is None
    assert st.dominant_model({"m": {"output": 0}}) is None

def test_dominant_model_not_intended_emits_one_model_mismatch_event():
    with host() as d:
        evs = _launch_end(d, model="sonnet")
        assert [e["event"] for e in evs] == ["launch", "session_end", "model_mismatch"], evs
        mm = evs[2]
        assert (mm["intended"], mm["actual"], mm["session"], mm["issue"]) == \
            ("sonnet", "claude-opus-5-5", FIXTURE_SID, 7), mm
        assert mm["prd"] == 5 and mm["repo"] == "acme/widget" and mm["prefix"] == "hz" and "usage" not in mm, mm
        # flagged in `harness stats`: the fleet summary, the PRD rollup's session and the issue timeline
        rc, out = run(["report", "--since", "2026-01-01"])
        assert rc == 0 and f"MODEL MISMATCH acme/widget #7 session {FIXTURE_SID}: intended sonnet ran claude-opus-5-5" in out, out
        rc, out = run(["report", "--since", "2026-01-01", "--json"])
        assert [(m["intended"], m["actual"], m["issue"]) for m in json.loads(out)["hz"]["model_mismatches"]] == \
            [("sonnet", "claude-opus-5-5", 7)], out
        rc, out = run(["report", "--prd", "5"])
        assert rc == 0 and "⚠ MODEL MISMATCH: ran claude-opus-5-5" in out, out
        rc, out = run(["report", "--prd", "5", "--json"])
        row = json.loads(out)["children"][0]["sessions"][0]
        assert row["model_mismatch"] == {"intended": "sonnet", "actual": "claude-opus-5-5"}, row
        rc, out = run(["report", "--issue", "7"])
        assert rc == 0 and "model_mismatch  ⚠ kind=impl intended=sonnet actual=claude-opus-5-5" in out, out
        # and in `harness status` (stats.py mismatches), scoped to its fleet
        rc, out = run(["mismatches", "--fleet", "hz"])
        assert rc == 0 and out.count("MODEL MISMATCH") == 1 and "intended sonnet ran claude-opus-5-5" in out, out
        assert run(["mismatches", "--fleet", "bw"]) == (0, "")

def test_matching_dominant_model_with_a_side_call_emits_nothing():
    for model in ("opus", "claude-opus-5-5", "opus[1m]", None):   # alias, full id, context suffix, CLI default
        with host() as d:
            evs = _launch_end(d, model=model)
            assert [e["event"] for e in evs] == ["launch", "session_end"], (model, evs)
            assert "claude-sonnet-5-5" in evs[1]["usage"], "the fixture's side call is in the usage"
            rc, out = run(["report", "--since", "2026-01-01"])
            assert "MISMATCH" not in out and run(["mismatches"]) == (0, ""), out
    assert st.model_mismatch({"model": "sonnet", "usage": {}}) is None, "no usage → no check"


def _msg(i, model, out, side=False):
    return {"type": "assistant", **({"isSidechain": True} if side else {}), "timestamp": "2026-10-01T00:01:00.000Z",
            "message": {"id": f"msg_{i}", "model": model, "content": [{"type": "text"}],
                        "usage": {"input_tokens": 1, "output_tokens": out}}}

def _orchestrator_cfg(d, main, sub):
    """A Claude config dir holding one session: a main transcript of <main> [(model, output)] and one
    sub-agent transcript of <sub> — the shape of a lane that mostly orchestrates (#461)."""
    sid = "99999999-8888-7777-6666-555555555555"
    tdir = os.path.join(d, "cfg", "projects", "-p")
    os.makedirs(os.path.join(tdir, sid, "subagents"))
    _write(os.path.join(tdir, sid + ".jsonl"), [_msg(i, m, o) for i, (m, o) in enumerate(main)])
    _write(os.path.join(tdir, sid, "subagents", "agent-x.jsonl"), [_msg(f"s{i}", m, o, True) for i, (m, o) in enumerate(sub)])
    return os.path.join(d, "cfg"), sid

def test_subagents_on_another_family_never_trip_model_mismatch():   # #461
    with host() as d:
        cfg, sid = _orchestrator_cfg(d, [("claude-sonnet-5-5", 100)], [("claude-opus-5-5", 5000)])
        os.environ["HARNESS_CLAUDE_CONFIG_DIRS"] = cfg
        ctx = os.path.join(d, "hz-main-i7.stats")
        assert st.main(["emit", "launch", "--write-ctx", ctx, "-c", "prefix=hz", "-c", "repo=acme/widget",
                        f"session={sid}", "goal=ISSUE:7", "prd=5", "model=sonnet"]) == 0
        assert st.main(["emit", "session_end", "--ctx", ctx]) == 0
        evs = events(d)
        assert [e["event"] for e in evs] == ["launch", "session_end"], evs
        end = evs[1]
        assert end["main_model"] == "claude-sonnet-5-5", end
        assert end["usage"]["claude-opus-5-5"]["output"] == 5000, "token and cost totals keep the sub-agents"
        assert st.dominant_model(end["usage"]) == "claude-opus-5-5"
        assert run(["mismatches"]) == (0, "")

def test_main_transcript_on_another_family_still_trips_model_mismatch_despite_subagents():   # #461
    with host() as d:
        cfg, sid = _orchestrator_cfg(d, [("claude-opus-5-5", 100)], [("claude-sonnet-5-5", 5000)])
        os.environ["HARNESS_CLAUDE_CONFIG_DIRS"] = cfg
        ctx = os.path.join(d, "hz-main-i7.stats")
        assert st.main(["emit", "launch", "--write-ctx", ctx, "-c", "prefix=hz", f"session={sid}",
                        "goal=ISSUE:7", "model=sonnet"]) == 0
        assert st.main(["emit", "session_end", "--ctx", ctx]) == 0
        evs = events(d)
        assert [e["event"] for e in evs] == ["launch", "session_end", "model_mismatch"], evs
        assert (evs[2]["intended"], evs[2]["actual"]) == ("sonnet", "claude-opus-5-5"), evs[2]

def test_session_end_without_main_model_falls_back_to_merged_usage():   # #461: logged before the field existed
    end = {"model": "sonnet", "usage": {"claude-opus-5-5": {"output": 9}}}
    assert st.model_mismatch(end)["actual"] == "claude-opus-5-5"
    assert st.model_mismatch({**end, "main_model": "claude-sonnet-5-5"}) is None


# --- --by-role (#378) ---------------------------------------------------------------
def test_session_kind_to_role_for_every_kind():
    want = {"impl": "implementer", "bug-fix": "implementer", "orch": "manager", "review": "manager",
            "bug-triage": "manager", "inject": "manager"}
    for kind, role in want.items():
        assert st.session_role({"kind": kind}) == role, kind
    assert st.session_role({"kind": "gauntlet-xyz"}) == "other", "unknown kind → other"
    # no kind (an event log from before kinds): the worktree's name says
    W = "/p/.harness/worktrees/"
    names = {W + "main-i7": "implementer", W + "bug-acme_widget-i9": "implementer",
             W + "orch-acme_widget-p3": "manager", W + "orch-acme_widget-p0/": "manager",
             W + "triage-acme_widget-i9": "manager", "/p/checkout": "other", "": "other"}
    for wt, role in names.items():
        assert st.session_role({"worktree": wt}) == role, wt
    assert st.session_role({}) == "other"

M = 1_000_000
ROLE_EVENTS = [
    # implementers: an issue lane (sonnet) and a bug fix (sonnet)
    _ev("launch", session="r1", issue=21, prd=9, kind="impl", model="sonnet"),
    _ev("session_end", session="r1", issue=21, prd=9, kind="impl",
        usage={"claude-sonnet-5-5": {"input": M, "output": M, "cache_create": 0, "cache_read": 0}}),
    _ev("session_end", session="r2", issue=30, kind="bug-fix",
        usage={"claude-sonnet-5-5": {"input": 0, "output": M, "cache_create": 0, "cache_read": M}}),
    # managers: PRD orchestration, review, triage, injector (opus)
    _ev("session_end", session="r3", prd=9, kind="orch", usage=_u(M)),
    _ev("session_end", session="r4", prd=9, kind="review", usage=_u(M)),
    _ev("session_end", session="r5", issue=30, kind="bug-triage", usage=_u(M)),
    _ev("session_end", session="r6", kind="inject", usage=_u(M)),
    # history from before kinds: the worktree on its launch attributes it
    _ev("launch", session="r7", worktree="/p/.harness/worktrees/main-i22"),
    _ev("session_end", session="r7", usage={"claude-sonnet-5-5": {"input": 0, "output": M, "cache_create": 0, "cache_read": 0}}),
    # an unknown kind, and one nothing attributes: `other`, never dropped
    _ev("session_end", session="r8", kind="mystery", usage=_u(M)),
    _ev("session_end", session="r9", usage=_u(M)),
]

def test_role_rollup_tokens_and_list_price_per_role():
    r = st.role_rollup(ROLE_EVENTS)
    assert list(r["roles"]) == ["manager", "implementer", "other"], r["roles"]
    mgr, imp, oth = r["roles"]["manager"], r["roles"]["implementer"], r["roles"]["other"]
    assert (mgr["sessions"], imp["sessions"], oth["sessions"]) == (4, 3, 2), r
    assert imp["input"] == M and imp["output"] == 3 * M and imp["cache_read"] == M, imp
    assert mgr["input"] == 4 and mgr["output"] == 4 * M and mgr["cache_create"] == 40 and mgr["cache_read"] == 400, mgr
    # list price: sonnet $2 in / $10 out / $0.10 cache read per Mtok (#832); opus $4 / $20 / $5 write / $0.20 read
    assert imp["usd"] == round(2 + 10 * 3 + 0.1, 4), imp["usd"]
    opus_one = (1 * 4 + M * 20 + 10 * 5 + 100 * 0.2) / M
    assert abs(mgr["usd"] - 4 * opus_one) < 1e-3 and abs(oth["usd"] - 2 * opus_one) < 1e-3, (mgr, oth)
    t = r["total"]
    assert t["sessions"] == 9 and t["output"] == 9 * M and abs(t["usd"] - (imp["usd"] + mgr["usd"] + oth["usd"])) < 1e-3, t
    assert set(imp["tokens"]) == {"claude-sonnet-5-5"} and set(mgr["tokens"]) == {"claude-opus-5-5"}

def test_role_rollup_respects_filters_and_omits_empty_other():
    r = st.role_rollup(ROLE_EVENTS, prd=9)
    assert "other" not in r["roles"], "no unattributed session → no other row"
    assert r["roles"]["manager"]["sessions"] == 2 and r["roles"]["implementer"]["sessions"] == 1, r
    r = st.role_rollup(ROLE_EVENTS, issue=30)
    assert r["roles"]["manager"]["sessions"] == 1 and r["roles"]["implementer"]["sessions"] == 1, r
    r = st.role_rollup(ROLE_EVENTS, model="sonnet")
    assert r["roles"]["manager"]["sessions"] == 0 and r["roles"]["implementer"]["sessions"] == 3, r
    assert r["roles"]["manager"]["usd"] == 0 and r["total"]["usd"] == r["roles"]["implementer"]["usd"]
    other_fleet = [dict(e, prefix="bw") for e in ROLE_EVENTS[:2]]
    assert st.role_rollup(st.filter_events(ROLE_EVENTS + other_fleet, fleet="bw"))["total"]["sessions"] == 1

def test_report_cli_by_role_text_and_json():
    with host() as d:
        p = os.path.join(d, "events.jsonl")
        for e in ROLE_EVENTS:
            st.append_event(e, p)
        rc, out = run(["report", "--by-role", "--since", "2026-01-01"])
        assert rc == 0, out
        lines = {l.split()[0]: l for l in out.splitlines() if l and not l.startswith(" ")}
        assert set(lines) == {"manager", "implementer", "other", "total"}, out
        assert "sessions 3  in 1,000,000  out 3,000,000" in lines["implementer"] and "$32.10" in lines["implementer"], out
        assert "sessions 9" in lines["total"] and "claude-sonnet-5-5: out 3,000,000" in out, out
        rc, out = run(["report", "--by-role", "--since", "2026-01-01", "--json"])
        j = json.loads(out)
        assert j["roles"]["implementer"]["usd"] == 32.1 and j["roles"]["other"]["sessions"] == 2, j
        rc, out = run(["report", "--by-role", "--prd", "9", "--json"])
        assert rc == 0 and json.loads(out)["total"]["sessions"] == 3, out
        rc, out = run(["report", "--by-role", "--issue", "30", "--json"])
        assert rc == 0 and json.loads(out)["total"]["sessions"] == 2, out
        rc, out = run(["report", "--by-role", "--fleet", "nope", "--since", "2026-01-01", "--json"])
        assert json.loads(out)["total"] == {"sessions": 0, "input": 0, "output": 0, "cache_create": 0,
                                             "cache_read": 0, "usd": 0, "tokens": {}}, out


def test_report_marks_a_codex_lane_as_a_fallback_price_estimate():   # #750
    """A model with no price row (codex, agy, opencode) is priced at the dearest row for the budget gate, but
    a spend report says so instead of presenting $75 per Mtok of output as real spend."""
    evs = [_ev("session_end", session="c1", kind="impl", usage={"gpt-5-codex": {"input": 0, "output": M, "cache_create": 0, "cache_read": 0}}),
           _ev("session_end", session="c2", kind="impl", usage={"claude-sonnet-5-5": {"input": 0, "output": M, "cache_create": 0, "cache_read": 0}})]
    imp = st.role_rollup(evs)["roles"]["implementer"]
    assert imp["usd"] == 75 + 10 and imp["usd_estimated"] == 75 and imp["unpriced_models"] == ["gpt-5-codex"], imp
    assert "usd_estimated" not in st.role_rollup(ROLE_EVENTS)["roles"]["implementer"], "all-Claude: no estimate"
    with host() as d:
        p = os.path.join(d, "events.jsonl")
        for e in evs:
            st.append_event(e, p)
        rc, out = run(["report", "--by-role", "--since", "2026-01-01"])
        assert rc == 0, out
        assert "estimate" in out and "$75.00" in out and "gpt-5-codex" in out and "dearest" in out, out
        rc, out = run(["report", "--by-role", "--since", "2026-01-01", "--json"])
        j = json.loads(out)["total"]
        assert j["usd_estimated"] == 75 and j["unpriced_models"] == ["gpt-5-codex"], j


# --- coding vs testing time (#379) ---------------------------------------------------
def _tx(path, *lines):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        for l in lines:
            fh.write(json.dumps(l) + "\n")

def _use(t, tid, cmd, name="Bash"):
    return {"type": "assistant", "timestamp": f"2026-10-01T{t}.000Z",
            "message": {"id": "m" + tid, "model": "claude-opus-5-5", "usage": {"input_tokens": 1, "output_tokens": 1},
                        "content": [{"type": "tool_use", "id": tid, "name": name, "input": {"command": cmd}}]}}

def _res(t, tid):
    return {"type": "user", "timestamp": f"2026-10-01T{t}.000Z",
            "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": "ok"}]}}

def _timed_transcript(d, sid="aaaaaaaa-0000-0000-0000-000000000001"):
    """600s of session: test calls cover 120s (t2) + 120s (t3/t4 overlap, union) in the main transcript,
    and 60s more in a sub-agent's; everything else is coding."""
    main = os.path.join(d, "projects", "-wt", sid + ".jsonl")
    _tx(main,
        {"type": "user", "timestamp": "2026-10-01T00:00:00.000Z", "message": {"role": "user", "content": "go"}},
        _use("00:00:10", "t1", "git status"), _res("00:00:12", "t1"),                     # coding call
        _use("00:01:00", "t2", "cd web && bash test/run.sh"), _use("00:01:01", "t2", "cd web && bash test/run.sh"),
        _res("00:03:00", "t2"),                                                           # 120s test (streamed twice)
        _use("00:04:00", "t3", "pytest -q test/"), _use("00:04:30", "t4", "go test ./..."),
        _res("00:05:00", "t3"), _res("00:06:00", "t4"),                                   # overlap -> 120s union
        _use("00:07:00", "t5", 'echo "run pytest later"'), _res("00:07:05", "t5"),         # mentions, does not run
        _use("00:07:10", "t6", "pytest", name="Read"),                                    # not a Bash call
        _use("00:09:00", "t7", "npm test"),                                               # never answered: 0s
        {"type": "assistant", "timestamp": "2026-10-01T00:10:00.000Z",
         "message": {"id": "mz", "model": "claude-opus-5-5", "content": [{"type": "text"}]}})
    _tx(os.path.join(d, "projects", "-wt", sid, "subagents", "agent-a.jsonl"),
        _use("00:08:00", "s1", "python3 -m pytest"), _res("00:09:00", "s1"))              # 60s test, in a sub-agent
    return main

def _call(mid, hms, cc, lines=1):
    """An assistant API call <mid> at 2026-10-01T<hms>Z with cc cache-write tokens, written <lines> times (streamed)."""
    return [{"type": "assistant", "timestamp": f"2026-10-01T{hms}.000Z",
             "message": {"id": mid, "model": "claude-sonnet-5-5", "usage": {"cache_creation_input_tokens": cc}}}] * lines

def test_cache_wait_calls_count_only_big_writes_after_a_gap_of_five_minutes():   # #1045
    with host() as d:
        main = os.path.join(d, "projects", "-wt", "bbbbbbbb-0000-0000-0000-000000000001.jsonl")
        _tx(main, *(_call("m1", "00:00:00", 900000)             # first call: no gap
                    + _call("m2", "00:04:59", 200000)           # 299s gap: inside the TTL
                    + _call("m3", "00:10:00", 99999)            # gap, but under 100K
                    + _call("m4", "00:15:01", 150000, lines=3)  # 301s gap, streamed three times: ONE call
                    + _call("m5", "00:15:30", 500000)           # no gap
                    + _call("m6", "00:30:00", 100000)))         # 870s gap, exactly 100K
        got = [(cc, int(g)) for _t, cc, g in st.cache_wait_calls(main)]
        assert got == [(150000, 301), (100000, 870)], got

def test_cache_waits_report_counts_per_session_and_hour_and_each_transcript_once():   # #1045
    with host() as d:
        sid = "bbbbbbbb-0000-0000-0000-000000000002"
        main = os.path.join(d, "projects", "-wt", sid + ".jsonl")
        _tx(main, *(_call("a1", "00:00:00", 10) + _call("a2", "00:06:00", 300000) + _call("a3", "00:12:00", 300000)
                    + _call("a4", "02:00:00", 300000)))
        _tx(os.path.join(d, "projects", "-wt", sid, "subagents", "agent-x.jsonl"),
            *(_call("s1", "00:00:00", 10) + _call("s2", "00:09:00", 120000)))   # a sub-agent counts to its session
        link = d + "-alias"
        os.symlink(d, link)   # the same tree reached by a second config dir (~/.claude vs a switch account)
        try:
            r = st.cache_waits([d, link])
        finally:
            os.unlink(link)
        assert (r["calls"], r["tokens"], r["sessions"], r["worst_hour_calls"]) == (4, 1020000, 1, 3), r
        row = r["per_session"][0]
        assert row["session"] == sid and row["worst_hour"] == "2026-10-01T00:00Z" and row["worst_hour_calls"] == 3, row
        since = st.parse_ts("2026-10-01T01:00:00Z")
        assert st.cache_waits([d], since)["calls"] == 1

def test_cache_waits_command_exits_1_over_the_per_hour_limit():   # #1045
    with host() as d:
        _tx(os.path.join(d, "projects", "-wt", "bbbbbbbb-0000-0000-0000-000000000003.jsonl"),
            *(_call("a1", "00:00:00", 10) + _call("a2", "00:06:00", 300000) + _call("a3", "00:12:00", 300000)))
        stats = os.path.join(HERE, "..", "scripts", "stats.py")
        def go(*a):
            return subprocess.run([sys.executable, stats, "cache-waits", "--dir", d, *a], capture_output=True, text=True)
        ok, bad = go("--max-per-hour", "2"), go("--max-per-hour", "1")
        assert ok.returncode == 0 and "ok: worst session-hour 2 vs the limit 2" in ok.stdout, ok.stdout
        assert bad.returncode == 1 and "FAIL: worst session-hour 2 vs the limit 1" in bad.stdout, bad.stdout
        js = json.loads(go("--json").stdout)
        assert js["calls"] == 2 and js["per_session"][0]["worst_hour_calls"] == 2, js
        assert go("--since", "zz").returncode == 2


def _user(hms, content):
    """A user entry at 2026-10-01T<hms>Z: a text string, or a list of content blocks."""
    return [{"type": "user", "timestamp": f"2026-10-01T{hms}.000Z", "message": {"role": "user", "content": content}}]

def _result(hms, tid="t1"):
    return _user(hms, [{"type": "tool_result", "tool_use_id": tid, "content": "done"}])

def _kinds(*lines):   # [kind] of every long-gap cache rewrite in a fixture transcript
    with host() as d:
        main = os.path.join(d, "projects", "-wt", "bbbbbbbb-0000-0000-0000-0000000000aa.jsonl")
        _tx(main, *lines)
        return [k for _t, _cc, _g, k in st.cache_wait_hits(main)]

def test_cache_waits_classify_each_wake_by_what_resumed_the_session():   # #1249
    big = lambda mid, hms: _call(mid, hms, 200000)
    # a 30-minute background slice: dispatch, the launch result, the turn ends, ONE notification 30 min later
    slice30 = (_call("a1", "00:00:00", 10) + _result("00:00:01", "agent1") + _call("a2", "00:00:05", 10)
               + _user("00:30:05", "<task-notification>\n<status>completed</status>\n</task-notification>") + big("a3", "00:30:10"))
    assert _kinds(*slice30) == ["notification"], _kinds(*slice30)
    # a foreground sleep loop: the tool_result arrives after the gap
    poll = _call("b1", "00:00:00", 10) + _result("00:10:00") + big("b2", "00:10:02")
    assert _kinds(*poll) == ["poll"], _kinds(*poll)
    # the engine's harness-wait resume, then a nudge, then a notification in a text block list
    wait = _call("c1", "00:00:00", 10) + _user("00:20:00", "wait done: pid 7 exited, rc=0, log tail: ok") + big("c2", "00:20:02")
    assert _kinds(*wait) == ["wait"], _kinds(*wait)
    nudge = _call("d1", "00:00:00", 10) + _user("01:06:00", "Please continue.") + big("d2", "01:06:02")
    assert _kinds(*nudge) == ["nudge"], _kinds(*nudge)
    blocks = (_call("e1", "00:00:00", 10)
              + _user("00:12:00", [{"type": "text", "text": "<task-notification>agent done</task-notification>"}]) + big("e2", "00:12:02"))
    assert _kinds(*blocks) == ["notification"], _kinds(*blocks)
    # a quick tool_result in front of a long idle gap is not a poll: the later user entry names the wake
    idle = _call("f1", "00:00:00", 10) + _result("00:00:03") + _user("00:15:00", "wake up") + big("f2", "00:15:01")
    assert _kinds(*idle) == ["nudge"], _kinds(*idle)

def test_wake_kind_sees_through_a_pasted_content_wrapper():   # #1253
    big = lambda mid, hms: _call(mid, hms, 200000)
    wrap = lambda body, i="6483": f'\n\n<pasted_content id="{i}">\n{body}\n</pasted_content id="{i}">\n'
    resume = "wait done: pid 7 exited, rc=0, log tail: ok"
    # a pasted resume is a wait: as a plain string, in a text block list, and with no leading whitespace
    forms = {"string": wrap(resume), "blocks": [{"type": "text", "text": wrap(resume)}],
             "bare": f'<pasted_content id="1">\n{resume}\n</pasted_content id="1">'}
    for name, content in forms.items():
        assert st.wake_kind(content) == "wait", name
        line = _call("c1", "00:00:00", 10) + _user("00:20:00", content) + big("c2", "00:20:02")
        assert _kinds(*line) == ["wait"], (name, _kinds(*line))
    # other pasted text keeps its own kind
    assert st.wake_kind('<pasted_content id="1">\nPlease continue.\n</pasted_content id="1">') == "nudge"
    assert st.wake_kind(wrap("<task-notification>x</task-notification>")) == "notification"
    assert st.wake_kind(wrap("OPERATOR (lane): stop")) == "nudge"
    # the plain forms are unchanged
    assert st.wake_kind(resume) == "wait" and st.wake_kind("Please continue.") == "nudge"
    assert st.wake_kind([{"type": "tool_result", "content": "x"}]) == "poll"
    # a cache_waits() report counts the pasted resume under wait, not nudge
    with host() as d:
        _tx(os.path.join(d, "projects", "-wt", "bbbbbbbb-0000-0000-0000-0000000000cc.jsonl"),
            *(_call("a1", "00:00:00", 10) + _user("00:20:00", wrap(resume)) + _call("a2", "00:20:02", 200000)))
        r = st.cache_waits([d])
        assert r["kinds"]["wait"] == 1 and r["kinds"]["nudge"] == 0, r

def test_cache_waits_report_and_command_count_by_kind():   # #1249
    with host() as d:
        sid = "bbbbbbbb-0000-0000-0000-0000000000bb"
        _tx(os.path.join(d, "projects", "-wt", sid + ".jsonl"),
            *(_call("a1", "00:00:00", 10) + _result("00:10:00") + _call("a2", "00:10:02", 200000)            # poll
              + _user("00:30:00", "<task-notification>x</task-notification>") + _call("a3", "00:30:02", 200000)   # notification
              + _user("00:50:00", "<task-notification>y</task-notification>") + _call("a4", "00:50:02", 200000)   # notification
              + _user("01:10:00", "wait done: path x, rc=0") + _call("a5", "01:10:02", 200000)))                  # wait
        r = st.cache_waits([d])
        row = r["per_session"][0]
        assert r["kinds"] == {"poll": 1, "notification": 2, "wait": 1, "nudge": 0} and row["kinds"] == r["kinds"], r
        polls = st.cache_waits([d], kinds=["poll"])
        assert (polls["calls"], polls["worst_hour_calls"], polls["kinds"]["notification"]) == (1, 1, 0), polls
        assert st.cache_waits([d], kinds=["nudge"])["calls"] == 0
        stats = os.path.join(HERE, "..", "scripts", "stats.py")
        def go(*a):
            return subprocess.run([sys.executable, stats, "cache-waits", "--dir", d, *a], capture_output=True, text=True)
        js = json.loads(go("--json").stdout)
        assert js["per_session"][0]["kinds"] == {"poll": 1, "notification": 2, "wait": 1, "nudge": 0}, js
        assert go("--max-per-hour", "0").returncode == 1                       # all kinds: over
        assert go("--max-per-hour", "1", "--kinds", "poll").returncode == 0    # one poll an hour is within the limit
        assert go("--max-per-hour", "0", "--kinds", "poll,wait").returncode == 1
        assert go("--max-per-hour", "0", "--kinds", "nudge").returncode == 0
        assert go("--kinds", "bogus").returncode == 2
        assert "poll 1" in go().stdout and "notification 2" in go().stdout, go().stdout

def test_time_split_exact_on_a_fixture_transcript():
    with host() as d:
        tr = _timed_transcript(d)
        r = st.time_split(tr)
        assert r == {"total_s": 600, "testing_s": 300, "coding_s": 300, "test_calls": 4}, r

def test_session_span_and_union_count_overlapping_sessions_once():   # #1194
    with host() as d:
        tr = _timed_transcript(d)
        a, b = st.session_span(tr)
        assert b - a == 600, (a, b)
        assert st.session_span(os.path.join(d, "nope.jsonl")) is None
        # two sessions of 600s that overlap by 200s cover 1000s of wall time, not 1200s
        assert st.union_s([(a, a + 600), (a + 400, a + 1000)]) == 1000
        assert st.union_s([(a, a + 600), (a + 100, a + 200)]) == 600, "a session inside another adds nothing"
        assert st.union_s([(a, a + 100), (a + 500, a + 600)]) == 200, "a gap between sessions is not covered"
        assert st.union_s([]) == 0

def test_time_split_command_patterns():
    rx = st.test_command_re()
    for cmd in ("pytest", "python3 -m pytest -x", "bash test/run.sh", "./test/run.sh", "cd a && npm test",
                "npm run test", "go test ./...", "cargo test --all", "bats test/x.bats", "rtdd which --base origin/main",
                "FOO=1 pytest", "git add -A; pytest", "python3 test/test_stats.py", "bash test/test_stats.sh"):
        assert rx.search(cmd), cmd
    for cmd in ("git status", 'echo "run pytest"', "gh issue comment 1 -b 'npm test failed'", "cat test/run.sh",
                "ls test/", "rtddx foo", "grep -n pytest README"):
        assert not rx.search(cmd), cmd

def test_time_split_pattern_is_overridable_by_env_and_config():
    with host() as d:
        tr = _timed_transcript(d)
        os.environ["HARNESS_TEST_COMMAND_PATTERNS"] = r"git status"
        try:
            r = st.time_split(tr)
            assert r["testing_s"] == 2 and r["test_calls"] == 1, r   # only the pattern's own call is testing
        finally:
            del os.environ["HARNESS_TEST_COMMAND_PATTERNS"]
        cfg = os.path.join(d, "state"); os.makedirs(cfg)
        with open(os.path.join(cfg, "config"), "w") as fh:
            fh.write('HARNESS_TEST_COMMAND_PATTERNS="go test"\n')
        os.environ["STATE_DIR"] = cfg
        try:
            r = st.time_split(tr)
            assert r["testing_s"] == 90 and r["test_calls"] == 1, r
        finally:
            del os.environ["STATE_DIR"]
        assert st.time_split(tr)["testing_s"] == 300   # defaults again

def test_time_split_no_transcript_or_calls():
    with host() as d:
        assert st.time_split(os.path.join(d, "nope.jsonl")) is None
        empty = os.path.join(d, "e.jsonl"); open(empty, "w").close()
        assert st.time_split(empty) is None
        one = os.path.join(d, "one.jsonl")
        _tx(one, _use("00:00:00", "a", "ls"), _res("00:00:30", "a"))
        assert st.time_split(one) == {"total_s": 30, "testing_s": 0, "coding_s": 30, "test_calls": 0}

def test_time_split_reaches_prd_and_issue_reports():
    with host() as d:
        _timed_transcript(d)
        sid = "aaaaaaaa-0000-0000-0000-000000000001"
        p = os.path.join(d, "events.jsonl")
        for e in (_ev("launch", session=sid, issue=21, prd=8, kind="impl", ts="2026-10-01T00:00:00Z"),
                  _ev("session_end", session=sid, issue=21, prd=8, kind="impl", wall_s=600, usage=_u(5)),
                  _ev("launch", session="gone", issue=21, prd=8, kind="impl", ts="2026-10-01T05:00:00Z"),
                  _ev("session_end", session="gone", issue=21, prd=8, kind="impl", wall_s=60, usage=_u(1)),
                  _ev("launch", session="s9", issue=22, prd=8, kind="impl"),
                  _ev("session_end", session="s9", issue=22, prd=8, kind="impl", wall_s=10, usage=_u(1))):
            st.append_event(e, p)
        os.environ["HARNESS_CLAUDE_CONFIG_DIRS"] = d
        rc, out = run(["report", "--prd", "8", "-R", "acme/widget", "--json"])
        j = json.loads(out)
        c21 = next(c for c in j["children"] if c["issue"] == 21)
        assert (c21["coding_s"], c21["testing_s"]) == (300, 300), c21
        assert [(s["coding_s"], s["testing_s"]) for s in c21["sessions"]] == [(300, 300), (None, None)], c21
        c22 = next(c for c in j["children"] if c["issue"] == 22)
        assert (c22["coding_s"], c22["testing_s"]) == (0, 0), c22
        assert (j["total"]["coding_s"], j["total"]["testing_s"]) == (300, 300), j["total"]
        rc, out = run(["report", "--prd", "8", "-R", "acme/widget"])
        assert "#21:" in out and "coding 5m00s  testing 5m00s" in out, out
        rc, out = run(["report", "--issue", "21", "-R", "acme/widget", "--json"])
        j = json.loads(out)
        assert (j["coding_s"], j["testing_s"]) == (300, 300), j
        rc, out = run(["report", "--issue", "21", "-R", "acme/widget"])
        assert "coding 5m00s  testing 5m00s" in out, out

def test_time_split_cli_subcommand():
    with host() as d:
        tr = _timed_transcript(d)
        rc, out = run(["time-split", tr])
        assert rc == 0 and json.loads(out) == {"total_s": 600, "testing_s": 300, "coding_s": 300, "test_calls": 4}, out
        assert run(["time-split", os.path.join(d, "none.jsonl")])[0] == 1


def test_internal_subcommand_wrong_arg_count_is_a_usage_error_not_a_traceback():   # #1006
    import subprocess
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "stats.py")
    cases = [["goal-env"], ["goal-env", "ISSUE:1", "2", "3"], ["transcripts"], ["transcripts", "a", "b"],
             ["usage"], ["time-split"], ["time-split", "a", "b"], ["ran"], ["ran", "a", "b"],
             ["parent-prd", "a", "b"]]
    for argv in cases:
        p = subprocess.run([sys.executable, script] + argv, capture_output=True, text=True, input="")
        assert p.returncode == 2, (argv, p.returncode, p.stderr)
        assert "Traceback" not in p.stderr and p.stdout == "", (argv, p.stdout, p.stderr)
        lines = p.stderr.strip().splitlines()
        assert len(lines) == 1 and lines[0].startswith(f"stats.py {argv[0]}: ") and "usage: stats.py " + argv[0] in lines[0], (argv, p.stderr)
    # the valid counts still run
    assert run(["goal-env", "ISSUE:12"])[0] == 0
    assert run(["goal-env", "ISSUE:12", "5"])[0] == 0


def test_report_into_a_reader_that_stops_early_is_quiet():   # #671: `harness stats | head -1`
    import subprocess
    script = os.path.join(HERE, "..", "scripts", "stats.py")
    with host() as d:
        p = os.path.join(d, "events.jsonl")
        with open(p, "w") as fh:
            for i in range(3000):
                for e in (_ev("launch", session=f"f{i}-s", prefix=f"fleet{i}", issue=i, prd=1, kind="impl", model="sonnet"),
                          _ev("session_end", session=f"f{i}-s", prefix=f"fleet{i}", issue=i, prd=1, kind="impl",
                              usage=_u(100, "claude-sonnet-5-5"))):
                    fh.write(json.dumps(e) + "\n")
        for extra in ([], ["--json"]):
            argv = [sys.executable, script, "report", "--events", p, "--since", "2026-01-01"] + extra
            full = subprocess.run(argv, capture_output=True, text=True)
            assert full.returncode == 0 and len(full.stdout) > 200_000, (extra, len(full.stdout), full.stderr)
            proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            first = proc.stdout.readline()
            proc.stdout.close()                      # head -1 has read its line and exited
            err = proc.stderr.read().decode()
            rc = proc.wait()
            assert first and err == "" and rc in (0, 141), (extra, rc, err)


RUN_DIR = os.path.join(HERE, "..", "bench", "archive", "results", "run-20261106", "harness.logs")

def _run_20261106_events():
    """The run's committed events with each claude session_end's usage re-folded from its committed
    transcript (the events predate the 5m / 1h split, #710), plus the bench's recompute over the same
    transcripts: ([events], bench_usd_per_transcript_session)."""
    import glob
    sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
    import forecast as fc
    trs = {os.path.basename(p).split("-", 1)[1][:-len(".jsonl")]: p
           for p in glob.glob(os.path.join(RUN_DIR, "transcripts", "*.jsonl"))}
    evs = []
    for line in open(os.path.join(RUN_DIR, "events.jsonl")):
        e = json.loads(line)
        if e.get("event") == "session_end" and e.get("session") in trs and e.get("usage"):
            e["usage"] = st.session_usage(trs[e["session"]])[0]
        evs.append(e)
    bench = {}
    for sid, p in trs.items():
        seen = {}
        for f in st.transcript_files(p):
            for key, model, u, _, _ in fc._messages(f):
                seen[key] = (model, u)
        bench[sid] = sum(fc.raw_cost(u, m) for m, u in seen.values())
    return evs, bench

def test_session_usage_keeps_the_1h_cache_writes_apart_and_counts_subagents():
    """#710: the folded usage carries the 1h share of cache_create; a sub-agent's turns are in the session."""
    tr = os.path.join(RUN_DIR, "transcripts", "8-b19488a1-eb39-44f5-b974-1f09845540ac.jsonl")
    (u,) = st.session_usage(tr)[0].values()
    # the main transcript wrote 109,500 tokens at 1h; the sub-agent's 59,855 are 5m (no 1h in its usage)
    assert u["cache_create"] == 169355 and u["cache_create_1h"] == 109500, u
    only_main = {}
    st._file_usage(tr, only_main, [None, None])
    assert next(iter(only_main.values()))["cache_create"] == 109500, "the sub-agent's writes are on top"
    # no TTL split recorded -> no key: old transcripts and other CLIs price as 5m
    assert all("cache_create_1h" not in u for u in st.session_usage(
        st.find_transcript(FIXTURE_SID, [FIXTURE_CFG]))[0].values())

def test_add_and_minus_usage_carry_the_1h_share():
    a = st.add_usage({}, {"m": {"input": 1, "output": 1, "cache_create": 10, "cache_read": 1, "cache_create_1h": 4}})
    a = st.add_usage(a, {"m": {"input": 1, "output": 1, "cache_create": 5, "cache_read": 1}})
    assert a["m"]["cache_create"] == 15 and a["m"]["cache_create_1h"] == 4, a
    d = st.usage_minus(a, {"m": {"cache_create": 5, "cache_create_1h": 1}})
    assert d["m"]["cache_create"] == 10 and d["m"]["cache_create_1h"] == 3, d

def test_stats_cost_for_run_20261106_matches_the_bench_recompute():
    """#710: `harness stats` priced every cache write at 5m: $5.07 for run-20261106 against the bench's
    $6.86 (at the $0.20 Sonnet 5.5 cache-read price that was wrong, #832; $6.26 at list). Priced by TTL, its fleet sessions cost what the bench recomputes from their transcripts. The bench
    figure also holds the front-door session (transcript 0-…, $0.70), the operator's own claude outside the
    fleet: it has no launch / session_end, so no events and no stats."""
    evs, bench = _run_20261106_events()
    front = sum(v for k, v in bench.items() if k.startswith("78d74eb3"))
    fleet = sum(bench.values()) - front
    assert abs(sum(bench.values()) - 6.2626) < 1e-3 and abs(front - 0.699) < 2e-3, (bench, front)
    got = st.role_rollup(evs)["total"]["usd"]
    assert abs(got - fleet) / fleet < 0.01, (got, fleet)
    # the same events with the split dropped price at the 5m default: the old, low figure
    for e in evs:
        for u in (e.get("usage") or {}).values():
            u.pop("cache_create_1h", None)
    old = st.role_rollup(evs)["total"]["usd"]
    assert 4.3 < old < 4.6 and got - old > 0.8, (old, got)


def test_read_config_ignores_a_leading_utf8_bom():   # #859
    for first in (': "${HARNESS_REPO:=VocanicZ/bom}"\n', 'HARNESS_REPO=VocanicZ/bom\n', 'export HARNESS_REPO="VocanicZ/bom"\n'):
        d = tempfile.mkdtemp()
        try:
            with open(os.path.join(d, "config"), "wb") as fh:
                fh.write(b"\xef\xbb\xbf" + first.encode() + b': "${HARNESS_UNIT:=u1}"\r\n')
            assert st.read_config(d) == {"HARNESS_REPO": "VocanicZ/bom", "HARNESS_UNIT": "u1"}, (first, st.read_config(d))
        finally:
            shutil.rmtree(d, ignore_errors=True)


def test_read_config_ends_an_unquoted_value_where_bash_does():   # #933
    """An unquoted value ends at ASCII space, tab, newline or `#` only: a form feed, U+2028 and other Unicode spaces stay in it,
    as when bash sources the file. Python's \\s ended it at the first of them."""
    for ch in ("\u2028", "\u2029", "\x0c", "\x0b", "\u00a0", "\u3000", "\x85"):
        for line, want in ((f"HARNESS_REPO=acme/wid{ch}get\n", f"acme/wid{ch}get"),
                           (f"export HARNESS_REPO=acme/wid{ch}get # note\n", f"acme/wid{ch}get"),
                           (f"HARNESS_REPO=acme/widget{ch}HARNESS_UNIT=u1\n", f"acme/widget{ch}HARNESS_UNIT=u1")):
            d = tempfile.mkdtemp()
            try:
                with open(os.path.join(d, "config"), "w", encoding="utf-8", newline="") as fh:
                    fh.write(line)
                assert st.read_config(d) == {"HARNESS_REPO": want}, (ascii(line), st.read_config(d))
                if shutil.which("bash"):   # the shell is the reference (Git's bash on Windows, never WSL's launcher: #605)
                    out = subprocess.run([portable.bash_exe(), "-c", 'source "$1"; printf %s "$HARNESS_REPO"', "x", os.path.join(d, "config")],
                                         capture_output=True, text=True, encoding="utf-8").stdout
                    assert out == want, (ascii(line), ascii(out))
            finally:
                shutil.rmtree(d, ignore_errors=True)
    d = tempfile.mkdtemp()
    try:
        with open(os.path.join(d, "config"), "w") as fh:
            fh.write("HARNESS_REPO=a/b\tHARNESS_UNIT=u1\nHARNESS_OWNER=o # c\n")
        assert st.read_config(d) == {"HARNESS_REPO": "a/b", "HARNESS_OWNER": "o"}, st.read_config(d)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_repr_style_error_sites_spell_a_form_feed_and_u2028_as_vis_does():   # #899
    """An option value echoed in a usage error with quotes (the repr style) shows U+000C / U+2028 as \\u000c / \\u2028,
    the way `vis` does, never as repr's \\x0c: stats.vrepr, and the -R / --fleet / --since / --events errors."""
    assert st.vrepr("a\x0cb") == "'a\\u000cb'" and st.vrepr("a\u2028b") == "'a\\u2028b'"
    assert st.vrepr("plain") == "'plain'" and st.vrepr(7) == "7" and st.vrepr("it's") == '"it\'s"'
    assert st.short_repr("a\x0c" + "b" * 40) == "'a\\u000c" + "b" * 18 + "'" + "\u2026"
    for ch, esc in (("\x0c", "\\u000c"), ("\u2028", "\\u2028")):
        # A form feed cannot be in a Windows file name: opening such a path says "Invalid argument", not "does not exist" (#605).
        # The escaped name in the message is what this test is about, so either wording is read on a Windows host.
        gone = ("does not exist", "is not readable") if portable.is_windows() else ("does not exist",)
        for argv, wants in ((["-R", f"a{ch}b"], (f"'a{esc}b' is not a repository",)),
                            ([f"--fleet=-a{ch}b"], (f"'-a{esc}b' is not a fleet prefix",)),
                            ([f"--since=3{ch}d"], (f"bad --since: '3{esc}d'",)),
                            ([f"--events=no{ch}pe.jsonl"], tuple(f"'no{esc}pe.jsonl' {g}" for g in gone))):
            r = subprocess.run([sys.executable, os.path.join(HERE, "..", "scripts", "stats.py"), "report"] + argv,
                               capture_output=True, text=True)
            assert r.returncode == 2 and any(w in r.stderr for w in wants), (argv, r.returncode, r.stderr)
            assert ch not in r.stderr and "\\x0c" not in r.stderr, repr(r.stderr)


def test_report_since_and_model_must_not_be_empty():
    """#862: --since= and --model= -> exit 2 like --fleet= (#839), not a silently dropped filter (exit 0)."""
    with host() as d:
        p = os.path.join(d, "events.jsonl")
        st.append_event(_ev("claim", issue=11), p)
        for flag in ("--since", "--model"):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                try:
                    rc, out = run(["report", f"{flag}=", "--events", p])
                except SystemExit as e:
                    rc, out = e.code, ""
            assert rc == 2 and out == "" and f"{flag} must not be empty" in err.getvalue(), (flag, rc, out, err.getvalue())
            r = subprocess.run([sys.executable, os.path.join(HERE, "..", "scripts", "stats.py"), "report", f"{flag}=",
                                "--events", p], capture_output=True, text=True)
            assert r.returncode == 2 and r.stdout == "" and "must not be empty" in r.stderr, (flag, r.returncode, r.stdout, r.stderr)
        rc, out = run(["report", "--since=7d", "--model=opus", "--events", p])
        assert rc == 0, (rc, out)


def test_every_stats_usage_error_has_the_one_argparse_shape():   # #1005
    """--since and --prd (argparse-checked), --prd=0 and --events (checked after parsing) all fail the same way:
    exit 2, the usage line, then `harness stats: error: argument --X: ...`; control characters stay escaped."""
    script = os.path.join(HERE, "..", "scripts", "stats.py")
    for argv, want in ((["--since=-x"], "argument --since: bad --since: '-x' (want 7d"),
                       (["--since", "zz"], "argument --since: bad --since: 'zz' (want 7d"),
                       (["--since=3\x0cd"], "argument --since: bad --since: '3\\u000cd'"),
                       (["--prd=-x"], "argument --prd: invalid int value: '-x'"),
                       (["--prd=0"], "argument --prd: --prd must be 1 or greater, got 0"),
                       (["--events=nope.jsonl"], "argument --events: 'nope.jsonl' does not exist")):
        r = subprocess.run([sys.executable, script, "report"] + argv, capture_output=True, text=True)
        lines = r.stderr.rstrip("\n").split("\n")
        assert r.returncode == 2 and r.stdout == "", (argv, r.returncode, r.stderr)
        assert lines[0].startswith("usage: harness stats"), (argv, r.stderr)
        assert lines[-1].startswith("harness stats: error: " + want), (argv, r.stderr)
        assert "\x0c" not in r.stderr, repr(r.stderr)


def test_long_string_option_values_are_clipped_in_stats_errors():   # #911
    """A 5000-character --since / --repo / --fleet value is echoed as 20 characters and an ellipsis, on a short line."""
    x = "a" * 5000
    for argv, want in ((["--since", x], "bad --since: '" + "a" * 20 + "'\u2026"),
                       ([f"--repo={x}"], "'" + "a" * 20 + "'\u2026 is not a repository"),
                       ([f"--fleet=-{x}"], "'-" + "a" * 19 + "'\u2026 is not a fleet prefix")):
        r = subprocess.run([sys.executable, os.path.join(HERE, "..", "scripts", "stats.py"), "report"] + argv,
                           capture_output=True, text=True)
        line = r.stderr.rstrip("\n").rsplit("\n", 1)[-1]
        assert r.returncode == 2 and want in line and len(line) < 200 and "a" * 21 not in r.stderr, (argv[0], r.returncode, len(line), line[:200])
    assert st.choice_type(("x", "y"))("x") == "x"
    try:
        st.choice_type(("x", "y"))(x)
    except Exception as e:
        assert "invalid choice" in str(e) and "choose from x, y" in str(e) and len(str(e)) < 100, str(e)
    else:
        raise AssertionError("expected ArgumentTypeError")


def test_dash_led_value_an_option_can_never_take_gets_the_reason_not_the_equals_advice():   # #1001
    stats = os.path.join(HERE, "..", "scripts", "stats.py")
    for opt, why in (("--fleet", "is not a fleet prefix"), ("-R", "is not a repository"), ("--prd", "invalid int value"), ("--issue", "invalid int value"),
                     ("--since", "bad --since")):   # #1005: a --since no dash-led value can satisfy is checked while parsing
        space = subprocess.run([sys.executable, stats, "report", "--events", os.devnull, opt, "-x"], capture_output=True, text=True)
        equals = subprocess.run([sys.executable, stats, "report", "--events", os.devnull, f"{opt}=-x"], capture_output=True, text=True)
        assert space.returncode == 2 and why in space.stderr and "looks like an option" not in space.stderr, (opt, space.stderr)
        assert space.stderr == equals.stderr, (opt, space.stderr, equals.stderr)


def test_dash_led_option_value_after_a_space_is_named_and_the_equals_form_suggested():   # #973
    stats = os.path.join(HERE, "..", "scripts", "stats.py")
    for opt, val in (("--model", "-5-5"),):   # a value the = form takes keeps the advice (--since takes none: #1005)
        r = subprocess.run([sys.executable, stats, "report", "--events", os.devnull, opt, val], capture_output=True, text=True)
        assert r.returncode == 2 and f"'{val}' looks like an option; write {opt}={val}" in r.stderr, (opt, r.returncode, r.stderr)
    r = subprocess.run([sys.executable, stats, "report", "--events", os.devnull, "--model"], capture_output=True, text=True)
    assert r.returncode == 2 and "expected one argument" in r.stderr and "looks like" not in r.stderr, r.stderr
    r = subprocess.run([sys.executable, stats, "report", "--events", os.devnull, "--model=-5-5"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# --- stats.py cost: list-price $ per finished task ---------------------------------------------------
def _cost_events():
    S = "claude-sonnet-5-5"
    def end(sess, kind, issue=None, prd=7, out=1000, cr=1_000_000, cc=10_000, ts="2026-12-01T01:00:00Z"):
        e = {"ts": ts, "event": "session_end", "prefix": "hzx", "kind": kind, "session": sess, "prd": prd,
             "usage": {S: {"input": 10, "output": out, "cache_read": cr, "cache_create": cc}}}
        if issue is not None:
            e["issue"] = issue
        return e
    L = lambda sess, issue, ts: {"ts": ts, "event": "launch", "prefix": "hzx", "kind": "impl", "issue": issue, "session": sess}
    return [
        L("a1", 1, "2026-12-01T00:00:00Z"), end("a1", "impl", 1),
        {"ts": "2026-12-01T01:00:01Z", "event": "merged", "prefix": "hzx", "kind": "impl", "issue": 1},
        L("a2", 1, "2026-12-01T02:00:00Z"), end("a2", "impl", 1, out=0, cr=0, cc=1000, ts="2026-12-01T02:01:00Z"),   # relaunched after merge
        L("b1", 2, "2026-12-01T00:00:00Z"), end("b1", "impl", 2, out=3000),
        end("r2", "review", 2, out=500, ts="2026-12-01T03:00:00Z"),
        {"ts": "2026-12-01T03:00:01Z", "event": "merged", "prefix": "hzx", "kind": "impl", "issue": 2},
        L("c1", 3, "2026-12-01T00:00:00Z"), end("c1", "impl", 3),                                                # never merged
        end("o1", "orch", None, out=2000, cr=0, cc=0),                                                           # PRD 7's orch
        end("t4", "bug-triage", 4, out=100, cr=0, cc=0), end("f4", "bug-fix", 4, out=900, cr=0, cc=0),         # a bug: the engine logs no merge
    ]


def _usd(out=0, cr=0, cc=0, inp=0):   # Sonnet 5.5 list price: forecast.PRICE["sonnet"]
    return (inp * 2 + out * 10 + cr * 0.1 + cc * 2.5) / 1e6


def test_cost_charges_sessions_to_their_merged_issue_and_spreads_orch():
    d = st.task_cost(_cost_events())
    assert d["finished_tasks"] == 2, d
    orch = _usd(inp=10, out=2000)
    t1 = _usd(inp=10, out=1000, cr=1_000_000, cc=10_000) + _usd(inp=10, cc=1000) + orch / 2
    t2 = _usd(inp=10, out=3000, cr=1_000_000, cc=10_000) + _usd(inp=10, out=500, cr=1_000_000, cc=10_000) + orch / 2
    assert abs(d["per_task_usd"]["sum"] - (t1 + t2)) < 1e-3, (d["per_task_usd"], t1 + t2)
    assert d["per_task_sessions"]["sum"] == 4, d["per_task_sessions"]
    assert abs(d["orch"]["spread_over_finished_usd"] - orch) < 1e-4, d["orch"]


def test_cost_reports_bug_issues_apart_since_bug_lanes_log_no_merge():
    d = st.task_cost(_cost_events())
    b = d["bug_issues"]
    assert b["issues"] == 1 and b["sessions"] == 2, b
    assert abs(b["per_issue_usd"]["sum"] - (_usd(inp=10, out=100) + _usd(inp=10, out=900))) < 1e-4, b


def test_cost_token_kinds_sum_to_the_total():
    d = st.task_cost(_cost_events())
    assert abs(sum(d["usd_by_token_kind"].values()) - d["usd_total"]) < 1e-3, d
    assert d["usd_by_token_kind"]["cache_read"] > d["usd_by_token_kind"]["input"], d["usd_by_token_kind"]


def test_cost_counts_unfinished_and_relaunch_waste():
    d = st.task_cost(_cost_events())
    assert d["unfinished"]["issues"] == 1, d["unfinished"]   # issue 3 only: the bug (issue 4) is not "unfinished"
    assert abs(d["unfinished"]["usd"] - _usd(inp=10, out=1000, cr=1_000_000, cc=10_000)) < 1e-4, d["unfinished"]
    w = d["relaunch_waste"]
    assert w["launched_after_merge"]["sessions"] == 1 and abs(w["launched_after_merge"]["usd"] - _usd(inp=10, cc=1000)) < 1e-4, w
    assert w["launched_after_goal_met"]["sessions"] == 0, w


def test_cost_cli_reads_an_events_file_and_prints_json_and_text():
    d = tempfile.mkdtemp()
    try:
        p = os.path.join(d, "events.jsonl")
        with open(p, "w") as fh:
            fh.write("\n".join(json.dumps(e) for e in _cost_events()) + "\n")
        rc, out = run(["cost", "--events", p, "--json"])
        assert rc == 0 and json.loads(out)["finished_tasks"] == 2, out
        rc, out = run(["cost", "--events", p])
        assert rc == 0 and "finished tasks: 2" in out and "relaunch waste" in out, out
        rc, out = run(["cost", "--events", p, "--fleet", "nope", "--json"])
        assert rc == 0 and json.loads(out)["finished_tasks"] == 0, out
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_cost_missing_events_file_is_a_usage_error():
    stats = os.path.join(HERE, "..", "scripts", "stats.py")
    r = subprocess.run([sys.executable, stats, "cost", "--events", "/nonexistent/events.jsonl"], capture_output=True, text=True)
    assert r.returncode == 2 and "does not exist" in r.stderr, (r.returncode, r.stderr)


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try: fn(); print(f"  ok: {name}")
            except Exception as e: print(f"  FAIL: {name} — {type(e).__name__}: {e}"); fails += 1   # any error is this test's, the run goes on (#744)
    print(f"── {'all pass' if not fails else str(fails)+' FAILED'}")
    sys.exit(1 if fails else 0)
