#!/usr/bin/env python3
"""Build submission/REPORT.md from submission/parts/. Edit the parts, never REPORT.md.

    python3 scripts/build-report.py
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PARTS = ROOT / "submission" / "parts"
SECTIONS = range(1, 12)  # REPORT_TEMPLATE.md


def main() -> None:
    out = ["# Báo cáo nhóm · Day 28 Capstone", "<!-- Sinh từ submission/parts/ bằng scripts/build-report.py, không sửa tay. -->"]
    for number in SECTIONS:
        paths = sorted(PARTS.glob(f"{number:02d}-*.md"))
        if not paths:
            raise SystemExit(f"Missing section {number} in {PARTS.relative_to(ROOT)}")
        for index, path in enumerate(paths):
            heading, _, body = path.read_text(encoding="utf-8").strip().partition("\n")
            match = re.fullmatch(rf"## {number}\. (.+?)(?: \(phần (.+)\))?", heading.strip())
            if not match:
                raise SystemExit(f"{path.name}: first line must start with '## {number}. '")
            if index == 0:
                out.append(f"## {number}. {match[1]}")
            if len(paths) > 1:  # one file per member, each under its own subheading
                out.append(f"### Phần {match[2] or path.stem}")
            # Parts are one folder deeper than the report.
            out.append(body.strip().replace("](../../", "](../").replace("](../images/", "](images/"))
    report = ROOT / "submission" / "REPORT.md"
    report.write_text("\n\n".join(out) + "\n", encoding="utf-8")
    print(f"Saved {report.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
