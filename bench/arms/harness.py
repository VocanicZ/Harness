"""harness arm — the same brief through `/harness <idea>` -> PRD -> decompose -> lanes (#383, PRD #345).
Options (--arm-opt K=V):

    workers=N    the fleet's pool size, HARNESS_POOL: how many issues run in parallel (default 1;
                 the optional 3-worker run is the `harness-3` arm, this module with workers=3)
    harness=CMD  the harness command (default: this checkout's bin/harness, so the engine measured is the
                 one the benchmark ships with); split like a shell line, for tests
    claude=CMD   the claude command for the front door (default `claude`), for tests
    poll=SECS    how often the arm looks at the fleet (default 30)
    end_front=0|1  end a front-door turn that is still running once every PRD is closed (default 1, #1244)
    model=M      every role (the front door and the manager and implementer lanes) on model M, and
    effort=E     every role at effort E (#590): the matched `harness-opus` arm sets opus / medium. Unset (the
                 default): the engine's role defaults, which is the headline arm

WHAT RUNS. ONE `claude -p` session in the run repo's clone is handed `/harness <brief>` (the brief file,
the whole input) plus one fixed line saying nobody is there to answer, so every
Confirm is a yes and every grilling question is the session's own to settle. The /harness skill then does
what it does for any user: `harness init`, the PRD, `harness start`. Out-of-the-box defaults everywhere: no
--model/--effort for the front door (the account's), and no HARNESS_MODEL_*/EFFORT_* in the environment, so
the fleet runs its role defaults (#373/#375). The models that actually ran come from the transcripts, like
every arm's: the front door's, and every session the fleet logs in its events.jsonl.
THE TIER CHECK (#621). The /harness skill's step 0 would send a small job down the direct path and so skip the fleet
the arm exists to measure; the fixed line (AUTONOMY_NOTE) overrides it to `fleet`, the user's `--prefer fleet`.
A front door that stops before a fleet is up gets the scripted reply `keep going, decide for yourself` (at
most 5; counts.continue_replies).

ISOLATED CLAUDE CONFIG (#590). Every session here runs on a throwaway CLAUDE_CONFIG_DIR (bench/armlib.py), the
config the plain arm runs on: the login linked in, no user skills, plugins, MCP servers, hooks or settings of the
host user's. The arm installs into it only what the Harness engine installs for any user: its own skills (the
`/harness` front door among them, linked from this checkout's skill/). No plugin (#924): lanes load the engine's own
harness-ralph by --plugin-dir (#616) and lean lanes cannot see user plugins. The front door's init is checked against
that: an MCP server or any plugin stops the arm before it
does any work (`init.json` in the logs keeps the init). Results `isolation` names what was installed.

ISOLATION. The run fleet shares nothing with the host's fleets: its own HARNESS_HOME (event log, fleet
registry, snapshots), its own state dir inside the run clone (<clone>/.harness), a session prefix made from
the run repo's name, and a scrubbed environment: every HARNESS_* and STATE_DIR/RUN_DIR of the host's
fleets is dropped (only the usage seam and the config-dir search list pass through), and no API key reaches
it. The host poller is off (HARNESS_USE_POLLER=0): a poller is a host-level process nothing here would stop.

STOP. The arm never matches processes by name. It stops the fleet with `harness stop --state-dir
<clone>/.harness`, the engine's own stop for exactly that state dir (its pidfiles, its prefix's sessions),
and terminates the front-door claude it spawned through ctx.spawn. Both happen however the arm ends: done,
error or a cap.

FRONT DOOR THAT DOES NOT END (#1244). The wall time is launch to "every PRD closed", so a front door that only
sits in its own wait loop after the fleet finished must not add its hang to it (a v2 medium run waited 123.5 min
for a fleet that was done after 13: the loop's `until harness status | grep -qE "complete=Y|STUCK"` never matched
"all work complete"). While a front-door turn runs, the arm looks at the board every `poll` seconds; once the
board has a PRD and none is open it ends that turn (`terminate`, its own handle) and counts it in
`counts.front_door_ended`. `end_front=0` turns that off: the arm then waits for the front door like before.

THE CRASH TEST (#1290). With `--crash-at-secs S` the fleet is killed once, S seconds in, while it has live pids: SIGKILL
for each pid in its pidfiles and `tmux kill-session` for each session of its own prefix (counts.crashes). The restart
logic below sees it down twice and runs `harness start --recover`, which counts in fleet_restarts like any restart.

DONE = every PRD issue of the run repo is closed. Counts: issues_closed (closed issues that are not PRDs),
prs_merged, workers, continue_replies, fleet_restarts.

CONFIG AND RESTARTS DISCLOSED (#584). The arm records what the front door's init event says was loaded: results
`claude_config` = {source, skills, plugins (user plugins, built-ins left out), mcp_servers}. `counts.fleet_restarts` is the restarts the arm made itself plus the ones the front-door session
made by hand: every `harness start` its Bash calls ran after the first (the engine logs no start/stop events,
so the front door's own transcript in the stream is the record). `bench/figures.py` renders both under the table.
"""
import glob, hashlib, importlib.util, json, os, re, shlex, shutil, signal, subprocess, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
_spec = importlib.util.spec_from_file_location("bench_armlib", os.path.join(os.path.dirname(HERE), "armlib.py"))
armlib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(armlib)
CONTINUE_REPLY = "keep going, decide for yourself"
CHANGE_INTRO = ("I have changed my mind about some of what I asked for. Extend the PRD with this change, in writing, and "
                "create the issues it needs:\n\n")
MAX_REPLIES = 5
MAX_RESTARTS = 3
AUTONOMY_NOTE = ("\n\n(Unattended run: nobody is here to answer. Treat every Confirm in the /harness steps as "
                 "a yes, answer your own grilling questions from the brief above, decide anything ambiguous "
                 "yourself and do not stop to ask. The fleet's settings are already in the environment: "
                 "keep them. The tier check (step 0, \"When to use Harness\") is already answered: the user "
                 "chose the fleet, as if you had passed `--prefer fleet` to `harness tier decide`; do the "
                 "full flow, not the direct path. #621)\n")
FRONT_FLAGS = ["-p", "--output-format", "stream-json", "--verbose", "--strict-mcp-config", "--dangerously-skip-permissions"]
SECRET_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
# The only HARNESS_* that cross into the run fleet: where usage is read and where transcripts are searched,
# and the prompt-cache TTL the run measures (#615: run the bench once with HARNESS_CACHE_TTL=5m, once with 1h).
PASS_ENV = ("HARNESS_USAGE_CMD", "HARNESS_CLAUDE_CONFIG_DIRS", "HARNESS_CACHE_TTL", "HARNESS_LANE_CONTEXT_MAX")
WIPE_ENV = ("STATE_DIR", "RUN_DIR", "HARNESS_DIR")


def _stats():
    spec = importlib.util.spec_from_file_location("bench_harness_stats", os.path.join(ROOT, "scripts", "stats.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def session_prefix(repo):
    """A tmux-session prefix no host fleet has: derived from the run repo's name (unique per run)."""
    return "bn" + hashlib.sha1(repo.encode()).hexdigest()[:5]


def _pid_alive(pid):
    """Whether a pidfile's pid is a live process, the engine's way (#1281). `os.kill(pid, 0)` is no probe on native
    Windows: signal 0 is CTRL_C_EVENT there, so it either raises for every pid (no shared console, as under sshd) or
    "succeeds" for any. The real engine writes an MSYS pid (bash `$!`), which portable.pid_alive maps through
    /proc/<pid>/winpid. A native Windows pid (what a Python fake engine's Popen.pid is) is accepted too, through
    portable.win_process_alive. Collision risk, Windows only: an MSYS pid MSYS no longer knows is read as a native pid,
    so a dead lane whose number is now a live Windows process reads as up for as long as that process lives."""
    portable = armlib._portable()
    if portable.pid_alive(pid):
        return True
    return portable.is_windows() and pid > 0 and portable.win_process_alive(pid)


def _kill_pid(pid, wait=10.0):
    """Kill the process a pidfile names, hard, and wait for it to be gone (so nothing is left holding the clone). POSIX:
    SIGKILL. Native Windows (#1295) has no SIGKILL (the attribute is missing: it raised AttributeError and the crash test
    never fired): the pid is an MSYS pid (the real engine) or a native one (a Python fake's Popen.pid); `taskkill /T /F` on
    its Windows pid ends the whole tree, as the engine's own proc_kill_tree does, with TerminateProcess as the fallback.
    Raises OSError for a pid nothing can be signalled for."""
    portable = armlib._portable()
    if not portable.is_windows():
        os.kill(pid, signal.SIGKILL)
        return
    w = portable.winpid_of(pid)
    if w is None and portable.win_process_alive(pid):
        w = pid
    if w is None:
        raise OSError(f"no Windows process behind pid {pid}")
    try:
        r = subprocess.run(armlib.resolve([os.environ.get("HARNESS_TASKKILL") or "taskkill", "/T", "/F", "/PID", str(w)]),
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
        failed = r.returncode != 0
    except (OSError, subprocess.SubprocessError):
        failed = True
    if failed and portable.win_process_alive(w):
        os.kill(w, signal.SIGTERM)   # TerminateProcess on Windows
    end = time.time() + wait
    while portable.win_process_alive(w) and time.time() < end:
        time.sleep(0.1)


class Fleet:
    """Where the run fleet lives and how it is driven: everything the arm starts or stops is named here."""

    def __init__(self, ctx, workers, harness, model=None, effort=None):
        self.ctx, self.workers, self.harness = ctx, workers, harness
        self.model, self.effort = model, effort
        work = os.path.dirname(os.path.abspath(ctx.clone))
        self.config = os.path.join(work, "claude-config")   # #590: the isolated Claude config, plain's plus the engine's own
        self.home = os.path.join(work, "harness-home")
        self.state = os.path.join(os.path.abspath(ctx.clone), ".harness")
        self.prefix = session_prefix(ctx.repo)
        self.owner = ctx.repo.split("/")[0]

    def env(self, base=None):
        """The scrubbed environment of everything the arm launches for the fleet."""
        src = os.environ if base is None else base
        env = {k: v for k, v in src.items()
               if not (k.startswith("HARNESS_") and k not in PASS_ENV) and k not in WIPE_ENV + SECRET_ENV}
        os.makedirs(self.home, exist_ok=True)
        extra = [d for d in (src.get("HARNESS_CLAUDE_CONFIG_DIRS") or "").split(os.pathsep) if d]
        env.update(CLAUDE_CONFIG_DIR=self.config, HARNESS_USER_SKILLS=os.path.join(self.config, "skills"),
                   CLAUDE_CODE_DISABLE_AUTO_MEMORY="1",
                   HARNESS_CLAUDE_CONFIG_DIRS=os.pathsep.join([self.config] + [d for d in extra if d != self.config]))
        if self.model:   # a matched arm: every role on one model; the role defaults stay in force otherwise
            env.update(HARNESS_MODEL_MANAGER=self.model, HARNESS_MODEL_IMPLEMENTER=self.model)
        if self.effort:
            env.update(HARNESS_EFFORT_MANAGER=self.effort, HARNESS_EFFORT_IMPLEMENTER=self.effort)
        env.update(HARNESS_HOME=self.home, HARNESS_MODE="prd", HARNESS_OWNER=self.owner,
                   HARNESS_REPO=self.ctx.repo, HARNESS_AUTONOMOUS="true", HARNESS_POOL=str(self.workers),
                   HARNESS_SESS_PREFIX=self.prefix, HARNESS_USE_POLLER="0")
        bindir = os.path.dirname(armlib.split_cmd(self.harness)[0])
        if bindir and os.path.basename(armlib.split_cmd(self.harness)[0]) == "harness":
            # split_cmd spells the path with "/" on Windows; PATH names the same directory the way the engine path does (#1281)
            env["PATH"] = os.path.normpath(bindir) + os.pathsep + env.get("PATH", "")
        return env

    def cmd(self, *args, timeout=300):
        """Run `harness <args> --state-dir <ours>`, always against this arm's own state dir."""
        argv = armlib.split_cmd(self.harness) + list(args) + ["--state-dir", self.state]
        p = subprocess.run(armlib.resolve(argv), cwd=self.ctx.clone, env=self.env(), capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=timeout)
        self.ctx.log(f"$ {shlex.join(argv)} -> {p.returncode}")
        return p

    def live_pids(self):
        """Pids in the fleet's own pidfiles that are still alive."""
        out = []
        rundir = os.path.join(self.state, "run")
        for f in sorted(os.listdir(rundir)) if os.path.isdir(rundir) else []:
            if not f.endswith(".pid"):
                continue
            try:
                pid = int(open(os.path.join(rundir, f)).read().split()[0])
            except (OSError, ValueError, IndexError):
                continue
            if _pid_alive(pid):
                out.append(pid)
        return out

    def crash(self):
        """The crash test (#1290): SIGKILL every pid in the fleet's own pidfiles and every tmux session of its prefix,
        no clean stop, so what survives is what a power cut leaves. Only pids the fleet wrote, only its own prefix."""
        killed = 0
        for pid in self.live_pids():
            if isinstance(pid, int) and pid > 1:
                try:
                    _kill_pid(pid)
                    killed += 1
                except OSError:
                    pass
        try:
            p = subprocess.run(armlib.resolve(["tmux", "list-sessions", "-F", "#{session_name}"]), env=self.env(),
                               capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
            for name in p.stdout.split() if p.returncode == 0 else []:
                if name.startswith(self.prefix):
                    subprocess.run(armlib.resolve(["tmux", "kill-session", "-t", name]), env=self.env(), capture_output=True,
                                   stdin=subprocess.DEVNULL, timeout=60)
                    killed += 1
        except (OSError, subprocess.SubprocessError) as e:   # no tmux on this host: the pids were the fleet
            self.ctx.log(f"crash test: tmux not asked: {e!r}")
        self.ctx.log(f"crash test: killed {killed} fleet processes and sessions")
        return killed

    def stop(self):
        """Stop what the arm started: the engine's own stop for this state dir, nothing else."""
        if not os.path.isfile(os.path.join(self.state, "config")):
            return
        try:
            self.cmd("stop")
        except (OSError, subprocess.SubprocessError) as e:
            self.ctx.log(f"harness stop failed: {e!r}")


def _n(v):
    return len(v) if isinstance(v, (list, tuple, dict)) else v if isinstance(v, int) and not isinstance(v, bool) else None


def _events(stream):
    try:
        with open(stream, encoding="utf-8") as fh:
            for line in fh:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if isinstance(ev, dict):
                    yield ev
    except OSError:
        return


def front_streams(logs):
    return sorted(glob.glob(os.path.join(logs, "front-*.stream.jsonl")))


def claude_config(logs):
    """What the front door's first init event says was loaded, as {source, skills, plugins, mcp_servers}, or
    None when no stream has an init (the arm never started a front door)."""
    for stream in front_streams(logs):
        for ev in _events(stream):
            if ev.get("type") == "system" and ev.get("subtype") == "init":
                plugins = ev.get("plugins")
                if isinstance(plugins, list):   # built-ins ship with the CLI; the rest are the host user's
                    plugins = [p for p in plugins if not (isinstance(p, dict) and p.get("path") == "builtin")]
                cfg = {"source": "front-door init", "skills": _n(ev.get("skills")), "plugins": _n(plugins),
                       "mcp_servers": _n(ev.get("mcp_servers"))}
                return cfg if all(cfg[k] is not None for k in ("skills", "plugins", "mcp_servers")) else None
    return None


START_RE = re.compile(r"(?:^|[\s;&|(/])harness\s+start\b")


def front_restarts(logs):
    """Fleet restarts the front-door session made itself: `harness start` runs in its Bash calls after the first."""
    starts = 0
    for stream in front_streams(logs):
        for ev in _events(stream):
            content = (ev.get("message") or {}).get("content") if ev.get("type") == "assistant" else None
            for b in content if isinstance(content, list) else []:
                if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "Bash":
                    starts += len(START_RE.findall(str((b.get("input") or {}).get("command") or "")))
    return max(0, starts - 1)


def logged_restarts(logs):
    """Every restart the committed logs show: the front door's by-hand ones plus the arm's own `start --recover`
    lines in run.log."""
    own = 0
    try:
        with open(os.path.join(logs, "run.log"), encoding="utf-8") as fh:
            own = sum(1 for line in fh if re.search(r"harness\S*\s+start\s+--recover\b", line))
    except OSError:
        pass
    return front_restarts(logs) + own


def gh_json(args):
    p = subprocess.run(armlib.resolve(["gh"] + args), capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
    if p.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])} failed: {(p.stderr or p.stdout).strip()[:200]}")
    return json.loads(p.stdout or "[]")


def board(repo):
    """(prds_total, prds_open, issues_closed, prs_merged) from GitHub, the source of truth."""
    prds = gh_json(["issue", "list", "-R", repo, "--label", "prd", "--state", "all", "--limit", "100",
                    "--json", "number,state"])
    closed = gh_json(["issue", "list", "-R", repo, "--state", "closed", "--limit", "500", "--json", "number,labels"])
    prs = gh_json(["pr", "list", "-R", repo, "--state", "merged", "--limit", "500", "--json", "number"])
    n_closed = sum(1 for i in closed if "prd" not in [l.get("name") for l in i.get("labels") or []])
    return len(prds), sum(1 for p in prds if str(p.get("state", "")).upper() == "OPEN"), n_closed, len(prs)


def transcript_dirs(fleet, st):
    """Where this run's sessions write transcripts: its isolated config dir first, then the usual search list."""
    return [fleet.config] + [d for d in st.config_dirs() if d != fleet.config]


def register_lane_transcripts(ctx, fleet, st, seen):
    """Every session the fleet logged (its own events.jsonl) whose transcript exists: for the $ cap and the
    model, token and time figures."""
    for e in st.load_events(os.path.join(fleet.home, "events.jsonl")):
        sid = e.get("session")
        if not sid or sid in seen:
            continue
        tr = st.find_transcript(sid, transcript_dirs(fleet, st))
        if tr:
            seen.add(sid)
            ctx.add_transcripts(tr)


def watch_front(ctx, p, poll, out, fleet=None):
    """#1244: end front-door turn `p` once every PRD of the run repo is closed (the fleet is done; whatever the front
    door still waits for is not the work). Runs until `p` exits; sets out["ended"] when it ended the turn.
    #1290: with `fleet`, the crash test also fires from here: the /harness session may babysit the whole run inside one
    turn, so the poll loop after the turn would never see the crash time. After the crash, a fleet still down after two
    polls is brought back with `harness start --recover`, the arm's own recovery, whatever the front door does."""
    down = 0
    while p.poll() is None and not ctx.stop.is_set():
        if fleet is not None and ctx.counts.get("crashes"):
            down = 0 if fleet.live_pids() else down + 1
            if down >= 2 and ctx.counts.get("fleet_restarts", 0) < MAX_RESTARTS:
                ctx.count("fleet_restarts")
                fleet.cmd("start", "--recover")
                down = 0
        elif fleet is not None and fleet.live_pids() and ctx.crash_due():
            try:
                fleet.crash()
            except Exception as e:   # a failed crash must not end the watch thread: it is also what ends the turn
                ctx.log(f"front-door watch: crash test failed: {e!r}")
        try:
            total, open_prds, _, _ = board(ctx.repo)
        except Exception as e:   # a gh blip is not a reason to end anything
            ctx.log(f"front-door watch: {e!r}")
            total, open_prds = 0, 1
        if total and not open_prds and p.poll() is None:
            out["ended"] = True
            ctx.log("every PRD is closed while the front door still runs: ending its turn")
            p.terminate()
            return
        ctx.stop.wait(poll)


def front_turn(ctx, fleet, claude, prompt, session, n, st, registered, poll=None):
    """One `claude -p` turn of the front door. Returns {"session", "result", "ended"}: "ended" is true when the
    arm ended the turn itself because every PRD was closed (`poll` is the watch interval; None: no watch)."""
    argv = (armlib.split_cmd(claude) + FRONT_FLAGS + (["--model", fleet.model] if fleet.model else [])
            + (["--effort", fleet.effort] if fleet.effort else []) + (["--resume", session] if session else []))
    with open(os.path.join(ctx.logs, "launch.txt"), "a", encoding="utf-8") as fh:
        fh.write(shlex.join(argv) + "\n")
    out = {"session": session, "result": None, "ended": False}
    with open(os.path.join(ctx.logs, f"front-{n:02d}.stream.jsonl"), "w", encoding="utf-8") as stream, \
            open(os.path.join(ctx.logs, f"front-{n:02d}.stderr"), "w", encoding="utf-8") as err:
        p = ctx.spawn(argv, cwd=ctx.clone, env=fleet.env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                      stderr=err, text=True)
        p.stdin.write(prompt)
        p.stdin.close()
        if poll is not None:
            threading.Thread(target=watch_front, args=(ctx, p, poll, out, fleet), daemon=True).start()
        for line in p.stdout:
            stream.write(line)
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "system" and ev.get("subtype") == "init":
                armlib.write_init_proof(ctx.logs, ev)
                bad = armlib.isolation_problems(ev, armlib.ENGINE_PLUGINS)
                if bad:
                    p.terminate()
                    raise armlib.IsolationError("isolation check failed: the front door's init lists " + ", ".join(bad))
            if ev.get("session_id"):
                out["session"] = ev["session_id"]
            if out["session"] and not registered:
                tr = st.find_transcript(out["session"], transcript_dirs(fleet, st))
                if tr:
                    ctx.add_transcripts(tr)
                    registered.append(tr)
            if ev.get("type") == "result":
                out["result"] = ev
        p.wait()
    return out


def finish(ctx, fleet, st, seen, front_registered):
    """Always: stop the fleet we started, keep its raw logs, take the last transcripts and the counts."""
    fleet.stop()
    try:
        register_lane_transcripts(ctx, fleet, st, seen)
    except Exception as e:   # best effort: a half-written event log must not hide the run's own error
        ctx.log(f"lane transcripts: {e!r}")
    for name, src in (("events.jsonl", os.path.join(fleet.home, "events.jsonl")),
                      ("fleet.config", os.path.join(fleet.state, "config"))):
        if os.path.isfile(src):
            shutil.copyfile(src, os.path.join(ctx.logs, name))
    try:   # what the sessions loaded, and the restarts the front door made by hand (#584)
        cfg = claude_config(ctx.logs)
        if cfg:
            ctx.extra["claude_config"] = cfg
        ctx.count("fleet_restarts", front_restarts(ctx.logs))
    except Exception as e:
        ctx.log(f"front-door config/restarts: {e!r}")
    try:
        p = fleet.cmd("stats", "--json", timeout=120)
        if p.returncode == 0 and p.stdout.strip():
            with open(os.path.join(ctx.logs, "stats.json"), "w", encoding="utf-8") as fh:
                fh.write(p.stdout)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        _, _, closed, merged = board(ctx.repo)
        ctx.count("issues_closed", closed)
        ctx.count("prs_merged", merged)
    except Exception as e:   # the counts are missing, the run is still recorded
        ctx.log(f"board counts: {e!r}")


def run(ctx):
    st = _stats()
    claude = ctx.opts.get("claude", "claude")
    harness = ctx.opts.get("harness") or shlex.join([os.path.join(ROOT, "bin", "harness")])
    workers = int(ctx.opts.get("workers", "1"))
    poll = float(ctx.opts.get("poll", "30"))
    watch = poll if ctx.opts.get("end_front", "1") not in ("0", "false", "no") else None   # #1244
    if workers < 1:
        raise ValueError("workers must be at least 1")
    model, effort = ctx.opts.get("model") or None, ctx.opts.get("effort") or None
    fleet = Fleet(ctx, workers, harness, model, effort)
    cfg = armlib.isolated_config(fleet.config)
    skills = armlib.install_engine_skills(fleet.config)
    ctx.log(f"isolated claude config {cfg['path']} (login: {cfg['login'] or 'none found; the environment must carry it'}); "
            f"engine skills {len(skills)}")
    ctx.extra["isolation"] = {"config": "isolated", "engine_skills": skills, "engine_plugins": list(armlib.ENGINE_PLUGINS)}
    ctx.extra["configured"] = {"model": model, "effort": effort}   # None: the engine's role defaults (#373, #375)
    with open(os.path.join(ctx.logs, "fleet.json"), "w", encoding="utf-8") as fh:   # how to stop it by hand
        json.dump({"state_dir": fleet.state, "harness_home": fleet.home, "prefix": fleet.prefix,
                   "workers": workers, "repo": ctx.repo, "stop": f"harness stop --state-dir {fleet.state}"}, fh, indent=2)
        fh.write("\n")
    ctx.count("workers", workers)
    ctx.count("continue_replies", 0)
    ctx.count("fleet_restarts", 0)
    seen, front_registered = set(), []
    try:
        with open(ctx.brief, encoding="utf-8") as fh:
            prompt = "/harness " + fh.read().rstrip("\n") + AUTONOMY_NOTE
        session, replies, n = None, 0, 0
        while not ctx.stop.is_set():                     # the front door: /harness <idea> until a fleet is up
            n += 1
            t = front_turn(ctx, fleet, claude, prompt, session, n, st, front_registered, watch)
            session = t["session"]
            if ctx.stop.is_set():
                return
            if t["ended"]:                               # every PRD closed while it ran: the fleet is done
                ctx.count("front_door_ended")
                break
            res = t["result"]
            if res is None or res.get("is_error"):
                raise RuntimeError("front-door claude turn failed: " + str((res or {}).get("result") or "no result")[:300])
            total, open_prds, _, _ = board(ctx.repo)
            if fleet.live_pids() or (total and not open_prds):
                break
            if replies >= MAX_REPLIES:
                raise RuntimeError(f"/harness did not start a fleet after {MAX_REPLIES} continue replies")
            replies += 1
            ctx.count("continue_replies")
            prompt = CONTINUE_REPLY
        down = 0
        while not ctx.stop.is_set():                     # the fleet works; GitHub says when it is done
            register_lane_transcripts(ctx, fleet, st, seen)
            total, open_prds, _, _ = board(ctx.repo)
            change = ctx.next_change(done=bool(total and not open_prds))
            if change:                                   # the mid-run requirement change (#592), through the live fleet's own door
                n += 1
                ctx.log("the change request is handed to the front door (/harness-prd)")
                t = front_turn(ctx, fleet, claude, "/harness-prd " + CHANGE_INTRO + change.rstrip("\n") + AUTONOMY_NOTE,
                               session, n, st, front_registered)
                session = t["session"] or session
                if t["result"] is None or t["result"].get("is_error"):
                    raise RuntimeError("front-door change turn failed: " + str((t["result"] or {}).get("result") or "no result")[:300])
                continue
            if total and not open_prds:
                ctx.log("every PRD is closed: done")
                break
            if fleet.live_pids() and ctx.crash_due():    # the crash test (#1290): kill it hard, the branch below recovers it
                fleet.crash()
            down = 0 if fleet.live_pids() else down + 1
            if down >= 2:
                if ctx.counts.get("fleet_restarts", 0) >= MAX_RESTARTS:
                    raise RuntimeError("the run fleet died and did not stay up after restarts")
                ctx.count("fleet_restarts")
                fleet.cmd("start", "--recover")
                down = 0
            ctx.stop.wait(poll)
    finally:
        finish(ctx, fleet, st, seen, front_registered)
