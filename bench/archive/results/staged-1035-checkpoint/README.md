# Runs from branch `issue/1035-checkpoint-202611182302`

Six run batches from 2026-11-18 that were stranded on a checkpoint branch (since deleted) and folded in here. They sit in a folder of their own, like `../staged-1035/`, so `bench/figures.py` and `bench/crossover.py` (which read the latest run of each fixture directly under `results/`) keep the table of the full 2026-11-10 to 2026-11-15 runs.

| Batch | Arm | Result |
|---|---|---|
| `run-20261118-large-harness` | harness (1 worker), large `tallybook`, n=5 requested | 3 ok (52 to 71 min, $19.19 to $24.64, 979 to 981 of 981 tests), 1 wall-capped at 6 h ($21.78), 1 billing error (`Claude Code can't use your Claude subscription`) after 0 s |
| `run-20261118-large-harness-3` | harness-3, large | 1 run, billing error after 0 s |
| `run-20261118-medium-harness-3` | harness-3, medium | 1 run, billing error |
| `run-20261118-medium-harness-topup` | harness, medium top-up | 1 run, billing error |
| `run-20261118-small-harness-3` | harness-3, small | 1 run, billing error |
| `run-20261118-small-harness-topup` | harness, small top-up | 1 run, billing error |

A billing error is a payment problem on the account that ran the bench, not a Harness result; it is kept as an `error` run and counted in no median.
