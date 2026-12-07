#!/usr/bin/env python3
"""Reproduce the controlled validation described in chapter 4 (section 4.1) of the thesis."""

from __future__ import annotations

import csv
import datetime as dt
import importlib.util
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROTOTYPE = HERE.parents[1] / "Software_prototype" / "qa_audit.py"
spec = importlib.util.spec_from_file_location("qa_audit", PROTOTYPE)
qa = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = qa
assert spec.loader is not None
spec.loader.exec_module(qa)

AS_OF = dt.date(2026, 8, 25)


def load_groups(path: Path) -> dict[str, str]:
    groups = {}
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            groups[row["id"]] = row["control_group"]
    return groups


def main() -> int:
    corpus = HERE / "corpus.csv"
    groups = load_groups(corpus)
    cases = qa.load_cases(corpus)
    assessments = qa.assess_cases(cases, AS_OF)

    qa.write_results(HERE / "results.csv", assessments)
    qa.write_summary(HERE / "summary.txt", assessments, AS_OF)
    qa.write_svg_chart(HERE / "quality_distribution.svg", assessments)

    by_group = defaultdict(list)
    for item in assessments:
        by_group[groups[item.id]].append(item)

    order = ["high", "medium", "poor"]
    with (HERE / "group_summary.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "control_group", "n", "mean_M1", "mean_M2", "mean_M3", "mean_M4",
            "mean_Q", "min_Q", "max_Q", "high_level", "acceptable_level", "needs_improvement"
        ])
        for group in order:
            items = by_group[group]
            levels = Counter(item.quality_level for item in items)
            writer.writerow([
                group,
                len(items),
                f"{statistics.mean(i.m1_completeness for i in items):.4f}",
                f"{statistics.mean(i.m2_uniqueness for i in items):.4f}",
                f"{statistics.mean(i.m3_actuality for i in items):.4f}",
                f"{statistics.mean(i.m4_unambiguity for i in items):.4f}",
                f"{statistics.mean(i.quality_score for i in items):.4f}",
                f"{min(i.quality_score for i in items):.4f}",
                f"{max(i.quality_score for i in items):.4f}",
                levels["високий"],
                levels["прийнятний"],
                levels["потребує доопрацювання"],
            ])

    print("Controlled validation completed.")
    for group in order:
        items = by_group[group]
        print(f"{group}: n={len(items)}, mean Q={statistics.mean(i.quality_score for i in items):.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
