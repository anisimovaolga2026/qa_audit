#!/usr/bin/env python3
"""Аналіз чутливості інтегрального індексу Q до вагових коефіцієнтів.

Використовує ті самі функції та значення M1-M4, що й прототип qa_audit.py
(сам qa_audit.py не змінюється). Ваги змінюються на +-20 % з наступним
нормуванням суми до 1: по одній (8 варіантів) і всі 16 комбінацій.

Розташування в пакеті: Evidence/experiment/sensitivity_weights.py (поруч із
corpus.csv); qa_audit.py береться з Software_prototype автоматично.
Запуск з цього каталогу:
    python sensitivity_weights.py
або з явними параметрами:
    python sensitivity_weights.py corpus.csv --as-of 2026-08-25
Лише стандартна бібліотека Python.
"""
import argparse
import csv
import datetime as dt
import itertools
from pathlib import Path

import sys

HERE = Path(__file__).resolve().parent
# qa_audit.py шукаємо поруч зі скриптом і в Software_prototype пакета.
for candidate in (HERE, HERE.parent.parent / "Software_prototype", HERE.parent / "Software_prototype"):
    if (candidate / "qa_audit.py").exists():
        sys.path.insert(0, str(candidate))
        break

import qa_audit as qa  # noqa: E402

KEYS = ("M1", "M2", "M3", "M4")


def normalize(weights):
    total = sum(weights)
    return [w / total for w in weights]


def q_values(metrics, weights):
    return [max(0.0, min(1.0, sum(w * m for w, m in zip(weights, row)))) for row in metrics]


def pair_order_kept(base, other):
    """Частка пар з різним базовим Q, для яких зберігається той самий порядок."""
    kept = total = 0
    for i in range(len(base)):
        for j in range(i + 1, len(base)):
            d0 = base[i] - base[j]
            if abs(d0) < 1e-12:
                continue
            total += 1
            kept += (other[i] - other[j]) * d0 > 0
    return kept, total


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("corpus", type=Path, nargs="?", default=HERE / "corpus.csv")
    ap.add_argument("--as-of", default="2026-08-25")
    args = ap.parse_args()
    as_of = dt.date.fromisoformat(args.as_of)

    cases = qa.load_cases(args.corpus)
    with args.corpus.open(encoding="utf-8-sig", newline="") as fh:
        groups = [row["control_group"] for row in csv.DictReader(fh)]
    assessed = qa.assess_cases(cases, as_of)
    metrics = [(a.m1_completeness, a.m2_uniqueness, a.m3_actuality, a.m4_unambiguity) for a in assessed]
    w0 = [qa.WEIGHTS[k] for k in KEYS]
    q0 = q_values(metrics, w0)
    levels0 = [qa.quality_level(q) for q in q0]
    order = ("high", "medium", "poor")

    def scenario(name, weights):
        q = q_values(metrics, weights)
        means = [sum(v for v, g in zip(q, groups) if g == grp) / groups.count(grp) for grp in order]
        kept, total = pair_order_kept(q0, q)
        return {
            "name": name,
            "pairs": kept / total,
            "total": total,
            "level_changes": sum(a != qa.quality_level(b) for a, b in zip(levels0, q)),
            "means": means,
            "group_order": means[0] > means[1] > means[2],
            "max_dq": max(abs(a - b) for a, b in zip(q0, q)),
        }

    print(f"Корпус: {len(cases)} тест-кейсів, дата оцінювання {as_of}; базовий середній Q = {sum(q0)/len(q0):.4f}")
    one = []
    for i, key in enumerate(KEYS):
        for factor, label in ((0.8, "-20%"), (1.2, "+20%")):
            w = w0[:]
            w[i] *= factor
            one.append(scenario(f"{key} {label}", normalize(w)))
    combos = []
    for combo in itertools.product((0.8, 1.2), repeat=4):
        w = normalize([a * b for a, b in zip(w0, combo)])
        combos.append(scenario("x".join(f"{c:.1f}" for c in combo), w))
    equal = scenario("рівні ваги 0.25", [0.25] * 4)

    print("\nПо одній вазі (±20 %):")
    for s in one:
        print(f"  {s['name']:8} пар збережено {s['pairs']*100:5.1f} % | змін рівня {s['level_changes']:2} | "
              f"середні Q груп {s['means'][0]:.4f}/{s['means'][1]:.4f}/{s['means'][2]:.4f} | max |dQ| {s['max_dq']:.4f}")
    print(f"\nУсі 16 комбінацій: пар збережено не менше {min(s['pairs'] for s in combos)*100:.1f} %, "
          f"порядок груп збережено в усіх: {all(s['group_order'] for s in combos)}, "
          f"мін. розрив між групами {min(min(s['means'][0]-s['means'][1], s['means'][1]-s['means'][2]) for s in combos):.4f}, "
          f"max |dQ| {max(s['max_dq'] for s in combos):.4f}, "
          f"змін рівня: до {max(s['level_changes'] for s in combos)} із {len(cases)}")
    print(f"Одна змінена вага: пар збережено {min(s['pairs'] for s in one)*100:.1f}-{max(s['pairs'] for s in one)*100:.1f} % "
          f"(із {one[0]['total']} пар), змін рівня не більше {max(s['level_changes'] for s in one)}")
    print(f"Рівні ваги: змін рівня {equal['level_changes']}, пар збережено {equal['pairs']*100:.1f} %")


if __name__ == "__main__":
    main()
