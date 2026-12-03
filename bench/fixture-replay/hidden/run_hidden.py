#!/usr/bin/env python3
"""The replay fixture's hidden-test runner (bench/grade.py's protocol): `--list OUT` the ids, `--run OUT` their results.
All the work is in bench/replay.py; the hidden test files and expected ids sit beside this file."""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
import replay  # noqa: E402

if __name__ == "__main__":
    sys.exit(replay.cli(replay.runner_main, sys.argv[1:], root=os.path.dirname(HERE)))   # a failure is one `replay: ...` line, no traceback
