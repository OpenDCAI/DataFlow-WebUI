#!/usr/bin/env python3
"""Recompute the ZhiTu comparison table from the reports kept in results/.

Standard library only; no network access, no model weights, no per-sample files.

Checks
1. every per-benchmark accuracy in results/comparison.csv matches the accuracy
   recorded in results/{base,zhitu}.report.json
2. the three group means (real_world_6, analytical_9, all_15) reproduce as
   equally weighted averages of the 15 per-benchmark accuracies
3. the all_15 relative gain equals (zhitu - base) / base * 100
and prints the row-weighted mean output tokens and length-limited share.
"""
import csv
import json
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"

ORDER = ["OSWorld_G", "CV-Bench-2D", "CV-Bench-3D", "MMBench_DEV_EN_V11",
         "RealWorldQA", "CountBenchQA", "SFE", "MMMU_DEV_VAL", "ScienceQA_TEST",
         "MathVista_MINI", "MathVerse_MINI", "LogicVista", "VisuLogic",
         "ChartQA_TEST", "CharXiv_reasoning_val"]
GROUPS = {"real_world_6": ORDER[:6], "analytical_9": ORDER[6:], "all_15": ORDER}
TOL = 5e-3  # comparison.csv is rounded to two decimals


def load_reports():
    out = {}
    for label in ("base", "zhitu"):
        data = json.loads((RESULTS / f"{label}.report.json").read_text(encoding="utf-8"))
        out[label] = {
            "means": data["means"],
            "rows": data["rows"],
            "coverage": data["coverage"],
            "table": {row["benchmark"]: row for row in data["table"]},
        }
    return out


def load_csv():
    with (RESULTS / "comparison.csv").open(encoding="utf-8-sig") as handle:
        return {row["benchmark"]: row for row in csv.DictReader(handle)}


def main():
    reports = load_reports()
    csv_rows = load_csv()
    problems = []

    print("%-24s%9s%9s%9s" % ("benchmark", "base", "zhitu", "delta"))
    for name in ORDER:
        base = reports["base"]["table"][name]["accuracy"]
        zhitu = reports["zhitu"]["table"][name]["accuracy"]
        row = csv_rows.get(name)
        if row is None:
            problems.append(f"{name}: missing from comparison.csv")
            continue
        for label, value, key in (("base", base, "base_pct"), ("zhitu", zhitu, "zhitu_pct")):
            if abs(float(row[key]) - value) > TOL:
                problems.append(f"{name}: {key} {row[key]} != {value:.4f}")
        if abs(float(row["delta_pp"]) - (zhitu - base)) > TOL:
            problems.append(f"{name}: delta_pp")
        print("%-24s%9.2f%9.2f%+9.2f" % (name, base, zhitu, zhitu - base))

    print()
    for group, members in GROUPS.items():
        for label in ("base", "zhitu"):
            computed = sum(reports[label]["table"][m]["accuracy"] for m in members) / len(members)
            recorded = reports[label]["means"][group]
            ok = abs(computed - recorded) < 1e-9
            if not ok:
                problems.append(f"{label}/{group}: mean mismatch")
            if group == "all_15":
                print("%-12s %-6s mean=%.4f  %s" % (group, label, computed, "ok" if ok else "MISMATCH"))
            else:
                print("%-12s %-6s mean=%.4f  %s" % (group, label, computed, "ok" if ok else "MISMATCH"))

    base_all = reports["base"]["means"]["all_15"]
    zhitu_all = reports["zhitu"]["means"]["all_15"]
    gain = (zhitu_all - base_all) / base_all * 100
    recorded_gain = float(csv_rows["all_15"]["relative_gain_pct"])
    if abs(recorded_gain - gain) > TOL:
        problems.append("all_15: relative gain")
    print("\nall_15 gain: %+.2f pp, relative %+.2f%%  (csv %+.2f%%)"
          % (zhitu_all - base_all, gain, recorded_gain))

    print("\n%-8s%8s%15s%16s" % ("label", "rows", "mean tokens", "length-limited"))
    for label in ("base", "zhitu"):
        table = reports[label]["table"].values()
        rows = sum(r["rows"] for r in table)
        tokens = sum(r["mean_output_tokens"] * r["rows"] for r in table) / rows
        limited = sum(r["length_limited_percent"] * r["rows"] for r in table) / rows
        print("%-8s%8d%15.1f%15.2f%%" % (label, rows, tokens, limited))

    if problems:
        print("\nfailed: " + "; ".join(problems))
        return 1
    print("\nall checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
