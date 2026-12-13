"""Run an evaluation suite and write evals/results/<run_id>.json and .md.

    python -m evals.run --suite deterministic      # no API key needed; needs Postgres
    python -m evals.run --suite live               # needs the provider key (GEMINI_API_KEY by default; free tier)
    python -m evals.run --suite live --case LIVE-03 --case LIVE-09

Exit code is 0 only if no case failed. Skipped and not-executed cases do not fail the run, but they are
reported as what they are, never as passes.
"""
from __future__ import annotations

import argparse
import sys

from evals.common import utc_now, write_results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m evals.run")
    ap.add_argument("--suite", choices=["deterministic", "live", "all"], default="deterministic")
    ap.add_argument("--case", action="append", help="live suite only: run just these case ids")
    args = ap.parse_args(argv)

    failed = False
    suites = ["deterministic", "live"] if args.suite == "all" else [args.suite]
    for suite in suites:
        started = utc_now()
        if suite == "deterministic":
            from evals import deterministic
            cases, metrics = deterministic.run()
            model = "none (model decisions are scripted)"
        else:
            from evals import live
            cases, metrics, model = live.run(args.case)
        path = write_results(suite, model, started, cases, metrics)
        counts = {s: sum(c.status == s for c in cases) for s in ("passed", "failed", "skipped", "not_executed")}
        print(f"{suite}: {len(cases)} cases  " + "  ".join(f"{k}={v}" for k, v in counts.items()))
        for c in cases:
            if c.status != "passed":
                print(f"  {c.id} {c.status}: {c.reason}")
        print(f"  results: {path.relative_to(path.parents[2])}")
        failed |= counts["failed"] > 0
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
