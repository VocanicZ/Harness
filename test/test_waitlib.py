"""test_waitlib.py — #1066: scripts/waitlib.py, the wait spec an engine-owned wait is made of. No network, no tmux, no lane:
real detached jobs and real files. A spec names a condition (a pid exits, a file appears, a regex appears in a log from now on,
the winsma queue, the usage limit) and a deadline; `fire` takes it exactly once and prints the message the engine resumes the
lane with (`wait done: <condition>, rc=<n>, log tail: …`)."""
import json, os, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
WAITLIB = os.path.join(ROOT, "scripts", "waitlib.py")

FAILS = []
RUN = 0


def check(cond, msg):
    global RUN
    RUN += 1
    if cond:
        print(f"  ok: {msg}")
    else:
        print(f"  FAIL: {msg}")
        FAILS.append(msg)


tmp = tempfile.mkdtemp(prefix="waitlib-")
SPEC = os.path.join(tmp, "lane.wait")
env = {k: v for k, v in os.environ.items() if not k.startswith("HARNESS_") and k != "TMPDIR"}   # a lane's own TMPDIR is a reaped dir (#1275)
env["HARNESS_WAIT_FILE"] = SPEC
started = []


def wl(*args, check_rc=None):
    p = subprocess.run([sys.executable, WAITLIB, *args], capture_output=True, text=True, env=env, timeout=60)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def spec():
    with open(SPEC, encoding="utf-8") as f:
        return json.load(f)


class Sleeper:
    """A 60 s process whose .pid is the kind waitlib's --pid takes. On Windows that is an MSYS pid (portable.pid_alive reads it through
    /proc/<pid>/winpid, #1280), not the native pid Popen reports, so the sleeper is started by Git's bash: `sleep 60 & echo $!`."""
    def __init__(self):
        if sys.platform == "win32":
            self.p = subprocess.Popen([shutil.which("bash") or "bash", "-c", "sleep 60 & echo $!; wait"], stdout=subprocess.PIPE, text=True)
            self.pid = int(self.p.stdout.readline())
        else:
            self.p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            self.pid = self.p.pid

    def kill(self):
        if sys.platform == "win32":
            subprocess.run([shutil.which("bash") or "bash", "-c", 'kill "$1" 2>/dev/null; true', "_", str(self.pid)])
        self.p.kill()

    def wait(self):
        self.p.wait()
        if sys.platform == "win32":   # the MSYS process can outlive its parent's death by a moment
            end = time.time() + 10
            while time.time() < end and portable_alive(self.pid):
                time.sleep(0.1)


def portable_alive(pid):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import portable
    return portable.pid_alive(pid)


def wait_until(pred, secs=15):
    end = time.time() + secs
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


print("== run: a detached job, its exit code, its log tail ==")
log = os.path.join(tmp, "job.log")
rc, out, _ = wl("run", "--deadline-s", "1800", "--log", log, "--", sys.executable, "-c",
                "import sys,time; print('start'); sys.stdout.flush(); time.sleep(1.2); print('all green'); sys.exit(3)")
check(rc == 0 and "wait set:" in out and "End your turn now" in out, "run prints that the wait is set and tells the lane to end its turn")
s = spec()
check(s["cond"] == "pid" and s["resume"] == "inject" and s["rc_file"] == log + ".rc" and s["log"] == log, "the spec is a pid wait on the job, with its log and rc file")
check(1790 < s["deadline"] - s["created"] <= 1800, "…and a deadline 1800 seconds out")
rc, out, _ = wl("check")
check(rc == 1 and json.loads(out)["done"] is False, "while the job runs, check says pending (exit 1)")
rc, out, _ = wl("fire")
check(rc == 1 and out == "", "…and fire takes nothing and prints nothing")
check(os.path.exists(SPEC), "…the spec stays")
check(wait_until(lambda: wl("check")[0] == 0), "the job exits: check says done (exit 0)")
c = json.loads(wl("check")[1])
check(c["rc"] == 3 and "all green" in c["tail"], "…with the job's exit code and its log tail")
rc, msg, _ = wl("fire")
check(rc == 0 and msg.startswith("wait done: pid ") and " exited, rc=3, log tail: start | all green" in msg,
      "fire prints `wait done: <condition>, rc=<n>, log tail: …`")
check(not os.path.exists(SPEC), "…and takes the spec")
rc, out, _ = wl("fire")
check(rc == 2 and out == "", "a second fire finds nothing: the lane is resumed once")

print("== fire is atomic: of many callers exactly one gets the message ==")
rc, _, _ = wl("set", "--deadline-s", "60", "--path", os.path.join(tmp, "go"))
open(os.path.join(tmp, "go"), "w").close()
with ThreadPoolExecutor(8) as ex:
    res = list(ex.map(lambda _: wl("fire"), range(8)))
check(sum(1 for r in res if r[0] == 0) == 1 and sum(1 for r in res if r[0] == 2) == 7, "one of eight concurrent fires wins, the others find no spec")
if sum(1 for r in res if r[0] == 0) != 1:
    print(f"  (rc/stderr of the eight: {[(r[0], r[2][-120:]) for r in res]})")
# #1295: the claim-file path winsma takes (an NTFS rename is not one-winner), exercised here by forcing it
rc, _, _ = wl("set", "--deadline-s", "60", "--path", os.path.join(tmp, "go"))
_env0 = dict(env)
env["HARNESS_WAIT_FIRE_CLAIM"] = "1"
try:
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(lambda _: wl("fire"), range(8)))
    check(sum(1 for r in res if r[0] == 0) == 1 and sum(1 for r in res if r[0] == 2) == 7, "claim-file fire: one of eight concurrent fires wins, the others find no spec")
    check(not os.path.exists(SPEC + ".claim") and not os.path.exists(SPEC), "…and the claim and the spec are both gone")
    with open(SPEC + ".claim", "w"):
        pass
    wl("set", "--deadline-s", "60", "--path", os.path.join(tmp, "go"))
    check(wl("fire")[0] == 2 and os.path.exists(SPEC), "a claim another fire holds: this one finds no spec to take, and leaves theirs and the spec")
    os.unlink(SPEC + ".claim")
    check(wl("fire")[0] == 0 and not os.path.exists(SPEC), "…released: fire takes the spec")
finally:
    env.clear(); env.update(_env0)

print("== set: pid, path, regex ==")
sleeper = Sleeper()
started.append(sleeper)
rc, out, _ = wl("set", "--deadline-s", "600", "--pid", str(sleeper.pid))
check(rc == 0 and wl("check")[0] == 1, "--pid: pending while the process lives")
sleeper.kill(); sleeper.wait()
check(wl("check")[0] == 0 and "exited" in json.loads(wl("check")[1])["reason"], "--pid: done once it exits")
wl("clear")
flag = os.path.join(tmp, "appears")
wl("set", "--deadline-s", "600", "--path", flag)
check(wl("check")[0] == 1, "--path: pending without the file")
open(flag, "w").close()
check(wl("check")[0] == 0 and "appeared" in json.loads(wl("check")[1])["reason"], "--path: done when the file appears")
wl("clear")
rlog = os.path.join(tmp, "r.log")
with open(rlog, "w") as f:
    f.write("PASS earlier run\n")
wl("set", "--deadline-s", "600", "--regex", r"^PASS .*done$", "--log", rlog)
check(wl("check")[0] == 1, "--regex: a line written BEFORE the spec does not match")
with open(rlog, "a") as f:
    f.write("PASS x\n")
check(wl("check")[0] == 1, "…nor a line that does not match")
with open(rlog, "a") as f:
    f.write("PASS all done\n")
check(wl("check")[0] == 0, "…a matching line appended after it does")
rc, msg, _ = wl("fire")
check(rc == 0 and msg.startswith("wait done: /^PASS .*done$/ matched in ") and msg.endswith("PASS all done"), "…and the message carries the log tail")
rc, _, err = wl("set", "--regex", "x")
check(rc != 0 and "--regex needs --log" in err, "--regex without --log is refused")
rc, _, err = wl("set", "--deadline-s", "10")
check(rc != 0 and "exactly one of" in err, "a spec without a condition is refused")

print("== the deadline ==")
wl("clear")
sleeper = Sleeper()
started.append(sleeper)
wl("set", "--deadline-s", "1", "--pid", str(sleeper.pid))
check(wl("check")[0] == 1, "before the deadline the job is pending")
time.sleep(1.3)
rc, msg, _ = wl("fire")
check(rc == 0 and msg.startswith("wait done: deadline passed (pid ") and ", rc=-, log tail: (empty)" in msg,
      "past it the lane is resumed anyway, naming the deadline, with rc=- and an empty tail")
sleeper.kill(); sleeper.wait()
wl("set", "--pid", "999999", "--deadline-s", "99999999")
check(0 < spec()["deadline"] - spec()["created"] <= 24 * 3600, "no deadline is longer than 24 hours")
wl("set", "--pid", "999999")
check(spec()["deadline"] - spec()["created"] == 6 * 3600, "a spec without one gets 6 hours")
wl("clear")

print("== the conditions the engine judges: winsma, limit ==")
wl("set", "--deadline-s", "600", "--winsma", "77", "--slug", "acme/widget", "--label", "waiting-winsma")
rc, out, _ = wl("check")
check(rc == 3 and json.loads(out)["done"] is False, "winsma: check leaves it to the engine (exit 3)")
check(wl("fire")[0] == 1, "…fire does not take it")
rc, msg, _ = wl("fire", "--satisfied", "#77 is first in the winsma queue")
check(rc == 0 and msg.startswith("wait done: #77 is first in the winsma queue, rc=-,"), "…the engine fires it with its own reason")
until = time.time() + 5
wl("set", "--limit", "--until", str(until), "--account", "acct1", "--what", "usage limit (resets 5pm)")
s = spec()
check(s["cond"] == "limit" and s["not_before"] == until and s["account"] == "acct1" and s["deadline"] == 0, "limit: the spec holds the earliest time and the account, no deadline")
check(wl("check")[0] == 3 and wl("fire")[0] == 1, "…and is the engine's to judge")
check(wl("fields", "cond", "account", "not_before")[1].split("\t")[:2] == ["limit", "acct1"], "fields prints the named fields on one line")
wl("clear")
# #1100: a limit park whose deadline ends before --until would wake the lane into a limit that has not cleared (the spec is
# consumed, the lane idles with none). Refused, and no spec is written; a deadline at or past --until, or none, is fine.
far = time.time() + 3 * 86400
rc, out, err = wl("set", "--limit", "--until", str(far), "--deadline-s", "20")
check(rc != 0 and "must not end before --until" in err and "omit --deadline-s" in err, "limit: a --deadline-s that ends before --until is refused with a clear message")
check(not os.path.exists(SPEC), "…and no spec is written")
rc, _, err = wl("set", "--limit", "--until", str(time.time() + 90000), "--deadline-s", "999999")
check(rc != 0 and "must not end before --until" in err, "…the 24 h cap counts: a deadline clamped to 24 h still ends before an --until further out")
wl("set", "--limit", "--until", str(time.time() + 600), "--deadline-s", "3600")
check(spec()["cond"] == "limit" and spec()["deadline"] > spec()["not_before"], "limit: a deadline past --until is accepted")
wl("clear")
wl("set", "--limit", "--until", str(far))
check(spec()["deadline"] == 0 and spec()["not_before"] == far, "limit: no --deadline-s still parks until the reset")
wl("clear")

print("== the redispatch park (winsma.sh park, #1034) ==")
d = os.path.join(tmp, "run"); os.makedirs(d)
wl("set", "--file", os.path.join(d, "hz-main-i5.wait"), "--winsma", "5", "--resume", "redispatch", "--deadline-s", "600")
wl("set", "--file", os.path.join(d, "hz-main-i6.wait"), "--winsma", "6", "--deadline-s", "600")
wl("set", "--file", os.path.join(d, "hz-main-i7.wait"), "--pid", "999999", "--resume", "redispatch")
rc, out, _ = wl("parked", "--dir", d)
rows = [l.split("\t") for l in out.splitlines()]
check(rc == 0 and [r[1] for r in rows] == ["5"] and int(rows[0][2]) > time.time(), "parked lists the redispatch winsma specs only: issue and deadline")
wl("forget", "--dir", d, "--issue", "5")
check(wl("parked", "--dir", d)[1] == "" and os.path.exists(os.path.join(d, "hz-main-i6.wait")), "forget drops that issue's park and nothing else")

print("== a long wait parks the lane (#1154): the slot is freed, the issue handed back ==")
# a lane's worktree: a clone of a bare origin with its branch pushed; a stub gh records the handoff and the label swap
bare = os.path.join(tmp, "origin.git"); wt = os.path.join(tmp, "wt"); fakebin = os.path.join(tmp, "bin"); GHLOG = os.path.join(tmp, "gh.log")
os.makedirs(fakebin)
with open(os.path.join(fakebin, "gh"), "w") as f:
    f.write('#!/usr/bin/env bash\nprintf "gh %s\\n" "$(printf %s "$*" | tr "\\n" " ")" >> "$GH_LOG"\n')
os.chmod(os.path.join(fakebin, "gh"), 0o755)
genv = {**env, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def git(*a, cwd=None):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, env=genv)


git("init", "-q", "--bare", bare)
git("clone", "-q", bare, wt)
git("checkout", "-q", "-b", "issue/33", cwd=wt)
with open(os.path.join(wt, "f"), "w") as f:
    f.write("x")
git("add", "f", cwd=wt); git("commit", "-q", "-m", "wip", cwd=wt); git("push", "-q", "-u", "origin", "issue/33", cwd=wt)
lane_env = {**env, "PATH": fakebin + os.pathsep + env["PATH"], "GH_LOG": GHLOG, "HARNESS_KIND": "impl", "HARNESS_ISSUE": "33", "HARNESS_REPO": "acme/widget"}


def wl_lane(*args, extra=None):
    p = subprocess.run([sys.executable, WAITLIB, *args], capture_output=True, text=True, env={**lane_env, **(extra or {})}, cwd=wt, timeout=60)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def gh_calls():
    try:
        return open(GHLOG).read().splitlines()
    except OSError:
        return []


reset = time.time() + 20 * 3600
rc, out, err = wl_lane("set", "--limit", "--until", str(reset), "--what", "usage limit (resets Sun 18:00)")
s = spec()
check(rc == 0 and "PARKED" in out, "limit --until 20h away: the lane is parked, and told to do nothing more")
check(s["resume"] == "redispatch" and s["cond"] == "limit" and s["issue"] == 33 and s["slug"] == "acme/widget" and s["label"] == "waiting-quota"
      and s["not_before"] == reset, "…the spec is resume=redispatch, with the issue, slug, label and the reset time")
calls = gh_calls()
check(len(calls) == 2 and calls[0].startswith("gh issue comment 33 -R acme/widget") and "harness-handoff issue=33 branch=issue/33" in open(GHLOG).read(),
      "…a handoff comment (first line the harness-handoff marker) is posted on the issue")
check(calls[1] == "gh issue edit 33 -R acme/widget --add-label waiting-quota --remove-label agent-working",
      "…and agent-working is swapped for waiting-quota in ONE edit")
rows = [l.split("\t") for l in wl("parked", "--dir", tmp)[1].splitlines()]
check([r[1:2] + r[4:] for r in rows] == [["33", "limit", str(int(reset))]], "parked lists it: issue, cond, not-before")
wl("forget", "--dir", tmp, "--issue", "33")
check(not os.path.exists(SPEC), "forget drops a quota park too")

open(GHLOG, "w").close()
rc, out, _ = wl_lane("set", "--limit", "--until", str(time.time() + 1800), "--what", "short")
check(rc == 0 and "PARKED" not in out and spec()["resume"] == "inject" and gh_calls() == [], "a wake 30 minutes away keeps the slot: an inject wait, no label")
rc, out, _ = wl_lane("set", "--limit", "--until", str(reset), "--resume", "inject")
check(rc == 0 and "PARKED" not in out and spec()["resume"] == "inject" and gh_calls() == [], "--resume inject keeps the slot however far the wake is")
rc, out, _ = wl_lane("set", "--limit", "--until", str(reset), extra={"HARNESS_KIND": "review"})
check(rc == 0 and "PARKED" not in out and spec()["resume"] == "inject", "only an implementation lane parks (a review lane keeps its slot)")
rc, out, _ = wl("set", "--limit", "--until", str(reset))
check(rc == 0 and "PARKED" not in out and spec()["resume"] == "inject", "outside a lane (no issue in the environment) nothing parks")
rc, out, _ = wl_lane("set", "--limit", "--until", str(reset), extra={"HARNESS_QUOTA_PARK_MIN_S": str(30 * 3600)})
check(rc == 0 and "PARKED" not in out, "HARNESS_QUOTA_PARK_MIN_S moves the threshold")
rc, out, _ = wl_lane("set", "--pid", "999999", "--deadline-s", "40000")
check(rc == 0 and spec()["resume"] == "inject" and gh_calls() == [], "a pid wait never parks (it can fire at any time; the job is the lane's own)")
rc, out, _ = wl_lane("set", "--path", os.path.join(tmp, "never"))
check(rc == 0 and spec()["resume"] == "inject" and gh_calls() == [], "a file wait with the default deadline does not park (the default is no promise of a long wait)")
rc, out, _ = wl_lane("set", "--path", os.path.join(tmp, "never"), "--deadline-s", "72000")
check(rc == 0 and "PARKED" in out and spec()["cond"] == "file" and spec()["resume"] == "redispatch", "a file wait with a 20h --deadline-s parks")
check(wl("parked", "--dir", tmp)[1].split("\t")[4] == "file", "…and parked reports its cond as file")
wl("forget", "--dir", tmp, "--issue", "33"); open(GHLOG, "w").close()

print("== the park never runs a bare `bash` (#1280): on Windows that is System32's WSL launcher, and every park was refused ==")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import waitlib as _wl   # noqa: E402
_seen, _real_resolve = [], _wl.portable.resolve_argv
_wl.portable.resolve_argv = lambda argv: _seen.append(list(argv)) or [sys.executable, "-c", "import sys; sys.exit(0)"]
_old_env = {k: os.environ.get(k) for k in ("HARNESS_KIND", "HARNESS_ISSUE", "HARNESS_REPO")}
os.environ.update(HARNESS_KIND="impl", HARNESS_ISSUE="77", HARNESS_REPO="acme/widget")
_pspec = os.path.join(tmp, "park1280.wait")
try:
    _wl.do_park(_pspec, {"v": 1, "cond": "limit", "resume": "inject", "deadline": 0, "not_before": time.time() + 72000, "what": "x"})
except SystemExit as e:
    print(f"  (do_park exited: {e})")
finally:
    _wl.portable.resolve_argv = _real_resolve
    for _k, _v in _old_env.items():
        os.environ.pop(_k, None) if _v is None else os.environ.__setitem__(_k, _v)
check(len(_seen) == 1 and _seen[0][0] == "bash" and _seen[0][1].endswith("quota-park.sh") and _seen[0][2:4] == ["77", "acme/widget"],
      "do_park hands its quota-park.sh command to portable.resolve_argv (the program that really runs is the resolver's, not a bare bash)")
check(os.path.exists(_pspec), "…and a park whose command succeeds keeps its spec")
_src = open(WAITLIB, encoding="utf-8").read()
check('subprocess.run(["bash"' not in _src and "subprocess.call([\"bash\"" not in _src and 'Popen(["bash"' not in _src, "waitlib.py runs no subprocess through a bare [\"bash\", …] argv")
os.unlink(_pspec)

print("== a parked file wait must not point where the session reap deletes (#1275) ==")
troot = os.path.join(tmp, "troot"); os.makedirs(troot)
rwt = os.path.realpath(wt)
ck = subprocess.run("printf %s " + repr(rwt) + " | cksum | cut -d' ' -f1", shell=True, capture_output=True, text=True).stdout.strip()
lane_tmp = os.path.join(troot, "hzt-" + ck)
claude_scratch = os.path.join(troot, f"claude-{os.getuid() if hasattr(os, 'getuid') else ''}", "".join(c if c.isalnum() else "-" for c in rwt))
durable = os.path.join(tmp, "durable"); os.makedirs(durable)
rx = {"HARNESS_TMP_ROOT": troot, "TMPDIR": lane_tmp}
open(GHLOG, "w").close()
# (#1280: the Claude scratch dir is keyed by the uid, which Windows has none of: waitlib names no such path there, so there is none to refuse)
for label, d in (("the lane TMPDIR", lane_tmp), ("the Claude scratch dir", claude_scratch), ("the worktree", os.path.join(wt, "job"))):
    if label == "the Claude scratch dir" and not hasattr(os, "getuid"):
        continue
    target = os.path.join(d, "drive.out.rc")
    rc, out, err = wl_lane("set", "--path", target, "--deadline-s", "64800", extra=rx)
    check(rc != 0 and not os.path.exists(SPEC) and gh_calls() == [], f"a parking --path under {label} is refused: no spec, no gh call")
    check(target in err and "session" in err and "setsid" in err and "--resume inject" in err,
          f"…the refusal names the path, the session end, setsid and --resume inject ({label})")
for flag in ("--log", "--rc-file"):
    rc, out, err = wl_lane("set", "--path", os.path.join(durable, "x.rc"), flag, os.path.join(lane_tmp, "x.out"), "--deadline-s", "64800", extra=rx)
    check(rc != 0 and not os.path.exists(SPEC) and gh_calls() == [], f"a durable --path with {flag} under the lane TMPDIR is refused too")
rc, out, err = wl_lane("set", "--path", os.path.join(troot, "hzt-424242", "x.rc"), "--deadline-s", "64800",
                       extra={"HARNESS_TMP_ROOT": troot, "TMPDIR": os.path.join(troot, "hzt-424242")})
check(rc != 0 and "hzt-424242" in err, "the lane's $TMPDIR (when it is <root>/hzt-*) counts too: a path under a TMPDIR that is not the cksum one is refused")
rc, out, err = wl_lane("set", "--path", os.path.join(lane_tmp, "x.rc"), "--deadline-s", "64800", "--resume", "inject", extra=rx)
check(rc == 0 and "PARKED" not in out and spec()["resume"] == "inject", "--resume inject under the lane TMPDIR still works: the session stays alive")
rc, out, err = wl_lane("set", "--path", os.path.join(lane_tmp, "x.rc"), "--deadline-s", "600", extra=rx)
check(rc == 0 and "PARKED" not in out, "a short wait under the lane TMPDIR still works: it does not park")
rc, out, err = wl_lane("set", "--path", os.path.join(durable, "x.rc"), "--log", os.path.join(durable, "x.out"), "--deadline-s", "64800", extra=rx)
check(rc == 0 and "PARKED" in out and spec()["resume"] == "redispatch", "a parking --path on a durable dir still parks")
wl("forget", "--dir", tmp, "--issue", "33"); open(GHLOG, "w").close()

print("== a file wait whose producer is gone is done (#1275) ==")
job = os.path.join(tmp, "gonejob"); os.makedirs(job)
target = os.path.join(job, "drive.out.rc")
wl("set", "--path", target, "--deadline-s", "64800", "--resume", "inject")
rc, out, _ = wl("check")
check(rc == 1 and json.loads(out)["done"] is False, "a live producer dir, no pid, no file yet: pending (as before)")
shutil.rmtree(job)
rc, out, _ = wl("check")
j = json.loads(out)
check(rc == 0 and j["done"] is True and "producer" in j["reason"] and "gone" in j["reason"] and "appeared" not in j["reason"] and j.get("gone") is True,
      "the watched file's parent directory was removed: done at once, reason says the producer is gone")
os.makedirs(job)
wl("set", "--path", target, "--deadline-s", "64800", "--resume", "inject", "--producer-pid", "999999")
check(spec().get("producer_pid") == 999999, "set --producer-pid records the producer pid")
rc, out, _ = wl("check")
j = json.loads(out)
check(rc == 0 and j["done"] is True and "999999" in j["reason"] and j.get("gone") is True, "a recorded producer pid that is dead and no file: done, reason names the pid")
with open(target, "w") as f:
    f.write("0\n")
rc, out, _ = wl("check")
check(rc == 0 and "appeared" in json.loads(out)["reason"] and not json.loads(out).get("gone"), "…but once the file is there the old reason holds (file appeared)")
os.unlink(target)
live = Sleeper()   # #1280: on Windows a producer pid is an MSYS pid, not the native one Popen reports
try:
    wl("set", "--path", target, "--deadline-s", "64800", "--resume", "inject", "--producer-pid", str(live.pid))
    rc, out, _ = wl("check")
    check(rc == 1 and json.loads(out)["done"] is False, "a live producer pid, no file: pending")
finally:
    live.kill(); live.wait()
wl("set", "--path", target, "--deadline-s", "64800", "--resume", "inject", "--producer-pid", "999999")
s0 = spec(); s0["pidns"] = "pid:[4026539999]"; s0["pidns_init_start"] = 777
with open(SPEC, "w") as f:
    json.dump(s0, f)


def fake_proc(root, members):
    """A /proc of its own (HARNESS_PROC_ROOT): members = [(pid, pidns inode, the pid in that namespace, start time in ticks)]."""
    shutil.rmtree(root, ignore_errors=True)
    os.makedirs(root)
    for pid, ns, inner, start in members:
        os.makedirs(os.path.join(root, str(pid), "ns"))
        os.symlink(f"pid:[{ns}]", os.path.join(root, str(pid), "ns", "pid"))
        with open(os.path.join(root, str(pid), "status"), "w") as f_:
            f_.write(f"Name:\tinit\nNSpid:\t{pid}\t{inner}\n")
        with open(os.path.join(root, str(pid), "stat"), "w") as f_:
            f_.write(f"{pid} (bw rap) " + " ".join(["S", "1"] + ["0"] * 17 + [str(start)] + ["0"] * 30) + "\n")


FP = os.path.join(tmp, "fakeproc")


def wl_proc(*args):
    p_ = subprocess.run([sys.executable, WAITLIB, *args], capture_output=True, text=True, env={**env, "HARNESS_PROC_ROOT": FP}, timeout=60)
    return p_.returncode, p_.stdout.strip(), p_.stderr.strip()


fake_proc(FP, [(4100, 4026539999, 1, 777), (4101, 4026539999, 5, 800)])
rc, out, _ = wl_proc("check")
check(rc == 1 and json.loads(out)["done"] is False, "a producer pid from a foreign pid namespace whose init is still up is not judged dead: waits for its file or deadline")
s0["deadline"] = time.time() - 5
with open(SPEC, "w") as f:
    json.dump(s0, f)
rc, out, _ = wl_proc("check")
check(rc == 0 and "deadline" in json.loads(out)["reason"], "…and its deadline still ends it")
shutil.rmtree(job); os.makedirs(job)
wl("clear")

with open(os.path.join(wt, "dirty"), "w") as f:
    f.write("y")
rc, out, err = wl_lane("set", "--limit", "--until", str(reset))
check(rc != 0 and "uncommitted changes" in err and "--resume inject" in err, "a dirty worktree refuses the park, naming the fix and the way out")
check(not os.path.exists(SPEC) and not any("issue edit" in c for c in gh_calls()), "…writing no spec and swapping no label: the lane keeps its slot and session")
os.unlink(os.path.join(wt, "dirty"))
with open(os.path.join(wt, "f"), "w") as f:
    f.write("changed")
git("commit", "-q", "-am", "unpushed", cwd=wt)
rc, out, err = wl_lane("set", "--limit", "--until", str(reset))
check(rc != 0 and "is not pushed" in err and not os.path.exists(SPEC), "an unpushed HEAD refuses the park too")

print("== a native Windows job is judged by its Windows pid, not an MSYS pid (#1109) ==")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import waitlib  # noqa: E402
seen = []
real_alive = waitlib.portable.win_process_alive
try:
    for alive in (True, False):
        waitlib.portable.win_process_alive = lambda w, alive=alive: seen.append(w) or alive
        ev = waitlib.evaluate({"cond": "pid", "pid": 999999, "winpid": 4242, "deadline": time.time() + 600})
        check(ev["done"] is (not alive), f"a spec with a winpid is {'pending' if alive else 'done'} when its Windows process is {'alive' if alive else 'gone'}")
    check(seen == [4242, 4242], "…and the Windows pid is the one asked about")
finally:
    waitlib.portable.win_process_alive = real_alive
check(waitlib.evaluate({"cond": "pid", "pid": 999999, "deadline": time.time() + 600})["done"] is True,
      "a spec with no winpid (an MSYS or POSIX pid) is still read as before: a dead pid is done")

print("== a pid from another pid namespace is never judged on this host (#1228) ==")
own_ns = waitlib.own_pidns()
foreign = {"pidns": "pid:[4026539999]", "deadline": time.time() + 600}
rcf = os.path.join(tmp, "foreign.rc")
for f_ in (rcf,):
    try:
        os.unlink(f_)
    except OSError:
        pass
gone = {"cond": "pid", "pid": 999999, "rc_file": rcf, "log": os.path.join(tmp, "none.log"), **foreign}
check(waitlib.evaluate(gone)["done"] is False, "a foreign-namespace pid that does not exist on this host stays pending: no early wake")
check(waitlib.evaluate({**gone, "deadline": time.time() - 1})["done"] is True
      and "deadline passed" in waitlib.evaluate({**gone, "deadline": time.time() - 1})["reason"], "…until its deadline passes")
alive = {**gone, "pid": os.getpid()}
check(waitlib.evaluate(alive)["done"] is False, "a foreign-namespace pid that is alive here (an unrelated process) is not taken for the job")
with open(rcf, "w") as f_:
    f_.write("7\n")
check(waitlib.evaluate(gone)["done"] is True and waitlib.evaluate(alive)["done"] is True,
      "…and either spec is done as soon as its rc file exists, whatever the pid looks like")
SPEC_OBJ = {**gone, "v": 1, "created": time.time(), "resume": "inject", "what": "job"}
with open(SPEC, "w", encoding="utf-8") as f_:
    json.dump(SPEC_OBJ, f_)
rc, out, _ = wl("fire")
check(rc == 0 and out.startswith("wait done: pid 999999 exited, rc=7, log tail:"), "…fire names the rc from the rc file")
if own_ns:
    check(waitlib.evaluate({"cond": "pid", "pid": 999999, "pidns": own_ns, "deadline": time.time() + 600})["done"] is True,
          "a pid recorded in this very namespace is still judged by its liveness")
    slp = Sleeper(); started.append(slp)
    wl("set", "--deadline-s", "600", "--pid", str(slp.pid))
    check(spec().get("pidns") == own_ns, "set --pid records the pid namespace it ran in")
    check(wl("check")[0] == 1, "…pending while the process lives")
    slp.kill(); slp.wait()
    check(wl("check")[0] == 0, "…done once it exits")
    rc, _, _ = wl("run", "--deadline-s", "600", "--log", os.path.join(tmp, "ns.log"), "--", sys.executable, "-c", "import time; time.sleep(0.6)")
    check(rc == 0 and spec().get("pidns") == own_ns, "run records the pid namespace too")
    check(wait_until(lambda: wl("check")[0] == 0), "…and fires when the job exits")
else:
    check(waitlib.foreign_pidns({"cond": "pid", "pid": 1}) is False, "no /proc/self/ns/pid here: a spec without pidns is judged as before")


print("== #1291: a producer in a pid namespace that is gone is gone, whatever the inode says now ==")
wl("set", "--path", target, "--deadline-s", "64800", "--resume", "inject", "--producer-pid", "999999")
s1 = spec(); s1["pidns"] = "pid:[4026539999]"; s1["pidns_init_start"] = 777
with open(SPEC, "w") as f:
    json.dump(s1, f)
fake_proc(FP, [(4100, 4026530001, 1, 777)])   # a /proc of its own (Windows has no real one): no process is in pid:[4026539999]
rc, out, _ = wl_proc("check")
j = json.loads(out)
check(rc == 0 and j["done"] is True and j.get("gone") is True and "producer gone" in j["reason"],
      "a spec written in another pid namespace, with no process left in it and no file: gone at once (not skipped as foreign_pidns)")
fake_proc(FP, [(4100, 4026539999, 1, 999), (4101, 4026539999, 5, 800)])
rc, out, _ = wl_proc("check")
check(rc == 0 and json.loads(out).get("gone") is True,
      "the inode now belongs to a LATER lane (its init started at another time): the producer's namespace is gone, not alive")
fake_proc(FP, [(4101, 4026539999, 5, 800)])
rc, out, _ = wl_proc("check")
check(rc == 1 and json.loads(out)["done"] is False, "members of the namespace but its init not readable: unknown, so not gone")
s1.pop("pidns_init_start", None)
with open(SPEC, "w") as f:
    json.dump(s1, f)
fake_proc(FP, [(4100, 4026539999, 1, 999)])
rc, out, _ = wl_proc("check")
check(rc == 1 and json.loads(out)["done"] is False, "a spec that recorded no init start cannot tell a reused inode from its own: a live-looking namespace is never gone")
fake_proc(FP, [(4100, 4026530001, 1, 777)])
rc, out, _ = wl_proc("check")
check(rc == 0 and json.loads(out).get("gone") is True, "…but a namespace with no member at all is gone whatever was recorded")
s1["deadline"] = time.time() + 600
check(waitlib.pidns_state("pid:[4026539999]", None, os.path.join(tmp, "no-such-proc")) == "unknown", "no /proc to read: unknown, never gone")
if own_ns:
    wl("set", "--path", target, "--deadline-s", "64800", "--resume", "inject", "--producer-pid", "999999")
    st = spec()
    check(st.get("pidns") == own_ns, "set --producer-pid records the pid namespace")
    init_ns = ""
    try:
        init_ns = os.readlink("/proc/1/ns/pid")
    except OSError:
        pass
    if init_ns == own_ns:
        check(st.get("pidns_init_start") == waitlib.proc_start(1) and isinstance(st.get("pidns_init_start"), int),
              "…and the start time of that namespace's init (pid 1 as this process sees it): what tells a reused inode from the producer's namespace")
    else:
        check("pidns_init_start" not in st, "…and no init start when /proc is not this namespace's (it would be the host init's)")
wl("clear")

print("== #1291: a parking --producer-pid that is a process of the lane's own session is refused ==")
lane_u = "11111111-2222-3333-4444-555555555555"
mine = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], env={**env, "HARNESS_SESSION": lane_u})
other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], env={**env, "HARNESS_SESSION": "someone-else"})
started += [type("K", (), {"kill": lambda self, p=mine: p.kill()})(), type("K", (), {"kill": lambda self, p=other: p.kill()})()]
time.sleep(0.3)
ldur = os.path.join(tmp, "ldur"); os.makedirs(ldur)
open(GHLOG, "w").close()
if os.path.isdir("/proc/self"):
    rc, out, err = wl_lane("set", "--path", os.path.join(ldur, "x.rc"), "--deadline-s", "64800", "--producer-pid", str(mine.pid), extra={"HARNESS_SESSION": lane_u})
    check(rc != 0 and not os.path.exists(SPEC) and gh_calls() == [], "a parking file wait whose producer carries the lane's HARNESS_SESSION is refused: no spec, no gh call")
    check("spawn" in err and "--resume inject" in err and "HARNESS_SESSION" in err and "setsid" in err,
          "…the message names the sanctioned spawn, --resume inject, and why setsid/nohup does not save it")
    rc, out, err = wl_lane("set", "--path", os.path.join(ldur, "x.rc"), "--deadline-s", "64800", "--producer-pid", str(mine.pid), "--resume", "inject", extra={"HARNESS_SESSION": lane_u})
    check(rc == 0 and "PARKED" not in out and spec()["producer_pid"] == mine.pid, "the same call with --resume inject still works (the session is kept)")
    wl("clear")
    rc, out, err = wl_lane("set", "--path", os.path.join(ldur, "x.rc"), "--deadline-s", "64800", "--producer-pid", str(other.pid), extra={"HARNESS_SESSION": lane_u})
    check("HARNESS_SESSION" not in err, "a producer of another session is not what the refusal is about")
    wl("forget", "--dir", tmp, "--issue", "33"); open(GHLOG, "w").close(); wl("clear")

print("== #1291: harness-wait spawn — a job the ENGINE starts on the host, outside the lane's session ==")
runs = os.path.join(tmp, "runs"); os.makedirs(runs)
LSPEC = os.path.join(runs, "sess-x.wait")
lenv = {**env, "HARNESS_WAIT_FILE": LSPEC, "HARNESS_SESSION": lane_u}
jd = os.path.join(tmp, "jobs"); os.makedirs(jd)
jlog, jrc, jdone = (os.path.join(jd, n) for n in ("job.log", "job.rc", "job.done"))


def reqs():
    d = os.path.join(runs, "spawn")
    return sorted(os.path.join(d, n) for n in os.listdir(d) if n.endswith(".req")) if os.path.isdir(d) else []


pr = subprocess.Popen([sys.executable, WAITLIB, "spawn", "--log", jlog, "--rc-file", jrc, "--done", jdone, "--timeout-s", "30",
                       "--env", "FOO=bar", "--", "echo", "hi"], env=lenv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=wt)
check(wait_until(lambda: len(reqs()) == 1), "spawn writes ONE request under <run dir>/spawn/ and waits for the engine")
req = reqs()[0]
rq = json.load(open(req))
check(rq["argv"] == ["echo", "hi"] and rq["log"] == jlog and rq["rc_file"] == jrc and rq["done"] == jdone and rq["session"] == "sess-x"
      and rq["env"] == {"FOO": "bar"} and os.path.realpath(rq["cwd"]) == os.path.realpath(wt), "…it names the command, log, rc file, done file, session, cwd and only the --env it was given")
check("HARNESS_SESSION" not in json.dumps(rq), "…and carries nothing of the lane's HARNESS_SESSION")
check(pr.poll() is None, "…the lane's spawn is still waiting: no ack yet")
hostjob = Sleeper(); started.append(hostjob)
rc, out, err = wl("spawn-ack", "--req", req, "--pid", str(hostjob.pid))
check(rc == 0, "spawn-ack (the engine's half) records the host pid")
so, se = pr.communicate(timeout=30)
jid = os.path.basename(req)[:-4]
check(pr.returncode == 0 and jid in so and str(hostjob.pid) in so, "…spawn returns once acked, naming the job id and the host pid")
rc, out, err = wl_lane("set", "--path", jdone, "--producer-job", jid, "--deadline-s", "64800", "--resume", "inject", extra={"HARNESS_WAIT_FILE": LSPEC, "HARNESS_SESSION": lane_u})
sp = json.load(open(LSPEC))
check(rc == 0 and sp["producer_pid"] == hostjob.pid and sp.get("pidns") == own_ns and isinstance(sp.get("producer_start"), int) == (own_ns is not None),
      "set --producer-job records the HOST pid, the host's pid namespace and the producer's start time")
rc, out, _ = wl("check", "--file", LSPEC)
check(rc == 1 and json.loads(out)["done"] is False, "…the live host job: pending")
sp["producer_start"] = (sp.get("producer_start") or 0) + 1
if own_ns:
    json.dump(sp, open(LSPEC, "w"))
    rc, out, _ = wl("check", "--file", LSPEC)
    check(rc == 0 and json.loads(out).get("gone") is True, "…a pid whose start time changed (the number was reused by a later process) is gone")
hostjob.kill(); hostjob.wait()
wl_lane("set", "--path", jdone, "--producer-job", jid, "--deadline-s", "64800", "--resume", "inject", extra={"HARNESS_WAIT_FILE": LSPEC})
rc, out, _ = wl("check", "--file", LSPEC)
check(rc == 0 and json.loads(out).get("gone") is True, "…and gone once the host job died with no done file")
rc, out, err = wl_lane("set", "--path", jdone, "--producer-job", "no-such-job", "--deadline-s", "600", extra={"HARNESS_WAIT_FILE": LSPEC})
check(rc != 0 and "spawn" in err, "set --producer-job for a job that was never acked is refused")
t0 = time.time()
p2 = subprocess.run([sys.executable, WAITLIB, "spawn", "--log", jlog, "--timeout-s", "1", "--", "true"], env=lenv, capture_output=True, text=True, cwd=wt, timeout=30)
check(p2.returncode != 0 and "engine" in p2.stderr and time.time() - t0 < 20 and reqs() == [], "no ack in time: spawn fails (the lane keeps its session) and withdraws its request")
pr = subprocess.Popen([sys.executable, WAITLIB, "spawn", "--log", jlog, "--timeout-s", "30", "--", "true"], env=lenv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=wt)
wait_until(lambda: len(reqs()) == 1)
wl("spawn-ack", "--req", reqs()[0], "--error", "cannot start: nope")
so, se = pr.communicate(timeout=30)
check(pr.returncode != 0 and "cannot start: nope" in se, "an engine that could not start the job says so: spawn fails with its reason")
check(wl("spawn-list", "--dir", os.path.join(runs, "spawn"))[1] == "", "spawn-list shows no served request")
xlog = os.path.join(jd, "x.out"); xrc = os.path.join(jd, "x.rc"); xdone = os.path.join(jd, "x.done")
rc, _, _ = wl("_exec", "--rc-file", xrc, "--done", xdone, "--", sys.executable, "-c", "import sys; sys.exit(3)")
check(rc == 3 and open(xrc).read().strip() == "3" and os.path.exists(xdone) and os.path.getmtime(xdone) >= os.path.getmtime(xrc),
      "_exec --done writes the rc file, then the done file, whatever the exit code")

for p in started:
    try:
        p.kill()
    except OSError:
        pass
shutil.rmtree(tmp, ignore_errors=True)
print(f"── {RUN - len(FAILS)}/{RUN} passed")
sys.exit(1 if FAILS else 0)
