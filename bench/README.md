# Benchmark

The live bench replays one real open-source Python project. It asks the question the first bench could not: on a job too big for one Claude Code session to hold, does Harness beat one plain session? The first bench (pennywise, medium, large, long-session, prompt-cache TTL) found that plain Claude Code won at every size it tried. It is kept whole in [archive/](archive/README.md), with every result, log and transcript. This bench was built to find the size where that stops being true.

## The fixture: an upstream replay of networkx

`bench/fixture-replay/` is one real project, [networkx](https://github.com/networkx/networkx), and a stretch of its real history.

- **The project.** About 195,000 lines of Python, 8,977 hidden tests, and a repo of over 1M tokens, so no session can read it whole. Dependencies are light (numpy, scipy, matplotlib and pandas, pinned in `requirements.txt`, are only for the tests).
- **The work.** The arm starts from a pinned base commit (`195092869192`) and gets the next 36 upstream changes, merged on 2026-07-02 and later, as issue texts in the order upstream merged them (`issues.json`, rendered into `brief.md`). It has to deliver all of them. A real developer would split this into dozens of pull requests over weeks.
- **The grading.** The hidden tests are the 343 tests those 36 changes added or changed (27 of the 36 changes carry tests), plus the 8,634 tests the project already had, which must keep passing. Every added test fails at the base commit and passes at the end commit (`56c7b0d0b614`); 1,101 tests that did not meet that bar are dropped and listed, with the reason, in `hidden/expected.json.gz`. Added tests are named `M<NN>:<test id>`, so the per-module score is a per-change score.

### Rebuild, run, grade

```
bench/replay.py build                  # clone networkx, build seed/, reference/ and hidden/ (needs the network; seed/ and reference/ are git-ignored)
bench/replay.py selftest               # the reference passes 100% of the hidden tests and the base fails every added one
bench/run.py plain --fixture replay --runs 1 --cost-cap-usd 70  --wall-cap-secs 28800 --crash-at-secs 1200
bench/run.py harness-3 --fixture replay --runs 1 --cost-cap-usd 110 --wall-cap-secs 28800 --crash-at-secs 600
```

`bench/run.py` is the same runner as before, with `--fixture replay`; `bench/grade.py` and `bench/aggregate.py` take the same flag. There is no second grader: grading runs the hidden tests in a fresh clone of the final default branch, as for every other fixture. The runner's flags, the guard and the caps are documented in [archive/README.md](archive/README.md#benchmark-runner). `test/test_bench_replay.py` runs the build and the self-test offline on a tiny synthetic upstream, and `test/test_bench_fixture.sh` holds the fixture shape.

**The crash test.** Each arm is killed once with SIGKILL partway through (`--crash-at-secs S`) and resumed the way a user would: plain with `claude --resume <session>`, Harness with `harness start --recover`. `counts.crashes` in a run's JSON says whether it fired. A run that finishes before its crash time is not a crash test.

**Context metrics.** Every run records `context.max_tokens`, `context.mean_tokens` and `context.compactions` over all its model calls, per session in `context.sessions`, and `cache_cost_usd` (cache reads and writes at list price).

## Result (2026-12-01 to 2026-12-02)

Six runs, three per arm, all on Claude Code 2.1.334 and the same pinned networkx base. Cost is list price. Every run is kept in [results/](results/) with its transcripts: a run is never dropped because it did badly. "Changes passing" is the number of the 27 changes with tests whose added tests all pass; "Added tests" is the 343 added tests (the 8,634 regression tests pass in every run).

| Run | Arm | Crash test | Wall time | Cost | Added tests | Changes passing | Largest context | Compactions |
|---|---|---|---|---|---|---|---|---|
| `replay-1290` | plain | none | 1h 41m | $22.66 | 343 / 343 | 27 / 27 | 147k | 0 |
| `replay-1290-plain-crash` | plain | none (finished first) | 37m | $12.66 | 327 / 343 | 20 / 27 | 119k | 0 |
| `replay-1290-plain-crash2` | plain | killed at 20m, resumed | 54m | $14.27 | 100 / 343 | 18 / 27 | 117k | 0 |
| `replay-1290-harness3` | harness-3 | none (front door never returned) | 1h 32m | $18.52 | 100 / 343 | 17 / 27 | 151k | 0 |
| `replay-1290-harness3b` | harness-3 | none (finished first) | 38m | $10.95 | 97 / 343 | 18 / 27 | 166k | 2 |
| `replay-1290-harness3c` | harness-3 | killed at 10m, recovered | 58m | $21.24 | 97 / 343 | 16 / 27 | 110k | 0 |

Median per arm: plain 54m, $14.27, 327 of 343 added tests, 20 of 27 changes; harness-3 58m, $18.52, 97 of 343 added tests, 17 of 27 changes. Total spend for the six runs: **$100.30** (plain $49.60, harness-3 $50.71), under the $205 the PRD set.

What it shows:

- **Plain was at least as good as harness-3 on every number, and no Harness arm was faster or cheaper.** Plain's median time (54m against 58m) and cost ($14.27 against $18.52) are close; its quality is not. Harness-3 did not deliver the 234-test change M15 in any of its 3 runs, and plain delivered it in 2 of 3. The one run that delivered everything (343 of 343) was plain.
- **Neither arm needed more than one window.** The largest context any call reached was 166k tokens of the 200k lane budget, with 0 compactions in 5 of 6 runs (2 in `harness3b`), although the repo is over 1M tokens. An agent finds what it needs with search instead of reading the repo, so repo size alone did not force a second session. That is the main thing this bench learned.
- **Both crash paths work.** The plain arm resumed with `claude --resume` and finished all of its work. The Harness arm's fleet came back with `harness start --recover` and finished as well, with 0 continue replies.
- **Harness mostly did not fan out.** The three-worker fleet split the brief into 12 issues in `harness3`, but into 1 and 2 in the other two runs, where the front door did most of the work itself.
- **The repo's price is cache reads.** Cache cost (reads and writes at list price) was $0.19 to $0.43 per change across the six runs, in both arms.

Caveats, in the open. Each arm has 3 runs, below the 5 the crossover rules require, so none of this is a verdict; it is three data points per arm. One fixture, one project. The first plain run (`replay-1290`) was recorded as running to the 60-reply cap: it had delivered everything by its eighth turn, and the runner did not see the agent say so (it counted the session's own untracked `.claude/` as undelivered work); that was fixed before the next runs, and it cost about $1.50 of its $22.66. `replay-1290-harness3` ended when the Harness front door itself closed the PRD, so its crash time passed without a crash; the front-door watch that fires the crash during a long front turn was added for the two runs after it. The 243-test gap in four runs is mostly one change, M15 (221 of 234 tests), which four of the six runs (all three harness-3 runs and one plain run) failed the same way.

## Tier thresholds

`scripts/tier.toml` and the README's "When to use Harness" section follow the crossover rules in [bench/crossover.py](crossover.py): a limit moves only when a size has 5 runs a side. The replay has 3 a side, so **no threshold moved**, and `test/test_tier.sh` is unchanged. The data does point one way: 36 changes (far past the fleet floor of 16 criteria) were done by one plain session in 37 to 101 minutes for $12.66 to $22.66, inside the 120-minute unattended floor. A rerun with 5 runs an arm is what would let `min_criteria` move.

## Archive

The first bench lives in [archive/](archive/README.md): what it found, with numbers, the full [RESULTS.md](archive/RESULTS.md), and every fixture's runs under `archive/results/`. That includes the runs that existed only on the branches `issue/1035` and `issue/1035-checkpoint-202611182302`, which were folded in and deleted. The old fixtures (`bench/fixture`, `fixture-medium`, `fixture-large`, `fixture-long`) stay where they were, and their self-tests still run.
