<p align="center">
  <img src="docs/logo.svg" alt="Harness logo" width="128" height="128">
</p>

<h1 align="center">Harness</h1>

<p align="center"><em>One orchestrator, a pool of autonomous agents, all state in GitHub.</em></p>

Harness drives a pool of agent CLI sessions (Claude Code by default) against a GitHub-issues board.
Workers claim dependency-ready issues, implement, audit, test and merge them, and file new issues
for any gap they find. All state lives in GitHub (issues, labels, pushed branches) plus a small local
run directory: no database, no daemon, resumable from any host.

You grill the idea once into a PRD; the fleet does the rest.

One fleet drives one repo. `HARNESS_POOL` is the number of parallel issues: each pool worker runs one issue at a time. A submodule is part of that repo: its issues are filed in the main repo with a `## Code location` section, not in a fleet of their own.

<img alt="Timeline of the same 6 issues done two typical ways. A chat agent needs the human 20 times: prompting, waiting while it codes, reviewing, re-prompting when #42 fails, merging. A single-agent loop harness needs the human less, but one agent codes the issues in a row, grades its own work, re-runs the full test suite after every issue, and the human finds the bug its self-review missed only when reviewing one big PR at the end." src="docs/figures/typical-agent-loop.gif">

<img alt="One Harness PRD from idea to done. The human answers grilling questions, wayfinder resolves 4 decisions, and PRD #40 is written; then the human leaves to grill projects B and C. Harness splits PRD #40 into 6 issues: #41 DB schema, #42 UI kit and #43 mail client are ready; #44 auth API is blocked by #41; #45 login page by #42 and #44; #46 password reset by #43 and #44. Three workers each run manager, implementer, auditor, rtdd and merge. The auditor fails #42 because buttons aren't keyboard-focusable, and it goes back to the implementer and passes on the second audit. #44 starts once #41 merges, and #45 and #46 run in parallel once #44 merges. The reviewer checks acceptance criteria 6 of 6, gauntlet round 1 loses to the reference, issue #47 is filed and fixed, round 2 wins, and PRD #40 is reviewed and COMPLETE. The human was needed for one grilling session." src="docs/figures/harness-loop.gif">

## Features

| Feature | Chat agent | Agent loop | Harness |
|---|:-:|:-:|:-:|
| Runs unattended | ✗ | ✓ | ✓ |
| Parallel workers | ✗ | ✗ | ✓ |
| PRD → issue breakdown | ✗ | ✗ | ✓ |
| Dependency ordering | ✗ | ✗ | ✓ |
| Independent review | ✗ | ✗ | ✓ |
| Targeted test selection | ✗ | ✗ | ✓ |
| Crash / limit recovery | ✗ | ◐ | ✓ |
| Resume on another host | ✗ | ✗ | ✓ |
| Steer mid-task | ✓ | ✗ | ◐ |
| Works without GitHub | ✓ | ✓ | ✗ |
| Zero setup | ✓ | ◐ | ✗ |
| Low token use | ✓ | ◐ | ✗ |

◐ partial. Harness steering is by injecting issues into a running fleet (`/harness-issue`).

**Commit credit.** Every commit an agent session makes ends with `Co-authored-by: Harness <353635118+vocanicz-harness[bot]@users.noreply.github.com>`, so GitHub shows the Harness avatar on it and lists Harness among the repo's contributors. It is added by a `git` wrapper on each lane's `PATH`, so it works for every agent CLI. Set `HARNESS_COAUTHOR=` (empty) in `.harness/config` or the environment to turn it off. Details: [reference](docs/reference.md#the-harness-commit-trailer-642).

## Install

Ask your agent:

> install https://github.com/VocanicZ/Harness

Or run:

```sh
npx -y github:VocanicZ/Harness
```

or, without Node:

```sh
curl -fsSL https://raw.githubusercontent.com/VocanicZ/Harness/main/install.sh | bash
```

<sub>Agents: run the `npx` line above, or the `curl` line when `git` is missing, and relay any missing prerequisites to the user.</sub>

Linux and macOS are the verified hosts. Harness is built to run on **native Windows** too (Git Bash, with every agent CLI
(`claude`, `codex`, `opencode`, `copilot`, `hermes`, `openclaw`, `agy`) running its lanes on the headless session
backend, since Windows has no tmux), but **Windows verification is deferred**: the Windows check host (winsma) is offline, so
recent releases have not been run there and the PRD (#475) does not claim Windows parity. Known Windows-only gaps are tracked
as deferred issues, for example #1113 (a fresh project's doctor is red) and #1116 (`harness update` from v0.1.1 does not
migrate the engine); the full list is in [Windows verification deferred](docs/windows-smoke.md#windows-verification-deferred).
On Windows, run either line above from Git Bash; WSL2 is optional (run the Linux instructions inside it if you prefer). The
[Windows guide](docs/windows-smoke.md) covers setup, daily use, the end-to-end smoke and troubleshooting; the
[parity matrix](docs/reference.md#windows-parity-matrix) lists every feature on both. Pin a release with
`HARNESS_REF=v0.1.0`.

| Prerequisite | |
|---|---|
| `node` ≥ 18 | runs the installer and adds [rtdd](docs/reference.md#test-selection-rtdd), the lane test loop. Optional with the `curl` line, which needs `bash` and `curl` instead; lanes without rtdd run the closest test files by hand |
| `git` | the `npx` line only: npm fetches a `github:` package with `git`, so without it `npx` fails before the installer runs. The `curl` line offers to install it |

The installer offers to install the rest: `git` (with the `curl` line), `tmux`, `python3`, `curl`,
`sha256sum`, `tar` and `gh` with your package manager (apt-get, dnf, pacman, zypper, apk or brew),
`gh auth login`, and Claude Code when no [agent CLI](docs/reference.md#supported-agent-clis) is
installed. It asks first; `HARNESS_INSTALL_PREREQS=1` (or `yes`, `true`, `on`) answers yes, `0` (`no`, `false`, `off`) no; any other value is reported and ignored. With neither a terminal
nor that setting, it prints the command to run and stops.

On Windows the package manager is **winget**: from Git Bash, `install.sh` offers Git for Windows
(`Git.Git`), a Python 3 that really runs (`Python.Python.3.13`; the Microsoft Store `python3` stub
does not count), the GitHub CLI (`GitHub.cli`), Claude Code (`Anthropic.ClaudeCode`) and Node for
rtdd (`OpenJS.NodeJS.LTS`), each only when missing and each as its own question. It also checks
that Developer Mode is on (or the shell is an administrator) and that git has an identity, and prints
the exact fix for either. Open a new Git Bash after winget installs something: winget changes PATH
for new terminals only. WSL2 stays an optional alternative, as Linux.

## Quick start

In your project repo, one step — tell your agent what to build:

> `/harness <your idea>`

e.g. `/harness a CLI that turns my bookmarks into a weekly digest email`. It installs `harness` if
it is missing, runs the setup wizard in `prd` mode, grills you on the idea until the goal, scope and
acceptance criteria are clear, files the PRD, and starts the fleet, asking before each step. On a
fleet that is already running it adds the idea through `/harness-prd` instead. It ends by telling you
where to watch: `harness status --watch` or `harness web` (http://127.0.0.1:4637/).

Plain `/harness` sets up and operates the fleet without filing work. Add more later with
`/harness-prd` or `/harness-issue` (both grill you first), or label issues `ready-for-agent`.

<details>
<summary>Without an agent</summary>

```sh
harness init              # wizard: repo + POOL (parallel issues) → .harness/config, seeds GitHub labels
harness start             # launch the worker pool
harness status --watch    # live dashboard
harness pause [--force]   # stop claiming work (--force: checkpoint every agent to GitHub)
harness resume            # continue, here or on another host
harness stop [--clean]    # stop the pool (--clean: remove worktrees)
harness update            # install the latest release (--rollback to go back)
```

| Mode | You provide | Fleet does |
|------|-------------|------------|
| `issue-only` | issues labelled `ready-for-agent` | implements and closes them |
| `prd` | an issue labelled `prd` | splits it into issues, implements, reviews |
| `planned` | a spec file (`HARNESS_SPEC`) | writes the PRDs, then as `prd` |

</details>

## Skills

`install.sh` installs these into your agent CLI's user skills (never over one of your own with the same name).

**Operate the fleet** from any session:

| Skill | Does |
|---|---|
| `/harness` | Full operator: set up, start, watch, and unstick the fleet conversationally |
| `/harness-init` | Setup wizard: writes `.harness/config`, seeds GitHub labels |
| `/harness-start` · `/harness-stop` | Start or stop the worker pool |
| `/harness-pause` · `/harness-resume` | Drain or checkpoint agents; resume here or on another host |
| `/harness-status` | Workers and the issue each runs; complete, or stuck |
| `/harness-one` | While the fleet is paused or usage-HELD: forecast one issue against live usage, APPROVE/DENY, you decide — then work it in your session, re-checked before each phase |
| `/harness-issue` | Grill a task, then add it to a running fleet |
| `/harness-prd` | Grill new scope, then grow a running fleet's PRD |
| `/harness-plan` | Grill a `PLAN.md` change, then apply it |
| `/harness-arc` | Deploy a design too big for one PRD as a sequenced chain of PRDs |
| `/harness-uninstall` | Remove the engine, a project's `.harness/`, and these skills |

**Used by the lanes** (also usable on their own):

| Skill | Does |
|---|---|
| `to-prd` | Turn a conversation into a PRD issue |
| `to-issues` | Break a PRD into independently grabbable issues |
| `writing-plans` | Write an implementation plan before coding |
| `subagent-task-tree` | Run a plan as a tree of implementer and auditor sub-agents |
| `handoff` | Write a handoff another agent can resume from |
| `caveman` | Terse output to save tokens |
| `rtdd` | Pick the tests a change needs (installed with rtdd) |

## Benchmark

**The live bench is an upstream replay** ([bench/README.md](bench/README.md)): one real project, networkx (about 195,000 lines, a repo over 1M tokens), and the 36 upstream changes merged after its pinned base, handed to one plain Claude Code session or to Harness with 3 workers, each killed once partway through and resumed. Three runs an arm, $100.30 in all: plain took a median 54 minutes and $14.27, Harness with 3 workers 58 minutes and $18.52, and plain delivered more of the hidden tests (327 against 97 of the 343 added tests, median). No run's context passed 166k tokens, so the repo's size alone did not force a second session. Three runs an arm is below the five a verdict needs, so it moves no threshold below.

**The first bench** (pennywise, medium, large, long-session, prompt-cache TTL) is archived whole in [bench/archive/](bench/archive/README.md). Its table:

<!-- bench:begin — generated by bench/figures.py from bench/archive/results/; do not edit by hand -->

One Claude Code session against Harness on the same task, median over the runs: wall time, list-price cost, and quality (hidden tests passed, plus the edge-case bug classes a differential fuzz finds).

**Small** (`pennywise`)

| Arm | Time spent | Cost | Quality |
|---|---|---|---|
| Plain Claude Code (n=5) | 3m 00s | $0.54 | 80/80 tests, 3 edge-case bug classes |
| Harness (1 worker) (n=4 of 5) | 1h 24m | $7.03 | 80/80 tests, no edge-case bugs |
| Harness (3 workers) (n=5) | 22m 45s | $3.93 | 80/80 tests, no edge-case bugs |
| Hx (n=1 of 5) | 27m 07s | $5.26 | 80/80 tests, 3 edge-case bug classes |
| Harness (all Opus, plain's effort) | — | — | skipped: no-information |

**Medium** (`medium`)

| Arm | Time spent | Cost | Quality |
|---|---|---|---|
| Plain Claude Code (n=5) | 6m 23s | $1.20 | 114/114 tests, no edge-case bugs |

Full results, ranges, per-run data and run settings: [bench/archive/RESULTS.md](bench/archive/RESULTS.md)

<!-- bench:end -->

<!-- when-to-use:start -->
## When to use Harness

**The crossover.** Quality (Harness matches or beats plain): not reached at a size with 5 runs a side. Time (Harness with 3 workers also matches or beats plain): not reached at a size with 5 runs a side. Indicative only (fewer than 5 runs a side): small. Still to run (not run: large; fewer than 5 runs: small) in #1035.

**The tier thresholds** (`scripts/tier.toml`, read by `harness tier decide`): direct up to 8 criteria, 500 changed lines, 10 files and 1 subsystem; fleet from 16 criteria, 3 subsystems or 2 independent workstreams with a pool of 2.

Tables, verdicts and sources: [bench/archive/RESULTS.md](bench/archive/RESULTS.md#when-to-use-harness)
<!-- when-to-use:end -->

**The replay bench** ([bench/README.md](bench/README.md#result-2026-12-01-to-2026-12-02)) did not move these thresholds: it has 3 runs an arm and a limit moves only at 5 a side. It does show that 36 changes, past the fleet floor of 16 criteria, were done by one plain session in 37 to 101 minutes for $12.66 to $22.66, so the 16-criteria floor is the first number a 5-run rerun should test.

## Documentation

- [Reference](docs/reference.md): every command, config key, pipeline mode, review gate, and host service
- [Supported agent CLIs](docs/reference.md#supported-agent-clis) and [their capabilities](docs/cli-capabilities.md)
- [Contributing](CONTRIBUTING.md)

## License

[MIT](LICENSE) © VocanicZ

## Star History
<a href="https://www.star-history.com/?repos=vocanicz%2Fharness&type=date&legend=top-left">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/chart?repos=vocanicz/harness&type=date&theme=dark&legend=top-left" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/chart?repos=vocanicz/harness&type=date&legend=top-left" />
   <img alt="Star History Chart" src="https://api.star-history.com/chart?repos=vocanicz/harness&type=date&legend=top-left" />
 </picture>
</a>
