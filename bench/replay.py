#!/usr/bin/env python3
"""bench/replay.py — the upstream-replay fixture (PRD #1272): one real open-source Python project, replayed.

The fixture is `bench/fixture-replay/`: a pinned BASE commit of an upstream project (networkx), the next N upstream
changes handed over as issue texts in order (`issues.json`, rendered into `brief.md`), and as hidden tests the tests those
changes added or changed plus the project's whole existing suite (regressions). The reference is upstream at the END
commit. Everything upstream is fetched by pinned sha, never committed: `seed/` (the base tree an arm starts from) and
`reference/` (the end tree) are built here and ignored by git.

    bench/replay.py select REPO BASE [--end REF]     # classify the commits after BASE: behaviour change, tests, docs only
    bench/replay.py build  [--cache DIR]             # clone, seed/, reference/, hidden/files, hidden/expected.json.gz, brief.md
    bench/replay.py rebrief                          # brief.md again from issues.json, naming no hidden test
    bench/replay.py selftest [--cache DIR]           # the reference passes every hidden test; the base fails every added one
    bench/replay.py hidden --list OUT | --run OUT    # the runner bench/grade.py calls (the run_hidden.py protocol)

HIDDEN TESTS (build). Three pytest runs, each over the whole suite: A = base tree as it is, B = base tree with the end
tree's test files laid over it, C = the end tree. A test id is
    added       when it passes at C and (does not pass at A, or fails at B)         -> must FAIL at B, else dropped
    regression  when it passes at A, B and C                                          -> must keep passing
    dropped     when it fails or is skipped at C, or is new but already passes at B  -> listed in expected.json.gz, with why
Added ids are named `M<NN>:<pytest id>` (NN = the issue that added the test function, `00` when no issue claims it), so
bench/grade.py's per-module scores are per-issue scores; regression ids are the plain pytest id (module "other").

SELFTEST. The reference (end tree) must pass 100% of the hidden tests (added and regression) and the base tree must fail
every added one: the same shape as test/test_bench_fixture.sh, run through bench/grade.py. Needs the network and a few
minutes; `test/test_bench_replay.py` runs the same code on a tiny synthetic upstream, offline. Stdlib only (the project's
own test requirements are installed into a venv by `ensure_python`).
"""
import argparse, ast, gzip, json, os, re, shutil, stat, subprocess, sys, tarfile, tempfile, time, xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE = os.path.join(HERE, "fixture-replay")
TEST_TIMEOUT_S = 120
STATUSES = ("passed", "failed", "error", "skipped")
ADDED_RE = re.compile(r"^M(\d\d):(.*)$", re.S)


# --- git helpers --------------------------------------------------------------------
def git(repo, *args, check=True):
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if check and p.returncode:
        raise RuntimeError("git %s: %s" % (" ".join(args), p.stderr.strip()[:300]))
    return p.stdout


def rmtree(path, ignore_errors=False):
    """shutil.rmtree that survives Windows: a read-only file is made writable and retried, and a file another process still
    holds open (PermissionError) is retried for a few seconds. POSIX removes in one pass, as shutil.rmtree does."""
    def fix(func, p, _exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)
    kw = {"onexc": fix} if sys.version_info >= (3, 12) else {"onerror": fix}
    tries = 8 if os.name == "nt" else 1
    for i in range(tries):
        try:
            shutil.rmtree(path, **kw)
            return
        except OSError as exc:
            if i == tries - 1 or isinstance(exc, FileNotFoundError):
                if ignore_errors:
                    return
                raise
            time.sleep(0.25 * (i + 1))


def archive(repo, rev, dest):
    """The tree of `rev` in `dest` (no .git). Extracted with tarfile: no `tar` binary (Windows' bsdtar reads \\.\tape0 when it
    is not told `-f -`), and a symlink the platform cannot create is skipped."""
    rmtree(dest, ignore_errors=True)
    os.makedirs(dest)
    with subprocess.Popen(["git", "-C", repo, "archive", rev], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                          stderr=subprocess.PIPE) as proc:
        try:
            with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
                for member in tf:
                    try:
                        tf.extract(member, dest, **({"filter": "tar"} if hasattr(tarfile, "tar_filter") else {}))
                    except OSError:
                        if os.name != "nt" or not (member.issym() or member.islnk()):
                            raise
            while proc.stdout.read(65536):   # the archive's padding: git must not block on a pipe nobody reads
                pass
            torn = None
        except tarfile.TarError as exc:
            proc.kill()
            torn = exc
        except BaseException:
            proc.kill()
            raise
        err = " ".join(proc.stderr.read().decode("utf-8", "replace").split())[:300]
    if torn or proc.returncode:
        raise RuntimeError("git archive %s failed: %s" % (rev, err or torn or "exit %s" % proc.returncode))
    for base, dirs, names in os.walk(dest):   # a link that points nowhere cannot be copied or committed: drop it
        for n in dirs + names:
            full = os.path.join(base, n)
            if os.path.islink(full) and not os.path.exists(full):
                os.unlink(full)
    rmtree(os.path.join(dest, ".github"), ignore_errors=True)   # a private bench repo takes no workflow files


def is_test_path(path, package):
    """A file the hidden tests own: tests under the package, its conftest, and their data."""
    return path.startswith(package + "/") and ("/tests/" in path or path.endswith("/conftest.py") or path.endswith("conftest.py"))


# --- select -------------------------------------------------------------------------
def _strip_docstrings(src):
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)) and node.body \
                and isinstance(node.body[0], ast.Expr) and isinstance(getattr(node.body[0], "value", None), ast.Constant) \
                and isinstance(node.body[0].value.value, str):
            node.body = node.body[1:] or [ast.Pass()]
    return ast.dump(tree)


def classify(repo, base, end, package):
    """[{sha, date, title, src, tests, behavior}] for the first-parent commits base..end, oldest first. `behavior`: a
    non-test source file's code (not just its docstrings or comments) changed."""
    out = []
    for line in git(repo, "log", "%s..%s" % (base, end), "--first-parent", "--reverse", "--format=%H %cs %s").splitlines():
        sha, date, title = line.split(" ", 2)
        files = git(repo, "diff", "--name-only", sha + "^", sha, "--", package).split()
        tests = [f for f in files if is_test_path(f, package)]
        src = [f for f in files if f.endswith(".py") and f not in tests]
        behavior = any(_strip_docstrings(git(repo, "show", "%s^:%s" % (sha, f), check=False))
                       != _strip_docstrings(git(repo, "show", "%s:%s" % (sha, f), check=False)) for f in src)
        out.append({"sha": sha, "date": date, "title": title, "src": len(src), "tests": len(tests), "behavior": behavior})
    return out


# --- the project's environment and pytest ------------------------------------------
def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def ensure_python(cache):
    """A python with the project's test requirements (fixture-replay/requirements.txt): $BENCH_REPLAY_PYTHON, else a
    venv in the cache made once (uv when there is one, else venv + pip)."""
    if os.environ.get("BENCH_REPLAY_PYTHON"):
        return os.environ["BENCH_REPLAY_PYTHON"]
    venv = os.path.join(cache, "venv")
    py = os.path.join(venv, "Scripts" if os.name == "nt" else "bin", "python")
    marker = os.path.join(venv, ".requirements-installed")
    req = os.path.join(FIXTURE, "requirements.txt")
    want = _read(req) if os.path.isfile(req) else ""
    if os.path.isfile(py) and os.path.isfile(marker) and _read(marker) == want:
        return py
    rmtree(venv, ignore_errors=True)
    os.makedirs(cache, exist_ok=True)
    uv = shutil.which("uv")
    if uv:
        subprocess.run([uv, "venv", "-q", venv, "--python", sys.executable], check=True)
        install = [uv, "pip", "install", "-q", "--python", py, "-r", req]
    else:
        subprocess.run([sys.executable, "-m", "venv", venv], check=True)
        install = [py, "-m", "pip", "install", "-q", "-r", req]
    if want.strip():
        subprocess.run(install, check=True)
    with open(marker, "w", encoding="utf-8") as fh:
        fh.write(want)
    return py


def run_pytest(py, tree, package, out_xml, targets=None, workers=4, timeout=3000, strict=False):
    """Run the project's tests in `tree`; {id: status} with id = junit classname + "." + name."""
    argv = [py, "-m", "pytest"] + (targets or [package]) + ["-q", "-p", "no:cacheprovider", "-o", "addopts=",
                                                             "--junitxml", out_xml, "--no-header", "-W", "ignore",
                                                             "--continue-on-collection-errors"]   # a test file that cannot import (the base lacks the module it tests) must not stop the others: without xdist pytest aborts the whole run on one (#1297)
    if workers > 1 and subprocess.run([py, "-c", "import xdist"], capture_output=True).returncode == 0:
        argv += ["-n", str(workers)]
    if subprocess.run([py, "-c", "import pytest_timeout"], capture_output=True).returncode == 0:
        argv += ["--timeout", str(TEST_TIMEOUT_S)]   # a test that never ends (an upstream bug at the base) fails, it does not hang the grade
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "PYTEST_ADDOPTS")}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=tree)
    p = subprocess.run(argv, cwd=tree, env=env, timeout=timeout, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT)   # a red suite is data, not an error: the XML says which
    if os.environ.get("BENCH_REPLAY_DEBUG"):   # the pytest output of every run, for a host where a build gives an unexpected split (#1297)
        sys.stderr.write("[replay debug] %s (rc %s) in %s\n%s\n" % (" ".join(argv), p.returncode, tree, p.stdout.decode("utf-8", "replace")[-3000:]))
    if strict and not os.path.isfile(out_xml):   # build only (a graded repo that breaks pytest is "did not run", not an error): no XML = pytest never ran (not installed in `py`, a bad option): an empty grade would pass as "nothing added" (#1297)
        raise RuntimeError("pytest wrote no results with %s (rc %s): %s" % (py, p.returncode, p.stdout.decode("utf-8", "replace").strip()[-400:]))
    return parse_junit(out_xml)


def parse_junit(path):
    res = {}
    if not os.path.isfile(path):
        return res
    for case in ET.parse(path).getroot().iter("testcase"):
        tid = ".".join(x for x in (case.get("classname"), case.get("name")) if x)
        kids = {c.tag for c in case}
        res[tid] = "failed" if "failure" in kids else "error" if "error" in kids else "skipped" if "skipped" in kids else "passed"
    return res


def func_of(test_id):
    """The test function name of an id: the last dotted part, without its parameters."""
    return re.split(r"\[", test_id, maxsplit=1)[0].rsplit(".", 1)[-1]


def file_of(test_id, package):
    parts = re.split(r"\[", test_id, maxsplit=1)[0].split(".")
    mods = [i for i, p in enumerate(parts) if p.startswith("test_")]
    return "/".join(parts[:mods[0] + 1]) + ".py" if mods else None


def owners(repo, shas, package):
    """({(file, function): NN}, {file: NN}): the issue whose commit added each test function, and the first issue whose
    commit touched each test file (for a test that was there before but fails until its file's new imports resolve)."""
    own, by_file = {}, {}
    for nn, sha in shas:
        diff = git(repo, "diff", "-U0", sha + "^", sha, "--", package, check=False)
        cur = None
        for line in diff.splitlines():
            if line.startswith("+++ b/"):
                cur = line[6:]
                if is_test_path(cur, package):
                    by_file.setdefault(cur, nn)
            m = re.match(r"^\+\s*(?:async\s+)?def (test\w*)\(", line)
            if m and cur and is_test_path(cur, package):
                own.setdefault((cur, m.group(1)), nn)
    return own, by_file


def name_added(ids, owned, package):
    """`M<NN>:<id>` for each added id: NN is the issue that added the test function, else the first one to touch its
    file, else 00."""
    own, by_file = owned
    out = []
    for tid in ids:
        f = file_of(tid, package)
        out.append("M%s:%s" % (own.get((f, func_of(tid))) or by_file.get(f) or "00", tid))
    return sorted(out)


# --- build --------------------------------------------------------------------------
def load_manifest(root=FIXTURE):
    with open(os.path.join(root, "fixture.json"), encoding="utf-8") as fh:
        return json.load(fh)


def split_ids(a, b, c):
    """(added, regression, dropped{id: why}) from the status maps of runs A (base), B (base + end tests), C (end)."""
    added, regression, dropped = [], [], {}
    for tid, st in c.items():
        if st != "passed":
            dropped[tid] = "does not pass at the end commit (%s)" % st
        elif a.get(tid) == "passed" and b.get(tid) == "passed":
            regression.append(tid)
        elif b.get(tid) == "passed":
            dropped[tid] = "new, but already passes at the base commit: it tests nothing the changes add"
        else:
            added.append(tid)
    return sorted(added), sorted(regression), dropped


def write_hidden(root, added, regression, dropped, own, package, files_from):
    """hidden/files (the end tree's test files), hidden/expected.json.gz: ids named as the runner lists them."""
    hidden = os.path.join(root, "hidden")
    rmtree(os.path.join(hidden, "files"), ignore_errors=True)
    for rel in files_from:
        dest = os.path.join(hidden, "files", rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copyfile(os.path.join(root, "reference", rel), dest)
    doc = {"added": name_added(added, own, package), "regression": regression,
           "dropped": {k: dropped[k] for k in sorted(dropped)}}
    with gzip.open(os.path.join(hidden, "expected.json.gz"), "wt", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=0, sort_keys=True)
    return doc


def test_files_between(repo, base, end, package):
    return [f for f in git(repo, "diff", "--name-only", "--diff-filter=AMR", base, end, "--", package).split()
            if is_test_path(f, package)]


def clean_body(body):
    """A PR body as the change request's prose: template comments, checklists and bot lines out."""
    body = re.sub(r"<!--.*?-->", "", body or "", flags=re.S)
    keep = []
    for line in body.replace("\r", "").splitlines():
        if re.match(r"^\s*[-*]\s*\[[ xX]\]", line) or re.match(r"^\s*(closes|fixes|resolves)\s+#\d+\s*\.?\s*$", line, re.I):
            continue
        keep.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(keep)).strip()


def new_names(repo, sha, package):
    """The public functions and classes a change adds to non-test source: [signature line], so the text can name what
    the hidden tests call (a request for `magnetic_laplacian_matrix` says what to call it)."""
    out = []
    diff = git(repo, "diff", "-U0", sha + "^", sha, "--", package, check=False)
    cur = None
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            cur = line[6:]
        m = re.match(r"^\+(?:async\s+)?(def|class)\s+([A-Za-z][A-Za-z0-9_]*)\b(.*)$", line)
        if m and cur and cur.endswith(".py") and not is_test_path(cur, package) and not m.group(2).startswith("test"):
            mod = cur[:-3].replace("/", ".")
            if line.startswith("+" + m.group(1)):   # top level only: methods are indented
                out.append("`%s.%s` (%s)" % (mod, m.group(2), "class" if m.group(1) == "class" else "function"))
    return sorted(set(out))


def compose_issues(repo, prs, package):
    """issues.json from the merged-PR records of the window (`prs`: sha, pr, title, body, in order)."""
    issues = []
    for pr in prs:
        title = re.sub(r"\s*\(#\d+\)\s*$", "", pr["title"]).strip()
        text = clean_body(pr.get("body"))
        names = new_names(repo, pr["sha"], package)
        if names:
            text += ("\n\n" if text else "") + "This adds: " + ", ".join(names) + "."
        issues.append({"sha": pr["sha"], "pr": pr["pr"], "title": title, "text": text or title})
    return issues


def render_brief(manifest, issues):
    head = manifest["brief_head"].format(project=manifest["project"], n=len(issues), base=manifest["base"][:10])
    parts = [head.rstrip("\n"), ""]
    for i, it in enumerate(issues, 1):
        parts += ["## Change %02d: %s" % (i, it["title"]), "", it["text"].strip(), ""]
    parts.append(manifest["brief_tail"].rstrip("\n"))
    return "\n".join(parts) + "\n"


WITHHELD = "(test name withheld)"


def withhold(text, test_ids):
    """`text` with the name of every hidden test it mentions replaced: upstream PR texts name the tests they add, and the
    brief must not name a test the agents are graded on."""
    names = {func_of(t) for t in test_ids}
    for n in sorted((n for n in names if len(n) > 12), key=len, reverse=True):
        text = re.sub(r"`?\b%s\b`?" % re.escape(n), WITHHELD, text)
    return text


def write_brief(root, m, issues, test_ids):
    with open(os.path.join(root, "brief.md"), "w", encoding="utf-8") as fh:
        fh.write(withhold(render_brief(m, issues), test_ids))


def rebrief(root=FIXTURE):
    """Rewrite brief.md from issues.json and the committed expected ids, without rebuilding anything."""
    m = load_manifest(root)
    with open(os.path.join(root, "issues.json"), encoding="utf-8") as fh:
        issues = json.load(fh)
    write_brief(root, m, issues, [plain_id(t) for t in expected(root)["added"]])


def build(cache, root=FIXTURE, keep_tests=False):
    m = load_manifest(root)
    package = m["package"]
    repo = os.path.join(cache, "repo")
    if not os.path.isdir(os.path.join(repo, ".git")):
        subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout", m["repo"], repo], check=True)
    for rev in (m["base"], m["end"]):
        if subprocess.run(["git", "-C", repo, "cat-file", "-e", rev], capture_output=True).returncode:
            subprocess.run(["git", "-C", repo, "fetch", "-q", "origin", rev], check=True)
    archive(repo, m["base"], os.path.join(root, "seed"))
    archive(repo, m["end"], os.path.join(root, "reference"))
    with open(os.path.join(root, "issues.json"), encoding="utf-8") as fh:
        issues = json.load(fh)
    py = ensure_python(cache)
    work = tempfile.mkdtemp(prefix="replay-build-", dir=cache)
    try:
        files = test_files_between(repo, m["base"], m["end"], package)
        seed_b = os.path.join(work, "base-plus-tests")
        shutil.copytree(os.path.join(root, "seed"), seed_b)
        for rel in files:
            os.makedirs(os.path.dirname(os.path.join(seed_b, rel)), exist_ok=True)
            shutil.copyfile(os.path.join(root, "reference", rel), os.path.join(seed_b, rel))
        a = run_pytest(py, os.path.join(root, "seed"), package, os.path.join(work, "a.xml"), strict=True)
        b = run_pytest(py, seed_b, package, os.path.join(work, "b.xml"), strict=True)
        c = run_pytest(py, os.path.join(root, "reference"), package, os.path.join(work, "c.xml"), strict=True)
        added, regression, dropped = split_ids(a, b, c)
        own = owners(repo, [("%02d" % i, it["sha"]) for i, it in enumerate(issues, 1)], package)
        doc = write_hidden(root, added, regression, dropped, own, package, files)
        write_brief(root, m, issues, added)
    finally:
        rmtree(work, ignore_errors=True)
    print("replay: %d issues, %d test files, %d added, %d regression, %d dropped" %
          (len(issues), len(files), len(doc["added"]), len(doc["regression"]), len(doc["dropped"])))
    return doc


def ensure(fx, cache=None):
    """Build the fixture's seed (and reference) when they are not there yet: `fx` is bench/fixtures.py's Fixture."""
    if os.path.isdir(fx.seed) and os.listdir(fx.seed):
        return
    cache = cache or default_cache()
    os.makedirs(cache, exist_ok=True)
    build(cache, root=fx.dir)


def default_cache():
    return os.environ.get("BENCH_REPLAY_CACHE") or os.path.join(os.path.expanduser("~"), ".cache", "harness-bench-replay")


# --- the runner bench/grade.py calls ------------------------------------------------
def expected(root=FIXTURE):
    with gzip.open(os.path.join(root, "hidden", "expected.json.gz"), "rt", encoding="utf-8") as fh:
        return json.load(fh)


def plain_id(tid):
    m = ADDED_RE.match(tid)
    return m.group(2) if m else tid


def list_ids(root=FIXTURE):
    doc = expected(root)
    return doc["added"] + doc["regression"]


def run_ids(out, repo=None, root=FIXTURE, py=None, cache=None):
    """Lay the hidden test files over a COPY of the arm's repo, run the suite, and report one entry per expected id."""
    m = load_manifest(root)
    repo = repo or os.environ.get("BENCH_REPLAY_REPO")
    if not repo:
        raise RuntimeError("BENCH_REPLAY_REPO is not set: say which repo the hidden tests run against")
    py = py or ensure_python(cache or default_cache())
    work = tempfile.mkdtemp(prefix="replay-grade-")
    try:
        tree = os.path.join(work, "tree")
        shutil.copytree(repo, tree, symlinks=True, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
        files = os.path.join(root, "hidden", "files")
        for base, _, names in os.walk(files):
            for n in names:
                rel = os.path.relpath(os.path.join(base, n), files)
                os.makedirs(os.path.dirname(os.path.join(tree, rel)), exist_ok=True)
                shutil.copyfile(os.path.join(base, n), os.path.join(tree, rel))
        got = run_pytest(py, tree, m["package"], os.path.join(work, "r.xml"))
    finally:
        rmtree(work, ignore_errors=True)
    results = []
    for tid in list_ids(root):
        st = got.get(plain_id(tid), "missing")
        results.append({"id": tid, "status": "passed" if st == "passed" else "failed",
                        "message": "" if st == "passed" else "did not run" if st == "missing" else st})
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(results, fh)
    return results


def runner_main(argv, root=FIXTURE):
    """run_hidden.py's protocol (bench/grade.py run_runner): `--list OUT` the ids, `--run OUT` their results."""
    if len(argv) < 2 or argv[0] not in ("--list", "--run") or not argv[1]:
        print("usage: run_hidden.py --list OUT | --run OUT [--phase P]", file=sys.stderr)
        return 2
    if argv[0] == "--list":
        with open(argv[1], "w", encoding="utf-8") as fh:
            json.dump(list_ids(root), fh)
        return 0
    run_ids(argv[1], root=root)
    return 0


# --- selftest -----------------------------------------------------------------------
def selftest(cache, root=FIXTURE):
    """(ok, [problem]): the reference passes every hidden test, the base fails every added one."""
    m = load_manifest(root)
    doc = expected(root)
    py = ensure_python(cache)
    problems = []
    for name, expect_pass in (("reference", True), ("seed", False)):
        out = os.path.join(cache, "selftest-%s.json" % name)
        res = run_ids(out, repo=os.path.join(root, name), root=root, py=py)
        by = {r["id"]: r["status"] for r in res}
        if expect_pass:
            bad = [i for i, s in by.items() if s != "passed"]
            if bad:
                problems.append("the reference fails %d of %d hidden tests, e.g. %s" % (len(bad), len(by), bad[:3]))
        else:
            ok = [i for i in doc["added"] if by.get(i) == "passed"]
            if ok:
                problems.append("the base passes %d added tests, e.g. %s" % (len(ok), ok[:3]))
            reg = [i for i in doc["regression"] if by.get(i) != "passed"]
            if reg:
                problems.append("the base fails %d regression tests, e.g. %s" % (len(reg), reg[:3]))
    print("replay selftest: %s (%d added, %d regression hidden tests, %s)" %
          ("ok" if not problems else "FAILED", len(doc["added"]), len(doc["regression"]), m["project"]))
    for p in problems:
        print("  " + p, file=sys.stderr)
    return not problems, problems


def _arg(value):
    """A repo, ref, package or file argument: not empty, and not a flag git or a file open could take for an option."""
    if not value or value.startswith("-"):
        raise argparse.ArgumentTypeError("%r is not a usable value (empty, or it starts with '-')" % value)
    return value


def _dir(value):
    """A cache directory: not empty; absolute, so `git clone URL <cache>/repo` never reads it as an option."""
    if not value:
        raise argparse.ArgumentTypeError("the cache directory is empty")
    return os.path.abspath(value)


def _parser():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("select"); s.add_argument("repo", type=_arg); s.add_argument("base", type=_arg)
    s.add_argument("--end", default="origin/main", type=_arg)
    s.add_argument("--package", default="networkx", type=_arg)
    for name in ("build", "selftest"):
        p = sub.add_parser(name)
        p.add_argument("--cache", default=default_cache(), type=_dir)
    i = sub.add_parser("issues"); i.add_argument("repo", type=_arg); i.add_argument("prs", type=_arg)
    i.add_argument("--package", default="networkx", type=_arg)
    sub.add_parser("rebrief")
    h = sub.add_parser("hidden", help="the runner protocol: hidden --list OUT | --run OUT")
    g = h.add_mutually_exclusive_group(required=True)
    g.add_argument("--list", metavar="OUT", type=_arg, help="write the hidden test ids to OUT")
    g.add_argument("--run", metavar="OUT", type=_arg, help="run the hidden tests, write their results to OUT")
    return ap


def _main(argv=None):
    a = _parser().parse_args(argv)
    if a.cmd == "select":
        for i, c in enumerate(classify(a.repo, a.base, a.end, a.package)):
            print(i, c["sha"][:8], c["date"], "B" if c["behavior"] else ".", "T" if c["tests"] else ".", c["title"][:80])
        return 0
    if a.cmd == "issues":
        with open(a.prs, encoding="utf-8") as fh:
            doc = compose_issues(a.repo, json.load(fh), a.package)
        with open(os.path.join(FIXTURE, "issues.json"), "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
        print("replay: %d issues written" % len(doc))
        return 0
    if a.cmd == "build":
        os.makedirs(a.cache, exist_ok=True)
        build(a.cache)
        return 0
    if a.cmd == "rebrief":
        rebrief()
        return 0
    if a.cmd == "selftest":
        os.makedirs(a.cache, exist_ok=True)
        return 0 if selftest(a.cache)[0] else 1
    return runner_main(["--list", a.list] if a.list else ["--run", a.run])


def _mute_stdout():
    """Point stdout at the null device, so what its buffer still holds is not flushed (and reported) again at exit."""
    try:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    except (OSError, ValueError, AttributeError):
        pass


def cli(fn, *args, **kw):
    """fn(*args) as a command: its return code; an error a user can cause (a git or file failure, a stdout that cannot be
    written, a bad json file) is one `replay: ...` line on stderr and status 1, never a traceback. A closed pipe is quiet."""
    try:
        rc = fn(*args, **kw)
        sys.stdout.flush()
        return rc
    except BrokenPipeError:
        _mute_stdout()
        return 1
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        if _stdout_failed():
            _mute_stdout()
        msg = " ".join(str(exc).split())[:400] or type(exc).__name__
        if isinstance(exc, KeyError):
            msg = "missing key %s" % msg
        print("replay: %s" % msg, file=sys.stderr)
        return 1


def _stdout_failed():
    try:
        sys.stdout.flush()
        return False
    except (OSError, ValueError):
        return True


def main(argv=None):
    return cli(_main, argv)


if __name__ == "__main__":
    sys.exit(main())
