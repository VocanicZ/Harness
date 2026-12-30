# Changelog

Notable changes to Harness. Releases and their full notes: [GitHub Releases](https://github.com/VocanicZ/Harness/releases).

## Unreleased

### Lane commits carry the Harness co-author line again

- A tmux lane runs in a login shell whose profile can replace `PATH` (Debian's `/etc/profile` does), which dropped `scripts/lane-bin`: commits had no `Co-authored-by: Harness` line, and the `gh` guard and `harness-wait` were not on `PATH` either. The launch line now puts `lane-bin` first again.

### A large PRD no longer leaves the task file empty (#1306)

- `render()` handed every template value to `python3` on the command line, which Windows caps at 32,767 characters (Linux: 128 KiB per argument). A large PRD made the launch fail with `Argument list too long`, the task file stayed empty, and the worker claimed and dropped the same issue with nothing in the log. The values now go through a temporary file that is removed afterwards, and so does the issue answer that the pre-launch closed-issue check reads.
- A failed render is logged with python's own error, and no lane is launched on it (implement, bug, orchestration and inject).

### Opt-in cost switches, all OFF by default, and `harness stats cost` (#1302)

- **Every new switch is OFF by default: with none of them set, the fleet behaves exactly as before.** To turn one off again, unset it (or set it to `0`). That is the whole rollback.
- `HARNESS_TIER_PLAIN_ROUTE=1`: `harness tier decide` sends a job inside `[plain_route]` of `scripts/tier.toml` (≤15 criteria, ≤650 changed lines, ≤13 files, ≤2 subsystems) to ONE plain session (`direct`), even unattended, instead of a lane. Fleet reasons and review requests still win. The limits are the bench's measured medium job: plain $1.20 vs Harness $5.14-5.97, with the same hidden-test result.
- `HARNESS_BUG_ONE_SESSION=1` (bugs labelled `HARNESS_LABEL_BUG_SMALL`, default `bug-small`) or `=all` (every bug): the bug skips the separate triage session. ONE fix session triages it first (`prompts/_bug_one_session.md`): it closes a non-bug with a comment, or writes the repro and acceptance and then fixes it test-first.
- `HARNESS_MODEL_TRIAGE`: the model for bug-triage lanes. Unset keeps the manager model (Opus), as before.
- `harness stats cost [-R repo] [--since D] [--fleet F] [--json]`: list-price $ per finished (merged) task, split into input, output, cache read and cache write. It shows orchestration spread over each PRD's tasks, unfinished work, relaunch waste and bug issues apart.

### The Windows full-suite run lists each file's time, and a script checks the cap markers against it (#1298)

- `test/smoke/winsma/suite.sh` always lists run.sh's `TIME:` lines in its log, not only under `HX_VERBOSE=1`. `scripts/windows-caps.sh <log>` compares each `# harness-test-timeout-windows:` marker with the file's time there: it names a marker to raise (time over half the cap), one to lower (marker over 6x the time), and a marker-less file the cap ended (a hang). The PRD review runs it after the Windows suite and files the rows.
- `test/run.sh` prints `HELD:` lines when the cap ends a file: the git lock files and the processes under that file's scratch dir, so a hang such as `test_lane_git.sh` at 600 s in the full suite shows what held it instead of getting a marker.
- The markers themselves are unchanged: a full Windows run takes about 21 hours and cannot be held inside a lane, so the full-suite comparison happens in the PRD review's run.

### The replay bench builds on Windows, the Windows caps are measured, and run.sh prints each file's time (#1297)

- `bench/replay.py` runs pytest with `--continue-on-collection-errors`: without pytest-xdist (the winsma venv has none) one test file that cannot import at the base commit stopped the whole run, so the build listed every test as added and no regression test. A build whose pytest wrote no results at all now fails with the pytest output instead of reporting "0 added, 0 regression"; `BENCH_REPLAY_DEBUG=1` prints each pytest run.
- `test/smoke/winsma/suite.sh` installs pytest into the venv, as it does setuptools.
- `test/run.sh` prints `TIME: <file> <seconds>s rc=<n>` after each file, so a `# harness-test-timeout-windows:` marker is set from a measurement. The ten raised markers now hold about twice the slowest isolated winsma run (`smoke/logs/rtdd-windows-*-1297-run*.log`); `test_lane_git.sh` runs in 40 s there and carries none.
- `test_signal_defaults.sh` runs its attach cell on Windows again (12/12 there); `test_headless_attach.sh` prints `attach.out` when the "detached" line is missing. The `test_bench_harness.py` taskkill fake runs under the interpreter, as the real `resolve_argv` does.

### A headless runner no longer dies when a reader holds `state.json` open, and two files stop running past the Windows cap (#1283)

- On Windows the rename over `state.json` is refused while a reader (status, fleetview, web) has the file open. `write_json_atomic` retried for about a second and then raised, `Runner.save()` caught only `FileNotFoundError`, and the error ended the runner or its turn thread, leaving the lane `busy` for ever. `save()` now keeps the state in memory when the rename is refused and the runner rewrites it at its next poll, and the leftover temp file is removed.
- `test/test_headless_usage_stats.sh` bounds every wait by wall-clock time (a count of tries never ended when each try started Python on a slow host), bounds the wait for the lane runner after `stop`, and keeps the runner's output so a red assertion prints it with `state.json`.
- The `test_headless_usage_stats.sh` TIMEOUT on Windows was the test, not the runner: its lane-runner case passed the fake claude as an MSYS path (`/c/hx-…/fake-claude`), which native Python read as `C:\\c\\hx-…`, so the turn ended `transient` and the wait for `idle` never finished. The case now passes `native_path` like the file's other fake-claude uses (confirmed on winsma: `state.json` carried `can't open file 'C:\\c\\hx-1283\\src\\test\\fixtures\\cli\\claude\\stream-json\\fake-claude'`).
- `test/test_lane_tend_tick.sh` is split in two (sections 9-12 are in `test/test_lane_tend_tick_2.sh`) so each half finishes under the per-test cap on Windows, where it is slower, not hung.
- Tests: `test/test_headless_core.py` (`test_save_survives_a_reader_that_holds_state_json_open_and_writes_it_on_the_next_chance`).

### Windows: a lane's long-wait park, `harness status` PR rows and pid waits work on native Windows (#1280)

- `waitlib set` parks an implementation lane by running `scripts/quota-park.sh`; it ran a bare `bash`, which on Windows is System32's WSL launcher, so every park was refused. It now resolves `bash` through `portable.resolve_argv`.
- `harness status` listed no open-PR rows on Windows: `pr_orphan_lines` runs `python3 -I`, which drops `PYTHONUTF8` and the LF sitecustomize, so printing the orphan marker raised `UnicodeEncodeError`. It now runs with `-X utf8` and writes UTF-8 with LF. (`scripts/release.sh`'s `python3 -I` only runs on the Linux release gate and is unchanged.)
- `portable.pid_alive` no longer reads a failed or timed-out MSYS winpid probe as "the process is dead" (a starved host made a live job look exited and fired its pid wait early). A probe MSYS answers "no such pid" still means dead.
- `waitlib fire` retries the spec rename when Windows refuses it while another caller holds the spec open, so of several concurrent fires one still wins and the lane is resumed (the first Windows run saw none win).
- Tests: nine Windows path/pid spelling fixes and three load-timing fixes in the lane, wait, usage, status and doctor tests; `test/test_waitlib.py`, `test/test_portable.py`, `test/test_status_orphaned.sh` pin the engine fixes.

### A parked file wait can no longer destroy the job it waits for, and a dead job wakes the issue (#1275)

- A lane that parked on `waitlib set --path` with the job's output under the lane `TMPDIR`, the Claude scratchpad or its worktree lost the job when the session ended: the session reap removes all three. Nothing noticed, and the issue sat under `waiting-quota` until the deadline (about 18h of an idle fleet on #1215). `waitlib set` now refuses a parking `--path` / `--log` / `--rc-file` under those directories (nothing written, no label change) and names the way out: a durable directory plus a detached job, or `--resume inject`.
- A `cond=file` wait is now done, with a "producer gone" reason, when its file's parent directory no longer exists or the new `--producer-pid` is dead and the file has not appeared (a pid from another pid namespace is never judged). `quota_wake_tick` wakes the issue on the next tick and comments that the run died and must be restarted. `prompts/_long_waits.md` tells lanes where a parked job must write.
- Tests: `test/test_waitlib.py`, `test/test_quota_park.sh` (section 5a), `test/test_prompt_long_waits.sh`.

### `harness update` no longer starts a fleet that was down (#1270)

- After a host reboot, crash or OOM kill, `run/worker-*.pid` still names dead pids (`harness stop`, which removes them, never ran). `fleet_roll` read every dead pid file as "relaunch this worker", so `harness update` (fleet-migrate `--all`) and supervise's auto-update started fleets that had been down. A roll now never changes run status: a fleet with no live worker at roll entry and nothing stopped by the roll is left down. A caller that stopped the workers itself asks for the relaunch with `ROLL_RELAUNCH=1`: fleet-migrate's fresh migration, and supervise's rollback for the fleets whose workers the bad release killed.
- Tests: new `test/test_roll_down_fleet.sh`; `test/test_fleet_roll_env.sh` arms a live old-engine worker instead of a dead pid file.

### The docs stop calling native Windows a verified first-class host (#1268)

- Owner's 2026-11-16 scope change on PRD #475: Windows verification is deferred while the Windows check host (winsma) is offline, and the PRD does not claim Windows parity when it closes. `README.md`, `docs/reference.md` (Native Windows section and the parity matrix intro) and `docs/windows-smoke.md` no longer say "first-class host", "not a reduced mode" or "PRD #475 is done"; each carries a "Windows verification deferred" note, and the guide lists the known Windows-only gaps (#1104-#1110, #1112, #1113, #1116, #1135, #1172). The parity matrix rows are unchanged.
- Tests: `test/test_windows_parity_doc.sh` keeps the deferred note and each listed issue number in the matrix section until the issues close; `test/test_fleet_smoke.sh` now asserts the README says verification is deferred instead of "first-class".

### Lanes and their sub-agents get a context budget (#1252)

- Measured on the bangwa fleet (PRD #691, issues #716-#722, 2026-11-16..18): about $369 for seven issues, cache reads 65% of it, 0 compactions in any lane or sub-agent transcript, largest context 804k (sub-agent) and 695k (lane). Nothing bounded a context: `scripts/portable.sh` strips every inherited `CLAUDE_CODE_*` variable, and Claude Code on the 1M window compacts only near its limit.
- New `HARNESS_LANE_CONTEXT_MAX` (default `200k`; a count, or `k` / `m`; `off` for none): a `claude` lane gets `CLAUDE_CODE_AUTO_COMPACT_WINDOW=<tokens>` as an `-e` pair after the scrub (tmux and headless), so Claude Code compacts the lane and its sub-agents at the budget. Verified in the 2.1.327 binary; Claude Code treats less than 100k as 100k and so does the knob. `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` is not used (a percentage, ignored by forks).
- the SUB-AGENT SCOPE rule in `prompts/_long_waits.md`, in the impl, resume, bug-fix and review prompts: a sub-agent is one bounded task, reads no whole repo, hands back a summary of at most 30 lines; a merge or conflict-resolution sub-agent resolves only the files it is given; long work goes to a fresh sub-agent.
- Bench: a run's results JSON records `context` (largest context, mean context per call, compactions and calls over the budget, per lane and per sub-agent), `aggregate.py` reports it, and a run prints `CONTEXT OVER BUDGET` for a lane or sub-agent past the budget (`bench/README.md` § Context per call). The before / after cache-read numbers on a bangwa-like slice need a live fleet run: tracked in a follow-up issue.
- Tests: `test/test_context_max.sh`, `test/test_prompt_subagent_scope.sh`, `test/test_bench_run.py`.

### The implementer lane writes less and in parallel; a re-review reads the diff; the bench arm ends a front door that never ends (#1244, PRD #1180)

- Cause of the medium wall time left after #1239, from the transcripts of `run-20261117-medium-harness-v3` (`bench/results/staged-1035/README.md`): the implementer lane (10.7-15.8 min of the 20.9-36.5) is output volume, about 100 output tokens a second, and its tests were 2-2.5x the size of the source (57-111k characters of test against 38-44k of source), with whole-file rewrites and regex fix-up passes in the slowest run; the review round that follows is 5.6-7.7 min, and each extra round (run 1 had three) is a lane plus a review (about 7 min).
- `prompts/impl.md` step 2a: tests are written once per file, table-driven, with shared helpers; the suite runs once on the oldest runtime the request names (run 1's first review finding was an install test that failed on Python 3.9); when 3+ test files are owed, 2-3 sub-agents write them in parallel while the lane runs its robustness pass.
- `prompts/review.md`: a re-review (the PRD already has a `harness-prd-suite sha=` comment) runs the suite, the earlier findings' repros and the probe on `git diff <sha>..HEAD`, instead of re-reading the whole project.
- `prompts/_probe.md`: the 5000-digit number also goes through the arithmetic (run 1's second finding: a `Decimal` context rounding at 28 digits) and a file with bytes that are not valid UTF-8 is the spec's unreadable-file case (the first small re-bench had 7 fuzz divergences on it).
- Re-bench, 3 runs each, no run failed, hidden tests 80/80 and 114/114, fuzz divergences 0 in all 6: small 15.5 min / $2.22, medium 20.3 min / $3.71 (was 16.4 / $2.39 and 28.1 / $3.68); `bench/results/staged-1035/README.md`, "Re-bench after #1244".
- `bench/arms/harness.py`: while a front-door turn runs, the arm ends it once every PRD is closed (`counts.front_door_ended`; `--arm-opt end_front=0` restores waiting for it). Operator decision, because it changes what the wall time measures: a front door that only sits in its own wait loop after the fleet is done (v2 run 3: 123.5 min for a fleet done after 13) is a hang of the front door, not work.

### The implementer runs the review's robustness probe, and the review runs it itself on a small project (#1239, PRD #1180)

- Measured on the six #1213 runs (`bench/results/staged-1035/README.md`): every PRD review spent 60% of its dollars ($0.7-1.7 of $1.4-2.9) on an Opus probe sub-agent that re-read the project, waited on it for about 5 minutes, then filed one I/O defect (closed pipe, oversized number, empty option value) that cost a whole extra implementer lane ($0.3-0.7, 2-6 minutes).
- `prompts/impl.md` step 2b: a lane that changes a user-visible interface runs the review's probe checklist once before it commits and fixes the defects in the same lane, with a test.
- `prompts/review.md` + new `prompts/_probe.md`: the reviewer runs the probe itself, after the suite, plus the sub-agent's other job, a spec-literal pass over the original request (every concrete rule gets one check; the implementer does the same before it commits). A sub-agent is for a project over 3000 source lines AND a suite over 2 minutes. The checklist gains an empty option value, a 5000-digit number and stdout that cannot be written. Models are unchanged.

### A PR the review opens no longer sits open with no owner; `harness status` flags such a PR `orphaned` (#1233)

- `prompts/review.md`: a review that opens a PR for its own artifacts (the PRD's full-suite logs, review notes) merges it in the same review session after the gate, as an impl lane does. If it cannot merge, it files a `ready-for-agent` issue that owns the PR (`## Blocked by` / `None`, `## Parent` / the PRD), the one exception to one issue per review round. The review is not done while a PR it opened has no owner (PR #1103 sat open for 4 days).
- `harness status`: the open-PRs block marks a PR with no linked open issue (a closing reference or its `issue/N` branch) and no live lane `⚠ orphaned`. If `gh` cannot list the issues, nothing is marked.

### Windows suite: pipe-closed, claude workspace trust and test-harness fixes (#1110)

- On Windows, `harness claude` pre-accepts the workspace-trust dialog in the native config file: the `CFG` path handed to Python is now converted with `native_path` (MSYS does not convert env vars, so Python opened a `C:\c\...` path), and the trusted-directory list also carries the `C:/x` spelling Claude Code keys projects by.
- A write into a closed pipe on native Windows, which the C runtime reports as EINVAL ("Invalid argument") instead of a broken pipe, now ends a command quietly like on Linux (`scripts/pipesafe.py`), not as `cannot write output: Invalid argument`. A named path's EINVAL, and EINVAL on other systems, still fail.
- `portable._cygpath` starts a `HARNESS_CYGPATH` script stand-in through `resolve_argv`, as `CreateProcess` cannot run an extensionless script.
- Windows-only test fixes: `test_pipe_closed.py` uses Git Bash, not WSL's `bash.exe`; the ralph flush-race delay, the guard-set caps, the tmux fallback PATH setup, the `lane_has_gh` cell and the unix-socket fixture in `test_launch_failed.sh` fit Windows. Windows-unverified: needs a winsma run.

### Windows: the tmp-hygiene and supervise-autoupdate tests clean up after themselves on Git Bash (#1106)

- `tmp_kill_rooted` (test/helpers.sh) ran a native Python that cannot read Git Bash's MSYS `/proc`, so on Windows it ended no process and a stand-in whose cwd or `HARNESS_HOME` sat in a tracked dir lived on and held the dir open. On Windows it now scans the MSYS `/proc` in bash; Linux still uses the Python scan.
- `test_supervise_autoupdate_headless.sh` ends a lane's runner by process tree and a fake claude by its Windows pid (checked against its command line), instead of an MSYS `kill` that could end an unrelated process. `test_tmp_hygiene.sh` compares the python TMPDIR in one path spelling, `test_supervise.sh` tracks its stub dir, and `test_tmp_hygiene_cli_matrix.sh` runs one CLI on Windows with a 3600 s cap.
- Windows-unverified: needs a winsma run of the seven files named in #1106. Linux behaviour is unchanged.

### `harness attach` drops a leading BOM and the CR of a CRLF line, and ends a line at a lone CR (#1127)

- A typed line that began with a UTF-8 BOM reached the CLI with the BOM, a CRLF line reached it with a trailing CR, and a line with a lone CR went out as one message with the CR inside. `harness attach` on a headless lane now strips a leading BOM and the CR of a CRLF line, and treats a lone CR as a line end, the same as LF (two messages). `test/test_headless_attach.sh`, on Linux and with `HARNESS_PLATFORM=windows`.

### Usage calibration counts all the account's spend, not just the event log's sessions (#1183, PRD #1180)

- `harness forecast`, the bench guard and `harness one` priced 1% of the weekly window at $0.46 when the real figure was at least $21: about $320 of host spend had moved the `main` window from 0 to 15% after the 2026-11-15 reset. The calibration summed only the spend of sessions the event log knew, so the nested bench fleets, ops and interactive sessions, and lanes with transcript saving off, were missing, and the bench guard refused five-run batches as "15% of the week" when they were about 2%. Issues #1031 and #1035 sat parked for four days on that number.
- The calibration now counts every message of every transcript under the account's config dir (the name the status line reports), main and sub-agents, each message once. The throwaway `claude-config` dir a bench run (or `bench/review.py`) logs in with is recorded in the account's config dir when it is created and its spend is kept there as per-minute buckets before the run deletes it, so it still counts afterwards (`bench/armlib.py`, `.harness-nested-configs.jsonl`). `harness one`'s own spend count (the stale-reading correction) reads the same set.
- When the account's spend cannot be measured (no config dir for it, or one with no `projects` directory) the calibration is `n/a` and says `spend not measured (...)`, instead of a fit from the fraction that was seen. The bench guard and `harness one` then use `HARNESS_ONE_USD_PER_PCT` if it is set, and otherwise refuse (guard, `no-calibration`) or deny (gate) naming the reason, never on a made-up number.
- The "85 pairs skipped: window reset" case: the old code treated any fall in the % as a reset, but the status lines of several fleets report stale values (17, 18, 17, 18, 19), so almost every pair was skipped. Now only a move of `resets_at` (or, with none, a fall of 10 points) is a reset; it starts a fresh segment, the pair across it is skipped and the pairs inside the new window count. A reading below the highest one of its window is ignored as stale. Only the last 8 days of readings, and the transcripts written since, are read; `test/test_forecast.py` times 3000 old transcripts and a fixture with two config dirs asserts the calibrated $/1% is within 2x of the true figure while the event-log-only figure is not.

### A lane end or a PRD close wakes the pool at once instead of at the next poll (#1183, PRD #1180)

- A one-worker bench run sat idle between lanes for 1 to 21 minutes, and the gap between `prd_closed` and the fleet seeing itself done passed 10 minutes in 6 of 27 runs. The cause: a worker that reaped a lane read a board snapshot up to a poller cycle old, found the next item not yet dispatchable (the PRD's last child still open, a review not yet due, a child the engine had just filed not listed), and slept the whole `HARNESS_POLL` (300 s). Nothing ever cut that sleep short.
- `session_end`, `prd_closed`, `child_filed` and `merged` events, and the engine's `LABEL_READY` chore, now write a stamp into `run/dispatch.wake`. Every idle wait of a pool worker is cut into 2-second slices that end as soon as the stamp changes, and the woken worker refreshes the host snapshot (one incremental read, once per wake across the fleet) before it checks the claim, so the next dispatch action starts within seconds. A wake written just before the wait begins, or while a step runs, is not lost, and a stamp the worker has already acted on does not shorten the next wait, so there is no busy loop. Pause, stop, the low-GitHub-budget slowdown and the failed-launch backoff behave as before.
- The new knob `HARNESS_DISPATCH_WAKE` (default `1`; `0` = wait out the full `HARNESS_POLL` as before) is in the configuration table, and [Waking the pool](docs/reference.md#waking-the-pool-1183) describes the mechanism. `test/test_dispatch_wake.sh` drives a fake lane end and a fake PRD close over a stale snapshot at `HARNESS_POLL=300` and asserts the next launch comes within 60 s (measured: under a second); `test/test_lane_tend_tick.sh` now pins `HARNESS_DISPATCH_WAKE=0` so it keeps testing the plain `POLL` cadence.

### Three launch failures in a row end the retries for that issue or PRD (#1183, PRD #1180)

- A bench run (`run-20261115` run 05) hit `launch_failed start_failed` on issue #2 once every poll for the whole 6 hour wall cap and scored 0 of 80: the launch backoff only doubled up to 900 seconds and never stopped, and a worker slept a whole `HARNESS_POLL` after a failed spawn, so even the first three failures took 11 minutes. Now the third consecutive launch failure of one issue or PRD (`start_failed`, or a lane gone within `HARNESS_LAUNCH_FAIL_SECS` having done nothing) gives it up: a `launch_giveup` event records the key, the count and the last reason, the log says so, and the issue or PRD gets the `agent-blocked` label, a comment with the cause, and a park like the crash-loop guard's, so no lane takes it until someone comments on it or edits its labels. The slot goes on to other work. A lane that really ran in between, or a goal that was met, clears the count, so only failures with no run between them add up. A PLAN / PRD session has no issue number and is held locally only.
- The new knob `HARNESS_LAUNCH_FAIL_MAX` (default 3, `0` = never give up, a bad value falls back to 3 with a one-time warning) sets the count. The give-up also holds the claim key locally for 6 hours, because the board snapshot shows the label only after its next refresh; after that it counts afresh. A worker whose spawn failed now sleeps until the soonest launch backoff ends instead of a whole poll, so three failures with the default backoff (60 s, then 120 s) land within about five minutes, inside the 10 minute goal, whatever `HARNESS_POLL` is. `harness status` lists a given-up issue, PRD or PLAN session until a lane of it launches again, and `harness stats` still leaves failed launches out of the session counts. `test/test_launch_giveup.sh` covers it.

### A PRD review round files at most one follow-up issue (#1183, PRD #1180)

- The owner asked for Harness to be faster and cheaper, and the bench showed 7 to 38 follow-up lanes per run, each about $0.31 and 2.4 minutes, because the reviewer filed one `ready-for-agent` issue per finding or per rtdd scope group and every review round added more lanes. A review pass now files at most one issue however many findings it holds: phase 1 gaps, step 2b I/O findings, phase 2 security findings and the phase 3 gauntlet gap all go into the same one, one checkbox per finding with its repro and expected vs actual, and one lane works it.
- Findings carry a severity, blocking or non-blocking (missing means blocking). Blocking findings stay mandatory: the reviewer still never signs off over an unfiled one (#600). Non-blocking findings that fit the `[direct]` limits in `scripts/tier.toml` (`max_criteria`, `max_files`, `max_subsystems`, `max_changed_lines`) file no issue and are listed as notes in the PRD comment, with or without blocking findings beside them; over those limits they go into the one issue.
- The rule is code, not prompt prose: `scripts/review_findings.py plan|file` takes the pass's findings as JSON and returns or files the one issue (its `## Scope` is the union of the files and tests, its trailer the `## Blocked by` `None` / `## Parent` the engine parses). `prompts/review.md` has the reviewer collect findings in one file and file them once at the end of the pass (`{{REVIEW_FINDINGS}}`, rendered by `scripts/drive.sh`), replacing the #1143 per-scope-group issues. `test/test_review_findings.py` (fixture reviews: K=0, K>=5 mixed, non-blocking below and over each limit, empty files, unicode and newlines in titles, missing severity) and `test/test_prompt_scope_grouping.sh` cover it.

### The installer's git identity check reads the global config, and `HARNESS_INSTALL_PREREQS` takes yes/no words (#1140)

- On Windows, `install.sh` read the identity from the current directory's git config, so running it inside a repo with a local `user.name` reported the identity as set even when the global one, which lanes use in other repos, was missing. It now reads `git config --global` (`GIT_AUTHOR_*` in the environment still counts).
- `HARNESS_INSTALL_PREREQS` accepts `1`/`yes`/`y`/`true`/`on` and `0`/`no`/`n`/`false`/`off`, in any case. Any other value is named on stderr (`HARNESS_INSTALL_PREREQS='maybe' is not yes or no`) and ignored, so the installer asks as before. `test/test_install_prereqs.sh`, `test/test_windows_installer.sh`.

### The README Benchmark is a 4-column table, the full log is `bench/RESULTS.md`, and the time bar is wall time (#1194)

- The README **Benchmark** section is now one sentence, one table per fixture size that has runs with only **Arm**, **Time spent**, **Cost** and **Quality** (hidden tests passed, and the median edge-case bug classes), and a link to the full log. **When to use Harness** keeps only its crossover and tier-threshold sentences. Everything that was removed (the full tables with ranges, the figure, the per-arm notes, run settings, the fuzz and ship-rule definitions, the stopped-early notes, the crossover tables) is in the new generated `bench/RESULTS.md`; `bench/figures.py --check` and `bench/crossover.py --check` cover it byte for byte.
- The figure's time bar drew the Harness (1 worker) arm about 2h12m long under a "1h 24m" label: coding and testing were summed over every agent session, and Harness sessions overlap. The bar is now exactly the median wall time; coding and testing are shares of the wall time the sessions actually covered (the union of their intervals, recorded as `session_s` in the results), and the rest is "outside sessions".

### `harness attach` to a headless lane ends once the lane has ended (#1129)

- When the attached headless lane ended, `harness attach` stayed blocked in `read` until the next keystroke and only then noticed. The read is now timed and the lane is checked every `HARNESS_ATTACH_POLL_S` seconds (default 2), also once stdin is closed: attach prints `headless lane <name> has ended` on stderr and exits 1 within a few seconds. `test/test_headless_attach.sh` covers it.

### `harness attach` with no unit prints the right usage and exits 2 (#1122)

- `harness attach` with no unit (or `harness attach ''`) printed `usage: attach.sh <unit> [issue]` on stdout and exited 0. It now prints `usage: harness attach <unit> [issue]` on stderr and exits 2. `test/test_headless_attach.sh`.

### Unknown-option errors read the same across `harness` subcommands (#1134)

- `harness supervise -x` said `unknown option -x`, `harness web -x` said `unknown argument: -x`, `harness release -x` said `unknown argument: -x` and `harness poll -x` printed only a `poller.sh` usage line. Each now prints `harness <cmd>: unknown option '<arg>'` (`unknown argument` for a word that is not dash-led) followed by `usage: harness <cmd> …` on stderr, exits 2 and prints nothing on stdout, like `harness doctor` and `harness version`. A control character in the argument is shown as `?`. `test/test_unknown_option.sh` runs each of them with `-x`.

### winsma: a closed issue's ticket no longer deadlocks the parked queue, and the wake tick makes one call (#1172)

- A lane whose issue closed while it was queued left its ticket at the head of the winsma queue, and no code ever dropped it: stale tickets were dropped only inside `lock`, which a parked queue never runs. Every parked waiter stayed at `queue position 2 of 2` until its 12 h deadline. `winsma.sh turn` now drops a dead ticket ahead of the asker (its issue is closed in the fleet's repo, or it is stale with its lane gone) and re-reads the queue in the same call; it logs the issue and session it dropped. A ticket of an issue that is still parked (`waiting-winsma`) is never dropped as dead, even when every parked ticket is stale after an outage; `lock` follows the same rule.
- `turn` is one ssh round trip (it was two), and the wake tick asks for all parked issues in one `winsma.sh turn <issue>…` call, so a pass costs at most one `WS_WAKE_TIMEOUT` instead of one per issue. The default grows from 20 s to 240 s to cover the host's latency of up to 2 minutes. A call that hits the budget is now logged as `the call to the Windows host timed out: timed out after N s` instead of `could not be asked (exit 2)` with no reason. `docs/windows-smoke.md`; `test/test_winsma.sh`, `test/test_winsma_park.sh`.

### `harness uninstall` with no terminal says why it did not remove anything (#1133)

- Run with no terminal (stdin closed or at end of file) and without `--force`, `harness uninstall` printed only `aborted — nothing removed.` on stdout. It now prints `harness uninstall: no terminal to confirm on; re-run with --force to uninstall without asking. Nothing was removed.` on stderr, leaves stdout empty and still exits 1. A typed or piped `n` keeps the old abort line. `test/test_uninstall.sh`.

### `harness attach` and `harness status` print config values and session names escaped (#1124)

- With a form feed in `HARNESS_PREFIX`, `harness attach xx` printed `no live session 'p<FF>z-xx-p0'` with the raw control character, and a U+2028 split the line on screen. `attach` (its error, its session lists) and `status` (the `prefix:` line, session names, sibling fleets, bug refs, open PRs) now escape them as `harness stats` and `harness tier` do (#952, #1003): `\u000c` for a form feed, `\u2028` for U+2028, any other C0 or C1 control character, DEL and U+2029 as `\uXXXX`, a newline `\n`, a tab `\t`. The helper is `vis` in `scripts/lib.sh`; `test_attach_status_vis.sh` covers it.

### A checkpointed tmux lane is ended once the pause or usage hold is gone (#1159)

- A lane checkpointed by a usage hold or `harness pause --force` pushed its branch, swapped its issue to `agent-paused` and then sat idle at its prompt for good on a tmux fleet: nothing ended it after the window reset or `harness resume`, so it held its pool slot and its issue was never resumed. Such a lane (checkpoint marker, issue `agent-paused`, pane idle at its prompt) is now ended on the first poll after the pause or hold is gone, and its issue resumes from its branch. Unpushed work is pushed first; a failed push keeps the lane alive and is retried. Priority and pool bug lanes follow the same rule. While the pause or hold stands, nothing is touched.
- A pool worker holding several claims no longer fills its log with `write error: Broken pipe` (`worker_has_claim` replaces the `worker_claims | head` pipes).

### `harness update` rejects arguments it does not know (#1119)

- `update.sh` used to ignore every argument it did not recognise: `harness update --help` ran an update (a real `git pull --ff-only` from a dev checkout) and `harness update --rollback -x` rolled back. `-h` and `--help` now print the usage and exit 0 with nothing changed, and an unknown or dash-led argument (`-x`, `-`, `--flag`) is a usage error on stderr, exit 2, before anything is touched. `test_update_args.sh` covers each case.

### A woken winsma issue that cannot be dispatched keeps its queue ticket (#1161)

- `winsma_wake_tick` removed `waiting-winsma` as soon as an issue's ticket was next and the lock free, even when every pool slot was taken or a usage hold paused claims. The woken issue's lane was gone and nothing refreshed its ticket, so `lock.sh` dropped it after `WS_STALE_SEC` (about 30 minutes) and the issue went to the end of any future queue (#1110, #1108). The tick now wakes an issue only when it can be dispatched at once (`winsma_wake_blocked`: a free pool slot and no usage hold); otherwise it stays parked, logs why once, and `winsma.sh turn` keeps refreshing its ticket each tick, so it still has its place when a slot frees. This covers the park-deadline wake too. `test/test_winsma_park.sh` section 8.

### A lane waiting hours on a usage window parks and frees its pool slot (#1154)

- Two bench lanes held 2 of 8 pool slots for about 45 hours, each re-arming a `cond=file` wait for the weekly window reset, while ready issues (and a woken winsma waiter) found the pool full. `harness-wait set --limit --until <epoch>` (or `--path <file> --deadline-s <s>`) from an implementation lane whose earliest wake is more than 2 hours away (`HARNESS_QUOTA_PARK_MIN_S`) now parks the lane the way `winsma.sh park` does: a `resume=redispatch` wait spec, a handoff comment, `agent-working` swapped for the new `waiting-quota` label in one edit (`HARNESS_LABEL_WAITING_QUOTA`, seeded by `harness init`), and the session ends so another ready issue takes the slot. `quota_wake_tick` re-dispatches the issue once, as a resume, when the reset time has passed and no usage hold stands, one issue per `HARNESS_WAIT_STAGGER_S`. A dirty or unpushed worktree refuses the park and keeps the session; `--resume inject` keeps the slot. The LONG WAITS prompt tells lanes to park a bench/budget block. `test/test_quota_park.sh`, `test/test_waitlib.py`.

### `harness attach` sends a final piped line with no trailing newline (#1128)

- `printf 'last line' | harness attach <unit>` never delivered `last line`: the read loop stopped at EOF without handling the partial line. A final line without a newline is now sent like any other line. `test_headless_attach.sh` covers it.

### `harness attach` prints its "no live session" error on stderr (#1123)

- `harness attach <name>` for a session that is not live wrote `no live session '…'` (and the list of near matches, and the several-orch-sessions list) to stdout, so `harness attach xx >/dev/null` showed nothing and `2>/dev/null` showed the error. They now go to stderr; the exit code is still 1. `test_headless_attach.sh` captures the two streams apart.

### `harness doctor` rejects an unknown argument (#1120)

- `harness doctor -x`, `harness doctor -`, `harness doctor --flag` and `harness doctor --fix -x` ran doctor, printed "healthy ✓" and exited 0, so a mistyped `--fx` silently ran without `--fix`. An argument other than `--fix`, `-h` or `--help` now prints `harness doctor: unknown option '<arg>'` and the usage on stderr and exits 2, before anything is checked or fixed.

### `harness uninstall` rejects what it does not know instead of ignoring it (#1118)

- `harness uninstall --force --help` ran a full uninstall: the argument loop acted only on `--force` and `--force-engine` and dropped everything else, so `-x`, `-` and `--help` with no terminal printed "aborted" with no usage. Every argument is now read before anything is touched: `--help` / `-h` print the usage and exit 0 whatever else is given, and any other argument prints `harness uninstall: unknown option '<arg>'` and the usage on stderr and exits 2, removing nothing. `test_uninstall.sh` covers `--force --help`, `-x`, `-` and `--flag`.

### `harness attach` no longer takes a dash-led argument as a unit name (#1121)

- `harness attach -x`, `attach -` and `attach --flag` looked for a session called `pz--x-p0`, `pz---p0` and so on, and `attach main -x` for `pz-main-i-x`; all printed `no live session` and exited 1. Now `--help` and `-h` print the attach usage and exit 0, any other dash-led unit is a usage error on stderr (exit 2), and an issue that is not a number is a usage error naming the value. `test/test_attach_args.sh` covers each case.

### A POSIX-only test cell on Windows is a pass, not a nameless SKIP (#1117)

- The winsma full suite printed six `SKIP (POSIX branch, no counterpart to run on a Windows host)` lines that named no parity-matrix row, against PRD #475's "every Windows skip names a row that is `n/a` on Windows". `skip_posix_branch` is now `posix_branch_off_windows`: on a real Windows host it asserts that the engine takes its Windows branch (`is_windows`, with no `HARNESS_PLATFORM` forcing it) and counts a pass; `test_portable.py` does the same. The only SKIP a Windows run prints is `windows_skip`'s, which names an `n/a` row, and `test_windows_skip.sh` checks both.

### The release gate no longer runs the full suite: it runs once per PRD, at review (#1148)

- `harness release` used to run a bare `test/run.sh` on every release, about an hour under fleet load, and 25 of its 29 runs since 10-29 filed a `gate-failed` bug. The gate is now the PRD review's recorded result when the release is at the sha the review tested (no test runs, and the release says which result it reused), otherwise rtdd Rounds 1+2 for `rtdd which --base <reviewed sha | last vX.Y.Z tag>` plus `test/guards.sh`. The review lane records the sha with a `<!-- harness-prd-suite sha=… -->` comment on the PRD; the auto-release reads it only from the fleet's own login. The `env -i` isolation, the `git archive` tree, the re-run-alone flake check and gate-failed, one bug, hold are unchanged. rtdd missing is exit 3 (safe to re-run), never a fallback to the whole suite.

### `harness update` from a v0.1.1 install says to run itself again, and the second run migrates the engine (#1116)

- On Windows, v0.1.1's own `update.sh` never recognises its git checkout (it compares `C:/x` with `/c/x`), so the logged run (`lifecycle-windows-20261112T114048Z.log`) ended with `engine now: not a link` and fell back to the install line. That script cannot be fixed from here, but the `install.sh` its pull brings is sourced by it, so the new `install.sh` now ends such a run with `NOTE: … Run 'harness update' once more` and the release the engine will move onto. The second `harness update` is run by the freshly pulled code and leaves `engine -> releases/<tag>`, the old checkout kept as `releases/git-<sha>`: two `harness update` commands, no install line. The current `update.sh` migrates in one go and never prints it.
- `test/smoke/winsma/lifecycle.sh` stage `v011` now runs exactly that on winsma, and the Windows guide documents it. `test_windows_update.sh` replays v0.1.1's `update.sh` (`test/fixtures/update-v0.1.1.sh`) against a real pull.

### rtdd no longer selects the whole suite for a changelog edit

- `CHANGELOG.md` is one node that most of the repo references, and most PRs append to it, so Round 2 picked all 254 test files for a 29-line fix (#1101). `.rtdd/config.yaml` now leaves `CHANGELOG.md`, `test/smoke/logs/**` and `bench/results/**` out of the scan: logs were counted as tests and bench transcripts as callers. #1101 measured 254 to 85 selected test files.

### The other CLIs' live headless smokes re-run at current main, each log with the lane's token usage (#1114)

- copilot, opencode, hermes, openclaw and agy each ran a real fleet session on the claude host (claim, headless lane, PR, merge, close) at v0.13.3, after the runner-core changes of 11-09 to 11-12 that the 11-08 logs predate: `test/smoke/logs/<cli>-headless-20261113T150912Z.log`, all PASS (opencode with its checkpoint and resume).
- `fleet_smoke.sh` now ends a headless run with a `== lane token usage` section, one `token usage: lane <name> <model>: in … out … cache_read … cache_write …` line per model (`test/smoke/lane_usage.sh`). `harness stats` showed usage only for copilot and hermes: a headless opencode, agy or openclaw lane's `session_end` carries none, because its stats sweep does not find the CLI's own record. The new section reads it from the CLI's store through the adapter, by the session id in the lane's `state.json` (openclaw: its lane events).
- The smoke log's `== engine` line was empty since `harness --state-dir` began to require an existing directory: it reads the version without it again.
- Still open: the codex live smoke. The account's usage limit resets 2026-11-18 15:21 UTC, so the run with a real turn is filed as #1145.

### Harness no longer writes `safe.directory` entries to the user's global git config (#1115)

- `ensure_safe` ran `git config --global --add safe.directory <dir>` for every checkout and lane worktree. The entries piled up in `~/.gitconfig` without limit and `harness uninstall` never removed them, against PRD #475 ("never `--global` or `--system`").
- `ensure_safe` now adds the directory to the process's `GIT_CONFIG_COUNT` / `GIT_CONFIG_KEY_n` / `GIT_CONFIG_VALUE_n` environment, after any entries the user's own environment already carries, and each lane's session is given its checkout and worktree the same way. The user's git config is never written, so there is nothing for uninstall to remove. `test/test_safe_directory.sh` asserts a lane launch leaves a temp `GIT_CONFIG_GLOBAL` unchanged.
- Entries a previous release already wrote to `~/.gitconfig` stay; remove them with `git config --global --unset-all safe.directory` if you no longer want them.

### The Windows release lifecycle works on winsma: a migrating `harness update` no longer deletes the release's own `update.sh`, and prune keeps the release a live worker runs from (#1104)

- On Windows a git-checkout engine's `harness update` runs from a temporary copy of itself, and that copy deletes itself first thing. The marker that tells it so (`HARNESS_UPDATE_COPY`) was handed on to the release the update then switches to, whose `update.sh` took itself for the copy and deleted itself. Every later `harness update` and `--rollback` on that host died with "update.sh: No such file or directory". The hand-off now drops the marker.
- `rel_in_use` (the check that stops prune from removing a release a live process runs from) compared a worker's `ENGINE_DIR` as Windows hands it to the process (`C:/x/...`) with the release directory in Git Bash's spelling (`/c/x/...`) as plain strings, so it never matched on Windows. Both are now compared in the same spelling.
- The tests: `test_migrate_release.sh` (and `test_hermetic_engine_2.sh`, which runs it) read the scheduled-task launcher a Windows host writes instead of a `.service` file, and fake `schtasks`, so the run no longer leaves `Harness\*` tasks on the host. `test_install_release.sh` gives the Store-stub case a wrapper script for `python` instead of a link to a venv's `python.exe`, which cannot start from another directory. `test_windows_update.sh` asserts the release's `update.sh` survives the hand-off.

### `harness-wait set --limit --until` refuses a `--deadline-s` that ends before `--until` (#1100)

- A lane on #1035 parked itself until the weekly reset with `--limit --until <reset> --deadline-s <small>`. The deadline resumes a lane like any condition, so the spec expired about 20 seconds later, the engine consumed it, and the lane sat idle with no wait spec at all (three times in nine hours); nothing would have woken it at the reset.
- `waitlib.py set --limit` now exits with "a limit park's deadline must not end before --until; omit --deadline-s" and writes no spec. Without `--deadline-s` the park has no deadline and waits for the reset. The LONG WAITS rule (`prompts/_long_waits.md`) tells lanes to omit it.

### Native Windows verified end to end on winsma, the Windows guide rewritten, and the supervisor finds fleets on Windows (#496)

The last task of PRD #475: everything the earlier tasks built, run for real on the owner's Windows 10 desktop (`winsma`) under the PRD's rules
(`C:\hx-496\` isolation, the `C:\hx-lock` lock, the before/after guard, no credential written, logs committed), plus the other CLIs' live headless
smokes on the claude host. Every parity-matrix row is now `✓` (with the test and the log that show it) or a sourced `n/a` (only `swarm submission`).

- **Live `claude` smoke on winsma** (the only run with the real Claude sign-in): claim → headless lane → PR → merge → close, a `pause --force`
  checkpoint mid-lane and the resume, then `harness stats` for the lane's Claude token usage: `test/smoke/logs/live-claude-windows-20261112T125158Z.log`.
- **Lifecycle once more on the final commit:** install by the `npx` and the `curl` line and again over it, update from v0.1.1 and from the previous
  release, `update --rollback` and forward, `uninstall --force --force-engine` leaving `HARNESS_HOME`, `HARNESS_BIN_DIR` and `HARNESS_USER_SKILLS`
  empty: `test/smoke/logs/lifecycle-windows-20261112T114048Z.log`. `update --with-skills` into the sandbox `CLAUDE_CONFIG_DIR`, and every `/harness*` skill linked:
  `test/smoke/logs/tooling-windows-20261112T120058Z.log`.
- **Operations:** `supervise --install` registers the per-home, logon-only task and a killed worker is restarted by the supervisor
  (`test/smoke/logs/e2e-windows-20261112T094302Z.log`); the web dashboard answers on a private port, from the foreground and from its task, and is gone after `web --uninstall`;
  `stats` (text, `--json`, `--issue`), `forecast`, `one check|gate`, `status`, `poll`, `migrate`, `tier` and `release --dry-run` run; `plan`, `prd` and
  `issue` each launch the injector lane: `test/smoke/logs/e2e-windows-20261112T094302Z.log`.
- **The other CLIs, live and headless on the claude host:** `opencode`, `copilot`, `hermes`, `openclaw`, `agy` (`test/smoke/logs/<cli>-headless-*.log`;
  copilot, hermes, openclaw and agy ran with the checkpoint step off, see the guide) and `codex` (`codex-headless-*.log`: its account is at its usage
  limit until 2026-11-18, so part A reports `limit`, as designed, and part B runs the real binary against the stand-in endpoint).
- **Fixed: the supervisor found no fleet on Windows.** A native Windows Python writes CRLF into a pipe, so the fleet path `sup_fleets` read ended in
  `\r`, `-f $d/config` never matched, and a killed worker was never restarted; the rules output and the auto-update phase (`sup_au_get`) had the same
  trailing CR. All three now strip it. `test/test_supervise.sh` runs them under a `python3` that ends every line with CRLF.
- **Fixed: three more reasons a killed worker stayed dead on Windows.** The supervisor's clean environment dropped `HARNESS_NATIVE_PATH_VARS` (which
  `lib.sh` reads under `set -u`, so sourcing it died silently and the pass skipped the fleet) and `HARNESS_USER_SKILLS` (so its `harness start` relinked the
  owner's real skills dir); and the task's `PATH` put `C:\Windows\System32` before `/usr/bin`, so a bare `bash` was System32's WSL stub ("no installed
  distributions") instead of Git's. All three are kept, and `detach_launch` now says why `Win32_Process.Create` failed. `test/test_supervise.sh` pins each.
- **Fixed: a winsma run could not tell that its command had killed its own shell.** A `kill -9 ""` in a first draft of the end-to-end script took the
  remote shell down, ssh still exited 0, and the run reported OK. The remote shell now ends with `WS-EXIT <status>`; a run without it fails.
  The end-of-run process sweep also matches the run folder in the `C:/hx-N/` and `/c/hx-N/` spellings, not only `C:\hx-N\` (a dashboard server started
  by a script was left running); the end-to-end script signals a process only through `kill_pid`, which refuses an empty, 0, 1 or negative pid.
- **Fixed: `harness uninstall` left `HARNESS_HOME` behind on Windows.** Python compiles the LF-stdio `sitecustomize.py` the `python3` shim puts on
  `PYTHONPATH` on its first run, and the `__pycache__` beside it kept `bin/pylf` (and so the home) alive after the uninstall. It is removed with the
  file; `test/test_windows_uninstall.sh` plants one. Found by the lifecycle run on winsma.
- **Fixed: the winsma guard failed a clean live run.** Claude Code itself re-stamps a marketplace's `lastUpdated` in the owner's
  `~/.claude/plugins/known_marketplaces.json` when a session starts under the real sign-in. The guard hashes that file with the stamp blanked (any other
  change, a moved source or a new marketplace, still fails; `test/test_winsma.sh` pins both sides), the way it already reads `~/.claude.json`.
- Two checks of the winsma scripts had gone stale and are fixed: `lifecycle.sh` tested "an old `update.sh` fails cleanly" against `origin/main`, which has
  carried the fix since #491 (it now uses `1467c2d^`), and `tooling.sh` looked for the retired `ralph-loop` registration instead of the engine's own
  `harness-ralph` plugin.
- `test/smoke/winsma/e2e.sh` (stages `supervise`, `ops`, `inject`, `supdiag`, `live`) is the script those runs send; `fleet_smoke.sh` takes
  `SMOKE_KEEP_ENV` so a run on a shared host keeps its `HARNESS_HOME` instead of the smoke's own default (the real `~/.harness`).
- **A finding, not a fix:** Task Scheduler does not start the supervise or web task on winsma over ssh: both are `InteractiveToken` tasks, they
  start at the task user's logon, and `pc` has no interactive session there (Last Result `267011`, "has not yet run"). The runs start the task's own
  command line by hand, which is what the task executes; the guide says how to see the difference.
- **Docs:** `docs/windows-smoke.md` is now the Windows guide (first-class host, the CLI table, daily use, setup, the smoke, the shared check host,
  troubleshooting); README "native Windows" no longer says reduced mode (all seven CLIs, WSL2 optional); the parity matrix has no `✓ target` left and
  `test/test_windows_parity_doc.sh` fails if one comes back.
- Filed: #662 (`pause --force` waits out `HARNESS_PAUSE_GRACE` for a headless lane that finished before its checkpoint turn).

### The six winsma matrix cells that were red by host load are green, two runs in a row (#944)

- `agy: headless-resume`, `hermes: stats-session-end-usage`, `hermes: headless-loop-mode`, `hermes: headless-stats-session-end-usage`, `openclaw: review-gauntlet` and `openclaw: headless-stats-session-end-usage` passed on winsma in two runs in a row of the agy, hermes and openclaw matrix (53/53, 51/51 and 49/49 each time), with the guard clean and `reap.ps1` finding nothing afterwards. No code change was needed: the reds predate the 8x Windows scaling of `hl_wait` (#1073) and the `proc_kill_tree` fix (#1071), which are the likeliest reason they cleared. The runs' logs and the command to rerun a cell are in `docs/windows-smoke.md`.

### A lane parked in the winsma queue is no longer claimed again from the stale board snapshot (#1092)

- `winsma.sh park` adds `waiting-winsma` and ends the lane, but the host snapshot lags the edit by minutes: the claim path still saw the issue as claimable, relaunched it about 15 seconds later, and each relaunch parked again, paying a whole session start every time (seen on #496).
- `prepare_impl`, `prebuild_build` and the REVIEW spawn now read the live labels before any worktree or label side effect. An issue or PRD that carries `waiting-winsma` there is skipped (`launch_skipped reason=winsma_parked`, rc 3, no slot lost, no backoff), a worktree pre-built for it is dropped, and it is held out of `claim_lane` and the pre-build until the mark ages out (`HARNESS_PARKED_LIVE_SECS`, default `HARNESS_PRIORITY_POLL` + 600) or the wake removes the label.
- The park's own `resume=redispatch` wait spec on the host keeps the issue out before even one `gh` call, but only while it is no older than the snapshot and the same ageout, so a label removed by hand does not block the issue for ever. `waitlib.py parked` prints the spec's creation time as a fourth column.

### An auto-release the engine roll orphaned still has its result recorded (#1068)

- An engine roll kills the worker whose `release_tick` kicked a release, and `release_run` with it. `release.sh` outlived it (it holds the flock fd), published, and nobody logged `released <sha>` or cleared `pending`, so the next worker gated and released the same entries again (a second ~1.5 h gate); a red gate (rc 4) left no `gate-failed-<sha>` marker and no bug, so the #1029 hold never engaged; any other rc left no `retry-after`.
- `release_run` now writes `inflight-<sha>` (start, reason, the `pending` entries it covers) before the job, and a wrapper that survives HUP/TERM writes `result-<sha>` (release.sh's rc) when the job exits. `release_tick` reconciles any unrecorded result first: clear the covered entries (0), write the marker and file the gate bug (4), or set `retry-after` (other). A result is claimed by rename, so two ticks never record it twice.

### The engine waits for a lane: long jobs and usage limits park the lane and resume it once, for every CLI (#1066)

- #1042's rule (`run_in_background`) relied on the model following it, and 72% of three days' spend ($1110 of $1547) still went to wait/poll wake-ups. A lane now starts a long job with `harness-wait run --deadline-s <s> --log <file> -- <command>` (`scripts/waitlib.py`, on every lane's PATH) and ends its turn. The worker tick checks the wait spec it wrote (a pid exits, a file appears, a regex appears in a log, the winsma queue) and, when the condition holds or the deadline passes, resumes the lane's session once through the adapter's resume path with `wait done: <condition>, rc=<n>, log tail: …`. No model call is made in between; the goal loops and the supervisor leave a waiting lane alone. The LONG WAITS rule (`prompts/_long_waits.md`) and the two Windows partials say so.
- The usage limit takes the same path for every CLI. Only an interactive Claude Code continues by itself after a reset; codex, copilot, hermes, openclaw, opencode and agy stop. A lane the limit freezes is parked instead of nudged every few polls, and resumed once its account's usage hold has cleared and its reset time has passed, one lane per `HARNESS_WAIT_STAGGER_S` (30) so a reset does not wake them all at once (`HARNESS_WAIT_JITTER_S`, `HARNESS_LIMIT_PARK_MIN`).
- #1034's winsma park is the same mechanism rather than a second one: `winsma.sh park` writes a wait spec (`resume=redispatch`, deadline `WS_PARK_DEADLINE_S`, default 12 h) beside the `waiting-winsma` label, and the pool's wake tick wakes the issue when its ticket is next or the deadline passes.

### Lanes run an always-run guard set, so a repo-wide guard goes red in the lane, not at the release gate (#1059)

- About half the release-gate reds were repo-wide guard tests (`test_cli_readme.sh`'s config-table row per `HARNESS_*`, `test_portable_guard.py`, `test_session_backend.sh`, `test_tmux_twins.sh`, the prompt-label lint, `test_py_runner_guard.sh`) that rtdd's coverage-based Rounds 1 and 2 never select: a change that only adds a variable, script or label executes none of them. Each red held the release for 30 minutes to 3 hours.
- `bash test/guards.sh` runs the guard set under `run.sh`'s isolation in under a minute (`list` prints it); a test joins it by carrying a `# rtdd: always` line in its first 15 lines. The lane prompts (`prompts/_rtdd.md`: impl, bug-fix, resume) have a lane run it with Round 1 and again before opening the PR. It is not the full suite.
- New `test/test_config_table.sh` is the config-table check on its own (a second, instead of `test_cli_readme.sh`'s minutes of matrix cells); `test_cli_readme.sh` keeps asserting it, through the same helper.

### A red release gate no longer files a duplicate of a triaged bug, or releases while its duplicate-closed bug's canonical is open (#1056)

- `release_gate_bug` looked for an open gate bug by label `bug` and by a title that holds the short sha, so a bug the bug lane had triaged (`bug-triaged`), or one filed for an earlier head, was invisible and a second red gate opened a duplicate (7 of the 21 gate issues from #333 to #1055). It now searches open issues by title whatever their label, and when a later head fails the same `FAILED:` test files as an open gate bug it files nothing: the new `gate-failed-<sha>` marker points at that bug and the new sha is commented there. A filed gate bug lists its failing files in a `Failing test files:` block for this comparison.
- `release_gate_held` no longer treats a gate bug closed as a duplicate as fixed: when the closing comment says `duplicate of #N` it repoints the marker to #N and keeps holding releases while #N is open (#692 closed as a duplicate of the still-open #687, the next gate ran, and it failed the same test again as #698).

### `stats.py cache-waits` counts cache rewrites after a long gap (#1045)

- `python3 scripts/stats.py cache-waits --since 24h` counts, per session and UTC hour, the calls with 100K or more cache-write tokens that follow a gap of 5 minutes or more, from the Claude transcripts; `--max-per-hour N` exits 1 over the limit. The 2026-11-09 to 2026-11-11 baseline is 1335 such calls, up to 7 per session-hour, so N = 2 (docs/reference.md).

### Lanes no longer sleep-poll long waits, and the supervisor flags a lane that burns money without committing (#1042)

- Over two days, 72% of the spend (about $1,066 of $1,470) was prompt-cache rewrites: lanes waited on the winsma lock, Windows suites, gate runs and bench batches in foreground Bash loops that slept 9-10 minutes, so every wake came after the 5-minute cache TTL and rewrote 150K-300K tokens of context.
- The implementation, resume, bug-fix and review prompts, and the two Windows-host paragraphs, now carry a LONG WAITS rule (`prompts/_long_waits.md`): a wait longer than about 4 minutes runs with `run_in_background` and its exit wakes the lane, a wait on another lane parks where a park exists (#1034), and a poll that cannot be avoided wakes under 270 seconds.
- `harness supervise` has a new alarm, `spend:<session>`: a Claude lane that spent more than `SUPERVISE_SPEND_PER_HOUR` dollars (default 10) in the last hour, with no commit in it, for two passes in a row. It is listed by `harness supervise --alarms` and resolves when the lane commits or its spend drops.

### A lane waiting for the winsma lock parks and frees its pool slot (#1034, #1038)

- An implementation lane that has queued for `C:\hx-lock` and is not next can run `winsma.sh park`: it keeps its queue ticket, posts a handoff and swaps `agent-working` for the new `waiting-winsma` label (`HARNESS_LABEL_WAITING_WINSMA`, seeded with the other labels). Its session ends and the slot is free; the label is not `agent-paused`, so the #417 self-park nudge leaves it alone.
- The pool does not dispatch an issue that carries the label. Each chores tick the engine asks `winsma.sh turn` (bounded by `WS_WAKE_TIMEOUT`) for every parked issue, which also refreshes the ticket so the place is kept; when the ticket is next and the lock is free the label is removed and the issue is resumed from its pushed branch, and its lock attempt succeeds without queueing behind a lane that queued after it. An unreachable host leaves the issue parked.
- The PRD review lane parks too (#1038): `winsma.sh park <prd> <owner/repo> --review` keeps its ticket and puts `waiting-winsma` on the PRD (no push check, no `agent-working` swap: the review has neither). The PRD is not dispatched a REVIEW while it carries the label, `check` reads the review session as done, and the same wake tick re-dispatches it as `REVIEW:<prd>` once the ticket is next.

### The winsma hold cap is enforced by the heartbeat, an idle lane cannot keep the lock, and `WS_POLL` is clamped (#1040)

- A background "driver" script (`lock`, `isolate`, a sleep loop, `cleanup`) never ran `exec`, so `WS_HOLD_MAX` never applied: one lane held `C:\hx-lock` for about 18 hours with five queued, another while its Claude session was idle. The lock's heartbeat loop now releases the lock once the hold passes `WS_HOLD_MAX` and a live lane is queued, whatever the holder is doing (a `run` is cut short only by `WS_HOLD_HARD`)
- A queued lane that finds the holder's session idle (turn ended or exited) for longer than `WS_IDLE_MAX` (default 600 s) cleans the holder's run and releases the lock
- `WS_POLL` below 300 is clamped to 300 (drivers polling every 15 s won every free-lock race); the Windows lane prompts forbid hand-rolled lock-holding drivers

### The engine tells a lane whose branch predates the winsma protocol check to rebase before it queues (#1050)

- A lane on a branch cut before #1033 has no `ws_proto_check` in `test/smoke/winsma/lock.sh`, so the #1041 protocol record cannot stop it: it kept polling beside the FIFO queue. With `HARNESS_WINDOWS_HOST` set the engine now looks at the lane's own lock code. A live lane without `ws_proto_check` is sent, once, an order to stop before any `winsma.sh` step and rebase onto `origin/<default branch>` (a chore, `winsma_stale_tick`, every `HARNESS_WINSMA_STALE_S` seconds, default 120). A lane (re)launched on a pushed branch that predates the check, such as one woken from the winsma park, gets the same order at the top of its task file. A lane is never rebased under its own feet. Branches with the check, and fleets with no Windows host, are untouched.

### The winsma lock records a protocol version; a lane on an old branch fails fast and is told to rebase (#1041)

- Each lane streams the lock code from its own worktree, so lanes on branches older than #1033 ran the take-when-free lock with a 300 s poll beside the new FIFO queue and starved for days. The host now records the lock protocol in `C:\hx-proto` (1 = take-when-free, 2 = the FIFO queue); `winsma.sh lock` and `winsma.sh run` from a client below the recorded protocol exit 1 at once with an error telling the lane to rebase onto `origin/main`, instead of waiting. A lane already running pre-#1033 code has no check to run: rebase it.

### The winsma lock is a FIFO queue with a hold cap, and `harness status` shows it (#1033)

- One lane could hold `C:\hx-lock` for about 12 hours while six others waited, and each release went to whichever waiter polled first. A lane that finds the lock held now takes a ticket in `C:\hx-queue` and the lock goes to the oldest live ticket; a lane that releases and asks again goes to the back. A ticket stale for `WS_STALE_SEC` whose lane is gone is dropped.
- Once a lock has been held longer than `WS_HOLD_MAX` (default 5400 s) and another lane is queued, `winsma.sh exec` refuses to start a new command (`hold cap reached, N lane(s) queued: release and re-queue`); a running command is never killed. `WS_HOLD_HARD` (default three times the cap, 0 = off) lets the first lane in line break a live runaway holder.
- `winsma.sh status`, and `harness status` when `HARNESS_WINDOWS_HOST` is set, show the holder, how long it has held the lock, the heartbeat age and the queue in order; an unreachable host is one `winsma: unreachable` line.

### test_cli_readme.sh and test_cli_matrix_guard.sh are green on winsma, with caps sized to what they take there (#969)

- First measured on winsma after the parallel matrix (#943): `test_cli_matrix_guard.sh` 4645 s and red, `test_cli_readme.sh` 5569 s and red (no CLI's matrix column was green). Now both pass there:
  the guard in 3290 s (42/42), the readme test in 5960 s (35/35). Their `harness-test-timeout-windows` caps are 7200 s (was 43200) and 10800 s (was 14400).
- The guard's "every headless-* row FAILs" assertions counted `headless-sweep-detached-jobs`, which runs nothing (and reads ok) on a host without `setsid` or `/proc/self/environ`, as Git Bash is; that one row is left out
  where it cannot run.
- A headless lane's start wait (`headless_sess_start`) is wall clock: its 600 tries are made to last 60 s on Windows (they ran out in ~25 s there while a native Python runner needs ~25 s to write its first state), which made
  `headless-checkpoint` and `headless-resume` fail about half the time for every CLI. The matrix's headless waits and the checkpoint grace are longer on a Windows host too.
- `openclaw_headless` hands the runner its `--config`, `--cwd` and `--state-dir` in native spelling (`C:/x`): inside the one `--flags=` word `/c/x` was read as `C:\c\x`, so the lane's transcript was written where the stats
  sweep never looked (`headless-stats-session-end-usage`). The hermes profile name hashes the worktree in native spelling too, as the headless runner does, so a headless hermes lane's `state.db` is found by session lookup
  (`headless-loop-mode`). `test_cli_matrix.sh`'s `review-gauntlet` row reads the brief path as the prompt spells it.

### Bench: a medium fixture, the plain arm's scripted nudge, and `bench/crossover.py` for "when to use Harness" (#621)

- New fixture `medium` (`bench/fixture-medium/`, **stockroom**: a stock-and-orders tool, two subsystems, 9 issues of work, a 12 KB brief) with a reference implementation, hidden tests and a blind differential fuzz written from the brief and the reference before any arm ran on it. `bench/run.py <arm> --fixture medium` runs it like the other two.
- The plain arm's one scripted nudge is now `continue until the brief is fully done` (it was `keep going, decide for yourself`); its count is reported as `continue_replies`. The Harness arms' fixed unattended line now answers the tier check as `fleet` (the user's `--prefer fleet`), so Harness really runs on a small job. The large fixture's requirement change reaches both arms through the same `ctx.next_change` at the same progress point (#592).
- `bench/crossover.py` builds the size x arm table (median and range of wall time, cost, hidden tests, fuzz classes, blind review, nudges, interventions), the quality and time crossovers (a verdict needs 5 runs a side), the tier thresholds for `scripts/tier.toml`, and the README's "When to use Harness" section; `--check` fails when either file is stale. The rules are written in the file before any number is read. `bench/results/crossover.inputs.json` names the run behind each size.
- The medium and large matrices (3 sizes x 4 arms x 5 runs) did not run: one account-week of the host's usage window is about $53 at list price and the matrix costs several hundred dollars at the medium size and thousands at the large one. Only the small size has data for both arms (the medium size has the plain arm, `run-20261111-medium`: n=5, 114/114 hidden tests, 0 fuzz classes, median 6.4 min and $1.20), so no tier threshold moved and the crossover reads "not reached at a size with 5 runs a side". The runs are #1035.

### The suite computes a CLI's matrix cells once per run, so the five adapter tests no longer time out on Windows (#1024)

- On winsma, `test_cli_codex.sh`, `test_cli_copilot.sh`, `test_cli_hermes.sh`, `test_cli_openclaw.sh` and `test_cli_opencode.sh` passed every assertion of their own and then hit the 1500 s cap in their closing
  `test_cli_matrix.sh --tsv` call: one CLI's cells take over 25 minutes there (about a minute on Linux), and the same cells were run again for `test_cli_matrix.sh`, `test_cli_readme.sh` and the next file that wanted them.
- `test/run.sh` now gives every test a `HARNESS_MATRIX_CACHE` for the run, and `test_cli_matrix.sh` keeps a CLI's finished cells there: a later run over the same fixtures, rows and environment prints them (`--tsv`) or replays
  them as passed assertions instead of running a cell. When two or more CLIs' cells are wanted (the adapter files named above, `test_cli_matrix.sh`, `test_cli_readme.sh`), `run.sh` first computes them together, in parallel,
  as a step of its own, so none of the files waits out the matrix under its own cap. A prefetch that fails changes nothing: the files run their cells themselves, as before.
- Sharing does not lower what a cell asserts and does not hide a red one: a failed cell stays `FAIL` in the cache and in every `--tsv` that reads it, and an assertion run never replays a CLI that has a red cell, it runs that
  CLI live so the failure comes with the cell's own output. `test_cli_matrix_cache.sh` covers it, and `test_cli_matrix_guard.sh` still runs every cell it checks live. Without `HARNESS_MATRIX_CACHE`
  (a direct `bash test/test_cli_codex.sh`) nothing changes.

### On Windows, ending a headless lane's turn also ends the background jobs its parent had already left behind (#627)

- Windows has no process groups, and `taskkill /T` follows only live parents, so a background job whose parent had already exited
  (a command a turn started, then the shell that started it ended) survived `sess_kill`, `harness interrupt` and a stop. The headless
  runner (`scripts/cli/headless_core.py`) now puts each turn's process in a Windows Job Object and `kill_tree` ends the job after
  `taskkill`, so every process the turn started goes, orphans included. A turn that ends on its own only lets go of its job: what it
  left running stays up, as on Linux, until the lane is killed or swept.
- The job also takes in what the turn's launcher had already started: a venv `python3.exe` starts the real interpreter before the
  runner can assign the job, so that process and the jobs it left behind were outside it (found by a probe on winsma, #627).
- The headless auto-update twin (`test_supervise_autoupdate_headless.sh`) reads a real file as `ONLINE_URL` (native curl cannot open
  `file:///etc/hostname`, so the supervisor's network gate held every action, the update included), compares one spelling of a
  worker's engine path, counts a fake claude's native pids as alive, and carries a Windows time cap. The other headless twins
  (fleet-migrate, supervise, headless lane) were already green on winsma after #605/#606/#607.
- `harness supervise` took the stable engine link only when `realpath` of the link and of the engine directory matched as text. On
  Windows they differ in spelling (`C:/…` against `/c/…`), so the supervisor restarted a dead worker through the old release's path:
  after a bad release it relaunched the dead workers from the old engine, hid the failure, and never rolled back. It compares them
  with `same_path` now (the rollback section of `test_supervise_autoupdate_headless.sh` covers it).
- The auto-update twin no longer relies on a systemd unit restart on Windows (there is none: the update re-registers the Task Scheduler
  task), the fake claude's grandchild and the stub workers sleep an hour instead of ten minutes, and the sweep twin runs the fake
  claude on the base interpreter (a venv `python3.exe` is a launcher that starts the real one outside the turn's Job Object).
- The five headless twins (fleet-migrate, supervise, headless lane, auto-update, session sweep) are 5/5 green on winsma:
  `test/smoke/logs/suite-windows-20261112T040410Z-627-5headless-twins.log`.

### `harness --version`, `harness version` and `harness help` reject an unknown extra argument (#994)

- `harness --version -x`, `harness version --bogus` and `harness help -x` exited 0 and ignored the extra argument, so a typo went unnoticed. Only `--verbose` is valid after `--version`/`version`,
  and `help` (also `-h`, `--help`) takes no argument; anything else is a usage error (exit 2) such as `harness: unknown option '-x'`, with control characters escaped as for an unknown command.

### `harness stats --events X --backfill` stays inside X's fleets, and the report on X no longer reads the default rtdd log (#1007)

- `--backfill` appended a `session_end` for every Harness transcript on the host (about 1,000 unrelated sessions in one check) into the file given with `--events`, and wrote the default `rtdd-events.jsonl`.
  With an explicit `--events X` it now adds only the sessions of the fleet prefix(es) X already holds, and leaves the default rtdd log alone unless `--rtdd-events` names one.
- A report on an explicit `--events X` showed an rtdd block from the default `$HARNESS_HOME/rtdd-events.jsonl` that had nothing to do with X. It now reads an rtdd log only when `--rtdd-events` names one.

### The internal `stats.py` subcommands reject a wrong argument count with a usage line, not a traceback (#1006)

- `python3 scripts/stats.py goal-env` with no arguments ended in `TypeError: goal_env() missing 1 required positional argument` and exit 1, and `goal-env a b c` silently dropped the extras. `goal-env`,
  `transcripts`, `usage`, `time-split`, `ran` and `parent-prd` now print one line (`stats.py goal-env: missing argument; usage: stats.py goal-env <goal> [prd]`) to stderr and exit 2 on a missing or extra argument.

### Every `harness stats` usage error has one shape (#1005)

- `harness stats --since=-x` printed a bare `harness stats: bad --since: '-x' (want …)` line, while `harness stats --prd=-x` printed the usage block and then `harness stats: error: argument --prd: …`.
  `--since`, `--prd`/`--issue` below 1 and a missing `--events`/`--rtdd-events` file now all print the usage block, then `harness stats: error: argument --X: …`; exit status stays 2 and control
  characters stay escaped. `--since -x` (a space) now gets the same real reason as `--since=-x`, not advice to write the `=` form.

### `harness`'s unknown-command error has the `harness:` prefix and always quotes the name (#1004)

- `harness -x` printed `unknown command: -x` and `harness ''` printed `unknown command: ''`, unlike the other `harness` errors (`harness: --state-dir '-x': …`). Both now read
  `harness: unknown command '<name>'`, quoted the same way for every name including the empty one, with control characters still escaped and exit status 2.

### A bodies or tier.toml parse error names its source and quotes the path like a not-found error (#1003)

- `harness forecast 3 -R o/r --bodies bad.json` reported `/p/bad.json: not valid JSON: …` and `HARNESS_TIER_TOML=bad.toml harness tier decide …` reported `/p/bad.toml: cannot parse it: …`, while a missing file
  said `--bodies '/p' does not exist`. They now read `harness forecast: --bodies '/p/bad.json': not valid JSON: …` and `harness tier: HARNESS_TIER_TOML '/p/bad.toml': cannot parse it: …` (also for a file that is not UTF-8
  or holds a number too large to read). A control character in the path stays escaped.

### A dash-led option value that is never valid gets its real reason, not "write --X=-x" (#1001)

- `harness forecast 3 --unit -x` said `'-x' looks like an option; write --unit=-x`, and the `--unit=-x` form it pointed to was then refused (`'-x' is not a unit name`). For an option that can never take a
  dash-led value the space form now gives the `=` form's message at once: `harness stats` `--fleet`, `-R`, `--prd`, `--issue`; `harness forecast` `-R`, `--unit`; `harness tier` the count options, `--prefer`, `--base`,
  `--repo-dir` (unless that directory exists), `-R`; and `bench/run.py` `--runs`, `--run-id`, `--results-dir`, `--owner`. An option that can take such a value (`--model`, `--files`, `--grader`) keeps the advice.

### The engine reads a `.harness/config` with a BOM or lone-CR line endings the way `harness stats` and `harness forecast` do (#1002)

- With a leading UTF-8 BOM the engine printed `config: line 1: HARNESS_REPO=o/r: No such file or directory` and left `HARNESS_REPO` unset, while stats and forecast resolved `o/r`; with lone-CR line endings
  it read the whole file as one assignment while stats and forecast read two keys. The engine now strips a leading BOM and folds CRLF and a lone CR to LF before sourcing, so both sides agree on every key.
  A config without either is still sourced in place. `test/test_config_encoding.sh` covers LF, BOM, CRLF and lone CR on both sides.

### `harness tier overlap` names `HARNESS_REPO` or `HARNESS_DEFAULT_BRANCH` when that is the bad value (#1000)

- `HARNESS_REPO=bad harness tier overlap --files a` reported `argument -R: 'bad' is not a repository`, and `HARNESS_DEFAULT_BRANCH=-x … -R o/r` reported `argument --base: …`, blaming an argument
  the user never gave. A bad value from the environment is now reported under the variable's name (`harness tier: HARNESS_REPO='bad' is not a repository — expected owner/name`) with exit 2;
  an explicit `-R` or `--base` keeps its message.

### `swarm-suite.sh --help` prints the usage and exits 0 (#998)

- `scripts/swarm-suite.sh --help` printed the usage on standard error and exited 2, and `-h x` was read as a worktree (`no such worktree: -h`). `-h` and `--help` as the first argument now print
  the usage on standard output and exit 0, quietly when standard output is closed or the reader stops early (`| head -1`).

### `swarm-suite.sh` runs a test file whose name starts with a dash (#996)

- A test file such as `-x.sh`, `-m.py` or `-c.py` was handed to `bash`, `grep` and `python3` as an option, so the shard failed (`bash: -.: invalid option`, or pytest exiting 5 with
  "no tests ran") even though the file passes. The default shard command now runs it as `./<name>`, so a dash-led `.sh`, a `.py` with `__main__` and a `.py` without it all report as passing.

### `swarm-suite.sh` reports a missing worktree as a usage error even without swarm (#997)

- With swarm off (`HARNESS_SWARM=off`) or missing from `PATH`, `swarm-suite.sh /nonexistent job` exited 3 with "run the suite locally", sending the caller to a path that does not exist.
  The argument and worktree checks now run first: a missing worktree exits 2 with `swarm-suite: no such worktree: …` whether or not swarm is available.

### `harness --version` keeps exit 0 when its output is cut off (#993)

- `harness --version | head -0` exited 141 (SIGPIPE), and `harness --version --verbose | head -1` did so in about 1 of 5 runs. The report is now written in one go with SIGPIPE ignored
  and a failed write dropped silently, so both forms exit 0 whether the reader stops early or standard output is closed.

### `harness --state-dir` rejects a missing path and a dash-led value (#986)

- `harness --state-dir /nonexistent/xyz stats` and `harness --state-dir -x stats` exited 0 and reported every fleet on the host, as if the option had not been given. A path that is not an
  existing directory is now a usage error (exit 2) naming the option and the escaped path, and a dash-led value after a space is rejected with the `--state-dir=-x` form suggested, as for
  the other options (#973). `harness init` may still name a directory it will create.

### swarm-suite.sh writes a valid swarm.toml when the workdir path has a control character (#982)

- `scripts/swarm-suite.sh` escaped only `\` and `"` in the `workdir` it writes to `swarm.toml`, so a path holding a form feed, newline or any other control character gave a file swarm
  could not parse (`Illegal character '\x0c'`). The submit failed, the helper exited 3 and the swarm run was silently lost. It now writes every control character (U+0000–U+001F, U+007F)
  as `\b`, `\t`, `\n`, `\f`, `\r` or `\uXXXX`.

### `harness --help` with standard output closed is quiet and exits 0 (#984)

- `harness --help >&-` (and `harness help >&-`, `harness -h >&-`, bare `harness >&-`) printed `cat: standard output: Bad file descriptor` and exited 1. The usage text is now dropped
  quietly with exit 0, as `harness stats`, `tier`, `forecast` and `bench/run.py` already do (#837); `harness --help | head -1` is unchanged.

### `swarm-suite.sh` keeps its exit status when its output is cut off (#983)

- Into a reader that stops early (`bash scripts/swarm-suite.sh <worktree> job | head -1` under default SIGPIPE handling) a red suite exited 141 instead of 1, and with standard output
  closed (`>&-`) it leaked `echo: write error: Bad file descriptor` and `cat: standard output: Bad file descriptor` on stderr. The verdict is now written so a failed write is dropped
  silently: green stays 0, red 1, not run 3.

### `harness stats --since` rejects every count that cannot be turned into a date (#974)

- `--since 99999999999999999999d` and `--since 1000000000d` silently reported over all time, while a count past 4300 digits was a usage error. A count that reaches back past year 1
  is now always `bad --since: the count is too large to turn into a date` (exit 2), however many digits it has; the `--since` help says so.

### A dash-led option value after a space is named in the error (#973)

- `harness stats --model -5-5` (also `--since`, `--fleet`, `-R`, `--prd`), `harness forecast --unit -x` (`-R`, `--bodies`), `harness tier decide --criteria -x` (`--prefer`),
  `tier overlap --files -x` (`-R`) and `bench/run.py --results-dir -x` (`--run-id`, `--runs`) said only `expected one argument`. They now say
  `argument --model: '-5-5' looks like an option; write --model=-5-5`. The `=` form already worked, and the exit status stays 2.

### A form feed in a tier.toml comment is spelled `\u000c` in the error (#971)

- A form feed in a `tier.toml` comment was reported as `Found invalid character '\x0c'`: the #912 rewrite matched only tomllib's `Illegal character` message, which it gives for a string value.
  Both messages now spell the character as `harness stats` does, `\u000c`. The exit status stays 2.

### `harness tier` with an unknown subcommand escapes control characters in its error (#970)

- `harness tier $'de\fcide '` said `invalid choice: 'de\x0ccide '`, spelling a form feed (and tab, `\x01`, `\x7f`, `\x85`) the way Python's repr does, unlike every other message in the
  tool. The name is now spelled as `stats.vis` spells it: `\u000c` for a form feed, `\u2028` for U+2028. The exit status stays 2.

### A dash-led non-number as the only positional is named in the error (#956)

- `harness forecast -x`, `bench/run.py -x` and `harness tier -x` said only `the following arguments are required: issue` (`arm`, `cmd`) and never named `-x`. The error now
  leads with `unrecognized arguments: -x`, and the exit status stays 2. `forecast -5` still names the bad number as before.

### The hermetic heavy slices no longer need hours on Windows (#963)

- `test_hermetic_heavy_1.sh` ran the whole of `test_cli_matrix.sh` under the live-fleet decoy, and on winsma it did not finish within 5400 s (the file carried a 14400 s Windows
  cap). The matrix is now cut per adapter: the decoy scan finds one `test_cli_matrix.sh@<cli>` unit for each CLI under `scripts/cli/` and runs it with `HARNESS_MATRIX_CLIS=<cli>`
  (each CLI already ran in its own subshell, so the cells are the same), and the heavy tests are shared out over four slice files, `test_hermetic_heavy_1..4.sh`, instead of three.
  No slice holds more than two CLIs' cells, about 2 minutes of matrix on Linux, and each slice carries a 7200 s Windows cap instead of 14400 s on one. `test_hermetic.sh` checks that
  every CLI has its unit and that the slices together run every unit exactly once. This was not run on winsma: it is the split, not a measured green run there.

### `bench --cost-cap-usd` refuses zero in its own validation (#955)

- `bench/run.py --cost-cap-usd=-1` said the value must be "zero or more", and then `--cost-cap-usd 0` was refused later with `bench: the caps must be positive`. The option now
  rejects zero and negative values itself, with `must be a finite number above zero` (as `--wall-cap-secs` does) and exit status 2. `--expected-usd` still accepts zero.

### `harness ''` shows the rejected empty name (#975)

- `harness ''` printed `unknown command: ` with nothing visible after the colon. The error now reads `unknown command: ''`, and the exit status stays 2.

### `harness` with an empty command name is a usage error (#953)

- `harness ""` printed the usage and exited 0, so a script running `harness "$cmd"` with an empty `$cmd` looked like it succeeded. An empty command name now prints
  `unknown command: ` and the usage on standard error and exits 2, like any other unknown command. `harness` with no arguments at all still prints the usage on standard output
  and exits 0.

### `harness` with an unknown command escapes control characters in its error (#952)

- `harness $'st\fats x'` echoed the unknown command's name to standard error with the raw form feed (or U+2028, U+2029, a C1 or other control character), so the message could
  show up broken over several lines. The name is now spelled as `harness stats`, `forecast` and `tier` spell names: `\u000c` for a form feed, `\u2028` for U+2028. Ordinary
  names, accented letters included, print unchanged.

### `harness` with an unknown command prints the usage on standard error (#951)

- `harness -x` (or any unknown command) wrote the full usage text to standard output, so a script that captured the output got it as if it were command output. The usage now
  goes to standard error after the `unknown command` line, standard output stays empty, and the exit status stays 2. `harness help`, `harness --help` and `harness -h` still
  print the usage on standard output with exit status 0.

### The task file's Original request is no longer split at a form feed or U+2028 (#950)

- `taskctx` read the issue body with `str.splitlines()`, which also breaks lines at a form feed, U+2028 and other Unicode separators, so a request containing one was cut
  short or had its line break rewritten. Only LF, CRLF and lone CR end a line now, and the `## Original request` text reaches the task file exactly as written.

### `harness tier decide` matches singular and plural to the count in its reason line (#949)

- `--criteria 1 --lines 1 --files 1 --subsystems 1` printed `1 criteria, ~1 lines, ~1 files, 1 subsystem`, and `--subsystems 0` printed `0 subsystem`. Each count in the
  reason line now uses the singular for exactly 1 and the plural for every other value, 0 included: `1 criterion, ~1 line, ~1 file, 1 subsystem` and `0 subsystems`.
  The "over the direct limits" and "will not fit one session" reasons follow the same rule.

### A PRD body with CRLF or lone-CR line endings, or a leading BOM, keeps its acceptance criteria and `## Task 1` (closes #948)

- A body typed in GitHub's web UI is often stored with CRLF line endings. The engine did not find its `## Acceptance criteria`, so it never filed the PRD's one child itself
  and dispatch fell back to `DECOMPOSE`; with `POOL=1` the child said "Everything PRD #N asks for" instead of copying the criteria. A `## Task 1` after a lone CR was missed the same way.
  A body that started with a UTF-8 BOM lost its first heading, so `parse_parent` returned nothing for `\ufeff## Parent`.
- Every heading match now sees the body with LF line endings and no leading BOM, the same normalisation #932 gave `## Parent` and `## Blocked by`.

### Windows suite: the headless runner tests and the CLI matrix run on a native host (closes #606)

- The cause of the original symptom ("timed out waiting for the runner's first state") is in #606's first comment: a Windows venv `python.exe` is a launcher, so
  `Popen.pid` is not the runner's `os.getpid()`. Across PRs #689, #690, #868, #927, #928 and this one the rest of the class was fixed: the matrix's headless
  cells started the fake agent by an MSYS path a native Python cannot open; `ps` cannot see a native runner (its model is now read from `state.json`); `agy -p /usage`
  was rewritten by Git Bash; codex's and agy's session lookups compared Windows and MSYS spellings of one directory as different; `harness supervise`'s
  fleet checks died silently on an unbound `HARNESS_NATIVE_PATH_VARS`; a headless runner gets 60 s on Windows for its first state; hermes's session lookup
  opens its db by a forward-slash URI.
- Test-side only: `wait_until N test "$(…)" = x` read once before waiting; fake `gh` label files are LF; `prereqs_ok` and the hermes/openclaw cells use native spellings;
  the fork-heavy files carry `harness-test-timeout-windows` caps (matrix 4 h, guard 12 h).
- Not covered: `test_cli_matrix_guard.sh` and `test_cli_readme.sh` have not finished on winsma (the guard reruns the matrix ~10 times); a few matrix cells
  (agy `headless-resume`, hermes and openclaw `stats-session-end-usage`) pass or fail by host load. Both are tracked in follow-up issues.

### Windows suite: `test_cli_readme.sh` and `test_cli_matrix_guard.sh` finish in a lane-sized time (#943)

- One matrix is ~8 min on Linux and ~100 min on winsma (every cell is many Git Bash forks), and the readme test ran it once, the guard about ten times,
  so neither finished under any cap. `test_cli_matrix.sh` over several CLIs (`--tsv` or asserting) is now one child run per CLI, each with a RUN_DIR of its
  own, up to `HARNESS_MATRIX_JOBS` at a time (default: the host's cores, at most 4; 1 = one after the other); the cells print in the CLIs' order, so the
  readme test reads the same table. `HARNESS_MATRIX_ROWS` now also skips the expensive arguments of a row it does not select (the lane launch, the
  transcript parse), not just the cell.
- `test_cli_matrix_guard.sh` starts its eighteen matrix runs together, each on only the rows its assertions read (the stubbed-trust run reads one row per
  CLI, not the whole matrix), and checks them once all have ended. Every assertion is unchanged; a new one checks that a 3-job run gives the 1-job run's
  cells in order and that its children overlap.

### An unrecognized trailing argument to `harness tier decide`, `overlap` or `thresholds` shows that subcommand's usage (#936)

- `harness tier decide … -x` (and a trailing `-`) was reported by the top-level parser, so the user saw the usage for `harness tier`. The usage and
  error now come from the subcommand (`usage: harness tier decide …`, `harness tier decide: error: unrecognized arguments: -x`), exit 2, the same for
  `overlap` and `thresholds`. `test_tier.sh` covers all three.

### The config reader ends an unquoted value where bash does, and a repository from config is checked like `-R` (#933)

- `stats.read_config` matched an unquoted value with `[^\s#]*`, and Python's `\s` is Unicode-aware, so `HARNESS_REPO=acme/wid<U+2028>get` read as
  `acme/wid` (bash keeps the whole value), and `KEY=a<FF>OTHER=2` split one value in two. An unquoted value now ends only at an ASCII space, tab or
  newline, or at `#`, and a line's leading blanks and the blanks around `export` and `:` are ASCII too.
- `harness forecast` used a `HARNESS_REPO` from `.harness/config` without the owner/name check `-R` gets, so a quoted `"acme/wid<U+2028>get"` printed
  `forecast #50 acme/wid get`. It is now refused with `… is not a repository — expected owner/name` (exit 2). `test_stats.py`, `test_forecast.py` cover both.

### Windows: agy's usage lookup and codex's session lookup work on a native host (#606)

- `agy_limit_usage` ran `agy -p /usage`; Git Bash rewrote the lone `/usage` argument into `C:/Program Files/Git/usage` for a native agy, so no usage
  window was ever read on Windows. The call now passes the argument unconverted (`MSYS2_ARG_CONV_EXCL`).
- `codex_session_id` compared a rollout's `cwd` with the worktree as strings, so `C:\x` (what codex writes) and `C:/x` never matched; they are compared as
  paths now. The matrix plants its codex and agy fixtures with native paths, and `prereqs_ok` runs its stub installer with the real tools on `PATH` (a
  copied `bash.exe` has no `msys-2.0.dll`).

### Windows: supervise's fleet checks run again, and a headless lane's runner gets 60 s for its first state (#606)

- `harness supervise` scrubs every `HARNESS_*` variable before it sources a fleet's `lib.sh`; on Windows that also dropped `HARNESS_NATIVE_PATH_VARS`, and
  under `set -u` the next `export_native_paths` ended that `lib.sh` silently, so a fleet check did nothing (no orphan-lock clearing, no frozen-lane nudge,
  no `harness start` for a dead worker). The default list now lives in `_NATIVE_PATH_VARS_DEFAULT`, which the scrub does not touch (`test_portable.sh`).
- `headless_sess_start` waited 10 s for the runner's first `state.json`; on a loaded Windows host a native Python runner takes longer, so a lane "did not
  start". It waits 60 s there (`_hl_start_tries`, `test_session_backend.sh`).
- Test-side only: `wait_until N test "$(…)" = x` read its value once, before waiting, in `test_headless_checkpoint.sh`, `test_headless_usage_stats.sh` and
  `test_headless_attach.sh` (now polled); `test_supervise_headless.sh` uses native paths for its rules stub and the state-dir spelling, and the scheduled-task
  launcher on Windows; `test_claude_headless.py` deletes a lane dir a running turn holds open the way Windows allows (a runner whose `state.json` is gone ends
  like one whose dir is).

### The bench Harness arms no longer install `ralph-loop` and `superpowers` (#924)

- `bench/armlib.py` installed the user-scope `ralph-loop` and `superpowers` plugins into a Harness arm's isolated config as the plugins its lanes
  need. Since #616 lanes load the engine's own `harness-ralph`, and lean lanes (#669, #595) cannot see user plugins, so neither is needed. The arm
  now installs only the engine's skills and records `isolation.engine_plugins: []`; any plugin in the front door's init stops the arm, the user's
  `ralph-loop` included. `bench/README.md` says so.

### `harness setup` no longer asks for the user's `ralph-loop` plugin (#915)

- Since #616 every `claude` lane loads the engine's own `plugins/claude/harness-ralph` and a full-config launch switches an installed `ralph-loop`
  off, yet `harness setup` still reported `MISSING claude plugin ralph-loop` or installed it. The `claude` check now needs the binary and the
  engine's `harness-ralph` directory, and `--install` installs only the binary. `HARNESS_MARKETPLACE` and `HARNESS_MARKETPLACE_NAME` are unused.

### The #608 Windows fixtures are green on winsma (#921)

- Harness fixes: `harness uninstall` keeps a release a live worker runs from when `HARNESS_HOME` is spelled `C:/x` and the worker's
  `ENGINE_DIR` `/c/x` (it removed it); `bin/harness`'s inherited-`STATE_DIR` guard and `skills_heal` compare the two spellings of one directory
  as equal instead of refusing (`harness uninstall` from inside a project exited 4); `harness doctor` finds a CRLF engine on Windows (`grep -U`:
  Git's grep strips the CR before matching, so the check never fired).
- Test fixes, each a Linux-only assumption: a fixture `PATH` of "just these tools" now holds real tools on Windows (`link_tool` in
  `test/helpers.sh` hard-links the `.exe` and Git's `msys-*.dll`; a symlink to an MSYS tool cannot be run from a `PATH` without `/usr/bin`, so
  install.sh's `dirname` came back empty and no CLI adapter loaded, which hid every Claude Code offer); a fake `rtdd` is named `rtdd.exe` on
  Windows (`rtdd_exe` asks for that first and found the host's real one); `helpers.sh` drops the host's pinned `HARNESS_USER_SKILLS`,
  `HARNESS_AGY_USER_SKILLS` and `HARNESS_CODEX_USER_SKILLS` (a winsma suite run pins them, so tests that set their own `HOME` installed skills
  into the pinned dir); `test_install_npx.sh` runs npm from Node's own folder on Windows (a linked `npm` cannot find its modules);
  `test_uninstall.sh` pins POSIX for the `--force-engine` override (Windows refuses it while another fleet runs, #490); a lone `rtdd.exe` is
  what bare `rtdd` resolves to under Git's bash; the mixed-form `TMPDIR` and launcher `<Arguments>` cases use real Windows spellings; the
  lifecycle test's fake workers sleep 600 s, not 30, so a slow host does not see them exit before the re-run.
- Slow files carry `# harness-test-timeout-windows` (1800 s; 14400 s for `test_hermetic_heavy_1.sh`, which runs `test_cli_matrix.sh`):
  `test_hermetic_heavy_1.sh`, `test_winsma.sh` (3600 s), `test_operator_skills.sh`, `test_uninstall.sh`, `test_windows_installer.sh`,
  `test_windows_lane_tooling.sh` and `test_windows_lifecycle.sh`.

### `bench/run.py` write-error message starts `bench:`, like its other messages (#900)

- The full-disk message added in #882 said `harness bench: cannot write output: ...` while every other `bench/run.py` message starts `bench:`, so
  a filter on the prefix missed it. It now reads `bench: cannot write output: No space left on device`. `harness stats`, `forecast` and `tier`
  keep `harness <cmd>:`. `test_pipe_closed.py` pins the text for each command.

### A usage error with standard error closed exits 2, not 120 (#896)

- `harness stats -x 2>&-` (and `forecast`, `tier`) exited 120: under bash a closed fd 2 is taken by the script itself, so the usage message
  could not be written and the flush of stderr at shutdown replaced the exit status. `scripts/pipesafe.py` now flushes stderr inside its guard and,
  if that fails, points it at devnull: a usage error is 2 and a successful run is 0 whether or not stderr is open. `test_pipe_closed.py` covers
  stats, forecast, tier and `bench/run.py`.

### `harness tier decide` adds `…` only to a value it cut (#894)

- A too-large count such as `--criteria 99999999999` was echoed whole but followed by `…`, as if part of it had been cut. The ellipsis now
  appears only when the echo was shortened to 20 characters. `test_tier.sh` covers a short and a long value.

### `test/run.sh` no longer passes a Python test file that runs no tests (#892)

- `test/run.sh` runs each `*.py` test as `python3 <file>`, so `test_ralph_stop_hook.py` (19 tests) and `test_bench_refeeds.py` (4) — which had no
  `if __name__ == "__main__":` runner — defined their tests, ran none and exited 0. Both now have a runner, and `run.sh` fails any Python test file
  that defines `test_` functions without one, naming the file. `test_py_runner_guard.sh` covers it, including that a failing test fails the run.

### `harness stats --since` with a huge count is a usage error (#879)

- A `--since` count of about 307 digits or more raised `OverflowError` and printed a traceback; above 4300 digits Python's own integer-conversion
  message reached the user. A count too large to turn into a date is now a one-line usage error naming `--since` (exit 2) that does not echo the digits.
  Counts that still fit, such as `999999999d`, work as before. `test_stats.py` covers 307 and 5000 digits.

### A full disk on stdout is a one-line error and exit 1, not a traceback and exit 120 (#882)

- `harness stats`, `harness forecast`, `harness tier` and `bench/run.py` ended a closed pipe quietly (#713), but any other stdout write
  error, such as `ENOSPC` on a full disk (`> /dev/full`), escaped as an `OSError` traceback plus "Exception ignored on flushing sys.stdout"
  and exit 120 (or 1). `scripts/pipesafe.py` now prints one line, `harness tier: cannot write output: No space left on device`, and exits 1.
  A closed pipe still ends quietly. `test_pipe_closed.py` writes to `/dev/full` for each command (skipped where it does not exist).

### `bench/run.py` refuses a time option above `threading.TIMEOUT_MAX` (#858)

- `--poll-secs`, `--grace-secs` and `--progress-poll-secs` (and `--wall-cap-secs`) passed the dry run with any finite value, then a live run
  crashed mid-arm when `Thread.join` raised `OverflowError`. A value above `threading.TIMEOUT_MAX` (about 9.2e9 seconds) is now a usage error
  (exit 2) that names the limit. `test_bench_run.py` covers each option.

### `harness tier decide` rejects tier.toml amounts whose estimate overflows to infinity (#856)

- Each `[estimate]` amount was checked alone, so `direct_usd_base = 1e308` plus `direct_usd_per_criterion = 1e308` passed, summed to infinity, and printed
  `~$inf` (and `"usd": Infinity`, which is not valid JSON, with `--json`). A non-finite estimate is now an error: one line on stderr naming the amounts, exit 2, nothing on stdout.
  `test_tier.sh` covers it.

### `harness tier overlap` escapes the command in its failure message and keeps git's whole first line (#857)

- When the `git diff` call failed, a `--base` holding U+2028 was echoed raw in the message, and git's error was cut at that character because it was read with `splitlines()`. The message now escapes line separators and control characters (`\u2028`), and git's first line is split only at `\n` or `\r\n`. `test_tier.sh` covers it.

### `harness tier decide` refuses a huge count with a usage error, not an OverflowError traceback (#855)

- `--criteria 999…9` (400 digits) got past `count()` and `estimate()` then failed to turn the int into a float: a traceback and exit 1. A count is now
  0 to 1,000,000,000; a larger value, however many digits, is a usage error (exit 2) saying it is too large, for every count option. `test_tier.sh` covers it.

### `forecast.py` escapes an invalid `HARNESS_ONE_USD_PER_PCT` in its stderr warning (#854)

- The warning that names an unusable `HARNESS_ONE_USD_PER_PCT` printed the value raw, so a U+2028 or a form feed in it reached
  stderr as a raw byte. It now goes through `st.vis`, the same escaping as the stdout render (#833): `\u2028`, `\u000c`.

### `bench/run.py` usage guard reads its settings and usage readings as ASCII decimal numbers only (#835)

- `HARNESS_ONE_STOP_PCT`, `HARNESS_ONE_RESERVE_PCT`, `BENCH_MIN_FREE_GB` and the percentage in each usage reading went through plain
  `float()`, which also takes `1_0`, `+5` and full-width digits (`HARNESS_ONE_STOP_PCT=9_0` was read as 90%). A setting in one of
  those forms is now reported invalid and the guard refuses; a usage reading with such a percentage is no reading. As a side effect an
  exponent (`1e2`) in these places is no longer accepted.

### Cost figures use the list price of each model version, not one price per family (#832)

- `PRICE` in `scripts/forecast.py` priced a family at one row, but the list price differs between versions. Sonnet 5.5 reads
  cache at $0.10 per Mtok (the table had $0.20), Opus 5.0 is $5 / $25 (it was priced as Opus 5.5 at $4 / $20), and Haiku 5.5 is
  $0.10 / $0.50 (it was priced as Haiku 4.5 at $1 / $5, ten times too high). `price()` now picks a row by version: Opus 5.0 and
  5.5, Sonnet 5.0 and 5.5, Haiku 4.5 and 5.5, and new Fable rows (5.2 $8 / $40, 5.1 and 5 $10 / $50) instead of the $15 / $75
  fallback. A version no row names takes the nearest row below it, a newer one the newest row; the rule is written above
  `PRICE`. Haiku 5.5's higher price above 100K prompt tokens is not modelled.
- `run-20261106` recomputes to **$6.26** for Harness (the $6.86 earlier quoted came from the wrong $0.20 Sonnet cache-read
  price) and still $0.64 for plain Claude Code. `bench/results/run-20261106/harness.json`, the README benchmark table and
  figure carry the corrected figure; `test_forecast.py` pins both arms. The earlier $6.86 entries below stay as written.

### `harness forecast` escapes line separators in the unit and account names (#833)

- A form feed, U+2028 or another line separator in the unit (`--unit` or an event's) or in a `usage_reading` account split the header, basis and `calibration` lines of the forecast.
  Every forecast text line now passes through `stats.vis`, as `harness stats` and `harness tier` do (#756, #803), so such a character prints as `\u000c` or `\u2028`.
  `test_forecast.py` covers a form feed and U+2028 in the unit and in the account.

### A failed rename of a lane's claim file no longer leaves the lane without a claim (#763)

- On Windows, renaming the claim file over an existing one while another process has it open can remove the old file and then fail, which left a launched lane with no claim and its issue free to be taken
  again; the winsma check of `test_pool_lanes.sh` section 1c caught it once in about 110 loops, after the #684 fix. `lane_claim_write` now retries a failed rename (`HARNESS_CLAIM_MV_TRIES` times, default 5)
  and as a last resort copies the claim in, so a claim that was written is never missing afterwards. `test_pool_lanes.sh` section 1c3 covers a rename that fails twice and one that always fails.

### Windows suite: a headless lane's model is read from its state, and the agy and fork-heavy tests fit a Windows host (#606)

- `scripts/cli/headless_core.py` writes the lane's `model` (`--model`, else the one in its claude flags) to `state.json`, and `fleetview.session_models` reads it
  where `ps` shows no argv: Git Bash's `ps` does not list a native Windows runner, so `harness status` showed no model for a Windows lane. `agy_session_id`
  compares the workspace keys of `last_conversations.json` as paths (`C:\x` and `C:/x` name one workspace).
- Test-side only: the fake `gh` of `test_headless_checkpoint.sh` and `test_headless_usage_stats.sh` writes its label files with LF (a CRLF made `paste -sd,`
  return `ready-for-agent\r,agent-working\r`); `test_agy.sh` and the matrix hand agy's hook and conversation map Windows paths; the quiet-clock cell of
  `test_supervise_headless.sh` compares with the pass's own start, not "within 5 s"; `test_supervise_headless.sh`, `test_cli_readme.sh`, `test_agy.sh`,
  `test_cli_matrix.sh` and `test_cli_matrix_guard.sh` carry a longer `harness-test-timeout-windows` cap, because each is many Git Bash forks and the 600 s
  cap ended the matrix at its first CLI.

### `HARNESS_RALPH_FLUSH_MS=inf` or `1e9` no longer makes the ralph Stop hook overrun its timeout (#811)

- The Stop hook re-reads the transcript for the promise for `HARNESS_RALPH_FLUSH_MS`, but `inf` or a huge value such as `1e9` made it wait past the hook's 30s timeout, so it
  was killed instead of finishing. A non-finite value (`inf`, `-inf`, `nan`) now falls back to the default 1500 ms and a value over 20000 ms is capped at 20000 ms, each with a one-time
  warning on stderr. `test_ralph_stop_hook.py` covers `inf` and `1e9`.

### `HARNESS_POOL` takes a positive ASCII integer only in the engine (#861)

- The engine read `HARNESS_POOL` with `int()`, so a full-width `１` or `+1` meant 1 (the engine then filed a single child itself even for a 40-criterion PRD), `1_0` meant 10 and `-1`
  was kept, all without a word in the log. Anything that is not a positive ASCII integer (including `0` and `abc`) now falls back to the default 3 with a one-time warning naming the value.
  `test_issuelib.py` covers `１`, `+1`, `1_0`, `-1`, `0` and `abc`.

### `HARNESS_ENGINE_CHILD_MAX` takes a non-negative ASCII integer only (#810)

- The value was read with `int()`, so `1_0` meant 10, a full-width `１５` meant 15, `-1` silently disabled engine-filed children and `abc` silently gave the default,
  all without a word in the log. Anything that is not a non-negative ASCII integer now falls back to the default 15 with a one-time warning naming the value.
  `test_issuelib.py` covers `1_0`, a full-width value, `-1`, `abc`, `+5` and `1.5`.

### `harness tier overlap --base=-x` and `-R=-x` print the overlap usage (#809)

- A dash-leading `--base` or a malformed `-R` given in the `=` form exited 2 but printed the usage of the top-level `harness tier` command, so the user did not see
  which subcommand's option was wrong. Both now print the `overlap` usage and an error naming the option, as the space-separated forms already did. `test_tier.sh` covers all four forms.

### `harness tier overlap` escapes control characters in the file names it prints (#803)

- The text output of `harness tier overlap` echoed a file name held by an open lane or PR as it was, so a name with U+2028 or a form feed reached the terminal raw
  and split one overlap across lines (the class #756 fixed for `harness stats`). Names are now escaped with `stats.vis` (`\u2028`, `\u000c`). `test_tier.sh` covers both
  characters; `--json` is unchanged.

### A closed standard output (`>&-`) no longer gives a traceback in `harness stats`, `harness tier` and `forecast.py` (#806)

- With standard output closed, `sys.stdout` is `None`; `pipesafe.run` and `stats.py`'s `_print_report` called `.flush()` on it and died with
  `AttributeError: 'NoneType' object has no attribute 'flush'` and exit 1. A closed stdout is now handled like a closed pipe: the output is dropped, nothing
  is printed to stderr, and the status is the one `main` returned (0). `test_pipe_closed.py` covers `>&-` for stats, tier and forecast.

### `bench/run.py` money and seconds options take ASCII digits only (#805)

- `--cost-cap-usd`, `--expected-usd`, `--wall-cap-secs`, `--poll-secs`, `--grace-secs` and `--progress-poll-secs` were parsed with `float()`, which also takes
  full-width and Arabic-Indic digits, `1_0` and `+5` (#784 covered the integer options only). They now accept ASCII digits with an optional decimal point and
  exit 2 naming the option otherwise. `test_bench_run.py` covers each form.

### `harness stats --since` takes ASCII digits only (#804)

- `parse_since` matched `7d` / `24h` / `30m` with `\d`, which also matches full-width and Arabic-Indic digits, so `--since ７d` and `--since ٣h` were read as 7 days
  and 3 hours and exited 0 (#784 covered the integer options only). They now exit 2 with `bad --since: '７d' (use ASCII digits only)`.
  `test_stats.py` covers both, through `parse_since` and through `harness stats report`.

### `HARNESS_SWARM_LOCAL_MAX_SECS` and `HARNESS_SWARM_SECS_PER_FILE` with a leading zero are read as decimal (#801)

- `scripts/swarm-suite.sh` used both knobs in bash arithmetic without `10#`, so `HARNESS_SWARM_LOCAL_MAX_SECS=08` or `09` printed `value too great for base`,
  skipped the small-suite check and submitted to swarm anyway, `HARNESS_SWARM_SECS_PER_FILE=09` ended with `est: unbound variable` and exit 1, and `060` was read
  as 48. Both are now read as decimal, and a value that is not a non-negative integer (or has more than 6 significant digits) falls back to the default
  (60 and 2) with a one-time warning naming the knob, like the launch knobs. `test_swarm.sh` covers `08`, `09`, `060`, `070`, a negative and an oversized value.

### `harness tier overlap` reads a PR's file name whole when it holds U+2028, U+0085 or a form feed (#802)

- `harness tier overlap` read the files an open PR changes from `gh pr diff --name-only` with `str.splitlines()`, which also breaks a line at U+2028, U+0085
  and form feed, so a PR changing `docs/a<U+2028>b.md` was recorded as `docs/a` and `b.md` and the real name reported the direct path as clear (#781 fixed the
  git side only). The `gh` output is now split on newline only. `test_tier.sh` covers a name with each of the three characters, and that its fragments stay clear.

### An oversized launch or idle-tick knob no longer wraps around and inverts the setting (#800)

- `HARNESS_LAUNCH_BACKOFF`, `HARNESS_LAUNCH_BACKOFF_MAX`, `HARNESS_LAUNCH_FAIL_SECS` and `HARNESS_TEND_IDLE_TICKS` accepted any string of digits and read it with
  `$((10#v))`, so a value of 2^63 or more (`9223372036854775808`, `99999999999999999999`) wrapped to a negative number or 0: a launch that failed a second ago
  was not held back, no launch counted as failed, and the decompose idle guard (#594) was off. A value above 86400 (one day) or with more than 6 significant
  digits now falls back to the default (60, 900, 30, 3) with the same one-time warning as a non-numeric value, so the backoff shift cannot overflow either.
  `test_launch_failed.sh` and `test_lane_tend_tick.sh` cover an oversized value for each knob.

### swarm-suite shards can no longer reach the host's tmux server (#793)

- `scripts/swarm-suite.sh` shards ran `bash test/test_x.sh` as the submitting user with no `TMUX_TMPDIR`, no `unset TMUX`, no `bwrap`: on a fleet host they
  shared its `/tmp/tmux-$UID` server, and on 2026-11-09 the PRD #587 review's shards took the shared tmux server down (the #649 failure, back through the swarm
  path). Each shard now makes a private `TMUX_TMPDIR` (under the condor scratch dir, removed with its tmux server afterwards), unsets `TMUX` / `TMUX_PANE`, and
  runs the test under `bwrap --unshare-pid` with a tmpfs over `/tmp/tmux-<uid>` when the worker has a working `bwrap` (trial run first, otherwise unwrapped with the
  private dir). `HARNESS_SWARM_SANDBOX=off` skips `bwrap`. `test/test_swarm.sh` runs a test that `tmux kill-server`s against a sentinel server standing in for the host's.

### Number arguments take ASCII digits only: `1_1`, `+5` and full-width digits are refused (#784)

- `harness forecast`, `harness stats --issue/--prd`, `harness tier decide` (every count) and `bench/run.py --runs/--workers` parsed numbers with Python's
  `int()`, so `forecast 1_1` forecast issue #11 and `tier decide --criteria ２０` read 20 criteria. A typo became a different number instead of an error.
  Each now exits 2 with `invalid int value: '1_1' (use ASCII digits only)` naming the option. `test_forecast.py`, `test_stats.py`, `test_tier.sh` and
  `test_bench_run.py` cover the three forms.

### A `HARNESS_TEND_TICK` or `HARNESS_TEND_IDLE_TICKS` that is not a number no longer kills the pool worker (#782)

- Both knobs feed bash arithmetic unchecked: `HARNESS_TEND_TICK=abc` stopped the worker on its first step (`abc: unbound variable`), `15s` left the tick
  undefined. A value that is not a non-negative integer (`abc`, `15s`, `-5`, empty) now falls back to the default (15 and 3) with one warning naming
  the knob and value, as `HARNESS_LAUNCH_BACKOFF` does (#759). `0` keeps its meaning. `test/test_lane_tend_tick.sh` covers both knobs.

### `--help` into a closed pipe ends quietly (#783)

- `{ sleep 0.3; harness stats --help; } | true` (also `forecast`, `tier`, `tier decide`, `bench/run.py`) printed `Exception ignored on flushing sys.stdout:
  BrokenPipeError` and exited 120: argparse prints the help and exits inside `parse_args`, before the closed-pipe guard saw it. `pipesafe.run` now catches that
  exit, flushes inside the guard and returns its status, and `stats.py` runs through `pipesafe.run` like the others. Help still prints, a usage error still exits 2.

### The #609 test fixes are confirmed on winsma, and a native Windows Python now finds a fake `gh` (#686)

- The first winsma run of the fake-`gh` / poller / prompt / bench tests found 17 of 20 files red. Causes fixed: a Python `subprocess.run(["gh", …])`
  never started a script first on PATH, so the real `gh.exe` answered (`portable.resolve_argv`, now used by `issuelib.py`, `forecast.py` and every `bench/`
  call of `gh`, `git`, `claude`, `harness` and `docker`; it runs a bash/python script by its shebang and finds `.cmd` shims in PATH order); `render` no longer
  lets Git Bash rewrite a `KEY=/path` value into `KEY=C:\path`; `bench/armlib.py` `engine_skills` kept a trailing backslash on Windows (so only `harness` was
  found); a Windows command line is split without eating its backslashes. The suite stage downloads `jq` (pinned by sha256) for the tests that run a `gh -q` filter.
- Test-side only: LF fixtures (`test_bench_figures`, `test_one_run` pins `core.autocrlf=false`), POSIX-only calls (`os.killpg`, `flock`, `grep $'\r'`) and
  path spellings in `test_python_lf`, `test_stats`, `test_drive`, `test_bench_*`.

### The bench usage guard refuses a usage reading outside 0-100 (#757)

- A usage command reporting `-5`% was accepted and the guard did its arithmetic with it (`-5% + 16% ...`), as it would
  with `140`%. A weekly reading below 0 or above 100 is now refused like an unparseable one (exit 3, or
  `skipped: no-usage-reading` for an `--optional` arm), and the guard names it: `usage reading -5 for acct seven_day is
  outside 0-100%`. `test/test_bench_run.py` covers a negative and an over-100 reading.

### `harness stats` and the bench usage guard escape line separators and control characters in names (#756)

- A U+2028 (or U+2029, U+0085, a form feed or another control character) inside a fleet prefix, a repo name or an account
  name was printed raw, so a terminal or log viewer showed one record on two lines (`fleet bn4e<U+2028>53c: ...`). The
  `harness stats` text output (fleet, PRD, role and issue views, and `stats mismatches`) and the `bench/run.py` guard
  message now write them as `\u2028`, `\u000c` and so on, as `--json` already did.

### `HARNESS_LAUNCH_BACKOFF` and `HARNESS_LAUNCH_BACKOFF_MAX` are checked to be numbers (#759)

- A value such as `30s`, `abc`, `-1` or `1.5` gave a bash arithmetic error or a wrong backoff after a failed launch. Each knob
  must now be a non-negative integer; anything else falls back to its default (60 and 900) with a one-time warning in the
  log, and the backoff still applies.

### Claude 3 Haiku and 3.5 Haiku are priced at their own list prices (#751)

- `price()` skipped the legacy split for Haiku, so `claude-3-5-haiku-20241022` and `claude-3-haiku` were priced at the
  current Haiku row ($1 / $5), overstating their spend in `harness stats` and the forecast. Claude 3.5 Haiku now has its
  own row ($0.80 / $4) and Claude 3 Haiku too ($0.25 / $1.25); Haiku 4.x and later keep the current row. Cache writes and
  reads follow the table's usual 1.25x / 2x / 0.1x multipliers of the input price.

### `tier.toml` thresholds are checked: a string no longer gives a traceback, and nan, inf, negative and zero values are errors (#749)

- `max_criteria = "8"` printed a `TypeError` traceback, while `nan` silently turned that check off and `-5`, `inf` or
  `max_subsystems = 0` were accepted without a word. Every `tier.toml` threshold must now be a finite number: the limits
  in `[direct]` and `[fleet]` whole numbers of 1 or more, the time and price figures in `[estimate]` 0 or more. A string,
  a boolean, `nan`, `inf`, a negative, a fraction for a count, a zero limit and a section that is not a table each give one
  line naming the file and the key (`tier.toml: direct.max_criteria = nan is not a finite number`) and exit 2, like the
  existing parse errors, for `decide` and `thresholds` alike.

### `HARNESS_ONE_USD_PER_PCT=inf` (or a tiny value) no longer makes the forecast read 0% and the one gate approve (#746)

- `inf` priced every window at 0.00%, put `Infinity` (not valid JSON) in `harness forecast --json` and let `harness one gate`
  approve with "p80 0% (fallback)". The setting must now be a finite number of at least `0.01` $ per 1%; `inf`, `nan`, `0`,
  a negative, a tiny value such as `1e-300` and non-numeric text are all invalid. An invalid value is ignored, warned about on
  stderr by `harness forecast`, recorded as `calibration.invalid` in its JSON, and named as `HARNESS_ONE_USD_PER_PCT=<value>
  invalid` by the forecast text, the one gate and the `bench/run.py` guard, which used to call a bad value "unset".

### An idle lane whose goal stays pending no longer calls gh every 15s (#721)

- Since #594 the short tend tick made one live `gh issue view` per idle lane per tick while the goal stayed pending
  (self-park grace, an auto-merge waiting, a usage-limit menu): about 240 calls an hour per lane, enough for several lanes
  on one account to hit the GitHub rate limit. The first check after the pane goes idle is still on the first idle tick, so
  `goal_satisfied` still lands within 30s. Each check that finds the goal pending now doubles the wait before the next one,
  up to `HARNESS_POLL`: about 6 calls in the first 10 idle minutes instead of 40. A busy pane resets the backoff.

### A lane that ran but ended within 30s of launch keeps its spend in `harness stats` (#720)

- The reap logged `launch_failed` for any lane gone under 30s after launch, before the session's `session_end` was
  written, and `harness stats` then dropped the whole session, tokens included. A lane that reports usage ran, whatever its
  age: stats keeps it with its tokens and cost, and the reap no longer logs `launch_failed` or backs the lane off for it. A
  launch that really failed (no session, no usage) is still logged as `launch_failed`, backed off and left out of the count.

### The pool no longer re-claims an issue that just closed, and a goal met at launch is not a failed launch (#730)

- After a lane's PR merged and closed its issue, dispatch (which reads the lagging board snapshot) could claim the closed issue
  again, build or reuse a worktree, stamp `agent-working` and launch a session that the first goal check killed 2-3 s later. The reap
  logged `launch_failed, backing off`, and each such session raised a false CHURN alert. `prepare_impl` now makes its one
  `gh issue view` first (it asks for `state` too, so there is still one call per lane switch) and, when the issue is closed, adds no
  worktree, no label and no session: it drops any pre-built worktree (`prebuilt_dropped`), emits `launch_skipped reason=issue_closed`
  and releases the claim. A closed issue is then held out of `claim_lane` and the pre-build for `HARNESS_CLOSED_LIVE_SECS`
  (default `HARNESS_PRIORITY_POLL` + 600) so the next tick does not read it again, and the pre-build checks the live state before it
  builds. A failed read keeps the old behaviour. The reap of a closed issue also removes its stale `ready-for-agent` / `agent-working`.
- A session ended by a `DONE` goal check is marked, so its quick reap logs no `launch_failed` and arms no backoff, and its
  `session_end` carries `goal_met=1`. `churn.py` treats `goal_met` and `goal_satisfied` sessions as ended on purpose.

### `bench/run.py --run-id` accepts only one short, safe path component (#717)

- `--run-id=.` wrote the results into the `--results-dir` root itself, and `--run-id=-x`, `--run-id=--flag` and a 5000-character
  id exited 0. A run id now matches `[A-Za-z0-9._-]`, is at most 128 characters, does not start with a dash and is not `.` or
  `..` (nor contains `..`, as since #674). Anything else is a usage error, exit 2. Ids such as `run-20261106` work as before.

### `harness stats` and `forecast.py` validate `-R` / `--repo` the same way (#716)

- `harness stats --repo=-x` exited 0 with "no events in range", and `forecast.py -R owner/-x` was accepted. Both now share
  one check (`stats.repo_arg`): each half of `owner/name` must be a valid GitHub name, which cannot start with a dash. Anything
  else is a usage error, exit 2. `tier.py overlap -R` uses the same pattern.

### `forecast.py`, `tier.py` and `bench/run.py` end quietly when the reader closes the pipe (#713)

- `harness forecast … | true`, `harness tier decide … | true`, `tier.py thresholds | true` and `bench/run.py … --dry-run | true`
  printed `Exception ignored on flushing sys.stdout: BrokenPipeError` on stderr and exited 120 (`| head -1` only passed
  because the output fit in the pipe buffer). All three now run through one shared helper, `scripts/pipesafe.py`, the same
  way `harness stats` already did (#671): a closed stdout ends the command with no message and the status `main` returned.

### `harness stats` prices 1-hour cache writes at the 1-hour rate (#710)

- `usage_cost` priced every folded `cache_create` token at the 5-minute write rate (1.25× input), so a session that wrote
  at the 1-hour TTL (2× input) came out low: `harness stats --by-role --since 2020-01-01` showed about $5.07 for
  `run-20261106` while the bench recompute of the same transcripts gave $6.86. The folded usage now carries
  `cache_create_1h`, the 1-hour part of `cache_create` (sub-agent transcripts included), and `usage_cost` prices it at the
  1-hour rate and the rest at the 5-minute rate. An event without the key (logged before this, a headless lane's `result`
  usage, another CLI) still prices all its cache writes at the 5-minute rate. Fleet sessions of `run-20261106` now price
  within 1% of the bench recompute; the rest of the bench's $6.86 (about $0.70) is the front-door session, the operator's own
  claude outside the fleet, which never logged a launch or session_end. `test/test_stats.py` pins it.

### The bench usage guard refuses negative, `nan` and `inf` budgets instead of passing them (#709)

- The guard only refused when `total > stop`, which is never true for `nan`, and a negative estimate lowers the total, so
  `--expected-usd -50`, `--expected-usd nan`, `--cost-cap-usd nan` (the cost cap then never fired) and
  `HARNESS_ONE_STOP_PCT=nan` all passed with exit 0 at a 97% window. Now `--expected-usd` and `--cost-cap-usd` accept only a
  finite number of zero or more (anything else is a usage error, exit 2), and a set but non-finite or out-of-range
  `HARNESS_ONE_STOP_PCT`, `HARNESS_ONE_RESERVE_PCT` or `BENCH_MIN_FREE_GB` refuses the run with a message naming it
  (cause `bad-setting`). A `nan`/`inf` usage reading or `$ per 1%` no longer counts.

### `harness tier overlap` no longer says "the direct path is clear" when it could not check (#708)

- A rate limit, an auth failure, a network error or a bad `-R` made every `gh` and `git` call in `overlap` look like "no
  files", so it printed the "clear" message with exit 0 (`--json`: `"overlap": false`) at exactly the moment it could not
  look. Now a failing `gh pr list`, `gh issue list`, `gh pr diff`, `git worktree list`, `git diff` or `git status` makes
  `overlap` print `could not check for overlap` and the failed command on stderr and exit 3 (not 0 for clear, not 1 for an
  overlap); `--json` prints `{"overlap": null, "hits": [], "error": …}`. An `agent-working` issue whose branch does not exist
  yet still owns no files. A `-R` value that is not `owner/name` (`-x`, `=-x`, `a/`, …) is a usage error, exit 2.
  `test/test_tier.sh` covers each failing call, in text and `--json`, with a stub `gh` that fails.

### `harness stats` no longer drops an events.jsonl line that starts with a UTF-8 BOM (#672)

- An event log saved with a leading BOM lost its first event without a word: the report showed 1000 output tokens instead of
  2000. The reader now strips a BOM (as it already folded CRLF and a lone CR), and a line that still cannot be parsed is
  counted: `harness stats` prints `skipped N event line(s) that could not be parsed; totals exclude them` on stderr, so the
  report on stdout is unchanged. `test/test_stats.py` covers both.

### Every call of the tmux backend targets the server the lane was created on (#670)

- #596 dropped the caller's `TMUX` for `tmux_sess_start` only. A worker holding a live `TMUX` on a server other than the
  default one under `TMUX_TMPDIR` (`tmux -L` / `-S`, or a different `TMUX_TMPDIR`) therefore created its lane on the default
  server and then looked for, typed into and killed it on its own: the lane was treated as dead, logged `launch_failed`, and
  its session was left running. Now every call in `scripts/session/tmux.sh` (find, list, type, capture, pane pid, kill, sweep,
  attach) runs with `TMUX` dropped, so the server is always the default one under `TMUX_TMPDIR`. A stale `TMUX` is ignored the
  same way; a start that leaves no session still fails loudly and logs `launch_failed`. `test/test_tmux_one_server.sh` covers
  it with two private tmux servers.

### Lean PLAN lanes can resolve every skill `writing-plans` requires (#669)

- `skill/writing-plans` named `superpowers:using-git-worktrees`, `superpowers:subagent-driven-development` and
  `superpowers:executing-plans`. A lean lane launches with `--setting-sources project,local`, so the user-scope
  superpowers plugin never loaded and those names dangled. The skill now names only `subagent-task-tree`, which the
  engine supplies, or no skill. `test/test_cli_lean.sh` walks every skill the prompts name and the skills those
  require, and fails on a name a lean lane cannot resolve. `claude_prereqs` (`harness setup --install`) no longer
  installs the `superpowers` plugin, since no lane can see it and nothing the prompts name needs it.

### With the poller off, `goal_satisfied` no longer waits for the 300s full step (#668)

- In `bench/results/ttl-ab-5m` (no poller) every `goal_satisfied` landed on the 300s full-step grid, 120–221s after the
  lane's last message, and the short tick never ended a lane early. Cause: the short tick read an idle pane as busy because
  its footer says `← 1 agent`. Claude Code draws that on every pane, a fresh session with nothing typed included, whether a
  sub-agent runs or not (real captures: `test/fixtures/cli/claude/idle.txt`, `idle-subagent-running.txt`,
  `idle-subagent-done.txt`), so the busy check always matched. The test hid it by deleting that line from `idle.txt`. A
  running sub-agent is now read from the `✻ Waiting for N background agent to finish` line above the input box, or the `◯`
  agent row under the footer; a finished agent's old `Waiting` line in the scrollback does not count.
- `<session>.idleticks` is removed when a lane is reaped, ended on its goal, found dead by the watchdog, or launched, so a
  later session with the same name no longer inherits the idle count and passes the `DECOMPOSE` idle guard early.

### Two takers of one lock no longer both get it on a Windows host, so two pool workers no longer take the same issue (#684)

- On Git Bash the lock is a `mkdir`'d directory (`scripts/portable.sh`). A taker whose `mkdir` failed asked `_mlock_stale` about the
  holder's lock, but if the holder had released in the meantime the directory was gone, and a missing directory counted as stale.
  The taker then "stole" it: it moved aside whatever lock stood there, which by then was the next taker's brand-new one (no owner
  file yet, so indistinguishable from the one judged stale), deleted it and took its place. Two takers were inside `pool.lock`
  together, both claimed the same issue, and the second claim file overwrote the first (`test_pool_lanes.sh` § 1c failed about 1
  run in 14 on winsma). A lock that is gone is now simply taken by `mkdir`; a lock moved aside for a steal is judged stale again
  and put back unless it is; and a taker whose owner file cannot be written (its directory was moved away) no longer believes it
  holds the lock. The liveness checks (`is_claimed`'s `kill -0`, the owner's `proc_alive`) were not at fault.
  `test/test_portable.sh` covers both races.
- `start_lane` also rewrote a lane's claim file (to add the pane pid) without `pool.lock`. A rename over an existing file is not
  atomic on Windows (a reader polling `[[ -f ]]` saw it missing in 6 of 1730 reads on winsma), so a claimer could read the gap as
  "no claim". The rewrite now holds `pool.lock`, as `claim_lane` and `adopt_lanes` already did (`test_pool_lanes.sh` § 1c2).
- Checked on the real Windows host (#831): `main` at the #830 fix, `test_pool_lanes.sh` § 1c (setup plus the 1c cell, suite isolation, venv python
  first on PATH) run as 4 parallel streams of 30 loops each, 120 loops in all, every one green (31 minutes).

### The short tend tick no longer waits for the poller's snapshot to see a closed issue (#667)

- On a fleet with the poller on, the #594 short tick checked an issue lane's goal against the poller's snapshot, which is
  refreshed only every `HARNESS_PRIORITY_POLL` (60s by default, 600s on some fleets), so `goal_satisfied` still lagged a closed
  issue by up to that long (+637s and +781s in the field). The gated short-tick check now reads that one issue from `gh`
  (`issuelib check … --live`: a single `gh issue view`). It still runs only while the pane is idle, so a busy lane costs no `gh`
  call; the full tend keeps reading the snapshot. `test/test_lane_tend_tick.sh` § 7 drives the real `check_session_goal` and
  `issuelib check` over a stale snapshot.

### A stale usage reading is no longer taken for the current one, and the fleets on a host share their readings (#658)

- A usage reading older than `HARNESS_USAGE_STALE_MIN` minutes (default `HARNESS_ONE_STALE_MIN`, 30; `0` = never) is stale. Below
  `HARNESS_USAGE_CHECKPOINT_PCT` it opens no hold: `usage_watch` logs `usage: <account> <window> reading is stale (…)` once per stale
  episode and records a `usage_stale` event, and the limit-message checkpoint is unchanged. At or above the threshold it still holds,
  and a reading gone stale never releases a hold: only the reset, or a fresh reading of the held window below the threshold, does.
  `harness status` marks it `STALE <age> old`.
- The claude adapter now also reads the status-line drops of every fleet in `$HARNESS_FLEETS_DIR` (`<run_dir>/usage/*.json`), the newest
  `at` per account window winning, so a fleet whose own panes stopped drawing the status line (hzhn held on a 30-hour-old 70% while a
  sibling fleet read 91% of the same account) still sees the account's usage. `harness one` reports the age of the reading that won.

### Windows suite: install, update, rollback and migrate fixtures run on Git for Windows, and the two oversized hermetic and tmp-hygiene tests are split (#608)

- The first full-suite run on winsma (#492) had these fixtures red for test-harness reasons, not engine ones. Release fixtures were served as
  `file:///c/...` (the MSYS spelling), which Git for Windows' native `curl` reads as `C:\c\...`; `file_url` in `test/helpers.sh` now spells it
  natively (`rel_server`, `test_update_release.sh`, `test_update.sh`, `test_web_install.sh`; `test_file_url.sh` covers it). Tests that
  narrowed `PATH` to `/usr/bin:/bin` lost `curl` and `git` (they live in `/mingw64/bin` there): `sys_path` gives the right system directories.
- `test_windows_lifecycle.sh` no longer needs `setsid` (absent on Git Bash) in its fake powershell and compares native paths; `test_winsma.sh`
  expects the `C:/` spelling `ws_env` prints and gives its lock-waiter case the time a state read costs on Windows.
- `test_hermetic.sh` ran about 60 other test files in one process (440 s on Linux, several times that on Windows) and `test_tmp_hygiene.sh`
  ran five (583 s). Both are now split into files that each finish under the 300 s cap: `test_hermetic_{state,fleets,agy}.sh`,
  `test_hermetic_engine_{1..4}.sh` and `test_hermetic_roll_{1..6}.sh` (slices of the same scans, with `test_hermetic.sh` asserting that the
  slices together cover every scanned test), `test_hermetic_heavy_{1..3}.sh` (one each for `test_cli_matrix.sh` and the two
  `test_supervise_autoupdate*.sh`, which alone fill a slice), and `test_tmp_hygiene_{claim,drive,watchdog,supervise,cli_matrix}.sh`. The
  shared helpers live in `test/hermetic_lib.sh` and `test/tmp_hygiene_lib.sh`, which `run.sh` does not run.

### A lean Claude lane no longer stops at the Bypass Permissions and CLAUDE.md-imports dialogs, and a supervisor-visible dialog is a stuck lane (#660)

- Since lean lanes (#595) a Claude lane on the tmux backend could launch into two dialogs nothing answered. `--setting-sources project,local`
  hides the user `settings.json` that holds `skipDangerousModePermissionPrompt`, so every launch asked "Bypass Permissions mode" (default
  `No, exit`). And the operator's global `CLAUDE.md` is then a project memory file whose `@` import lies outside the repository, so the first
  launch into a repository with no recorded answer asked "Allow external CLAUDE.md file imports?".
- `claude_bypass` now also writes `skipDangerousModePermissionPrompt: true` into the worktree's `.claude/settings.local.json`
  (`claude_bypassed` checks for it). The workspace pre-accept sets `hasClaudeMdExternalIncludesWarningShown` next to
  `hasTrustDialogAccepted`, for the lane directory and, for a linked worktree, for its main checkout, where Claude Code keeps the answer.
  `hasClaudeMdExternalIncludesApproved` is never set true (imports stay disabled) and an answer already recorded is kept.
- `harness supervise` no longer ignores a pane a dialog owns. Once it is quiet past the nudge threshold it logs `dialog: <session> has sat
  on a CLI dialog …` and records a `dialog_stuck` event, never types into the pane, and at the kill threshold checkpoints and ends the
  session through the frozen-session path so the pool re-dispatches it.
- The self-park nudge (#417) sends nothing into a dialog-owned pane, and ignores a lane launched less than `HARNESS_SELFPARK_LAUNCH_GRACE_S`
  (600) ago: a resumed paused issue still carries `agent-paused` until its lane removes it.

### A stale usage reading no longer releases a usage hold, keeps one from opening, or lets `harness one gate` approve what `phase` checkpoints (#659)

- The claude adapter's readings are status-line drops, and they stop updating once every session on the account is checkpointed. `usage_watch`
  released a hold on any below-threshold reading, so a 27-hour-old 70% reading deleted a correct hold (the real value was 91%) and the pool
  resumed claims in a window that had not reset; the same reading also kept a hold from opening. `cli_limit_usage` lines now carry an optional
  5th column, the epoch the reading was taken (absent = a live query), and a hold is released only when its window's `resets_at` has passed
  or a reading of the held window taken after the hold opened is below `HARNESS_USAGE_CHECKPOINT_PCT`. A stale claude reading below the
  threshold is brought up by the account's transcript spend since it (cached, `HARNESS_USAGE_SPEND_TTL`) before it is compared.
- `harness one gate` now counts the spend since each reading, as `harness one phase` does, so the two no longer answer differently on the same
  data (the incident: gate APPROVE, phase CHECKPOINT after $523 of spend). Where the spend cannot be counted, the stale pad still applies.

### The fake-`gh`, poller, prompt and bench tests run green on native Windows: Python writes LF, git's `C:/` paths are read, Python finds Git's bash (#609)

- The first full-suite run on the Windows check host (#492) had 96 red files; the class this fixes is a tool whose output the engine
  or a test reads and gets wrong. Three of the causes were Harness bugs, the rest were Linux-only assumptions in tests.
- **A native Windows Python writes `\n` as CRLF**, so every `$(python3 …)` in the engine read a stray CR and `render` produced lane
  prompts with CRLF line endings (a multi-line phrase of a prompt no longer matched). The `python3` shim `install.sh` writes now puts a
  `sitecustomize.py` (new `pylf/` directory beside it, written by `python_lf_dir` and removed by `harness uninstall`) on `PYTHONPATH` that
  sets stdout and stderr to LF. `harness update` rewrites it with the shim. The Windows suite stage does the same for its venv python.
- **`git.exe` answers `C:/…`, bash compares `/c/…`.** `remove_session_worktrees` never matched a worktree git listed, so a session's
  `worktree-*` branch stayed; `sweep_orphan_bug_worktrees` read `--git-common-dir` as a relative path and removed the dead lane's
  worktree without its local `issue/<n>` branch. The new `posix_path` (portable.sh, `cygpath -u`; the identity on Linux) fixes both.
- **A bare `bash` from native Python is WSL's.** `CreateProcess` looks in `System32` before `PATH`, so `bench/run.py` (the usage
  reading its guard needs: `bench guard: REFUSED: no weekly usage reading`) and `session_backend.lane_rows_argv` ran WSL's launcher. They
  use `portable.bash_exe()` now (`HARNESS_BASH`, else the first `bash` on `PATH`, as `portable.winpid_of` already did).
- Tests: the `jq` that a fake `gh` runs ends its lines CRLF where `gh -q` does not (`test_gauntlet.sh`, `test_security_audit.sh`,
  `test_handoff.sh` strip it); `test_stats.sh`'s CRLF python no longer starts through `env -i`, which a native Windows python will not
  survive; `test_fleet_smoke.sh` pins `SMOKE_PLATFORM=posix` for its tmux flows. The suite stage installs `setuptools` into its venv
  (the bench grader's `pip install --no-build-isolation` needs it). New: `test_python_lf.sh`.
  `test_bench_harness.py`'s MCP-isolation case no longer races the arm: the fake front door waits to be terminated at its init
  instead of running `harness init` first (it failed about one run in two on a loaded host, on main too).

### The Windows test suite no longer asserts POSIX-only mechanisms on a Windows host (#607)

- The first full-suite run on winsma (#492) left 96 of 168 test files red. The ones in this change asserted how Linux does something
  — a `flock` fd inherited by a child, a systemd unit, an `apt-get` hint, procps `ps -o`, a tmux pane — where Windows has a counterpart that
  another test covers, or read a Windows path or pid wrongly. Each now runs the branch the host runs, or is fixed where the code was wrong.
- `fleetview.run_cmd` resolves the program through `PATH` and `PATHEXT` on native Windows. `CreateProcess` searched System32 first, so the
  bare `bash` of the headless session probe was WSL's, and it appended only `.exe`, so a `gh.cmd` or `tmux.cmd` shim was never found.
- Lock tests take their locks through `lock_try` / `lock_acquire` (`flock` on Linux, the owned `mkdir` lock on Windows); the cells that
  prove the POSIX implementation itself (`flock` fd inheritance, `fcntl`, `os.kill(pid, 0)`) skip on a real Windows host through
  `skip_posix_branch` and still run on Linux. The package-manager offers and the systemd unit run with the POSIX branch forced
  (`test_install_prereqs.sh`, `test_web_install.sh`); `test_web_install.sh` gains a Windows section for the scheduled task.
- Python tests record pids through `test/pidfix.py` (a fake `/proc` that maps a native pid to itself), so a fleet reads a live process as live.
  The portable-use guard keys its allowlist on forward slashes on every OS.
- `fleet_slugs_of` compares an owner directory and a registered project in their native spelling (the registry holds `C:/x` where a session
  names `/c/x`), and the registry and poller readers in `lib.sh` write `\n`, not the `\r\n` a native Windows Python defaults to, so a
  carriage return no longer ends up inside the last field a `read` gets (`harness status` printed `(acme/gadget\r)`).
- `test/run.sh` takes `# harness-test-timeout-windows: <seconds>` in a test file: on a Windows host with a cap set, that is its cap when
  longer. `test_pool_lanes.sh` takes about two minutes on Linux and sixteen under Git Bash.
- The release fixture serves `file:///C:/...` to a native `curl`; `test_windows_update.sh` runs with real symlinks and the engine's
  `C:/` spelling on a Windows host, and `test_doctor.sh`, `test_install.sh`, `test_status*.sh`, `test_prefix_guard.sh`, `test_portable.*`
  and the web tests give a Windows host the fixtures it needs (`.cmd` shims for their `tmux` / `gh` stubs, native registry paths, the
  headless backend).
### Windows: one directory, one spelling — `posix_path` / `native_path` in `portable.sh` and `portable.py`, and the test suite no longer compares `C:/x` with `/c/x` (#605)

- The first full-suite run on the Windows check host (#492) had 96 red files. A large share had one cause: a path built in one spelling
  (`C:/x`, from `HARNESS_HOME`/`TMPDIR`, from `export_native_paths`, from `os.path.abspath`) compared with, or handed to a tool that
  wants, the other (`/c/x`, from `pwd`, `realpath`, `mktemp`; a native Python cannot open it, and Git Bash rewrites a bare `/proj/b`
  to `C:/Program Files/Git/proj/b`).
- Engine fixes, once, behind the portable helpers: `posix_path` / `same_path` (`portable.sh`) and `native_path` / `posix_path`
  (`portable.py`; the shell already had `native_path`). A lane's `PATH` entry for `scripts/lane-bin` is now in MSYS form: it held
  `C:/…`, and a drive colon splits a colon-separated `PATH`, so a Windows lane never found the git trailer wrapper. `fleet_migrate.py`
  wrote `C:\…` into the config's `HARNESS_CHECKOUT` (bash read the backslashes as escapes). The codex, copilot and openclaw adapters find
  a trusted folder, a rollout's `cwd` or a `[projects]` table by the directory, not by its spelling, and write one spelling (no
  `C:/x\y` skill dirs, no backslashes in a transcript path that `read` would eat).
  Hermes asked `os.kill(pid, 0)` whether a delegation's owner was alive, which ends the process (or raises) on Windows: it asks
  `portable.pid_alive` now. A hangup of an openclaw pane's loop found the turn's process tree with `ps -o`, which Git Bash's `ps`
  lacks, so the turn outlived the pane: on Windows the loop ends it through `proc_kill_tree` (taskkill /T). Test:
  `test_cli_openclaw.sh` drives that with a `ps` that refuses `-o` and a recording `taskkill`.
  On the real host that was not enough: `taskkill /T` follows Windows parents, and an MSYS fork or `exec` leaves a child (the turn's own
  `sleep &`) whose Windows parent is gone. `proc_kill_tree` now also reads the MSYS descendants from `/proc/*/status` (`proc_msys_descendants`)
  before it kills anything, and signals them. Test: `test_portable.sh` runs it against real processes with a taskkill that does nothing.
- The five adapter tests (codex, copilot, hermes, openclaw, opencode) each ran the whole CLI matrix and kept one CLI's cells; they now
  compute only their own (`HARNESS_MATRIX_CLIS`), which is what let them finish inside the per-test cap on a Windows host.
- Tests: `helpers.sh` gains `posix_path`, `assert_path_eq` and `grep_path`; the tests that compared engine paths with `pwd`/`mktemp` ones,
  that made a made-up `/proj/b` or `/old/proj` go through a native Python, that embedded a path in a `python3 -c` program, that `ln -s`
  (a copy on Windows) or `chmod`ed (no effect on NTFS) now do it in a way that holds on both.

### Windows suite: the headless runner tests start their runner with the real interpreter, so they reach its first state (#606)

- Cause: on winsma `python3` is a venv `python.exe`, and a Windows venv's `python.exe` is a launcher that starts the base interpreter as a
  child. The runner tests waited for `runner_pid == Popen.pid`, but the runner's own `os.getpid()` is the child's, so the first state
  never matched and every `test_*_headless.py` timed out ("timed out waiting for the runner's first state"). A `proc.kill()` ended only
  the launcher, which also left the runner behind.
- The tests now start a runner with `test/hlproc.py`'s `RUNNER_PY` (the base interpreter on Windows, `sys.executable` elsewhere), probe a
  process with `OpenProcess` instead of `os.kill(pid, 0)` (which ends a process on Windows), and end one with `taskkill /T /F`. The
  SIGTERM test uses the stop file on Windows, where no signal reaches a process from outside.

### While a lane runs, the pool builds the next claimable issue's worktree ahead, so a lane switch skips the `worktree add` and the hook (#644)

- The last item of #618: a lane switch still paid `git worktree add`, the worktree hook and the `ensure_*` setup after the claim, about 10 s
  of the 10-15 s switch in run-20261106. While a lane runs, the chores now build the worktree of the next claimable issue
  (`prebuild_tick`, once per full step, one worktree at a time); when that issue is claimed, `prepare_impl` reuses it, moves its branch to
  today's `origin/<default branch>` and only renders the task file.
- The issue is not labelled `agent-working` while its worktree is pre-built, and holds no claim: the label is still stamped when the lane
  starts (#416). A marker file in `run/prebuilt/` says whose the worktree is. `reap_team` keeps off a worktree that has one, and
  `busy_issues_for` does not count it, so the issue stays claimable. The marker is `building` while the add runs, which holds the issue
  back from every claim.
- The worktree is removed (with its local branch and marker) as soon as its issue is no longer claimable: claimed by someone else
  (`agent-working`), closed, blocked, or backed off after a failed launch. The check-then-remove runs under `run/pool.lock`, where claims
  are written, so a claim that lands first keeps the worktree. A dead builder's marker, or a marker whose worktree is gone, is swept. A
  failed add is not retried for `HARNESS_PREBUILD_RETRY_SECS` (600). `HARNESS_PREBUILD=0` turns it off.

### Test runs can no longer reach the host's shared tmux server; a roll starts a fleet with its own configured CLI binary (#649)

- Three times on 2026-11-07 a lane's test run killed the host's default tmux server (`/tmp/tmux-$UID/default`) and took every other lane
  with it. tmux does not fail when `$TMUX_TMPDIR` names a directory that no longer exists: it silently uses `/tmp/tmux-$UID/`. A test that
  wiped the private home it had pinned (`test_supervise_autoupdate.sh`'s `fresh_host` removed `$HOME_PIN/tmux`) then ran its `tmux
  kill-server` at the host's server, and still passed.
- The suite now puts a fail-closed `tmux` guard (`test/guard/tmux`) first on `PATH` (`run.sh`, and `pin_host_home` for a direct `bash
  test_foo.sh`). It refuses any tmux call, with exit 97 and a stderr line naming the test, while `TMUX_TMPDIR` is unset, empty, missing or
  `/tmp`, or `TMUX` names a socket outside it; otherwise it runs the next `tmux` on `PATH`. `test_supervise_autoupdate.sh` and
  `test_fleet_migrate.sh` keep their private tmux dir outside the host root they wipe. `test_tmux_fallback_guard.sh` covers the guard and a
  planted wiping test that must fail under `run.sh`.
- `fleet_roll` (and so `harness update`, `harness start`'s roll and supervise's auto-update) starts a fleet with the fleet config that
  `lib.sh` and the CLI adapters export dropped from the environment. Config lines are `: "${VAR:=…}"`, so an inherited `HARNESS_CLAUDE_BIN=claude`
  beat the fleet's own configured wrapper: every priority and bug lane on the host launched bare `claude`, outside the host's lane sandbox. Path
  seams (`*_DIR`, `*_HOME`, `*_FILE`) and `HARNESS_START_*` still pass. `test_fleet_roll_env.sh` covers every adapter's `_BIN`/`_FLAGS`/`_TIMEOUT`,
  `HARNESS_CLI` and `HARNESS_SESSION_BACKEND`.
- `tmp_kill_rooted` (the sweep behind every test's `tmp_cleanup`) now ignores a tracked root that is shallow, is `$HOME`, or contains `$HOME` or
  the host's `~/.harness`, so a stray broad root can never stop a user's live workers and lanes. `test_tmp_kill_rooted_scope.sh` covers it.

### `start`, `start --recover`, `fleet_roll` and `status` look at the process table, not only the pid files: no second worker beside a live one (#647)

- A fleet ran 27 pool/priority workers instead of 3 for about 40 hours: 24 orphan v0.5.0 workers (8 full sets) beside the 3 official v0.9.0
  ones. A lane running a test had written stand-in pid files into the live `run/`; the manager's `start --recover` then cleared the pid
  files as stale and `pool.sh` / `priority.sh`, seeing no live pid, launched a full new set while the real workers kept running, named by
  nothing. Neither `start`, `fleet_roll` (whose "all live workers current" read only `run/*.pid`) nor `harness status` ever looked at the
  workers themselves again, and the extra claimers and reapers are a likely cause of races such as #643.
- `harness start` (also `--recover`, `harness resume` and the `fleet_roll` relaunch) now scans for live top-level `pool-worker.sh` /
  `priority-worker.sh` processes of its own `STATE_DIR` (by realpath) before it launches a slot. One that no pid file names is adopted into
  the slot's pid file when it is on the current engine, otherwise stopped with TERM; the choice is printed with the pid. A worker holding a
  bug claim is never killed: its slot is not launched and the pid is printed. A worker in a slot the pool does not launch is stopped, so a
  start leaves at most `POOL` + 1 workers.
- `fleet_roll` finds such untracked workers too and stops them under `run/pool.lock`, deferring any with a bug claim, logging `ACT roll:
  stopped untracked …`; a dry run only logs. `harness status` prints a `⚠ duplicate workers` warning listing the pids and slots when more
  workers are running than the pid files name, or a slot has two.
- A worker's own `$(…)` and background subshell forks (same command line and environment), another fleet's workers and a `grep
  pool-worker.sh` are never counted, adopted or killed. Without a `/proc` (macOS) nothing is found and behaviour is as before.

### A reap can no longer delete a lane's worktree 5 s before its session starts; adoption validates the lane; a leftover old-loop worker is stopped (#643)

- On a fleet running two engine versions, a v0.5.0 worker left over from before a roll launched impl lanes without a lane
  claim. A v0.9.0 worker's reap deleted the worktree of #618 between the old loop's `git worktree add` and its launch, and the
  session started in an empty directory, sat idle for 2.5 h holding a pool slot, and was then adopted. Four changes close it:
  the reap spares a claimless worktree younger than the launch grace (`HARNESS_LAUNCH_FAIL_SECS`, 30 s) that never had a
  session, and re-checks the claim under `run/pool.lock` before it removes anything; `spawn_impl` no longer launches into a
  worktree that is not a git worktree or has no task file; adoption kills (and logs, as a `lane_adopt_rejected` event) a live
  impl session whose worktree is not on `issue/<N>` with its `.harness-task.md`, so the issue is re-dispatched; and
  `fleet_roll` (so `harness start`, `harness update` and supervise auto-update) stops a live worker of the retired unit-claim
  loop that no pid file names, logging a `WARN` instead when it cannot verify the process. The worker log warns once per pid
  while such a worker is alive.

### Every agent commit credits Harness: a `Co-authored-by` trailer from a `lane-bin/git` wrapper (#642)

- A commit a Harness agent session makes now ends with `Co-authored-by: Harness <353635118+vocanicz-harness[bot]@users.noreply.github.com>`
  (the `vocanicz-harness[bot]` GitHub App), the way Claude Code credits Claude. GitHub shows the Harness avatar on those commits and lists it
  under the repo's contributors; a squash merge keeps the trailer in the default message. `scripts/lane-bin/git` adds `--trailer` to
  `git commit` (skipping global options such as `-C <dir>` and `-c k=v` to find the subcommand) and passes every other command through
  untouched; an amend or a message that already ends with the trailer does not get it twice. It works for every CLI the fleet runs and does
  not depend on prompt wording; Claude Code's own `Co-Authored-By: Claude` line stays beside it.
- `scripts/lane-bin` is now first on the `PATH` of **every** lane (impl, bug-fix, resume, plan, inject), not only a submodule repo's;
  `lane-bin/gh` still runs the gitlink guard only where there is a `.gitmodules`, so `gh` behaves as before elsewhere.
- Opt out with `HARNESS_COAUTHOR=` (empty) in `.harness/config` or the environment; any other value replaces the trailer.
  Covered by `test/test_lane_git.sh`.

### Fewer serial waits: review sub-agent beside the suite, small suites local, no-op rebase skipped, fewer `gh` calls per lane switch (#618)

- Review: `prompts/review.md` starts the review sub-agent first and runs the suite while it works (it used to start after about 80 s of
  serial checks). `scripts/swarm-suite.sh` exits `3` ("run it locally") for a small suite: files × `HARNESS_SWARM_SECS_PER_FILE`
  (default 2) under `HARNESS_SWARM_LOCAL_MAX_SECS` (default 60; `0` = always swarm). In run-20261106 the swarm job took 61 s and gave
  a false red where a local run takes about 2 s.
- Implementer: `prompts/impl.md` skips the rebase and the re-gate when `git rev-list HEAD..origin/<default-branch>` is empty, and
  merges with one direct `gh pr merge --squash --delete-branch`; the promise is printed once it exits 0 (the engine's `merged` check
  confirms it). `--auto` is only the retry for a merge that failed. `bug-fix.md` and `resume.md` are unchanged.
- Lane switch: `default_branch` asks GitHub once per fleet (kept in `RUN_DIR` for an hour; a gh failure is never kept). Spawning an
  impl lane makes one `gh issue view` for its issue: the labels, the issue text and the parent PRD for stats attribution all come off
  that answer (the parent PRD's own `## Original request` still costs its own view). The fixed `sleep 1.5` after a tmux session
  starts is gone. `test/test_lane_switch.sh`, `test/test_prompt_fast_ship.sh` and `test/test_swarm.sh` cover them.

### The engine files one child itself for a small PRD or POOL=1: no decompose session (#614)

- In bench run-20261106 the decompose session cost $1.29 and split a 4.7 KB brief into 6 issues, which 6 implementer sessions
  then ran one after another, each paying a ~35k-token start. `dispatch()` now has a `FILE_CHILD` action that takes no slot
  and no session: the pool's chores run `file_child`, which files one `[AFK] Implement PRD #N` issue with a single
  `gh issue create`, labelled ready. Its body carries the PRD's `## Acceptance criteria` section word for word, `## Blocked by`
  `None`, and the `## Parent` / `Part of #N` attribution. It fires for a PRD with no child yet when `HARNESS_POOL=1`, or when
  the PRD lists 1 to K acceptance criteria (`HARNESS_ENGINE_CHILD_MAX`, default 15). A larger PRD with `HARNESS_POOL` above 1,
  a PRD with no criteria section, and a PRD with a `## Task 1` plan-first section still go through decompose. The PRD session
  in front and the REVIEW after the child closes are unchanged. `file_child` checks for an existing child by title and leaves a
  marker, so a snapshot that lags a poll behind cannot file two.

### "When to use Harness": a tier check (direct / single lane / fleet) before setup or new work (#619)

- In bench run-20261106 a 3-minute single-session job took Harness 59 minutes and about $7.58, against $0.64 done in the
  session. `/harness <idea>` now runs a tier check as its step 0, before the install and `harness init`; `/harness-prd`,
  `/harness-issue` and `/harness-arc` run it first too. The session grills just enough to estimate, then
  `harness tier decide` names the tier (direct: do it in the session on a branch with a PR; single lane: PRD, one child,
  review; fleet: the full flow), the reason, and a rough time and cost for direct and fleet. The user can override either way
  (`--prefer`). The thresholds live in one file, `scripts/tier.toml`, marked provisional until #621 recalibrates them.
- On a live fleet a direct fix first runs `harness tier overlap --files …`: it refuses (exit 1) and routes to `/harness-issue`
  when an open `agent-working` issue's branch or worktree, or an open PR, touches any of the files. A direct fix records
  `Direct fix: fits one session` in its PR body. The `/harness` rule "don't do a unit's work by hand" now allows such a fix.
  `test/test_tier.sh` covers the three tiers, the override, and the overlap check against a stubbed `gh` and real worktrees.

### The engine owns the Claude goal-loop Stop hook: a short nudge, no re-feed while a sub-agent runs, no lost promise (#616)

- In bench run-20261106 the user-scope `ralph-loop` plugin's hook re-sent the whole task prompt 15 times (about 39.6k tokens,
  $1.87 of turns after the first re-feed, about 85 s): the decompose lane printed `<promise>DECOMPOSE DONE</promise>` and was
  re-fed three more times, and the reviewer was re-fed four times while it waited on its own background sub-agent. The engine now
  ships the hook (`plugins/claude/harness-ralph`) and every `claude` lane launch loads it with `--plugin-dir`, lean or full.
  A lean launch no longer needs a `ralph-loop` plugin on the host; a full-config launch switches an installed `ralph-loop` off for
  the lane so the two hooks do not both re-feed.
- Before nudging, the hook re-checks the transcript for the promise for up to `HARNESS_RALPH_FLUSH_MS` (1500 ms), so a final
  message flushed just after Stop fires ends the loop. A Stop while a background sub-agent runs gets no nudge (and a sub-agent
  whose transcript has not moved for `HARNESS_RALPH_AGENT_STALE_S`, 1800 s, no longer holds it). The nudge is
  `Not done: <goal>` plus a line to continue or print the promise; the whole task is re-sent only after a context compaction.
- The bench records `refeeds` and `refeed_tokens` per run (and in the aggregate); run-20261106 measures 15 and about 39.6k.
  `test/test_ralph_stop_hook.py`, `test/test_bench_refeeds.py` and `test/test_cli_lean.sh` pin the behaviour.

### The task file carries the issue, the caveman rules and the user's original request, and no prompt can hit the `gh issue view` error (#617)

- In bench run-20261106 every plain `gh issue view N` failed with the "Projects (classic) is being deprecated" error and
  lanes retried with `--json`, a wasted turn in 8 of 9 sessions. Every prompt's `gh issue view` now passes
  `--json title,body,labels,comments`, and `test/test_task_context.sh` greps the prompts for the bare form.
- `.harness-task.md` now holds the issue title, body and comments (the one `gh issue view` call `prepare_impl` already made
  for the labels is widened, no extra call). The parent PRD is inlined only when the issue is its sole child.
- The caveman rules are inlined in `prompts/_caveman.md`; no lane invokes the `caveman` skill, saving a turn per session.
- PRDs carry an `## Original request` section with the user's words verbatim (`/harness`, `prompts/prd.md`). Implementer and
  reviewer task files put it at the top with the rule that it outranks the PRD, which outranks the issue.
- `scripts/taskctx.py lint` flags a function or library an issue names that is in neither the original request nor the repo at the
  base commit (run-20261106's issue #2 named `str.splitlines()`); the implementer's task file lists such names as its own call.

### The PRD review judges against the brief and files every user-visible I/O finding (#600)

- In bench run-20261106 the review's probe sub-agent found the UTF-8 byte-order-mark bug but filed it as a minor observation
  "consistent with 'read as UTF-8'"; the review judged against the PRD, never read `brief.md`, and signed off with no
  follow-up issue. `prompts/review.md` now tells the reviewer to find the original brief or spec in the repo (`brief.md`,
  `HARNESS_SPEC`, ...) and judge against it as well as the PRD, with the brief winning a disagreement. Every finding about
  user-visible input or output, of any severity, becomes a `ready-for-agent` follow-up issue before sign-off. The probe
  sub-agent always runs a fixed robustness checklist: for a CLI, dash-leading values (positional and option), output piped
  into `head -1`, a UTF-8 BOM, CRLF and lone-CR line endings, and a form feed or U+2028 inside a field; for any other
  interface it writes the equivalent checklist first. `test/test_prompt_review_probe.sh` pins each rule.

### Running fleets pick up the tend tick, launch check and lean lane context through the engine roll, with no manual step (#602)

- The engine roll (`fleet_roll`, run by `harness update`, `harness start` and `harness supervise`) restarted a worker only when its
  `ENGINE_DIR` differed from the new engine's. A git-checkout engine that `update` fast-forwards in place keeps the same
  directory, so its running workers stayed on the old loop, without the 15 s lane tend tick (#594) and the launch check (#596).
  `pool.sh` and `priority.sh` now export `HARNESS_ENGINE_STAMP` (`engine_stamp` in `scripts/portable.sh`, a checksum of the engine's
  scripts) to the worker they launch, and `fleet_roll` also rolls a worker whose stamp differs from the engine's current one.
  A worker that predates the stamp on a git checkout is rolled once: that one-time migration is the roll's own. Lane sessions keep
  running and the relaunched worker adopts them. A worker on a release directory is unchanged: the release never changes under it.
- Lanes launch from the worker's engine, so a lane launched after the roll carries the lean-context flags (#595) with no further step.
- `harness update` no longer prints "pause, drain, stop, start --recover". It prints a note only for a worker the roll deferred
  because it holds a bug claim, which the next roll moves on its own. `test/test_engine_roll.sh` covers the roll.

### The implementer treats a known gap as a failed gate (#599)

- In bench run-20261106 the implementer of issue #5 wrote "Known gap: An AMOUNT like `-abc` exits 2 instead of 1" only in its
  chat output, merged anyway and output the done promise. `prompts/impl.md` now carries a KNOWN-GAP GATE in its closing promise paragraph: a known gap against the
  issue's acceptance criteria or the brief is a failed gate. The implementer fixes it, or files it as a follow-up under the
  `_followup.md` rules and links it in the PR body, and never outputs the done promise over a gap that is neither fixed nor
  filed. `test/test_prompt_known_gap.sh` pins the rule.

### A small PRD stays small: decompose splits only when it pays, the PRD stops prescribing primitives (#598)

- In bench run-20261106 a 4.7 KB brief became 6 issues, 6 implementer sessions and 6 PRs, one of them a final
  sweep/README issue that repeated what review Phase 1 already does. `prompts/decompose.md` now carries a slicing rule that
  explicitly overrides the vendored `to-issues` skill's "prefer many thin slices": with `POOL` 1 it files one issue (unless
  the PRD has more than ~15 acceptance criteria or unrelated subsystems); with `POOL` above 1 it splits only when the
  dependency graph is at least 2 wide at its top; it never files a final sweep, README or acceptance-check issue (docs go
  into the slices). The engine passes `POOL` into the decompose render (`scripts/drive.sh`) as an upper bound on parallelism.
- Neither `prompts/prd.md` nor `prompts/decompose.md` may add an implementation primitive the brief does not require.
  In the bench run the PRD prescribed `str.splitlines()` and "read as UTF-8", and decompose copied it into an issue; that
  caused the byte-order-mark and form-feed / U+2028 bugs. They state the behaviour instead. `test/test_prompt_decompose.sh`
  pins both rules and the `POOL` render.

### Cost figures use current list prices (#597)

- `scripts/forecast.py` still priced Opus at $5 / $25 and Sonnet at $3 / $15 per Mtok (cache read $0.50 / $0.30), the 4.x
  prices, so every reported dollar figure ran about 1.5× high. `PRICE` now carries the 5.x list prices: Opus $4 / $20,
  Sonnet $2 / $10, cache reads $0.20 for both, cache writes at 1.25× (5 minutes) and 2× (1 hour) input. Opus and Sonnet
  4.x and older (`claude-opus-4-1`, `claude-3-5-sonnet`, ...) keep the old rows. The `harness one` budget gate, `harness
  stats` and `bench/run.py` read the same table.
- Run `run-20261106` is re-costed from its committed logs: $6.86 for Harness (was $10.28) and $0.64 for plain Claude
  Code (was $0.92).

### A tmux launch counts only if the session exists; an instantly dead lane backs off (#596)

- A stale inherited `TMUX=` (its socket directory gone) made `tmux new-session` print `error creating …` but exit 0, so
  the launch was logged as a success and the worker re-claimed at once with no backoff: in a benchmark run the first
  3.7 minutes were 13 DECOMPOSE launches that died in 0-1s, and `harness stats` counted 21 sessions where 9 ran.
  `tmux_sess_start` now confirms the session with `has-session` and fails when it is missing, and no longer passes the
  caller's `TMUX` through; a pool worker started with a stale `TMUX` drops it at start.
- A lane that is gone within 30s of its launch (`HARNESS_LAUNCH_FAIL_SECS`) logs a `launch_failed` event, and the worker
  holds that issue or PRD action back for `HARNESS_LAUNCH_BACKOFF` seconds (60, doubling per consecutive failure up to
  `HARNESS_LAUNCH_BACKOFF_MAX`, 900) before claiming it again; other ready work is claimed meanwhile.
- `harness stats` does not count a `launch_failed` lane as a session.

### Lean lane context: Claude lanes start without the operator's user-scope config (#595)

- Every lane inherited the operator's whole personal Claude Code config (186 skills, user plugins, MCP servers and
  hooks): about 13k tokens of fixed context, re-cached with the 1h TTL in every session. A `claude` lane now launches
  with `--setting-sources project,local --strict-mcp-config` and `--disallowedTools` for the tools no lane used
  (`Workflow`, `ScheduleWakeup`, `ReportFindings`, `ListAgents`, and `AskUserQuestion` on an autonomous fleet). In 12
  local runs the first-turn cache write fell from 32.5k to 3.85k tokens. The Skill tool stays (`--disable-slash-commands`
  would remove it), and no custom `--tools` list is used (it misses the shared prompt cache).
- The engine supplies what a lane uses. Each skill a prompt names is linked into the worktree's `.claude/skills` from the
  engine's `skill/<name>` (rtdd's own from the user skills dir), git-excluded so `git add -A` never commits it; a skill the
  project ships itself is left alone. The goal loop's Stop hook, the `ralph-loop` plugin, is loaded with `--plugin-dir`.
- `HARNESS_CLAUDE_LEAN=0` launches with the full config as before. A `--setting-sources` in `HARNESS_CLAUDE_FLAGS`, or a
  host with no `ralph-loop` plugin to load, does too, so the goal loop never breaks silently. The other CLI backends cannot
  drop user config without dropping what a lane needs; each is listed with the reason in `docs/cli-capabilities.md`
  (§ Lean lane). `test/test_cli_lean.sh` pins the flags, the skills and the engine-supplies-every-prompt-skill check.

### A worker tends its own lane on a ~15s tick (#594)

- In bench run-20261106 every lane sat idle about 5.5 minutes after its work finished, because the worker only checked
  the lane's goal on its `POLL`-spaced tick. A worker that owns a live lane now ticks every `HARNESS_TEND_TICK` (15s) and
  runs only that lane's tend step; the next claim happens at once after a reap. Fleet-wide chores and the stall watchdog
  stay on `POLL`.
- The goal check runs only while the lane's pane is idle, so `gh` is not hit every 15s while the agent works. A pane whose
  sub-agent is still running (`← 1 agent`) counts as busy, so a review lane waiting on its sub-agent is not reaped. A
  `DECOMPOSE` lane is not reaped partway through filing children: it waits for its completion promise, or
  `HARNESS_TEND_IDLE_TICKS` idle ticks with no `gh` process running.

### Bench quality gate: fuzz root-cause classes, blind fuzz generators, a scripted blind review and a ship rule (#620)

- The bench could not show "same or better quality": the hidden tests and SonarQube score both arms alike, coverage points the
  wrong way, the fuzz counts raw cases (one lone CR swamps it) from one fixture, one seed and a generator written after the
  Harness arm's bugs were known, and the blind review was done by hand so nobody can reproduce it.
- **Root-cause classes.** `bench/rootcause.py` groups fuzz divergences by (input feature, what differed); results carry
  `fuzz_classes` and `fuzz_class_counts` and the README table shows the class count. Two planted bugs that make 100 cases
  diverge are 2 classes.
- **Blind fuzz per fixture.** The pennywise generator is rewritten from the brief and the reference alone
  (`bench/fixture/fuzzgen.py`, seed 620); the large fixture's carries a provenance note. Both say how they were written; results
  of the old pennywise fuzz (seed 589) are not comparable with the new ones.
- **Scripted blind review.** `bench/review.py` takes a fixed rubric, the brief and two anonymised repos; three Opus judges each
  review in both orders; the mean score (out of 10) goes into the results JSON as `review_score` / `review`.
- **Ship rule.** A fleet change ships only if, over at least 5 runs against 5 of the baseline, the median class count is no
  higher, no new class appears and the review mean has not dropped by more than 0.5. `bench/shiprule.py` applies it.

### Bench: a large fixture, `tallybook`, with a mid-run requirement change (#592)

- The only fixture, `pennywise` (a 4.7 KB brief, about 400 lines), fits one session in under 3 minutes: the case where
  Harness cannot win, and nothing it is for is tested. `bench/fixture-large/` is a second fixture, picked with
  `bench/run.py <arm> --fixture large`: a long brief for a double-entry bookkeeping library, SQLite storage with four
  schema versions and migrations, a command line and a small HTTP API; a stdlib-only reference implementation; about a
  thousand black-box hidden tests in 16 modules; a frozen differential fuzz against the reference (`bench/fuzz.py
  --fixture large`); and `shape.json`, the 36-issue decomposition a planner reaches (never given to an arm).
- **A change halfway.** `bench/progress.py` grades the repo every few minutes while an arm works (milestones) and, when half
  of the pre-change hidden tests pass, hands every arm the same written change (`change.md`: round half to even, a lock
  date, a new API error body). A plain session is interrupted and resumed with it, Harness gets `/harness-prd <change>`,
  Hx a second PRD; an arm that finishes first gets it then. The hidden tests exist in pre- and post-change variants.
- **New measures** in the results JSON and a table of their own in the README: wall time to the first full pass,
  $ per passed hidden test, regressions (a test that passed at one milestone and fails later), context compactions,
  continue replies (the plain arm's cap is 50 here), the 1 to 3 worker speed-up, how often an arm hits a cap, and the
  hidden tests per module.

### Lane prompts and review.md use `HARNESS_WINDOWS_HOST` for rtdd rounds and the PRD-review full suite (#494)

- With `HARNESS_WINDOWS_HOST` set, a lane whose diff touches Windows-relevant code (`scripts/portable.*`, `install.sh`,
  `update.sh`, `scripts/uninstall.sh`, `scripts/doctor.sh`, `scripts/session/headless.sh`, `scripts/cli/*`,
  `scripts/supervise.sh`, `scripts/web.sh`, `scripts/attach.sh`, `test/smoke/winsma/*`) also runs its rtdd Rounds 1 and 2 (never
  the full suite) on that host, through the winsma lock, isolation and guard helpers. The new `scripts/windows-relevant.sh` answers
  "does this diff touch that list?" for the lane.
- `prompts/review.md`: the PRD review's single full suite also runs on the Windows host, in the full-suite isolation with the guard.
  The bar is no Windows failure that Linux does not also have at the same commit, and every Windows skip names an `n/a` row.
- With the key unset the rendered prompts are byte-for-byte what they were. The Windows paragraphs live in
  `prompts/_windows_rtdd.md` and `prompts/_windows_suite.md` and are rendered in only when the key is set.
  `docs/reference.md` documents it ("Windows host checks"); `test/test_windows_prompts.sh` covers it.

### Bench: SonarQube on a tmpfs, a skipped scan invalidates the run, branch coverage (#588)

- `bench/quality.py` mounts SonarQube's data directory as a tmpfs, so a host with under 10% free disk no longer
  stops Elasticsearch from starting (both the bench host and the owner's desktop were about 95% full, so the
  first run measured no quality at all). A server that exits now reports the log's first `ERROR` /
  `MessageException` line instead of the log tail, and its container is removed with its anonymous volumes.
- A run in which any arm's quality scan did not run is **invalid: rerun**. The README Benchmark section opens
  with `INVALID RUN: rerun.` naming the arm and the reason, and `bench/run.py` says so on stderr, so a host
  problem is not published as a footnote or counted against an arm.
- New `bench/testcov.py` runs each arm's own tests under coverage.py with branch measurement, counting the
  subprocess CLI calls, and `bench/run.py` records it as `coverage` (line, branch and total %, aggregated over
  `--runs N`). The README table always shows the SonarQube and Coverage columns, `n/a (<reason>)` when missing.
- `run-20261106` is backfilled: both arms scan `ok` (0 bugs, 0 vulnerabilities, 0 code smells, rating A), and own-test
  coverage is 94% for plain and 98.6% for Harness.

### The fleet cleans up after its lanes: test temp dirs, `run/*.wd`, and closed PRDs' gauntlet dirs (#610)

- Every lane session now runs with its own `TMPDIR` (`<tmp root>/hzt-<n>`), removed together with the lane's worktree
  by the same reap, so the `mktemp -d` dirs a test in the lane never deleted (about 3,800 of them, 1.5 GB of tmpfs
  on one host) are gone even after a crash. `test_hermetic.sh` and `test_vocanicz_skill.sh` also put their own temp
  dirs in one private dir, so a run from a plain shell leaves `/tmp` as it found it.
- The goal check that ends a session removes `run/<sess>.wd` along with `.goal`, and `gc_orphan_goals` sweeps any
  `.wd` / `.loop` left without a `.goal` once its session is not live (it never touches a live session's).
- `CLOSE_PRD` removes `gauntlet/<unit>/p<prd>`, and `harness start --recover` removes the gauntlet dirs of PRDs that
  are already closed (open PRDs' dirs and any it cannot read are kept).

### Bench: `--runs N` per arm, median and range, `n=1` labelled (#591)

- Every number in the benchmark was one run, and agent wall time and cost vary 20–40% between runs. `bench/run.py
  --runs N` (default 5) now runs an arm N times, each in its own private repo, under the same caps and with the
  held-usage and headroom guard checked again before every run. Each run's results and logs are kept in
  `<arm>.runs/` and `<arm>.json` is the aggregate: median and min–max of wall time, cost, tokens, hidden tests,
  fuzz divergences and coverage. A batch that cannot finish (the budget ran out, a run failed, a repo could not be
  deleted) stops early and records how many runs completed and why. `--runs 1` keeps the old single-run files.
- `bench/figures.py` adds an `n` column, shows median and range in the table and median bars with range whiskers
  in the figure, labels every single run `n=1` (including the committed `run-20261106`), and `--check` also fails
  when an aggregate does not match its runs.

### Bench arm parity: one isolated Claude config, a matched Opus arm, and the provenance of every run (#590)

- In `run-20261106` the arms differed in more than "plain vs Harness": the Harness arm ran on the operator's own Claude
  setup (186 skills, user plugins, 4 MCP servers and hooks), Harness lanes ran at effort `high` against plain's
  `medium`, Harness implementers ran on Sonnet against plain's Opus, and neither the engine commit nor the `/harness`
  skill version was recorded. Now both arms run on a throwaway `CLAUDE_CONFIG_DIR` (`bench/armlib.py`) that holds only
  the login (symlinked) and, for the Harness arms, only what the engine itself installs: its own skills (`skill/`) and
  the ralph-loop and superpowers plugins. The Harness front door's init is checked and the arm stops before doing any
  work if it lists an MCP server or a plugin that is not the engine's; the plain arm's existing check is unchanged.
- A matched arm, `bench/run.py harness-opus [--optional]`: Harness with the front door and every manager and
  implementer lane on Opus at effort `medium`, the plain arm's. `harness` stays the headline arm at Harness's
  out-of-the-box defaults. `harness-opus` is optional and records `skipped: <cause>` when the guard refuses.
- Every arm's results JSON now records `effort` (messages per effort, from the transcripts, re-checked by
  `bench/figures.py --check`), `configured` (the model and effort the arm asked for; null is the default),
  `provenance` (`engine_commit`, `skill_version`, `cli_version`) and, for Harness arms, `isolation`. The README
  Benchmark section prints a **Run settings** line per arm with them.

### Bench grading: a differential fuzz of every arm against the reference implementation (#589)

- The 80 hidden tests cannot tell the arms apart (both scored 80 / 80, while a blind review found five bugs they never
  exercise). `bench/fuzz.py` now feeds 1000 random argv and ledger files (dash-led arguments and `--`, a byte order
  mark, invalid UTF-8, LF / CRLF / lone CR line endings, form feeds and U+2028 in notes, stdin or a file, a closed
  output pipe) from a frozen seed and generator through the arm's `pennywise` and the reference, and counts where
  standard output, "standard error is empty" or the exit status differ. `bench/grade.py` runs it after the hidden
  tests; results carry `fuzz_cases`, `fuzz_divergences`, up to 10 `fuzz_examples`, `fuzz_seed` and `fuzz_hash`, and the
  README table has a **Fuzz divergences** column. `grade.py REPO --fuzz-only --arm-json FILE` backfills a graded run:
  `run-20261106` shows Harness 387 / 1000 and Plain 234 / 1000 divergences.
- The reference implementation is fixed on those shapes first: `add` takes a dash-led amount or note as typed, a byte
  order mark is dropped, a line ends only at LF, CRLF or a lone CR, a closed output pipe ends quietly, `-0` prints as
  `0.00`, and `add` refuses a category or note that would corrupt the ledger.

### Bench: an arm's committed raw logs reproduce its results JSON, sub-agent transcripts included (#579)

- `bench/run.py` copied only the main `.jsonl` of each registered transcript into `<arm>.logs/transcripts/`, while the
  measurement also counts each one's `subagents/*.jsonl`; the Harness arm's committed logs re-measured to $9.32, not
  the recorded $10.28. It now keeps `<i>-<name>/subagents/` beside `<i>-<name>.jsonl`, the layout `stats.transcript_files`
  reads, and `bench/figures.py --check` fails when re-measuring an arm's logs (tokens, $, coding / testing split, test
  calls) does not reproduce its results JSON. `run-20261106`'s Harness arm is backfilled with its one sub-agent transcript.

### Bench arm: Harness (`--workers N`) — the same brief through `/harness <idea>` in an isolated run fleet (#383)

- `bench/run.py harness` (and `harness-3`) hands the benchmark brief to one `claude -p` session as `/harness <brief>`,
  unattended, and lets the /harness skill take it to a PRD, lanes and a running fleet, on Harness's out-of-the-box
  role defaults. `--workers N` (new on `bench/run.py`, also `--arm-opt workers=N`) is passed through as
  `HARNESS_POOL`. The run fleet is isolated (own `HARNESS_HOME`, own state dir in the run clone, a run-named session
  prefix, the host's `HARNESS_*` and `STATE_DIR` scrubbed, no host poller) and is stopped only with
  `harness stop --state-dir <its own>`, however the arm ends. Results carry `issues_closed`, `prs_merged`, the models
  that ran, and the fleet's own event log. `test/test_bench_harness.py` drives it with a fake front door, engine and gh.

### Every test that draws tmux panes has a headless twin that runs on Windows (#493)

- Windows has no tmux, so the nine shell tests that start a tmux pane or gate on the binary (`test_supervise.sh`,
  `test_watchdog.sh`, `test_sess_sweep.sh`, `test_tmux_env_leak.sh`, `test_unit_tmux_safe.sh`,
  `test_bug_session_tmux_safe.sh`, `test_supervise_autoupdate.sh`, `test_fleet_migrate.sh` and the frozen-pane cells of
  `test_cli_matrix.sh`) were silent gaps there. Each now has a twin on the headless session backend that asserts the same
  behaviour on real headless lanes with the fake CLI: `test_supervise_headless.sh` (existing), and the new
  `test_watchdog_headless.sh`, `test_sess_sweep_headless.sh`, `test_env_leak_headless.sh`,
  `test_session_names_headless.sh`, `test_supervise_autoupdate_headless.sh` and `test_fleet_migrate_headless.sh`.
- `test/tmux_twins.tsv` pairs every tmux test with its twin, and `test/test_tmux_twins.sh` is the grep check that lists
  what is left over: a tmux test with no twin, a stale line, and a twin that is missing, needs tmux itself, skips instead
  of asserting, or is not on the headless backend all fail. The detector is `tmux_needing_tests` in `test/helpers.sh`.
  A twin may also be a skip through `windows_skip` on a matrix row that is `n/a` on Windows; no tmux test needs that today,
  because only `swarm submission` is `n/a`.
- On a host with no tmux the `supervisor-frozen-session` and `supervisor-skips-trust-dialog` cells of `test_cli_matrix.sh`
  run the CLI's headless supervisor cell instead of failing; with tmux they draw panes as before.
- `test/run.sh` accepts test file names (`bash test/run.sh test_a.sh test_b.sh`), and the winsma suite stage takes
  `HX_TESTS` to run just those files in the full-suite isolation.
- Running the twins on winsma found why headless lanes with a fake agent never ran a turn there (the cause behind most of
  #606): the native Python lane runner was handed `python3 /c/.../fake-claude` and read it as `C:\c\...`, and the fake
  claude's `turn-hook` is a shebang script CreateProcess cannot run. `native_path` in `test/helpers.sh` passes the fake's
  path in native form, and the fake runs its hook through bash on Windows. With those, on winsma
  (`test/smoke/logs/suite-windows-20261106T225957Z.log`, guard clean, no credential written, winsma clean)
  `test_watchdog_headless.sh` (57/57), `test_env_leak_headless.sh` (46/46) and `test_session_names_headless.sh` (76/76) pass;
  `test_sess_sweep_headless.sh` has one red assertion. The earlier runs are `suite-windows-20261106T193904Z.log` (before the
  fixes: 1 of 8 twins), `T211737Z`, `T222737Z` and `T224844Z`. The twins still red on Windows (`test_fleet_migrate_headless.sh`,
  `test_supervise_headless.sh`, `test_supervise_autoupdate_headless.sh`, and the sweep assertion) fail on Windows behaviour of the
  code under test that their tmux counterparts share; they are tracked in #627.

### The test suite runs in Git Bash on Windows, and a Windows skip must name an `n/a` matrix row (#492)

- `test/helpers.sh` gains `windows_skip <matrix row> <why>` (and `windows_skip_file`, which ends the file): the one way a test
  skips itself on Windows. It reads the Windows column of the parity matrix in `docs/reference.md`. An `n/a` row skips on Windows
  and names the row in the `SKIP` line; a `✓` or `✓ target` row, or a row the matrix does not have, is a failure on every OS,
  so a wrong skip shows on Linux first. `test/test_swarm.sh` takes the one real skip (`swarm submission`).
  `test/test_windows_skip.sh` covers the helper.
- `test/windows_coverage.tsv` names, for every row that is `✓` on Windows, a test that actually runs there.
  `test/test_windows_parity_doc.sh` now fails on a `✓` row with no running test (no line, a missing file, or a test that skips
  itself without tmux) and on a line for a row that is `n/a` or not in the matrix.
- `test/run.sh` takes `HARNESS_TEST_TIMEOUT=<seconds>` (a hung test ends as `TIMEOUT` instead of stalling the run) and ends with
  `== run.sh: N/M test files passed ==` plus one `FAILED: <file>` line per red file; `test/test_run_summary.sh` covers both. On a Windows host `run.sh` also points
  `HARNESS_SCHTASKS` and `HARNESS_WINGET` at recording stubs: the first full run on winsma registered five real
  `Harness\harness-*` Task Scheduler tasks from tests and tripped the before/after guard.
- `test/smoke/winsma/suite.sh` runs the whole suite on the Windows check host in the full-suite isolation (`HOME` and
  `USERPROFILE` under `C:\hx-<issue>\home`), see `docs/windows-smoke.md`. It ends the processes tests leak (they held the ssh
  session open) and the logs are committed under `test/smoke/logs/`: the first complete run on winsma passes 72 of 168 test
  files with the guard clean; the Windows-only failures are filed as #605 to #609.

### `harness start` replaces a fleet's old-engine workers instead of leaving them on the default cap (#566)

- `harness start` migrates the fleet's config with `--no-start`, which for an already-migrated fleet only dropped a
  leftover `HARNESS_CAP` line and killed nothing; `pool.sh` then saw each old worker pid alive and skipped it. Those
  workers, on a release with #467 but not the step loop (#468), kept the unit-claim loop and fell back to that
  release's default `HARNESS_CAP=3`, running more lanes than the fleet ever had until a manual stop and start. The
  migration now also stops every worker and priority pid whose `ENGINE_DIR` is not the current engine (the same
  comparison `fleet_roll` makes, through a new stop-only mode, so there is no nested `harness start`), and
  `pool.sh` relaunches them. Workers already on this engine are left alone, so a second `harness start` kills
  nothing; a worker holding a bug claim waits for a later pass; lane sessions keep running and the new workers
  adopt them. `test/test_fleet_migrate.sh` covers old, current and bug-claim workers through `start.sh`.

### A repo name with a dot no longer gives tmux-unsafe bug-lane session names (#557)

- `sess_bug` built `<prefix>-bug-<repo>-<n>-<phase>` from the repo slug with only `/` mapped to `_`, so
  `vercel/next.js` gave `hz-bug-vercel_next.js-7-fix`. tmux creates that session as `hz-bug-vercel_next_js-7-fix` but
  `has-session -t` on the dotted name fails, so `bug_session_live` was always false and the fleet never saw its own bug
  lanes. One helper, `slug_safe`, now maps every character outside `[A-Za-z0-9_-]` to `_`, and `sess_bug`, the bug
  claim key (`_bug_claim_key`) and the bug-session prefix in `fleet_bug_numbers` all use it, so they keep agreeing.
  A repo without such characters keeps its session and claim names. `test/test_bug_session_tmux_safe.sh` starts a bug
  lane for a dotted repo on a private tmux server and checks `bug_session_live` sees it.

### A repo name with a dot no longer gives a tmux-unsafe `HARNESS_UNIT` (#554)

- `harness init` wrote the lowercased repo short name as `HARNESS_UNIT` and nothing else, so `vercel/next.js` gave
  `next.js`. tmux reads `.` and `:` in a session name as a window/pane separator (it creates `hz-next_js-i5` but
  `has-session -t hz-next.js-i5` says "can't find pane"), so `session_live` was always false for that fleet's lanes:
  every lane looked dead right after it spawned. `init.sh` and `fleet_migrate.py` now map every character outside
  `[A-Za-z0-9_-]` to `_` (`next_js`), and `fleet_unit` applies the same rule (`unit_safe`) to a `HARNESS_UNIT` set
  by hand, so no reader uses a raw unsafe unit. A unit that is already safe is returned unchanged, so the session
  names of existing fleets do not move. `test/test_unit_tmux_safe.sh` spawns a dotted-repo lane on a private tmux
  server and checks `session_live` sees it.

### `start --recover` no longer orphans a live pool-taken bug lane (#540)

- `clear_stale_claims` drops the `bug-*.claim` of a killed pool worker, and nothing adopted the bug session
  afterwards: it got no watchdog, was never torn down or reaped, and did not count toward POOL. The chores winner
  now adopts every live `<prefix>-bug-<repo>-<n>-triage|fix` session of the fleet repo that has no claim file
  (`adopt_bug_sessions`), writing a `pool-<wid>` bug claim so the owner tends it and reaps its worktrees and
  claim once it ends. A claimless live bug session counts toward POOL (`pool_lane_keys`), and `claim_lane` will
  not dispatch a bug whose session still lives. Any existing claim file is left alone, so a priority-lane bug
  claim is never taken over. `test/test_pool_lanes.sh` section 6b covers it.

### `harness update` rolls fleets that were already migrated onto the new worker loop (#537)

- `scripts/fleet-migrate.sh` returned before rolling anything when a fleet's config was already one repo (exit 10)
  or only had its leftover `HARNESS_CAP` line dropped (exit 11), on the assumption that its workers already ran the
  new loop. A fleet migrated by a release that has #467 but not the step loop (#468) has the new config under
  workers still on the old unit-claim loop, and `harness update` left them there. It now calls `fleet_roll` for
  every registered fleet whatever the config step did. `fleet_roll` kills only a worker whose `ENGINE_DIR` is not
  the target engine, so a worker already current is left running and a second update kills nothing; lane sessions
  survive and the relaunched worker adopts them. Only a freshly migrated config still kills all of the fleet's
  workers. `HARNESS_FLEET_MIGRATE=0` now also skips the migration and roll in `harness update`.
- `test/test_fleet_migrate.sh` unsets the inherited `STATE_DIR` (a lane's own fleet is the "folder update ran in"
  fallback) and `test/test_hermetic.sh` runs it against a decoy fleet to prove it.

### The lane spawn that creates the tmux server no longer leaks its fleet's env into it (#547)

- tmux copies the environment of the client that creates the server into the server's global environment, so a
  pool worker's `STATE_DIR`, `HARNESS_REPO`, `HARNESS_SESS_PREFIX`, `RTDD_EVENT_LOG` and every other exported
  `HARNESS_*` reached every later session on that server: other fleets' lanes and the operator's own shells.
  Observed 2026-11-05, when a re-created operator session failed `harness status` in 5 of 6 fleets with
  "STATE_DIR is set to … (inherited from the environment)". `tmux_sess_start` now runs `tmux new-session` from a
  subshell that unsets those variables, so a server it creates starts clean; the lane still gets its own values
  from the `-e` pairs, and `TMUX_TMPDIR`, `PATH` and `HOME` are untouched. `test/test_tmux_env_leak.sh` covers it
  on a real tmux with a private socket.

### Crash-loop guard: an issue whose every session dies young is parked, not relaunched forever (#545)

- When every session on an issue died a few minutes after launch (the #541 / #543 incident: a test run SIGKILLed
  the live tmux server, over and over, for about 6 hours), the reaper freed the issue and the next dispatch
  relaunched it with no limit and no signal. Now `HARNESS_CHURN_COUNT` (3) sessions of one kind on one issue that
  each ended in under `HARNESS_CHURN_MAX_WALL_S` (900) seconds within `HARNESS_CHURN_WINDOW_MIN` (180) minutes,
  across the pool and the priority lane together, make the engine strip `agent-working`, add `agent-blocked`,
  post an evidence comment (end time, wall time and lane of each session, its last tool calls, `Exit code 137`
  called out as SIGKILL, secrets redacted) and park the issue with the #271 mechanism. `scripts/churn.py` holds
  the detection; `lib.sh` `churn_check` runs from every reaper's `stats_sweep_ended`, before the issue is unlocked.
- Checkpointed, paused, watchdog-killed and goal-met sessions never count; after a park lifts only sessions
  launched afterwards do. `HARNESS_CHURN_COUNT=0` turns the guard off.
- The next lane's prompt (`{{CHURN}}` in `impl.md`, `bug-fix.md`, `bug-triage.md`, `resume.md`) carries the
  evidence and an instruction to find out what killed the earlier sessions before repeating their steps. A trip
  logs one `churn` event; `harness status` and `harness web` list each churn-parked issue.

### A lane cleanup can no longer kill the user manager, and `supervise --install` says how to revive it (#543)

- A lane's `pgrep -P ${p:-0}` with a missing pidfile listed PID 1's children and killed `systemd --user`, taking
  every fleet down for 10.5 h. All six lane prompts now require a PID to be non-empty, all digits and greater than
  1 before `kill` / `pgrep -P`, and name that anti-pattern. `proc_kill_tree` refuses an empty, non-numeric, `0` or `1` pid.
- `harness supervise --install` (Linux) prints a `NOTE` with root commands for a system `harness-user-revive.timer`
  that starts `user@<uid>.service` when inactive (linger does not restart an exited manager); it is skipped when
  that timer is already enabled. See "Surviving the user manager" in `docs/reference.md`.

### Pool worker: a failed spawn sleeps, and a missing checkout is cloned (#539)

- A pool worker whose lane failed to spawn used to count it as a claim and re-claim the same item with no sleep,
  burning GitHub API budget. `worker_tick` now returns rc 6 for a failed spawn and `worker_step` sleeps `POLL`.
- `ensure_checkout` is back (deleted with the multi-topology code): before it claims, the worker clones
  `HARNESS_REPO` into a missing `HARNESS_CHECKOUT`, or holds with one logged line per cause when it cannot.

### Benchmark: optional code quality, and an online-audit guide (#387)

- `bench/quality.py` scans an arm's final default branch with SonarQube Community in local Docker (no account, no
  token) and records bugs, vulnerabilities, code smells, maintainability rating, duplication and coverage in the
  arm's results; `bench/run.py` runs it after grading. It never blocks: Docker absent or a failing scan is recorded
  as `quality: skipped (<reason>)` and the run still exits 0. `bench/figures.py` shows the quality column.
- [docs/online-code-audit.md](docs/online-code-audit.md): the one-time GitHub sign-in steps for a free online
  audit of the public Harness repo (SonarQube Cloud, Codacy or DeepSource). Not a gate; nothing depends on it.

### Benchmark arm: plain Claude Code (#382)

- `bench/run.py plain` runs one `claude` session in the fresh run repo, on the host's existing CLI login: never
  `--bare`, no API key, no copied credentials dir. It starts from `--disable-slash-commands --strict-mcp-config
  --setting-sources project,local` with auto-memory off, and the account's default model and effort.
- Isolation is proven from the session's init, kept in the run's logs: the arm fails, before any work, unless the init
  lists 0 skills, 0 plugins and 0 MCP servers (plugins built into the claude binary do not count).
- The brief is the first message. When the session stops before the work is delivered to `main`, the scripted reply
  `keep going, decide for yourself` is sent, at most 20 times; the count and the commits on `main` are recorded in the
  results JSON next to the core's tokens, models, $, coding/testing time and hidden-test result.

### Benchmark runner core: `bench/run.py` (#381)

- `bench/run.py <arm>` runs one benchmark arm through a pluggable arm interface (`bench/arms/<arm>.py`, with a `stub`
  arm for plumbing checks): a fresh private GitHub repo per run, seeded with the brief only and deleted after the
  results are recorded, also when the arm fails or hits a cap.
- A guard refuses to start while any account is usage-HELD or when forecast-style headroom against the weekly window
  is short; `--dry-run` prints the decision and spends nothing.
- Each arm is capped at 6 h wall clock and $80 at list price; an arm that hits a cap is stopped and recorded as
  `capped: wall|cost`.
- One `bench/results/<run-id>/<arm>.json` per arm (schema in `bench/README.md`: wall, coding/testing, tokens, list-price
  $, % of the weekly window, models that ran, hidden-test result, counts, cap status) with raw logs beside it.

### The retired unit-claim loop is deleted (#529, PRD #464)

- `drive_unit`, `finalize_unit`, `spawn_pool_bug`, `count_pool_bugs`, `reap_pool_bugs` (`scripts/drive.sh`) and
  `claim_next`, `claimable_units`, `worker_unit` (`scripts/lib.sh`) are gone: the step-based pool worker replaced the
  loop and nothing called them. The tests that only drove them went too; the ones that used `drive_unit` as a harness
  for a live behaviour (usage hold, GitHub budget, CI gate, self-park, stall banner, release tick) now run through the
  pool worker's `worker_tick` / `worker_chores`.
- Stale comments and the `prompts/review.md` sentence that still described the old unit loop or a multi topology are
  updated.
- A leftover `claims/<unit>.claim` whose worker pid is dead (written by an old-loop worker before a roll) is now removed
  by the pool chores' stale-claim sweep, without `start --recover`.

### Pool chores: LABEL_READY and CLOSE_PRD no longer wait behind a DECOMPOSE (#527)

- The pool's chores pass now asks `issuelib.py slotless` (`slotless_actions`) for its slotless actions instead of
  reusing the claim-path `dispatch`, which returns a lone `DECOMPOSE` before it reaches LABEL_READY or CLOSE_PRD. While
  any PRD waited to be decomposed and every worker was busy, no unlabelled child was labelled ready and no reviewed PRD
  was closed. The claim path is unchanged: DECOMPOSE still comes before IMPL.

### A finished lane is reaped once (#528)

- `reap_team` and `reap_orch` skip a worktree that is gone once its claim check passes. Before, a lane the owning worker finished
  between the chores' worktree listing and their claim check was reaped a second time: a duplicate `reap` event, a second
  `gh issue view`, and a second `merged` event (and release queue entry for a bug fix) or a second unlock.

### `harness stats`: coding vs testing time per issue (#379)

- `harness stats --prd N` and `--issue N` split each session's wall time into **testing** (the time inside test-command
  Bash tool calls, from the call to its result) and **coding** (the rest), per session, per issue and in the PRD total;
  `--json` carries `coding_s` / `testing_s`. The split is a reusable function (`stats.time_split(transcript)`, also
  `scripts/stats.py time-split <transcript>`), so the benchmark can run it on any transcript.
- Which commands count as tests is a documented default pattern, replaceable with `HARNESS_TEST_COMMAND_PATTERNS`
  (environment or `.harness/config`); see [Coding vs testing time](docs/reference.md#coding-vs-testing-time-379).

### Lane tooling and skills on Windows (#495)

- `rtdd` resolves to `rtdd.exe` on Windows: `rtdd_exe` (`scripts/portable.sh`, and `inst_rtdd` in `install.sh`, which runs before any
  engine exists) looks for `rtdd.exe` by that name first, so `install.sh`/`harness update` count it as installed instead of running
  `npx` again, `harness doctor` prints `rtdd: ✓ (<path>/rtdd.exe)`, `harness setup` installs the rtdd skill through it, and the
  supervise task's `PATH` holds its directory.
- Fixed: `install.sh --with-skills` / `harness update --with-skills` copied `to-prd`, `to-issues` and `subagent-task-tree` into
  `$HOME/.claude/skills` even when `HARNESS_USER_SKILLS` pinned the skills dir, so a sandboxed host (a winsma lane: `HOME` is the real
  one) wrote outside its sandbox. They now go where the engine's own skills go. The two upstream clones also run with
  `core.autocrlf=false` and `core.longpaths=true`, so Git for Windows' default CRLF conversion no longer reaches a skill.
- Fixed: the `python3` shim baked its interpreter as `p="${HARNESS_PYTHON:-C:\ Program\ Files\ …}"`; the backslashes survive in
  double quotes, so an interpreter under a path with a space (`C:\Program Files\Python313\python.exe`, or a user name with a space)
  was reported "not found". The default is now its own assignment.
- `test/test_windows_lane_tooling.sh` (forced `HARNESS_PLATFORM=windows`, everything under a root whose name holds a space): the
  `{{skill:…}}` check finds, installs and re-finds every prompt-named skill in the Windows skills dir; `--with-skills` installs the same
  plugin calls and skills set as on Linux, into the pinned dir only; rtdd resolves to `rtdd.exe`; a lane-shaped shell in a worktree path
  with spaces runs git, gh, `rtdd.exe`, python3 (the shim), grep and sed with a short `TMPDIR`. On winsma `test/smoke/winsma/tooling.sh`
  does the same for real in `C:\hx-495` (sandbox `CLAUDE_CONFIG_DIR`), log
  `test/smoke/logs/tooling-windows-20261104T141533Z.log`. The parity rows for `rtdd` and the `/harness*` skills that were targets of this task are now `✓`.

### Benchmark fixture: end-user brief, hidden tests, `bench/grade.py` (#380)

- `bench/fixture/brief.md` is the one project brief every benchmark arm gets (PRD #345), written the way an end user
  would: a small Python library + `pennywise` command for a plain-text money ledger, with examples of the expected
  behaviour and no file layout or test hints.
- `bench/fixture/hidden/` holds the hidden acceptance tests (black box: the command line and the library's documented
  surface) and `bench/fixture/reference/` a reference solution that passes all of them. Neither is referenced by the
  brief or copied by any run script; `test/test_bench_fixture.sh` checks that.
- `bench/grade.py REPO_DIR` copies a checked-out final default branch into a throwaway directory, builds it with
  `pip install --target` (falling back to the copy on `PYTHONPATH`), runs the hidden tests and prints
  `{passed, failed, total, details}`. The reference scores 100%; an empty repo scores 0 without crashing the grader.

### Headless turn adapter for `agy` (#486)

- `agy` runs on the headless session backend: `scripts/cli/agy_headless.py` is its adapter on the shared core (#480),
  and `agy` stops being refused as tmux-only. Each turn is one
  `agy --input-format stream-json --output-format stream-json -p=` in the lane's worktree with the message on stdin as a
  stream-json user line (so it never rides argv; the bare `-p=` only switches print mode on, because agy refuses a prompt
  on the command line beside that input format). agy names its own conversations: the first turn passes none and every
  later turn (or a relaunched lane's first) passes `--conversation <id>`, read off the stream. A `result` with `SUCCESS`
  and exit 0 is `idle`; an error that is a quota (`Individual quota reached. … Resets in 93h41m3s`, and the strings
  the tmux adapter already knew) is `limit` with the time it lifts; any other error, or an exit with no `result`, is
  `transient`. A conversation agy no longer has is no error: agy runs the message in a new one and the lane adopts its id.
- The core gained an optional adapter `stdin_payload(text)`, what a turn's process is sent on stdin for a message (agy
  reads one JSON line, not raw text). A lane's reply is the last `agent_response` step's text: the `harness-ralph` Stop
  hook runs inside `agy -p` too and its re-fed answers are joined in the stream's `response`.
- `test/test_agy_headless.py` runs the adapter against captures of the real CLI (`test/fixtures/cli/agy/stream-json/`,
  Antigravity CLI 1.4.12; the transient one is synthetic, as the pane fixture is), and the matrix's `headless-*` rows now
  pass for `agy` from fixture replay on Linux. Under `HARNESS_PLATFORM=windows` on the Linux fleet host all of them pass
  but `headless-checkpoint` and `headless-resume`, which fail the same way there for `claude` on `main`. The parity matrix
  in `docs/reference.md` and the per-CLI facts in `docs/cli-capabilities.md` are updated.
- A live headless smoke on the fleet host (Antigravity CLI 1.4.12, `claude-sonnet-4-6`) did NOT pass:
  `test/smoke/logs/agy-headless-20261104T081918Z.log`. The lane ran on agy, `harness pause --force` checkpointed it
  (`agent-paused`, handoff comment) and `harness resume` put the issue back, but the resumed lane then ran a single turn
  for about 15 minutes polling a `sleep 240` and used up the account's Claude-and-GPT model group weekly quota (the Gemini
  group's was already out: `agy -p /usage` reads 0 remaining for both). The lane parked as `limit` with agy's own reset
  time, as designed, and the run was stopped by hand (result `rc 130`). The account's quota lifts about 2026-11-11; the
  matrix's `headless-*` fixture rows are the proof until the smoke is re-run.
- Caveat: `--effort` is refused for `claude-sonnet-4-6` (`--effort is not supported for model`), so an operator who
  pins a Claude-group model in `HARNESS_AGY_FLAGS` drops the default `--effort high` there.

### A Windows lane's environment no longer carries a stray CR (#509)

- `session_env` strips the carriage return from each line of the `goal-env` output it reads. A native Windows python
  ends its lines with CRLF, so an empty `GOAL` used to give the lane an `-e HARNESS_\r` pair (the headless backend then
  failed with `env: 'HARNESS_\r': No such file or directory`) and a set goal gave values ending in a CR, such as
  `HARNESS_KIND=issue\r`. No env pair a lane gets carries a CR now.

### Install, update and rollback on Windows (#491)

- The `npx -y github:VocanicZ/Harness` line now works from Git Bash. The npx entry used to refuse native Windows;
  it now runs `install.sh` under Git for Windows' `bash.exe` by path (never npx's plain `bash`, which is WSL's) and
  still refuses, pointing at Git for Windows and WSL2, when no Git bash is found. Both install lines, `HARNESS_REF=<tag>`
  pinning and re-running the installer over an install are covered by `HARNESS_PLATFORM=windows` tests and a logged run
  on a real Windows host.
- `harness update` migrates a git-checkout engine on Windows. A directory cannot be renamed while a file in it is open,
  and the running `update.sh` is a file of that checkout, so the update now runs from a temp copy of itself first; the
  checkout (uncommitted edits and all) moves to `releases/git-<sha>` as on Linux. If something else still holds the
  engine open, the failure says to `harness stop` and leave the folder.
- After `harness update --rollback` onto a release that predates native Windows support (v0.1.1 and earlier), the
  rollback prints the one command that comes forward again (`MSYS=winsymlinks:nativestrict harness update --rollback`),
  because that release's own `update.sh` copies instead of linking.
- Fixed: the python3 shim could be written pointing at itself, so the first `harness update` of a home whose
  `HARNESS_HOME` is written `C:/x` (not `/c/x`) hung forever in the post-flip redeploy. The probe now recognises the shim
  by its own text, not its path.
- `harness doctor` checks the engine on Windows: a real link into `releases/`, no dangling link, no plain-folder copy,
  no leftover `engine.flip.*` or `.staging-*`, `harness` on PATH a link, each task's launcher running the engine through
  its link, and the rolled-back state (a newer release kept beside the engine) with the command that goes forward.
- New `test/test_windows_update.sh`: task re-install after the flip, prune keeps 3, git-checkout migration under
  Windows' open-file rule, rollback and forward again, idempotent re-install, the python3 shim, and the doctor states.

### Complete `harness uninstall` on Windows (#490)

- `harness uninstall --force --force-engine` leaves nothing Harness put on a Windows host. Besides the engine, the
  `harness` link and the skill links it now removes this `HARNESS_HOME`'s Task Scheduler tasks (every launcher under
  `$HARNESS_HOME/tasks`, by its per-home name, so another home's tasks are untouched) and the launchers, `harness.cmd`,
  the python3 shim, the running poller (by its pidfile) and its registry, the fleet registry, snapshots, event logs,
  the supervisor's state and log, and `HARNESS_HOME` itself when that leaves it empty. It removes only files carrying
  Harness's own text and names it owns: a user's file in the bin dir or in `HARNESS_HOME` survives. The same host
  cleanup now runs on Linux whenever uninstall removes the engine.
- On Windows `--force-engine` is refused while another fleet still uses the shared engine: nothing is removed, and
  the message says to stop that fleet. (A running worker holds its scripts open there.) Linux keeps `--force-engine`
  as an override.
- `harness doctor`'s `windows:` section checks the uninstalled state: with no engine under `HARNESS_HOME` it lists
  what is left (a task or launcher, the shim, `harness.cmd`, the poller, the fleet registry) and names the fix,
  `bash <a Harness checkout>/scripts/uninstall.sh --force --force-engine`.

### Per-`HARNESS_HOME`, logon-only Task Scheduler tasks on Windows (#489)

- The `supervise --install` and `web --install` tasks are named per `HARNESS_HOME`. The default `~/.harness` keeps
  `Harness\harness-supervise` and `Harness\harness-web`, so existing installs are unchanged. Any other home appends
  the first 8 hex digits of a hash of its path, e.g. `Harness\harness-supervise-1a2b3c4d`, so two homes on one
  machine (a test install beside a real one) get distinct tasks, and uninstalling one leaves the other's alone.
- The tasks are registered with a logon trigger only, never a boot trigger. They always use the interactive logon
  type, so installing no longer needs an administrator and no longer prints the "could not register to start at
  boot" warning. An existing install keeps its boot trigger until `harness supervise --install` /
  `harness web --install` (or `harness update`) re-registers it.

### Headless turn adapter for `openclaw` (#485)

- `openclaw` runs on the headless session backend: `scripts/cli/openclaw_headless.py` is its adapter on the shared
  core (#480), and `openclaw` stops being refused as tmux-only. Each turn is one
  `openclaw agent exec --json --message-file -` (the message on stdin) on the lane's own config, in the worktree, with
  the lane's `.harness-openclaw` as its state dir: the config and state a tmux lane's loop runs on. `agent exec` has no
  resume id (every turn is its own OpenClaw session), so the lane stays the Harness one: its id never changes, and each
  turn's envelope is appended to `.harness-openclaw/runs/<lane id>.jsonl`, the transcript the stats sweep reads. An
  envelope with `ok` true is `idle`; a failed one whose error is a quota or billing message (a provider's usage limit,
  OpenClaw's `The AI service needs a short break`) is `limit`, with the `Retry-After` it names; any other error, or an
  exit with no envelope, is `transient`.
- `agent exec --json` prints one pretty-printed JSON document when the turn ends, not a stream, so the core can now read
  stdout as whole documents: an adapter sets `json_documents = True` and each document is one event.
- `scripts/stats.py` read any headless lane whose `state.json` named the session as a claude lane, and folded its
  `events.jsonl` as claude's stream-json. It now does so only for a claude lane (`state.json`'s `adapter`); another
  CLI's usage comes from its own adapter. Nothing changes for `claude`, `opencode` or `hermes`, whose lane sessions are
  not the Harness lane id.
- `test/test_openclaw_headless.py` runs the adapter against captures of the real CLI
  (`test/fixtures/cli/openclaw/agent-json/`), and the matrix's `headless-*` rows now pass for `openclaw` from fixture
  replay on Linux. Under `HARNESS_PLATFORM=windows` on the Linux fleet host all of them pass but
  `headless-checkpoint`, `headless-resume` and `headless-stats-session-end-usage`, which fail the same way there for
  `claude` on `main`. The parity matrix and the per-CLI non-interactive table in `docs/reference.md` are updated.
- A live headless smoke on the fleet host (OpenClaw 2026.10.8 on its `claude-cli` provider, `claude-haiku-5-5`) passes:
  the sandbox issue was claimed, run by an `openclaw` headless lane and merged,
  `test/smoke/logs/openclaw-headless-20261104T081207Z.log` (`SMOKE_CHECKPOINT=0`).

### Headless turn adapter for `hermes` (#484)

- `hermes` runs on the headless session backend: `scripts/cli/hermes_headless.py` is its adapter on the shared
  core (#480), and `hermes` stops being refused as tmux-only. Each turn is one
  `hermes chat --format stream-json --yolo --accept-hooks -c <session> --create-if-missing --query-file -` (the
  message on stdin) in the lane's own Hermes profile, seeded exactly as a tmux lane's is. `-c` titles the lane's
  session on the first turn and finds it on every later one, so a lane is one Hermes session. A `result` with
  `exit_code` 0 is `idle`; an error that is a quota (usage limit, exhausted credits, a Nous account's rate limit)
  is `limit` with its reset time; any other error, or an exit with no `result`, is `transient`.
- Hermes runs a turn's commands in its host gateway, so killing a turn's process left its command running. The core
  gained an optional adapter `abort_turn(bin, cwd)`, called after a stop or an interrupt kills a turn; hermes stops
  the lane's gateway there and lifts the park that leaves on the profile (a parked profile's next turn fails after
  60 s). The core's optional adapter `env()` now receives the lane's worktree.
- `test/test_hermes_headless.py` runs the adapter against captures of the real CLI
  (`test/fixtures/cli/hermes/stream-json/`), and the matrix's `headless-*` rows now pass for `hermes` from fixture
  replay on Linux. Under `HARNESS_PLATFORM=windows` on the Linux fleet host all of them pass but
  `headless-checkpoint`, `headless-resume` and `headless-stats-session-end-usage`, which fail the same way there for
  `claude` and `opencode` on `main`. The parity matrix and the per-CLI non-interactive table in `docs/reference.md`
  are updated.
- A live headless smoke on the fleet host (Hermes 0.22.5 on the Copilot provider, `gpt-4.1`) passes: the sandbox
  issue was claimed, run by a `hermes` headless lane and merged, `test/smoke/logs/hermes-headless-20261104T065612Z.log`
  (`SMOKE_CHECKPOINT=0`). The checkpoint-and-resume run did not confirm on this host: the lane ran the checkpoint
  turn and pushed its branch, but the agent stopped before the handoff: the `caveman` skill it was told to load
  exists in both `~/.hermes/skills` and `~/.claude/skills` on this host, and `skill_view` refused the ambiguous name,
  so no `agent-paused` label followed. The matrix's `headless-checkpoint` and `headless-resume` rows cover the mechanics from fixtures.

### Headless turn adapter for `opencode` (#482)

- `opencode` runs on the headless session backend: `scripts/cli/opencode_headless.py` is its adapter on the shared
  core (#480). Each turn is one `opencode run --format json` (the message on stdin); OpenCode names its own
  session, so the first turn passes none and every later turn (or a relaunched lane's first) passes
  `--session <id>`, read off the stream. A quota error becomes the `limit` state with its reset time, any other
  error or a missing final step `transient`, a session OpenCode lost is started afresh. `cli_headless_list` now
  lists `opencode` and the tmux-only refusal no longer names it.
- `opencode` has no quota meter, so its `headless-usage-windows` row is `n/a` with that reason; a limit parks the
  lane from its error. Usage reaches the stats sweep through the same `opencode.db` fold a pane's session uses.
- The goal loop on an `opencode` headless lane is Harness's driven one (`opencode_loop`, `opencode_last_reply`);
  `claude`'s `last_reply` reader moved to `_cli_headless_last_reply` in `dispatch.sh`, shared by both. The core
  gained an optional adapter `env()` for variables a turn's process needs.
- `test/test_opencode_headless.py` runs the adapter against captures of the real CLI
  (`test/fixtures/cli/opencode/run-json/`), and the matrix's `headless-*` rows now pass for `opencode` from fixture
  replay, on Linux and under `HARNESS_PLATFORM=windows`. The parity matrix and the per-CLI non-interactive table in
  `docs/reference.md` are updated.
- A live headless smoke on the fleet host (OpenCode 1.19.5, the free `opencode/big-pickle` model, no account)
  passes, checkpoint and resume included: `test/smoke/logs/opencode-headless-20261104T051434Z.log`.

### Headless lanes for `copilot` (#483)

- `copilot` runs on the headless session backend: `scripts/cli/copilot_headless.py` is its adapter on the shared
  runner core (#480). Each turn is one `copilot --output-format json --session-id=<id>` with the message on stdin;
  copilot creates the session under that id when it is new and resumes it when it exists, so a lane is one copilot
  session across turns and relaunches. The turn's JSONL is folded into the lane's states: exit 0 is `idle` with the last
  `assistant.message` as the reply, a quota error (`You've hit your rate limit`, `You've reached your weekly rate
  limit`, `You've run out of your included AI credits`, …) is `limit`, any other failure `transient`. `cli_headless_list`
  now lists `copilot`, and the tmux-only refusal no longer names it on `HARNESS_SESSION_BACKEND=headless`.
- Usage and limits feed the same places as for a pane: the stats sweep's `session_end` takes the lane's tokens from
  copilot's `session-state/<id>/events.jsonl` (a headless lane whose events fold has no usage now falls back to the
  CLI adapter's own, and a resumed run reports only what it added), `cli_limit_usage` reads the account's quota windows
  from the same file, and the watchdog and supervisor read the lane's drawn screen with the shared headless pane
  patterns on that backend. The lane's last reply for the driven goal loop is its own `state.json`, as claude's.
  A headless copilot lane's drawn screen carries a turn timer (a pane's copilot draws none), so the stuck-turn interrupt
  can free a checkpoint queued behind a long turn — the live smoke's first run showed a 7-minute turn holding it.
- Fixtures captured on Linux from copilot 1.0.105 in `test/fixtures/cli/copilot/stream-json/` (a normal turn, a tool-use
  turn resumed by id; the limit and transient turns are built from
  the runtime's own strings, as the pane captures are) and a `fake-copilot` that replays them. All 14 `headless-*`
  rows pass for `copilot` in `test/test_cli_matrix.sh` from fixture replay, with no network and no `copilot` binary;
  `HARNESS_MATRIX_ROWS` / `HARNESS_MATRIX_HEADLESS_PLATFORM=windows` run the headless rows alone on the Windows code paths
  (a flock-backed msvcrt stands in for the real one), where 12 of the 14 pass for `copilot` and `claude` alike — checkpoint and
  resume wait for the winsma run; `test/test_copilot_headless.py` runs the adapter through the runner.
  `docs/reference.md` (parity matrices, adapter and headless sections) and `docs/cli-capabilities.md` are updated.
- Live: `SMOKE_BACKEND=headless bash test/smoke/fleet_smoke.sh copilot` on the fleet host (Copilot CLI 1.0.105, Free plan,
  Auto) closed a sandbox issue through a merged PR, with the lane checkpointed mid-task and resumed on its session:
  `test/smoke/logs/copilot-headless-20261104T054622Z.log`. The run on native Windows (winsma) is still #475 task 8.

### `harness attach` drives headless lanes (#487)

- `harness attach <lane>` on a headless lane keeps the live watch and adds input: each line you type goes to the
  lane's inbox through `cli_send` and runs as the next turn, queued behind a turn that is still running.
- Ctrl-C (or a TERM) detaches: the attach and its watch end, the lane keeps running with its state unchanged.
  Only the inbox / `cli_send` contract is used, so it keeps working on any runner that honours it.
- `test/test_headless_attach.sh` covers both against a fake headless lane, on Linux and on native Windows (winsma, in
  `C:\hx-487\`: `test/smoke/logs/headless-attach-windows-20261104T033325Z.log`); `docs/reference.md` documents the attach and flips its parity-matrix rows to `✓`.

### Headless turn adapter for `codex` (#481)

- `codex` now runs on the headless session backend: `scripts/cli/codex_headless.py` is its adapter on the shared
  core, one `codex exec --json` per turn and `codex exec resume <thread id>` after the first (codex names its
  own thread; the lane keeps the id the first turn reports). `cli_headless_list` includes it and `codex` is no
  longer refused as tmux-only. Limits (`You've hit your usage limit … try again at <date>`) park the lane with
  the parsed reset time, `Reconnecting… n/5` shows as a retry, and a thread codex lost is started afresh.
- The goal loop on a headless codex lane is the driven one (as claude's), and the usage windows and the stats
  sweep read the rollout `codex exec` writes, as they do for a pane. Headless lanes are drawn in claude's pane
  shapes whichever CLI they run, so on that backend the pane-reading `cli_*` regexes resolve to claude's.
- The `headless-*` rows of `test/test_cli_matrix.sh` now run for `codex` too, from fixture replay: captures of the
  real `codex exec --json` in `test/fixtures/cli/codex/stream-json/` (the account's own usage-limit reply, and a
  local stand-in endpoint for the rest) and a `fake-codex` replaying them. `test/test_codex_headless.py` shows
  the adapter contract's behaviours on codex's stream. `test/smoke/codex_headless_smoke.sh` runs the real
  binary behind the runner; its log is under `test/smoke/logs/`.
- Parity matrix: `cli codex` is ✓ on Windows (the headless runner), and the `headless-*` rows are ✓ for codex.

### Shared headless runner core, with `claude` as its first adapter (#480)

- `scripts/cli/claude_headless.py` is split into `scripts/cli/headless_core.py` (the inbox, `state.json`,
  the busy / idle / limit / transient / ended states, interrupt, stop, the pane the watchdog reads, `watch`)
  and a per-CLI adapter that starts one turn with its resume id, parses its stream and reports usage and
  limits. `claude_headless.py` stays the claude entry point and is now just that adapter; claude's lanes
  behave exactly as before and every existing headless test passes unchanged.
- `cli_headless_list` and the tmux-only refusal derive from the adapters present
  (`scripts/cli/<cli>_headless.py`): a new adapter enables its CLI on the headless backend without editing
  the refusal.
- The adapter contract is documented in `docs/reference.md` ("Headless adapter contract") and proved by
  `test/test_headless_core.py` through a tiny fake CLI and adapter, independent of claude.

### Windows installer: winget prerequisite offers, Developer Mode and git identity checks, per-repo git settings, doctor (#488)

- On Git Bash, `install.sh` offers each missing prerequisite through **winget**, one question per package:
  Git for Windows (`Git.Git`), Python 3 (`Python.Python.3.13`; the Microsoft Store `python3` stub counts as
  missing), the GitHub CLI (`GitHub.cli`), Claude Code (`Anthropic.ClaudeCode`) and Node for rtdd
  (`OpenJS.NodeJS.LTS`). `HARNESS_INSTALL_PREREQS=1` accepts without asking, `0` declines and prints the
  commands, and `HARNESS_WINGET` names the winget binary (the tests point it at a stub; no test runs a real
  `winget install`). Linux is unchanged.
- `install.sh` checks Developer Mode (off in the registry is only a stop when the shell cannot make a
  symlink either, as an administrator can) and the git identity, and prints the exact fix for each.
- Harness sets `core.longpaths=true`, `core.autocrlf=false` and `core.eol=lf` on its checkout and on every
  lane worktree it adds, with `git -C <repo> config` (never `--global` or `--system`), on Windows only.
- `harness doctor` on Windows adds `gh`, an agent CLI, rtdd/Node, Developer Mode, the git identity and the
  per-repo settings, each failure naming its fix (`harness doctor --fix` writes the per-repo settings).
- Fixed: `install.sh` could not extract a release when `TMPDIR` was a mixed-form Windows path (`C:/…`):
  GNU tar read `C:` as a remote host. The archive is now read from stdin.
- Fixed: on Windows `detach_launch` left every exported variable, `GH_TOKEN` included, in
  `.harness/run/<name>.pid.env` for as long as the fleet ran. The launcher now deletes that file as soon as it
  has restored the environment, and a failed launch removes it too (#510).
- The winsma isolation (`test/smoke/winsma/`) also sets `GIT_CONFIG_GLOBAL` under `C:\hx-<issue>\`: a fleet's
  `ensure_safe` writes `safe.directory` entries to the global git config, which the guard rightly flagged.
- A recorded winsma run (`test/smoke/logs/windows-installer-windows-20261104T041438Z.log`): `install.sh` with a
  stubbed winget, `harness init`, `harness start` claiming an issue, per-repo git settings on the lane's
  worktree, `harness doctor` green, the guard and the credential scan clean, winsma clean after.
- README, `docs/windows-smoke.md` and the `docs/reference.md` parity matrix describe the installer; WSL2 stays
  documented as an optional alternative.

### `HARNESS_WINDOWS_HOST` and the winsma helpers in `test/smoke/winsma/` (#479)

- New config key `HARNESS_WINDOWS_HOST`: the ssh alias of a Windows check host. Read like every other key
  (`.harness/config` or the environment), empty by default, documented in `docs/reference.md`. Empty means no
  Windows host, and the helpers refuse to run.
- `test/smoke/winsma/winsma.sh` and its helpers let a lane check Harness on a shared Windows desktop without leaving a
  trace: the `C:\hx-lock` lock (atomic `mkdir`, owner, a detached 5-minute heartbeat loop; a live holder is waited
  for, a stale one broken only when its heartbeat is over 30 minutes old **and** its lane is gone), the
  `C:\hx-<issue>\` isolation (base, install and full-suite environments, a python venv, logon-only per-run tasks),
  the before/after guard (machine-file checksums, the `Harness\*` task list, `~/.claude.json` outside the run's
  folder), the `GH_TOKEN`-on-stdin credential rules with an end-of-run leak scan, and cleanup that never names
  `C:\hx-smoke\`. `test/test_winsma.sh` covers them on Linux with a fake ssh and fake Windows paths.
- `docs/windows-smoke.md` documents the helpers and the winsma rules; a recorded run is committed under
  `test/smoke/logs/`.

### Windows parity matrix in `docs/reference.md`, with per-CLI non-interactive mode research (#478)

- `docs/reference.md` gains a "Windows parity matrix": one row for every `harness` subcommand, every
  `/harness*` skill, every agent CLI (claude, agy, codex, copilot, opencode, hermes, openclaw) and the
  lifecycle features (rtdd, supervise, web, inject, pause/resume, install, update, rollback, uninstall,
  swarm). Each row has a Linux and a Windows value: `✓`, `✓ target (#475 task N)` for a feature planned but
  not yet shown working on Windows, or `n/a` with a source link. The only `n/a` today is swarm submission,
  a Linux-only HTCondor service.
- A second table records, for each agent CLI, the exact non-interactive command, its output format, how it
  resumes a session, how it reports usage and rate limits, and the vendor's Windows install page. Every
  supported CLI ships a Windows build and a non-interactive mode, so none is `n/a` on Windows. The per-CLI
  headless runners of PRD #475 build on it.
- `test/test_windows_parity_doc.sh` fails when a row has no Linux or Windows value, an `n/a` has no source,
  a Windows `n/a` sits on a feature Windows can do, a subcommand, skill or CLI has no row, or a CLI has no
  sourced research row. Fixture cases (the real doc with one defect each) prove each failure.

### `init`, `/harness-plan`, skills and docs describe a one-repo fleet with one issue per worker (#474)

- `harness init` writes `HARNESS_REPO`, `HARNESS_UNIT` (the lowercased repo short name, so `Acme/Widget`
  gives `widget`; a `HARNESS_UNIT` you set wins) and `HARNESS_POOL`. It writes no `HARNESS_TOPOLOGY`,
  `HARNESS_CAP` or `targets.tsv`.
- `/harness-plan`, `prompts/inject.md` and `prompts/decompose.md` no longer edit or read `targets.tsv` or talk
  about topology: `/harness-plan` changes `PLAN.md` and cascades it into the PRD and delta issues.
  `/harness-prd`, `/harness-issue` and `/harness-one` lose their `--unit` text.
- The `/harness*` skills, `README.md`, `CONTRIBUTING.md` and `docs/reference.md` say what `HARNESS_POOL` means
  (the number of parallel issues), and `docs/reference.md` retires separate submodule fleets: a submodule with
  its own fleet folder is no longer supported; its issues go in the main repo with a `## Code location`
  section (#471).

### Delete the multi-topology code paths: `targets.tsv`, `HARNESS_TOPOLOGY`, unit deps, `HARNESS_MAIN_REPO` (#473)

- With one fleet = one repo (#464), the engine no longer has a second mode. `unit_deps`, `deps_complete`,
  `_tgt_field` / `_tgt_row`, `ensure_checkout`, the old whole-unit worker loop and every `HARNESS_TOPOLOGY`
  branch are gone from `lib.sh`, `drive.sh`, `pool-worker.sh`, `init.sh`, `seed.sh`, `setup.sh`,
  `forecast.py` and `stats.py`. `harness init` no longer asks for a topology and always asks for the repo.
- A config with no `HARNESS_UNIT` now just takes the defaults: unit `main`, checkout `$PROJECT_ROOT`. A stray
  `HARNESS_TOPOLOGY` line or `targets.tsv` beside it is ignored, not read. The migration (#467) has already
  written `HARNESS_UNIT` / `HARNESS_CHECKOUT` for every registered fleet.
- `HARNESS_MAIN_REPO` and the umbrella-repo code path that read it are removed.
- `scripts/fleet-migrate.sh` and `fleet_migrate.py` are the only code that still reads `targets.tsv` /
  `HARNESS_TOPOLOGY`, so a not-yet-migrated fleet is still converted by `harness start` / `harness update`.
- `docs/reference.md` updated. Tests that fed a multi-unit registry through `targets.tsv` now use a
  test-only fixture registry in `test/helpers.sh`; `test_registry.sh` and `test_one_repo.sh` pin the one-repo
  behaviour and that a leftover `targets.tsv` / topology key is not read.

### Status, web dashboard and stats show workers and their issues instead of units (#472)

- `harness status` prints one row per worker: `worker-N → #<issue> <session> <state>` for a worker running a
  lane, or `idle`. The "units: x/y complete" line, the "driving unit" line and the unit frontier are gone;
  the priority bug lane keeps its own row.
- The web fleet page (`/fleet/<prefix>`) has a Workers section with the same rows, and `/api/fleet/<prefix>`
  carries a `workers` list. A claim whose worker pid is gone is not shown as the worker's assignment.
- `harness stats` adds `lanes` to each fleet: lane claims per repo with the workers behind them. The new
  `lane_claim` events (`repo`, `worker`) and the older `claim` events (`unit`) both count; old events keep
  their totals, and one with no `repo` is attributed by its `unit`.
- `docs/reference.md` updated; new `test_web_workers.py`, plus cases in `test_status.sh` and `test_stats.py`.

### Remove CAP: `POOL` is the number of parallel issues; the migration drops the kept `HARNESS_CAP` line (#469)

- With one lane per worker (#468) the per-unit `CAP` had no meaning left, so `HARNESS_CAP` is gone from
  `drive.sh`, `pool.sh`, `pool-worker.sh`, `start.sh`, `inject.sh`, `status.sh`, `init.sh` and `lib.sh`.
  `HARNESS_POOL` (default `3`) is the only parallelism knob; `harness init` no longer asks for sessions
  per unit and `harness status` no longer prints `cap=`. The gauntlet and security-audit round caps in
  `prompts/review.md` are a different thing and are unchanged.
- `scripts/fleet-migrate.sh` now drops the `HARNESS_CAP=<old CAP>` line it used to keep. `HARNESS_POOL` was
  already `max(old POOL, old CAP)`, so no fleet loses parallelism. A config #467 already migrated that still
  carries the line loses just that line (backed up as `config.bak-<date>`, workers not restarted). Running
  it twice changes nothing.
- A `HARNESS_CAP` still set in the environment or the config is ignored, with one warning per
  `harness start`: "CAP is gone; POOL is the number of parallel issues".
- `docs/reference.md`: `CAP` removed from the config table, the `POOL` meaning updated; new
  `test_cap_removed.sh`, and `test_fleet_migrate.sh` covers the dropped line, idempotence and the warning.

### Submodule issues end to end: `## Code location`, lane prompt rules, resume across submodules (#471)

- An issue for code inside a submodule is filed in the main repo. `decompose.md`, `bug-triage.md` and the
  inject prompt now tell their writer to add a `## Code location` section with the submodule path (for
  example `ORGE-ENGINE/src/...`); lanes never claim issues from a submodule's own repo.
- `impl.md`, `bug-fix.md` and `resume.md` share a new `prompts/_submodule.md` (and `_rtdd.md` points at
  it): work in the submodule on `issue/<unit>-<n>` and run `rtdd which` there too, merge into the
  submodule's base branch first, point the gitlink at the merged commit on `origin/<base>`, then commit
  and merge the bump in the main repo. The prompts now take a `UNIT` key.
- Resume detection checks the issue branch in the main repo and in every submodule
  (`submodule_branch_pushed`), so a lane that died after pushing only `issue/<unit>-<n>` in a submodule is
  resumed, not restarted. This covers `prepare_impl` and the bug fix lane.
- `test_submodule.sh` covers the submodule-first merge then bump, the submodule-only resume, and the
  prompt text; `docs/reference.md` Submodules section extended.

### Step-based pool worker: one worker claims one lane, capped by `POOL` fleet-wide (#468)

- A pool worker used to claim the whole unit and drive it, so `POOL=3` with three ready issues ran three
  sessions inside one worker while the other two sat idle. A worker now claims **one lane** (one issue, one
  bug, or one PRD action), runs it, reaps it, releases it and claims the next. `HARNESS_POOL` is the most
  lanes that run at once; the new loop no longer reads `HARNESS_CAP`.
- The worker is step-based (`worker_step` per tick) and never blocks inside a lane: it runs the preamble,
  the fleet-wide chores (one winner per tick under `run/chores.lock`: reapers and watchdog for ownerless
  lanes, adoption, `LABEL_READY` / `CLOSE_PRD`, `PLAN.md` archival on completion), tends the lanes it
  owns, and only then claims. Chores keep running while every worker is busy, and a pause stops claims
  without stopping the tending of running lanes (driven goal loops included).
- No double claims: a claim is written under `pool.lock` after dispatch is told the PRDs and issues held by
  live sessions, worktrees and live claims; `PLAN` / `PRD` are offered only with no lane live. A bug a pool
  worker takes is claimed as `pool-<worker-id>`, and `dispatch` no longer offers a bug a claim holds.
- Lanes are adopted from their sessions, not from claim files, so a killed worker's lane, a lane left by a
  worker roll (#467) and the lanes live across `harness start --recover` are picked up, tended and reaped
  once.
- Fix: `pool_bug_claims` read the claim's token as the rest of the line, which would have broken once a
  claim carries the session and pane pid after it.
- `test_pool_lanes.sh` covers all of it (one-repo fixture fleet, real `dispatch` over a snapshot);
  `docs/reference.md` has a new [pool worker section](docs/reference.md#the-pool-worker-step-loop). A
  config still on `targets.tsv` runs the old unit loop until `harness start` migrates it (#467).

### Submodule lane plumbing: init in every worktree, base-branch resolver, gitlink merge guard (#470)

- A lane worktree made by `git worktree add` had every submodule as an empty directory unless the
  project's `HARNESS_WORKTREE_HOOK` initialised them. `run_worktree_hook` now runs
  `git submodule update --init --recursive` first, so the hook and the lane see each submodule checked
  out at the gitlink. A repo without a `.gitmodules` is unaffected, and ORGE's existing hook stays
  compatible.
- `submodule_base_branch` (`scripts/submodule.sh`) resolves a submodule's base branch: `.gitmodules`
  `branch =` when set, otherwise the remote branch that contains the main repo's current gitlink
  (the default branch when several do), so a fleet on `rebuild` with no `branch =` resolves to `rebuild`.
- `scripts/gitlink-guard.sh` refuses a main-repo merge whose changed gitlink is not reachable from the
  submodule's `origin/<base>` or does not descend from the current gitlink. A lane in a repo with
  submodules gets a `gh` first on its `PATH` (`scripts/lane-bin/gh`) that runs it before `gh pr merge`, so
  it cannot be skipped; a repo without submodules sees no change.
- `test_submodule.sh` covers all three on a real fixture repo with a submodule; `docs/reference.md` has a
  new Submodules section.

### `harness supervise` installs a published release and rolls every fleet's workers onto it (#477)

- A release the fleet published never reached the fleets: nothing on the host installed it, and
  `harness update` flips `~/.harness/engine` but every running worker keeps the release directory it
  started on (on 2026-11-03 every worker on all 7 fleets was still on `releases/v0.2.0` after v0.4.0
  through v0.4.4 had been installed). It took an operator running `harness update` and then a rolling
  restart by hand.
- Each `harness supervise` pass now checks the latest release at most once per
  `HARNESS_AUTO_UPDATE_EVERY` (600 s) and, when it is newer, runs `harness update` and rolls the
  workers of every registered fleet. Off with `HARNESS_AUTO_UPDATE=0`; never on a `HARNESS_REF` pin, a
  git-checkout engine or a dev clone's supervisor; never a downgrade, a re-install, or an unparseable tag.
- The roll (`fleet_roll`, new `scripts/roll.sh`, the one implementation `harness update` of #467 shares)
  kills only the worker and priority processes not already on the new release, each under the fleet's
  `pool.lock`, never one holding a `bug-*.claim` (rolled on a later pass) and never a lane session, then
  runs `harness start` (no `--recover`). A paused fleet is rolled and stays paused (`start.sh` honours
  `HARNESS_START_KEEP_PAUSE`).
- `HARNESS_AUTO_UPDATE_HEALTH_S` (120 s) after the roll, a dead worker or priority pid runs
  `harness update --rollback`, rolls the workers back, records the tag in `supervise/auto-update.skip`
  and files one `bug` on `VocanicZ/Harness`. The update's phase is kept in `supervise/auto-update.json`,
  so the supervisor the update restarts resumes the roll and the health check.
- Events `engine_updated`, `workers_rolled` and `engine_rolled_back`; every action in `supervise.log`;
  `--dry-run` only logs.
- test_supervise_autoupdate.sh: install and roll of two fleets on a file:// release fixture with lane
  sessions left alone, bug-claim deferral, a paused fleet, a stopped fleet, every opt-out, the throttle,
  offline, `--dry-run`, rollback with exactly one bug and no retry (a newer tag still installs), and a
  supervisor killed by the update's own restart (fails without the change).

### `scripts/fleet-migrate.sh`: `harness update` migrates every registered fleet to one repo and rolls its workers (#467)

- Second step of one fleet = one repo (#464). `harness update` runs the new `scripts/fleet-migrate.sh`
  for **every fleet registered in `$HARNESS_HOME/fleets/*.json`**, not only the current folder's, and
  `harness start` runs it for its own fleet before it reads the config. No operator step; session
  names, unit names and parallelism are kept.
- Per fleet that still needs it: back up the config as `config.bak-<date>`; write `HARNESS_REPO`
  (the target's repo wins, so ImPrint becomes Imprinted), `HARNESS_UNIT` and `HARNESS_CHECKOUT` (the
  clone that exists under `.harness/checkouts/`; `single`: `main` and the project root), move the other
  `targets.tsv` rows to `targets.tsv.migrated` with a `fleet_migrated` event (harness-dev keeps `harness`
  and drops `rtdd`), remove `HARNESS_TOPOLOGY`, set `HARNESS_POOL` to `max(POOL, CAP)` and keep
  `HARNESS_CAP` (dropped since #469); then kill only that fleet's `run/worker-*.pid` and `run/priority.pid` processes (never
  `harness stop`) and relaunch the workers through `fleet_roll` (`scripts/roll.sh`, #477), which runs
  `harness start --state-dir <fleet>`. Live lanes keep running.
- Both config line forms (`: "${KEY:=val}"` and plain `KEY=val`) are read and written in place, comments
  kept. Running it twice changes nothing. A paused fleet is migrated and comes back paused; a fleet
  with no worker pid files was stopped on purpose and is migrated, not started.
- The config migration and the worker roll ship together: a migrated config under old workers would
  leave them reading a missing `targets.tsv` and idling as "all complete".
- test_fleet_migrate.sh: fixtures of all seven host configs give the expected unit, repo, pool and an
  existing checkout, a second run changes nothing, and a fixture update with two registered fleets and
  live old-loop workers kills only their pids and relaunches them (fails without the change).

### `HARNESS_UNIT` and `HARNESS_CHECKOUT`: every reader takes the fleet's one repo from config (#466)

- First step of one fleet = one repo (#464). Two new config keys: `HARNESS_UNIT`, the unit's name in
  session and worktree names (`<prefix>-<HARNESS_UNIT>-i<N>`, default `main`), and `HARNESS_CHECKOUT`,
  where the repo clone lives (default `$PROJECT_ROOT`). `HARNESS_REPO` is unchanged.
- `unit_repo`, `unit_slug`, `unit_checkout`, `unit_desc`, `all_units`, `bug_checkout` and `_bug_repos`
  in `scripts/lib.sh`, `stats.py`'s `_unit_repo` and `forecast.py` all read those keys, so a config with
  `HARNESS_REPO`, `HARNESS_UNIT` and `HARNESS_CHECKOUT` and no `targets.tsv` resolves everywhere. A
  single fleet with neither key behaves exactly as before (`hzbw-main-i<N>`, `$PROJECT_ROOT`).
- `forecast.py` read only `: "${KEY:=val}"` config lines, so a plain `KEY=val` config (bangwa's) gave it
  no project; it now parses both forms.
- `--unit` on `harness inject` and `harness one` is optional and defaults to `HARNESS_UNIT`.
- Transitional: a config with no `HARNESS_UNIT` that is `multi` still resolves through `targets.tsv`, so
  this can ship before the migration; the dead-code step of #464 removes that fallback.
- test_one_repo.sh: every reader on a config with no `targets.tsv`, the defaults, an un-migrated `multi`
  config, `inject` / `one` without `--unit`, and `forecast.py` / `stats.py` on both config forms (fails
  without the change).

### The web dashboard flags a `model_mismatch` on PLAN/PRD and injector sessions (#462)

- The dashboard rolls up only sessions that carry an `issue` or a `prd`, so a `model_mismatch` on a
  Manager session with neither (the PLAN or PRD session, an injector) showed in `harness status` and
  `harness stats` but nowhere on the web dashboard.
- The fleet page's header now carries a banner listing each such session, its kind, and the intended and
  actual model, over the same 7-day window as `harness status`. A mismatch on an issue's session still
  flags that issue's node and its PRD, and no banner shows without one.
- test_web_awaiting.py: a fixture with a `model_mismatch` on a PLAN session and on an injector session is
  flagged on the page, while an older one, another fleet's, and an issue's own are not (fails without the fix).

### `model_mismatch` decides on the lane's own transcript, not its sub-agents (#461)

- The check (#376) took the dominant-by-output model of the session's merged usage, which folds in
  every `subagents/*.jsonl`. A lane on the intended model that mostly orchestrated while sub-agents on
  another family (an explicit `model: opus`, a built-in agent on another model) wrote most of the
  output was flagged as a launch-routing failure that never happened.
- `session_end` now records `main_model`, the dominant model of the session's own `<id>.jsonl`, and
  `model_mismatch` compares that with the launched model. The merged `usage` is unchanged, so token
  and cost totals still count the sub-agents. A `session_end` without `main_model` (logged earlier, or a
  lane with no transcript) falls back to the dominant model of its merged usage.
- test_stats.py: a sonnet main transcript plus an opus sub-agent that out-writes it gives no
  `model_mismatch`; an opus main transcript on a sonnet launch still gives one (fails without the fix).

### `harness one phase` no longer checkpoints when a live codex/copilot window resets mid-issue (#459)

- Since #457 a live window that reset partway through an issue was put back from the start snapshot
  at 0% as "gone since its window reset" and, with no Claude config dir to count the spend since,
  CHECKPOINTed — although the query had answered. The codex and copilot adapters leave a window out
  once its `resets_at` has passed, so every 5h reset forced a `/harness-one` session to checkpoint.
- `live_readings` marks a reset window `answered` when its account's live query still answers; `_stale`
  exempts it, so it is 0% plus the stale pad as before #457. A query that failed or came back empty
  (nothing answered for the account) still CHECKPOINTs, and a window that did not reset is still frozen.
- test_one_run.sh: codex 5h read at 91% at start, reset mid-issue while the query answers only 7d →
  FITS; the query going dark → CHECKPOINT (the FITS case fails without the fix); test_one.py covers
  `_stale` and `phase_check` for the answered, empty, claude and other-account cases.

### `harness one phase` stops on a live source's reading put back from the start snapshot (#457)

- Since #451 a live query's reading (`HARNESS_USAGE_CMD`, codex, copilot, hermes, agy, openclaw) was
  padded, never `usage stale` — even when the query had stopped answering and `live_readings` had put
  the start snapshot's reading back. That value is frozen: a source that went dark mid-issue (auth
  expiry, an outage, a cached fetch that failed) left every phase FITS on the start % whatever the
  session spent, so the stop % was never reached.
- `_stale` exempts only a live reading that was not put back. A `restored` one is "gone since this
  session started" / "gone since its window reset" and CHECKPOINTs unless its spend since can be
  counted. A live query that answers still pads and FITS at 10% (#451).
- test_one_run.sh: start on a live `HARNESS_USAGE_CMD` codex 10%, then the query fails (`exit 1`) or
  prints nothing → CHECKPOINT (fails without the fix); test_one.py covers `_stale` and `phase_check`
  for a `live` + `restored` reading.

### `harness one phase` checks the session's own account when no reading holds it (#452)

- After #445 each reading counted the session's transcript spend, but a window of the session's own
  Claude account that no reading held was never checked. On a multi-account host the readings may
  cover only `sub` while the `/harness-one` session runs on `main`: `phase` checked `sub` (zero spend)
  and said FITS with nothing unchecked. And a 5h window that reset before `harness one start` (a fleet
  paused overnight) is dropped by `claude_limit_usage`, so neither the readings nor start's snapshot
  held it — only `seven_day` was checked, and the session could hit the 5h limit mid-phase.
- `harness one phase` passes the session's account (`--session`, the basename of `CLAUDE_CONFIG_DIR`,
  `default` for none — the status line's name for it). Each of its `five_hour` / `seven_day` windows
  no reading holds is checked from 0% at `start` plus the account's spend since: a lower bound, sound
  while the fleet is paused or held. With no snapshot, no config dir for the account or no $ per 1%,
  the window is listed under `unchecked` with a WARNING — never left out silently.
- test_one_run.sh: only account `sub` read, the session on `main` spends 96% → CHECKPOINT; a 5h
  window reset before `start` reaches CHECKPOINT on the spend since (both fail without the fix).
  test_one.py: `session_readings` / `phase_check(session=…)`, the warnings, and the `--session` CLI.

### test_one_run.sh's reset-window case no longer races the wall clock (#454)

- The #445 reset-window block dropped a reading whose `resets_at` was 2s ahead, ran
  `harness one start`, then `sleep 3`. On a loaded node start could take longer than the 2s, so the
  window had already reset when start took its snapshot; the snapshot held no reading, `phase` had
  nothing to check, FITS, and three asserts failed at random.
- The lead now doubles (2s up to 128s) until start's snapshot holds the window — asserted — and the
  test waits until the reset has passed instead of a fixed sleep, so the spend is logged after it.
  Under a 3s-slow `git worktree add` the old block fails all three asserts and the new one passes;
  50/50 runs pinned to one CPU, ten at a time. No assertion is weakened.

### `harness one phase` works on codex, copilot and `HARNESS_USAGE_CMD` usage (#451)

- Since #445 a reading of unknown age whose spend could not be counted was a CHECKPOINT once
  `harness one start` had taken its snapshot. Only the claude adapter's status-line drops give a
  reading an age, and spend is counted only for a Claude config dir, so on a fleet whose usage came
  from codex, copilot or an operator's `HARNESS_USAGE_CMD`, every `harness one phase` CHECKPOINTed
  before the first phase ("usage stale — the reading is of unknown age").
- `one_readings` now marks a live query's readings `live` (a sixth column): `HARNESS_USAGE_CMD`, or
  any adapter but claude's. `one.py` pads those as before #445 (`HARNESS_ONE_STALE_PAD_PCT`), so they
  FIT under the stop % and CHECKPOINT over it on the arithmetic. A claude reading frozen since the
  fleet paused still CHECKPOINTs when its spend since cannot be counted.
- test_one_run.sh: `harness one start` then `phase` with a codex reading from `HARNESS_USAGE_CMD`
  and from the codex adapter, no claude drop — FITS at 10%, CHECKPOINT at 92% / 93% (fails without
  the fix). test_one.py: a `live` reading of unknown age is padded, put back padded, and the same
  reading without the mark still fails closed; `parse_readings` reads the mark.
### Lanes test with rtdd Rounds 1+2 only; the full suite runs once, at PRD review (#449)

- The impl, bug-fix and resume prompts ran the full suite up to three times per issue — a `baseline`
  before the first edit, a `final` at the end (`THE FULL-SUITE BAR` + `ON SWARM`, #204), rtdd's
  `Round 3` (#218) and step 6b's "the full suite IS the gate" (#246) — 15–22 min each on swarm, about
  17h of 37.5h across the last 30 impl lanes. The rule #172 set is back: lanes never run it.
- `prompts/_rtdd.md`: no Round 3 and no `→ FULL-SUITE BAR`. When rtdd is missing, older than v0.3,
  erroring, or both rounds are empty, the lane runs the closest test files by hand, notes it in an
  issue comment and files one rtdd bug if rtdd misbehaved — never the full suite. A failing test is
  still re-run on `origin/<default-branch>` first; red there too is pre-existing.
- `impl.md` / `bug-fix.md` / `resume.md`: the baseline/final suite runs (and resume's `hz-baseline`
  worktree) are gone. Without a repo CI entrypoint (`scripts/ci-local.sh`, still the gate when
  present) the step-6b gate is rtdd Rounds 1+2 re-selected on the rebased HEAD plus the lane's own
  new tests.
- `prompts/review.md` keeps its `{{SWARM_SUITE}} … -prd<N>-review` run and says it is the only
  full-suite run in the pipeline. `docs/reference.md`, `README.md` and `CONTRIBUTING.md` describe the
  new rule. `test/test_prompt_no_full_suite.sh` pins it on every lane prompt, raw and as `drive.sh`
  renders it; `test_swarm.sh`, `test_rtdd.sh`, `test_ci_gate.sh` and `test_readme_docs.sh` follow.

### `harness one done` and HARNESS_ONE_AUTO skip an issue a live lane still owns (#446)

- `issuelib next` skipped only `--exclude`, while dispatch also skips the issues a live lane still owns
  (`busy_issues_for`, #416). A checkpointed lane keeps its worktree after it drops `agent-working`, and
  `next` puts `agent-paused` issues first, so under a hold it often offered that very issue:
  `harness one start` then failed ("worktree add failed … claim released"), and `one_auto_tick` picked
  it every poll, failed to spawn it and never moved on.
- `harness one done` and `one_auto_tick` now pass `busy_issues_for` through `issuelib next --exclude`:
  they offer / start the next claimable issue nobody owns, or none. test_one_run.sh, test_one_auto.sh.

### `harness one phase` sees the interactive session's own spend (#445)

- On the claude adapter the per-phase re-check read only status-line drops and this fleet's headless
  lanes. The interactive `/harness-one` session runs no Harness status line, and a paused or held fleet
  renders none, so `now%` stayed frozen while the forecast left shrank: the checked value fell phase by
  phase and the stop % was never reached mid-issue. A reading past its `resets_at` was dropped, leaving
  the window unchecked.
- `harness one phase` now adds what the reading's account spent since the reading was taken — its
  Claude transcripts (main and sub-agents, each message once), priced at list price, over the window's
  $ per 1% (the #364 bound, else `HARNESS_ONE_USD_PER_PCT`). `harness one start` keeps the readings it
  saw (`run/one/<unit>-i<n>.start`, removed by `release` and the reaper), so a window that reset since
  is checked from 0% at the reset plus the spend since, and one gone without a reset as it was read.
- It fails closed: a reading that is not current (from before `start`, stale, of unknown age, or gone
  since `start`) whose spend cannot be counted is a CHECKPOINT (`usage stale`), never a silent FITS.
- `test/test_one_run.sh`: with no usage stub, a frozen status-line drop and the session's spend written
  as Claude Code transcripts, `phase` goes FITS → FITS → CHECKPOINT without the drop being touched; a
  window reset since `start` is checked from 0%; both CHECKPOINT when the spend is uncountable.
  `test/test_one.py`: the spend arithmetic, the restored windows, the fail-closed cases, and
  `account_spend_since` on a fixture config dir.

### `test_hermetic.sh`'s update.sh scan no longer misses tests at random (#441)

- `runs_update` piped `grep -v` into `grep -q` under `set -o pipefail`. `grep -q` quits at its first
  match; when `grep -v` still had a write pending (non-comment text over one pipe write), that write
  took SIGPIPE, `grep -v` exited 141, and the scan read false. On one CPU it missed
  `test_web_install.sh` (8/300) and `test_supervise.sh` (5/300): the suite went red at random
  (`FAIL: the update.sh scan finds test_web_install.sh`), and a missed test outside the must-find list
  silently ran without its decoy home and curl tripwire (#434).
- The reader now drains its input (`grep -E … >/dev/null`), so the pipeline's status is the match.
  Both files are found 300/300 under `taskset -c 0`.
- `test/test_hermetic.sh`: a fixture whose match sits in the first 4 KiB of >8 KiB of non-comment text
  is found 300/300 (pinned to one CPU where `taskset` exists), and the scan has no `| grep -q`.

### The README names `git` for the `npx` install line (#440)

- The README said `node` ≥ 18 was the only prerequisite for `npx -y github:VocanicZ/Harness`, and that
  the installer offers `git`. But npm fetches a `github:` package by running `git`, so on a host
  without it (a fresh Ubuntu/Debian with node from apt) `npx` failed with an npm error
  (`spawn git`, "An unknown git error occurred") before `install.sh` ran, and nothing offered `git`.
- The README's prerequisite table now lists `git` for the `npx` line, the agent note sends a host
  without `git` to the `curl` line (which offers to install it), and `/harness <idea>` step 1 says the
  same.
- `test/test_install_npx.sh`: on a PATH with `node` and `npm` but no `git` (throwaway HOME and npm
  cache, offline), npm cannot fetch `github:VocanicZ/Harness` and fails spawning `git`; the README
  names `git` for the `npx` line, and the agent note and skill send a git-less host to `curl`.

### The `/harness` skills reach every installed CLI, Hermes included, as links (#439)

- A host with Hermes got no `/harness*` skills in Hermes: `install.sh` copied them into
  `~/.claude/skills` and the agy, codex and copilot dirs only, and the operator's Hermes reads
  `~/.hermes/skills`. Every adapter now names the dir its CLI reads user skills from
  (`cli_user_skills_dir`; hermes: `~/.hermes/skills`, openclaw: `~/.agents/skills`), and every
  supported CLI installed on the host (binary on PATH, or its config dir present) gets every engine
  skill there.
- Each skill is a symlink to the one copy in the engine, named through `~/.harness/engine/skill/`, so
  an update refreshes every CLI at once; `harness/` is a dir holding a `SKILL.md` link. Hermes follows
  them (`test/fixtures/cli/hermes/skills-symlink.txt`: listed and loaded by the real Hermes).
- Every `harness update` — no flags, already current included, run from the new release after a
  flip — and `harness setup` / `harness start` re-link: a missing, dangling or old-release link, or an
  old Harness copy, is relinked. A same-named skill of the operator's own is kept, and the update
  names it. `harness uninstall` removes only Harness's links, dangling ones too (it now reads the CLIs'
  dirs before it removes the engine).
- `test/test_operator_skills.sh`: a fake HOME with every CLI on PATH and an old install (copies in
  `~/.claude/skills` only) gets links in every CLI's dir from a plain `harness update`; an operator's
  own `~/.hermes/skills/harness` is untouched; a removed link comes back; setup/start heal; uninstall.
  Matrix row `operator-skills`. `test/test_hermetic.sh`: no update test links into the inherited HOME.

### The update tests no longer touch the host's real engine (#434)

- `test/test_update.sh` and `test/test_web_install.sh` set no `HARNESS_HOME`, so `update.sh` read the
  host's real `~/.harness/engine`. Every host installed since releases (#279) has a release symlink
  there, so both tests failed on such a host and queried the real GitHub releases API. With a newer
  release published, `test_web_install.sh` would have installed it over the live engine. Both tests
  now set a throwaway `HOME` and `HARNESS_HOME` and a local releases URL, and pass with or without a
  `~/.harness`.
- `test/test_hermetic.sh` finds every suite test that runs `update.sh` or `harness update`. It runs
  each one against a decoy home whose engine is a release symlink, with a curl tripwire on PATH.
  Each test must pass, leave the decoy's `.harness` unchanged, and never reach github.com.

### The `/harness-*` skills run `harness` off PATH (#433)

- `/harness-prd` (where `/harness <idea>` goes on a live fleet) and the other per-command skills
  (`/harness-init`, `-issue`, `-one`, `-pause`, `-plan`, `-resume`, `-start`, `-status`, `-stop`,
  `-uninstall`) still ran `.harness/bin/harness`, which nothing creates any more, so the agent ran a
  missing path and the idea never reached the fleet. They now run `harness <cmd>`, the command
  `install.sh` puts on PATH, with the same arguments (#343 had fixed only `/harness`).

### `/harness <idea>` files its PRD on a fresh repo (#432)

- A non-interactive `harness init` (the agent's shell, which has no terminal) wrote the config and
  seeded no labels, so `/harness <idea>` step 3's `gh issue create --label prd` failed
  `could not add label: 'prd' not found`. Non-interactive init now seeds the harness labels on a
  single-topology repo when `gh` is signed in (labels only; `harness setup` still disables the
  repo's Actions); signed out, it prints a NOTE naming `harness setup`. `HARNESS_INIT_SEED=0` skips it.
- `/harness` step 2: the `prd` label must exist before the PRD is filed — init seeds it, else
  `harness setup` runs before step 3.

### Claude Code installed by the prerequisite offer is found in `~/.local/bin` (#431)

- Accepting install.sh's "install Claude Code?" offer on a fresh Linux host still ended in
  `MISSING: an agent CLI`: Claude Code's native installer puts `claude` in `~/.local/bin`, which a
  fresh session's PATH often lacks. install.sh now puts `~/.local/bin` on PATH for the rest of the
  install when it exists (before it offers or checks an agent CLI), and `_cli_bin_ensure` does the
  same after a vendor installer lands the binary there, so the check passes and a re-run does not
  offer the install again.
- When the agent CLI or the `harness` link sits only in a directory the user's own PATH lacks, the
  installer prints the exact `export PATH=...` line and says to re-open the shell; it does not fail.
- `/harness` step 1: after installing, a `harness` still off PATH is run as `~/.local/bin/harness`
  and the user is told the PATH line.

### Ending a headless lane ends its detached background jobs (#427)

- #418's guarantee did not hold on `HARNESS_SESSION_BACKEND=headless`: a turn that ended normally
  left its background jobs (`sleep 777 &`, a `setsid`'d server) running, re-parented, and neither
  `sess_kill` on the idle lane nor the stats sweep of a lane that exited on its own reached them.
  The lane now records the `HARNESS_SESSION` uuid it started with, and both end every process whose
  environment carries it exactly (`proc_sweep_session`: SIGTERM, then SIGKILL after
  `HARNESS_SWEEP_GRACE`; never the caller, its ancestors or a tracked worker; by pid only).
- A lane relaunched on its claude session keeps its uuid: nothing is swept while a live lane carries it.
- On Windows a process still up after the grace is also `taskkill /F`'d by its winpid.

### Dispatch never re-claims an issue its live lane still owns (#416)

- Dispatch decided an issue was claimable from its labels alone, so a live lane that dropped
  `agent-working` (it checkpointed, or parked itself `agent-paused`) had its issue re-claimed every
  pool pass: `agent-working` flapped, `worktree add failed #<n>` repeated, the stuck issue took the
  free slot ahead of real work (resumable-first, #210), and the re-stamp reset a self-parked lane's
  grace timer, so #417's checkpoint never fired. The pool now passes the issues a lane still owns —
  an impl/bug/triage worktree, a live impl or bug session, a fresh `harness one` lease — to
  `issuelib.py dispatch --busy-issues`, which drops them before slots are counted. A dead lane's
  issue (no session, no worktree) still resumes as before.
- `prepare_impl` stamps `agent-working` only after `git worktree add` succeeds (as `spawn_bug` has
  since #34), so a failed add no longer leaves the label behind.

### `harness stats` no longer double-counts a headless lane's tokens (#426)

- A headless lane relaunched on its claude session (after a checkpoint, a crash or a usage park)
  appends to the same transcript; its `session_end` re-counted the earlier run. It now reports only
  what that run added, flagged `resumed: true`, and `harness stats` adds it to the session's earlier
  runs — the two `session_end`s sum to the session's real usage. Earlier logs read as before.
- A lane with no transcript summed every turn's stream-json `modelUsage`, which on a `--resume`d
  turn is the session's running total. Each turn now counts its own usage
  (`model_usage_since_last_result`, or `modelUsage` less the previous turn's).
- tmux lanes are unchanged.

### `harness stats --by-role` (#378)

- Tokens (input, output, cache) and list-price $ per role — Manager, Implementer, and `other` for a
  session whose kind says neither — so the per-role model saving is measurable before and after.
  Works on history from before roles (by session kind, or the worktree name), and takes the usual
  filters (`--since`, `--fleet`, `-R`, `--model`, `--prd`, `--issue`) and `--json`.

### A lane that parks itself `agent-paused` no longer holds its slot (#417)

- On an autonomous fleet, an impl lane that swaps its issue to `agent-paused` without a
  `HARNESS CHECKPOINT` (to wait for a human decision) used to idle at its prompt forever: the reap,
  the stall watchdog and the supervisor's nudges all let it be. The pool's poll now sees it
  (`issuelib.py check ISSUE:<n>` reads `PAUSED`: open, `agent-paused`, no `agent-working`), sends it
  one nudge to decide and continue, and, if it is still parked after `HARNESS_SELFPARK_GRACE_MIN`
  minutes (new, default 30), checkpoints it mechanically (WIP pushed, `harness-handoff` comment) and
  ends it; the issue then resumes from `resume.md`. Work that cannot be pushed is never killed.
- Every checkpoint the engine sends (`pause --force`, the usage checkpoint, `harness one`) now records
  `run/<session>.checkpoint`, so a requested pause is never mistaken for a self-park.
- `impl.md`, `resume.md` and `bug-fix.md` reserve `agent-paused` for a received `HARNESS CHECKPOINT`;
  `resume.md` tells an autonomous lane to settle a handoff's open decision itself and document it.

### A tmux lane's background jobs end with it (#418)

- Killing a tmux lane (`sess_kill`: reapers, `harness supervise`, adapters) now also ends what it left
  running. `tmux kill-session` only reached the pane's own process group, so a detached background job
  the agent started (a test server, `tail -F`, a watcher) outlived the lane forever, holding ports and
  RAM. The kill now reads the session's `HARNESS_SESSION` and its panes' process trees first, then
  SIGTERMs every process whose environment carries that uuid exactly, plus the pane tree, and
  SIGKILLs what is still up after `HARNESS_SWEEP_GRACE` seconds (default 3).
- A lane that exits on its own (Ralph promise, inject loop end) is swept the same way by
  `stats_sweep_ended` when it claims the session's stats context (new seam function `sess_sweep`;
  a no-op on the headless backend, whose runner already ends a turn's tree).
- By pid only, never by pattern: a near-miss uuid, an argv naming the uuid, the caller and its
  ancestors, the tmux server and the fleet's tracked workers are never touched.

### Verify what ran: `model_mismatch` (#376)

- At `session_end`, the model with the most output tokens in the session is compared with the model
  its launch logged, by family (`sonnet` = `claude-sonnet-5-5`). A different family emits a
  `model_mismatch` event (intended, actual, session, issue), flagged in `harness status`,
  `harness stats` and the web dashboard. Side calls on another model never trip it; a lane on the
  CLI's default model is not checked.

### Caveman in every lane (#377)

- Every session prompt — plan, prd, decompose, review, bug-triage, bug-fix, impl, resume, inject —
  invokes the `caveman` skill at session start through one shared partial, `prompts/_caveman.md`.
  Before, only impl and bug-fix did.
- Scoped: caveman for the session's own output and agent-to-agent comments (handoffs, review
  findings, checkpoint notes); human-facing artifacts (PRD and issue bodies, PR descriptions, docs,
  README, commit messages) stay plain prose; exact strings (code, commands, errors, labels, issue
  refs) are never compressed.

See [docs/reference.md § Lane output style](docs/reference.md#lane-output-style-caveman).

### Workers and headless lanes exit when their home is deleted (#419)

- `pool-worker.sh` and `priority-worker.sh` exit 0 (logging the missing path) once the `STATE_DIR` or
  `HARNESS_HOME` they serve is deleted or replaced. The check runs first in every poll, before any
  `mkdir -p` could re-create the root, so a leaked worker no longer calls `gh` from a dead home or
  re-creates `$HARNESS_HOME/poller` on every tick.
- `claude_headless.py run` stops itself when its lane dir is deleted (whose `stop` file can then
  never be written): idle, it exits 0; mid-turn, it kills the claude child's process tree first. It
  writes nothing more and does not re-create the lane.
- Tests: `tmp_cleanup` (`test/helpers.sh`) now stops this user's processes whose cwd, or
  `STATE_DIR` / `HARNESS_HOME` / `HARNESS_LANE_DIR`, is inside a tracked dir before removing it — by
  path, never by command-line pattern. A no-op without `/proc`.

### Roles: model and effort per lane (#375)

- Every lane is a **Manager** (orchestration `-p*`: PLAN, PRD, DECOMPOSE, REVIEW/gauntlet; bug triage;
  the injector) or an **Implementer** (issue lanes `-i*`, incl. `resume.md`; bug fixes), and launches
  with its role's model and effort: `HARNESS_MODEL_MANAGER`, `HARNESS_EFFORT_MANAGER`,
  `HARNESS_MODEL_IMPLEMENTER`, `HARNESS_EFFORT_IMPLEMENTER`.
- Defaults on `claude`: `opus`/`high` (Manager), `sonnet`/`high` (Implementer). Every other CLI: empty =
  the CLI's own default unless configured.
- Precedence: a worktree hook's `.harness-lane` > the role keys > a `--model`/`--effort` in
  `HARNESS_*_FLAGS`. `harness init` asks for and shows both roles.
- **Behaviour change:** a fleet pinning `--model opus` in `HARNESS_CLAUDE_FLAGS` (harness-dev, ORGE,
  bangwa) gets Sonnet implementers after this. Set `HARNESS_MODEL_IMPLEMENTER=opus` in
  `.harness/config` to keep the old behaviour.

See [docs/reference.md § Roles](docs/reference.md#roles-model-and-effort-per-lane).
