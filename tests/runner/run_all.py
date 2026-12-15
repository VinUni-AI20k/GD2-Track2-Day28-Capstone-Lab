#!/usr/bin/env python3
"""Acceptance test runner.

    python3 tests/runner/run_all.py            all 10 cases, saved to evidence/cp7-make-test-<time>.txt
    python3 tests/runner/run_all.py case04     only matching cases, nothing saved

Exits non-zero when a case fails or, in a full run, when a case has no file yet.
"""

import importlib.util
import re
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASES_DIR = ROOT / "tests" / "cases"
EXPECTED_CASES = range(1, 11)
# `python3 tests/runner/run_all.py` only puts tests/runner on sys.path.
sys.path.insert(0, str(ROOT))

from tests.runner import helpers  # noqa: E402

lines: list[str] = []


def say(text: str) -> None:
    text = helpers.redact(text)
    print(text, flush=True)
    lines.append(text)


def check(name: str, run) -> bool:
    started = time.monotonic()
    try:
        run()
    except Exception as exc:
        say(f"[FAIL] {name} ({time.monotonic() - started:.1f}s): {type(exc).__name__}: {exc}")
        print(helpers.redact(traceback.format_exc()), file=sys.stderr)
        return False
    say(f"[PASS] {name} ({time.monotonic() - started:.1f}s)")
    return True


def run_case(path: Path) -> None:
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.run()


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    filters = sys.argv[1:]
    paths = [
        p for p in sorted(CASES_DIR.glob("case*.py")) if not filters or any(f in p.stem for f in filters)
    ]
    if not paths:
        print("No matching test cases in tests/cases/")
        return 1

    started = datetime.now().astimezone()
    say(f"# make test - {started.isoformat(timespec='seconds')}")
    results = [check(p.stem, lambda p=p: run_case(p)) for p in paths]
    passed, total = sum(results), len(paths)

    if not filters:
        present = {int(m[1]) for p in paths if (m := re.match(r"case(\d+)", p.stem))}
        for number in EXPECTED_CASES:
            if number not in present:
                say(f"[MISSING] case{number:02d}")
        total = len(EXPECTED_CASES)

    # Required after every run by tests/ACCEPTANCE.md.
    traces = check("langfuse: every chat has an agent-chat trace", helpers.check_traces)
    logs = check("agent-api log has no secrets", helpers.check_agent_log)

    seconds = (datetime.now().astimezone() - started).total_seconds()
    say(f"Summary: {passed}/{total} cases passed in {seconds:.0f}s")
    if not filters:
        out = ROOT / "evidence" / f"cp7-make-test-{started:%Y%m%d-%H%M%S}.txt"
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"Saved {out.relative_to(ROOT)}")
    return 0 if passed == total and traces and logs else 1


if __name__ == "__main__":
    sys.exit(main())
