import csv
import json
import random
from pathlib import Path

random.seed(20260630)

SRC = Path("outputs/audit/benchmark_results_minimally_corrected.json")
PDF_DIR = Path("work/benchmark_papers/papers")
OUT_DIR = Path("outputs/stability")
OUT_DIR.mkdir(parents=True, exist_ok=True)

OUT = OUT_DIR / "stability_subset_20.csv"

def gold_count(record):
    return int(record.get("true_positive", 0)) + int(record.get("false_negative", 0))

def stratum(g):
    if g == 0:
        return "zero_gold"
    if 1 <= g <= 2:
        return "low_1_2"
    if 3 <= g <= 5:
        return "medium_3_5"
    return "high_6plus"

targets = {
    "zero_gold": 4,
    "low_1_2": 6,
    "medium_3_5": 6,
    "high_6plus": 4,
}

with open(SRC, "r", encoding="utf-8") as f:
    data = json.load(f)

records = []
for r in data["results"]:
    pdf = r["pdf_name"]
    g = gold_count(r)
    p = PDF_DIR / pdf
    if p.exists():
        records.append({
            "pdf_name": pdf,
            "gold_count": g,
            "stratum": stratum(g),
            "ground_truth": r.get("ground_truth", "")
        })

by_stratum = {}
for r in records:
    by_stratum.setdefault(r["stratum"], []).append(r)

selected = []
selected_names = set()

for s, n in targets.items():
    pool = sorted(by_stratum.get(s, []), key=lambda x: x["pdf_name"])
    take = min(n, len(pool))
    chosen = random.sample(pool, take)
    for r in chosen:
        selected.append(r)
        selected_names.add(r["pdf_name"])

# Fill any missing slots from remaining records, preserving stratification as much as possible
if len(selected) < 20:
    remaining = [r for r in records if r["pdf_name"] not in selected_names]
    remaining = sorted(remaining, key=lambda x: x["pdf_name"])
    extra = random.sample(remaining, 20 - len(selected))
    selected.extend(extra)

selected = sorted(selected, key=lambda x: (x["stratum"], x["pdf_name"]))

with open(OUT, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=["pdf_name", "gold_count", "stratum", "ground_truth"])
    w.writeheader()
    for r in selected:
        w.writerow(r)

print("Saved:", OUT)
print("Selected PDFs:", len(selected))
print()
for s in sorted(set(r["stratum"] for r in selected)):
    ss = [r for r in selected if r["stratum"] == s]
    print(s, len(ss))
    for r in ss:
        print("  ", r["pdf_name"], "gold=", r["gold_count"])
