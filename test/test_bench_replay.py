#!/usr/bin/env python3
"""test_bench_replay.py — #1290 (PRD #1272): the upstream-replay fixture's builder and grader, offline.

A tiny synthetic upstream (a git repo with a package, its tests, and three commits after the base) stands in for networkx:
    change 1 adds `tiny.shapes.area` and its test          -> an added test that fails at the base
    change 2 fixes `tiny.core.clamp` and adds its test     -> an added test that fails at the base, a regression that stays
    change 3 touches a docstring and adds a test of code that already works at the base -> dropped (it tests nothing new)
Covered: classify (behaviour change vs docs only), build (seed and reference trees, hidden files, expected ids named per
issue, drops reported with a reason), the reference passing 100% and the base failing every added test (the fixture
self-test), bench/grade.py --fixture replay scoring a repo (no build, no fuzz), an unrelated `.github` tree left out of the
seed, and the runner protocol of hidden/run_hidden.py. Needs pytest in the python that runs this."""
import contextlib, importlib.util, json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True
ROOT = os.path.dirname(HERE)
BENCH = os.path.join(ROOT, "bench")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


replay = load("t_replay", os.path.join(BENCH, "replay.py"))
fixtures = load("t_fixtures", os.path.join(BENCH, "fixtures.py"))


@contextlib.contextmanager
def workdir():
    """A scratch directory removed the way the builder removes its own (Windows: retried while a file is still held)."""
    work = tempfile.mkdtemp(prefix="t-replay-")
    try:
        yield work
    finally:
        replay.rmtree(work, ignore_errors=True)


def jload(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)

CORE_BASE = '"""core."""\n\n\ndef clamp(x, lo, hi):\n    return max(lo, min(x, hi)) if lo < hi else lo\n\n\ndef double(x):\n    return 2 * x\n'
CORE_FIXED = CORE_BASE.replace("if lo < hi else lo", "if lo <= hi else hi")
TEST_CORE_BASE = ("from tiny.core import clamp, double\n\n\ndef test_clamp_inside():\n    assert clamp(5, 0, 9) == 5\n\n\n"
                  "def test_clamp_swapped():\n    assert clamp(5, 3, 3) == 3\n")
TEST_CORE_FIXED = TEST_CORE_BASE + "\n\ndef test_clamp_inverted_bounds():\n    assert clamp(7, 4, 2) == 2\n"
SHAPES = "def area(w, h):\n    return w * h\n"
TEST_SHAPES = "from tiny.shapes import area\n\n\ndef test_area():\n    assert area(3, 4) == 12\n\n\ndef test_area_zero():\n    assert area(0, 4) == 0\n"
TEST_DOUBLE = TEST_CORE_FIXED + "\n\ndef test_double_already_works():\n    assert double(4) == 8\n"


def sh(cwd, *argv):
    p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert p.returncode == 0, (argv, p.stderr)
    return p.stdout.strip()


def put(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def commit(repo, msg):
    sh(repo, "git", "add", "-A")
    sh(repo, "git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", msg)
    return sh(repo, "git", "rev-parse", "HEAD")


def make_upstream(work):
    """(repo, base sha, [change shas], end sha)."""
    repo = os.path.join(work, "upstream")
    os.makedirs(repo)
    sh(repo, "git", "init", "-q", "-b", "main")
    put(repo, "tiny/__init__.py", "")
    put(repo, "tiny/core.py", CORE_BASE)
    put(repo, "tiny/tests/__init__.py", "")
    put(repo, "tiny/tests/test_core.py", TEST_CORE_BASE)
    put(repo, ".github/workflows/ci.yml", "name: ci\n")
    base = commit(repo, "base")
    put(repo, "tiny/shapes.py", SHAPES)
    put(repo, "tiny/tests/test_shapes.py", TEST_SHAPES)
    c1 = commit(repo, "Add area (#1)")
    put(repo, "tiny/core.py", CORE_FIXED)
    put(repo, "tiny/tests/test_core.py", TEST_CORE_FIXED)
    c2 = commit(repo, "Fix clamp with equal bounds (#2)")
    put(repo, "tiny/core.py", CORE_FIXED.replace('"""core."""', '"""The core helpers."""'))
    put(repo, "tiny/tests/test_core.py", TEST_DOUBLE)
    c3 = commit(repo, "Docs: core docstring, and a test of double (#3)")
    return repo, base, [c1, c2, c3], c3


def make_fixture(work, repo, base, shas, end):
    """A fixture root shaped like bench/fixture-replay/, pointing at the local upstream."""
    root = os.path.join(work, "fixture-replay")
    os.makedirs(os.path.join(root, "hidden"))
    manifest = {"name": "replay", "title": "tiny", "project": "tiny", "package": "tiny", "cmd_env": "TINY_CMD", "replay": True,
                "repo": repo, "base": base, "end": end, "seed": "seed", "reference": "reference",
                "modules": {"00": "other tests", "01": "pr1", "02": "pr2", "03": "pr3"},
                "brief_head": "# Work on {project}\n\n{n} changes at {base}.", "brief_tail": "That is the queue."}
    put(root, "fixture.json", json.dumps(manifest))
    put(root, "requirements.txt", "")
    put(root, "issues.json", json.dumps([{"sha": s, "pr": i, "title": t, "text": "Please " + t.lower() + "."}
                                         for i, (s, t) in enumerate(zip(shas, ("Add area", "Fix clamp", "Touch docs")), 1)]))
    shutil.copyfile(os.path.join(BENCH, "fixture-replay", "hidden", "run_hidden.py"), os.path.join(root, "hidden", "run_hidden.py"))
    shutil.copyfile(os.path.join(BENCH, "replay.py"), os.path.join(work, "replay.py"))   # the runner finds it two levels up, as in bench/
    return root


def test_classify_tells_behaviour_changes_from_docs_only():
    with workdir() as work:
        repo, base, shas, end = make_upstream(work)
        got = replay.classify(repo, base, end, "tiny")
        assert [c["sha"] for c in got] == shas
        assert [c["behavior"] for c in got] == [True, True, False], "a docstring-only edit is not a behaviour change"
        assert [c["tests"] for c in got] == [1, 1, 1]


def test_build_names_added_tests_per_issue_and_reports_the_drops():
    with workdir() as work:
        repo, base, shas, end = make_upstream(work)
        root = make_fixture(work, repo, base, shas, end)
        cache = os.path.join(work, "cache")
        os.makedirs(cache)
        os.environ["BENCH_REPLAY_PYTHON"] = sys.executable
        doc = replay.build(cache, root=root)
        assert doc["added"] == ["M01:tiny.tests.test_shapes.test_area", "M01:tiny.tests.test_shapes.test_area_zero",
                                "M02:tiny.tests.test_core.test_clamp_inverted_bounds"], doc
        assert doc["regression"] == ["tiny.tests.test_core.test_clamp_inside", "tiny.tests.test_core.test_clamp_swapped"]
        assert list(doc["dropped"]) == ["tiny.tests.test_core.test_double_already_works"], doc["dropped"]
        assert "already passes at the base" in doc["dropped"]["tiny.tests.test_core.test_double_already_works"]
        assert not os.path.exists(os.path.join(root, "seed", ".github")), "workflow files are not committed to a bench repo"
        assert os.path.isfile(os.path.join(root, "seed", "tiny", "core.py")) and os.path.isfile(os.path.join(root, "reference", "tiny", "shapes.py"))
        assert not os.path.exists(os.path.join(root, "seed", "tiny", "shapes.py")), "the seed is the base, not the end"
        with open(os.path.join(root, "brief.md"), encoding="utf-8") as fh:
            brief = fh.read()
        assert "3 changes at" in brief and "## Change 01: Add area" in brief and "## Change 03: Touch docs" in brief
        assert brief.endswith("That is the queue.\n")
        for needle in ("test_area", "hidden"):
            assert needle not in brief, "the brief never names a hidden test"


def test_the_reference_passes_everything_and_the_base_fails_every_added_test():
    with workdir() as work:
        repo, base, shas, end = make_upstream(work)
        root = make_fixture(work, repo, base, shas, end)
        cache = os.path.join(work, "cache")
        os.makedirs(cache)
        os.environ["BENCH_REPLAY_PYTHON"] = sys.executable
        replay.build(cache, root=root)
        ok, problems = replay.selftest(cache, root=root)
        assert ok, problems
        # a one-test-short solution lands strictly between: copy the reference and break clamp
        broken = os.path.join(work, "broken")
        shutil.copytree(os.path.join(root, "reference"), broken)
        put(broken, "tiny/core.py", CORE_BASE)
        out = os.path.join(work, "broken.json")
        res = replay.run_ids(out, repo=broken, root=root, py=sys.executable)
        by = {r["id"]: r["status"] for r in res}
        assert by["M02:tiny.tests.test_core.test_clamp_inverted_bounds"] == "failed"
        assert by["M01:tiny.tests.test_shapes.test_area"] == "passed"
        assert 0 < sum(1 for s in by.values() if s == "passed") < len(by)


def test_grade_py_scores_the_replay_fixture_without_a_build_or_a_fuzz():
    with workdir() as work:
        repo, base, shas, end = make_upstream(work)
        root = make_fixture(work, repo, base, shas, end)
        cache = os.path.join(work, "cache")
        os.makedirs(cache)
        os.environ["BENCH_REPLAY_PYTHON"] = sys.executable
        replay.build(cache, root=root)
        grade = load("t_grade", os.path.join(BENCH, "grade.py"))
        fx = fixtures.Fixture("replay", root, jload(os.path.join(root, "fixture.json")))
        assert fx.replay and fx.modules["01"] == "pr1"
        frag = grade.grade(os.path.join(root, "reference"), fx)
        assert (frag["passed"], frag["failed"], frag["total"]) == (5, 0, 5), frag["details"].get("error")
        assert "fuzz" not in frag and frag["details"]["install"] == "in-place"
        assert frag["modules"] == {"01": {"passed": 2, "total": 2}, "02": {"passed": 1, "total": 1}, "other": {"passed": 2, "total": 2}}, frag["modules"]
        frag = grade.grade(os.path.join(root, "seed"), fx)
        assert (frag["passed"], frag["total"]) == (2, 5)
        assert frag["modules"]["01"]["passed"] == 0 and frag["modules"]["02"]["passed"] == 0


def test_the_runner_speaks_the_list_and_run_protocol():
    with workdir() as work:
        repo, base, shas, end = make_upstream(work)
        root = make_fixture(work, repo, base, shas, end)
        cache = os.path.join(work, "cache")
        os.makedirs(cache)
        os.environ["BENCH_REPLAY_PYTHON"] = sys.executable
        replay.build(cache, root=root)
        runner = os.path.join(root, "hidden", "run_hidden.py")
        out = os.path.join(work, "ids.json")
        subprocess.run([sys.executable, runner, "--list", out], check=True, stdin=subprocess.DEVNULL)
        ids = jload(out)
        assert len(ids) == 5 and ids[0].startswith("M01:")
        env = dict(os.environ, BENCH_REPLAY_REPO=os.path.join(root, "reference"))
        out = os.path.join(work, "res.json")
        subprocess.run([sys.executable, runner, "--run", out], check=True, env=env, stdin=subprocess.DEVNULL)
        res = jload(out)
        assert [r["id"] for r in res] == ids and all(r["status"] == "passed" for r in res)
        assert subprocess.run([sys.executable, runner, "--bogus", out], capture_output=True).returncode == 2
        assert subprocess.run([sys.executable, runner, "--list", ""], capture_output=True).returncode == 2


def cli(*argv, stdout=subprocess.PIPE, env=None, script=None, cwd=None):
    """bench/replay.py (or `script`) run as a user would: (rc, stdout, stderr)."""
    p = subprocess.run([sys.executable, script or os.path.join(BENCH, "replay.py"), *argv], stdin=subprocess.DEVNULL,
                       stdout=stdout, stderr=subprocess.PIPE, text=True, env=env, cwd=cwd)
    return p.returncode, p.stdout, p.stderr


def test_hidden_takes_the_documented_form_hidden_list_out():
    with workdir() as work:
        out = os.path.join(work, "ids.json")
        rc, _, err = cli("hidden", "--list", out)
        assert rc == 0 and err == "", (rc, err)
        ids = jload(out)
        assert ids == replay.list_ids() and ids, "the same ids run_hidden.py --list writes"
        out2 = os.path.join(work, "ids2.json")
        assert cli("hidden", "--list=" + out2)[0] == 0 and jload(out2) == ids
        env = {k: v for k, v in os.environ.items() if k != "BENCH_REPLAY_REPO"}
        rc, _, err = cli("hidden", "--run", os.path.join(work, "res.json"), env=env)
        assert rc == 1 and err.startswith("replay: ") and "BENCH_REPLAY_REPO" in err and err.count("\n") == 1, (rc, err)
        for bad in (("hidden",), ("hidden", "--list", out, "--run", out), ("hidden", "--list")):
            rc, _, err = cli(*bad)
            assert rc == 2 and "Traceback" not in err, (bad, rc, err)


def test_a_failure_is_one_replay_line_and_a_status_never_a_traceback():
    full = "/dev/full"
    with workdir() as work:
        repo, base, shas, end = make_upstream(work)
        missing = os.path.join(work, "missing.json")
        out = os.path.join(work, "x.json")
        runner = os.path.join(BENCH, "fixture-replay", "hidden", "run_hidden.py")
        bad_json = os.path.join(work, "bad.json")
        with open(bad_json, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        # (argv, script, rc, stdout to /dev/full)
        table = [
            (["select", os.path.join(work, "nowhere"), "abc"], None, 1, False),
            (["select", repo, "no-such-ref"], None, 1, False),
            (["issues", repo, missing], None, 1, False),
            (["issues", repo, bad_json], None, 1, False),
            (["hidden", "--list", os.path.join(work, "no-dir", "ids.json")], None, 1, False),
            (["hidden", "--run", out], None, 1, False),
            (["select", repo, base, "--end", end, "--package", "tiny"], None, 1, True),
            (["--list", os.path.join(work, "no-dir", "ids.json")], runner, 1, False),
            (["--list", full], runner, 1, False),
            (["selftest", "--cache="], None, 2, False),
            (["selftest", "--cache", ""], None, 2, False),
            (["build", "--cache="], None, 2, False),
            (["select", repo, base, "--end="], None, 2, False),
            (["select", repo, base, "--package="], None, 2, False),
            (["select", "--", repo, "--upload-pack=x"], None, 2, False),
            (["select", "--", "-C", base], None, 2, False),
            (["issues", repo, "--", "-x"], None, 2, False),
            (["hidden", "--list="], None, 2, False),
            (["hidden", "--run", ""], None, 2, False),
            (["nonsense"], None, 2, False),
        ]
        for argv, script, rc_want, to_full in table:
            if (to_full or full in argv) and not os.path.exists(full):
                continue
            env = {k: v for k, v in os.environ.items() if k != "BENCH_REPLAY_REPO"}
            if to_full:
                with open(full, "w") as sink:
                    rc, _, err = cli(*argv, stdout=sink, env=env)
            else:
                rc, _, err = cli(*argv, env=env, script=script)
            assert rc == rc_want, (argv, rc, err)
            assert "Traceback" not in err and "Exception ignored" not in err, (argv, err)
            if rc_want == 1:
                assert err.startswith("replay: ") and err.count("\n") == 1, (argv, err)
        assert not os.path.exists(os.path.join(work, "no-dir"))


def test_a_closed_pipe_is_quiet_and_a_good_select_still_prints():
    with workdir() as work:
        repo, base, shas, end = make_upstream(work)
        rc, out, err = cli("select", repo, base, "--end", end, "--package", "tiny")
        assert rc == 0 and err == "" and len(out.splitlines()) == 3 and "Add area" in out, (rc, out, err)
        p = subprocess.Popen([sys.executable, os.path.join(BENCH, "replay.py"), "select", repo, base, "--end", end, "--package", "tiny"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
        p.stdout.close()
        err = p.stderr.read().decode()
        p.stderr.close()
        p.wait()
        assert "Traceback" not in err and "Exception ignored" not in err, err


def test_archive_extracts_without_a_tar_binary_and_names_a_bad_rev():
    with workdir() as work:
        repo, base, shas, end = make_upstream(work)
        dest = os.path.join(work, "tree")
        saved = os.environ["PATH"]
        os.environ["PATH"] = os.path.join(work, "no-bin")   # git is found by the absolute path below, tar by nothing
        try:
            git = shutil.which("git", path=saved)
            orig = replay.subprocess.Popen
            replay.subprocess.Popen = lambda argv, **kw: orig([git] + argv[1:], **kw)
            replay.archive(repo, end, dest)
        finally:
            replay.subprocess.Popen = orig
            os.environ["PATH"] = saved
        assert os.path.isfile(os.path.join(dest, "tiny", "shapes.py")) and not os.path.exists(os.path.join(dest, ".github"))
        try:
            replay.archive(repo, "no-such-rev", os.path.join(work, "t2"))
        except RuntimeError as exc:
            assert "git archive no-such-rev" in str(exc) and "\n" not in str(exc), str(exc)
        else:
            raise AssertionError("a bad rev must raise")


def test_rmtree_removes_a_read_only_tree():
    with workdir() as work:
        d = os.path.join(work, "ro", "sub")
        os.makedirs(d)
        f = os.path.join(d, "f.txt")
        with open(f, "w") as fh:
            fh.write("x")
        os.chmod(f, 0o444)
        replay.rmtree(os.path.join(work, "ro"))
        assert not os.path.exists(os.path.join(work, "ro"))
        replay.rmtree(os.path.join(work, "never-there"), ignore_errors=True)


def test_a_pytest_that_wrote_no_results_is_an_error_when_building_not_an_empty_grade():   # #1297
    with workdir() as work:
        xml = os.path.join(work, "r.xml")
        args = (sys.executable, work, "tiny", xml)
        assert replay.run_pytest(*args, targets=["--no-such-option"]) == {}, "grading is lenient: a repo that breaks pytest is 'did not run'"
        try:
            replay.run_pytest(*args, targets=["--no-such-option"], strict=True)
        except RuntimeError as exc:
            assert "wrote no results" in str(exc), exc
        else:
            raise AssertionError("a build with no pytest results must not pass as '0 added, 0 regression'")


def test_one_test_file_that_cannot_import_does_not_stop_the_others_without_xdist():   # #1297 (winsma has no xdist)
    with workdir() as work:
        tree = os.path.join(work, "tree")
        put(tree, "tiny/__init__.py", "")
        put(tree, "tiny/tests/__init__.py", "")
        put(tree, "tiny/tests/test_ok.py", "def test_fine():\n    assert True\n")
        put(tree, "tiny/tests/test_bad.py", "from tiny.missing import x\n\n\ndef test_x():\n    assert x\n")
        got = replay.run_pytest(sys.executable, tree, "tiny", os.path.join(work, "r.xml"), workers=1, strict=True)
        assert got.get("tiny.tests.test_ok.test_fine") == "passed", got
        assert got.get("tiny.tests.test_bad") == "error" or "error" in got.values(), got


def test_split_ids_is_the_whole_rule():
    a = {"t.a": "passed", "t.b": "failed", "t.c": "passed"}
    b = {"t.a": "passed", "t.b": "failed", "t.c": "passed", "t.new": "failed", "t.new2": "passed", "t.bad": "failed"}
    c = {"t.a": "passed", "t.b": "passed", "t.c": "failed", "t.new": "passed", "t.new2": "passed", "t.bad": "failed"}
    added, regression, dropped = replay.split_ids(a, b, c)
    assert (added, regression) == (["t.b", "t.new"], ["t.a"]), (added, regression)
    assert sorted(dropped) == ["t.bad", "t.c", "t.new2"], dropped


def test_withhold_takes_every_hidden_test_name_out_of_the_brief():
    replay = load("replay", os.path.join(ROOT, "bench", "replay.py"))
    text = "Added `test_edgeless_subgraph_with_edge_match` and test_other_long_name_here, kept test_short."
    out = replay.withhold(text, ["pkg.tests.test_x.TestA.test_edgeless_subgraph_with_edge_match[1]", "pkg.tests.test_x.test_other_long_name_here"])
    assert "test_edgeless" not in out and "test_other_long" not in out, out
    assert out.count(replay.WITHHELD) == 2 and "test_short" in out, out


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception as exc:   # noqa: BLE001
                fails += 1
                print("FAIL", name, "-", repr(exc)[:400])
    sys.exit(1 if fails else 0)
