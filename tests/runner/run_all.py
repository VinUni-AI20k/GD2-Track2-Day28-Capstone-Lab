#!/usr/bin/env python3
"""Shared acceptance test runner for Day 28 Capstone."""

import importlib.util
import sys
import traceback
from pathlib import Path

CASES_DIR = Path(__file__).resolve().parent.parent / "cases"


def main() -> int:
    case_files = sorted(CASES_DIR.glob("case*.py"))
    if not case_files:
        print("No test cases found in tests/cases/")
        return 1

    passed = 0
    failed = 0
    for path in case_files:
        name = path.stem
        try:
            spec = importlib.util.spec_from_file_location(name, path)
            mod = importlib.util.module_from_spec(spec)
            assert spec and spec.loader
            spec.loader.exec_module(mod)
            mod.run()
            print(f"[PASS] {name}")
            passed += 1
        except Exception as exc:
            print(f"[FAIL] {name}: {exc}")
            traceback.print_exc()
            failed += 1

    print(f"\nSummary: {passed} passed, {failed} failed (total {passed + failed})")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
