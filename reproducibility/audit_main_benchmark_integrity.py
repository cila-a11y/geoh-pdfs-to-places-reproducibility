import json
import csv
from pathlib import Path
from collections import Counter

BASE = Path("work")
OUT = Path("outputs/audit")
OUT.mkdir(parents=True, exist_ok=True)

benchmark_path = BASE / "benchmark_papers" / "benchmark_results_sanitised.json"
ground_path = BASE / "benchmark_papers" / "ground_truth_99.json"

with open(benchmark_path, "r", encoding="utf-8") as f:
    benchmark = json.load(f)

with open(ground_path, "r", encoding="utf-8") as f:
    ground = json.load(f)

results = benchmark["results"]
summary = benchmark.get("summary", {})

sum_tp = sum(int(r.get("true_positive", 0)) for r in results)
sum_fp = sum(int(r.get("false_positive", 0)) for r in results)
sum_fn = sum(int(r.get("false_negative", 0)) for r in results)

def no_location_label(text):
    t = str(text or "").lower()
    return (
        "sem localizações" in t
        or "sem localizacoes" in t
        or "no terrestrial" in t
        or "no localities" in t
        or "é sobre marte" in t
    )

flags = []

for r in results:
    pdf = r.get("pdf_name")
    gt = r.get("ground_truth", "")
    pred = r.get("predicted_truth", [])
    tp = int(r.get("true_positive", 0))
    fp = int(r.get("false_positive", 0))
    fn = int(r.get("false_negative", 0))
    tokens = int(r.get("approx_input_token_count", 0))

    if pdf not in ground:
        flags.append({
            "pdf_name": pdf,
            "issue": "pdf_not_in_ground_truth_99",
            "ground_truth": gt,
            "TP": tp,
            "FP": fp,
            "FN": fn,
            "predicted_count": len(pred),
            "tokens": tokens,
        })

    if no_location_label(gt) and (tp > 0 or fn > 0):
        flags.append({
            "pdf_name": pdf,
            "issue": "no_location_label_but_TP_or_FN_nonzero",
            "ground_truth": gt,
            "TP": tp,
            "FP": fp,
            "FN": fn,
            "predicted_count": len(pred),
            "tokens": tokens,
        })

    if tokens == 0 and (tp + fn) > 0:
        flags.append({
            "pdf_name": pdf,
            "issue": "zero_input_tokens_but_gold_count_positive",
            "ground_truth": gt,
            "TP": tp,
            "FP": fp,
            "FN": fn,
            "predicted_count": len(pred),
            "tokens": tokens,
        })

lines = []
lines.append("Main benchmark integrity audit")
lines.append("=" * 40)
lines.append("Number of result records: {}".format(len(results)))
lines.append("Number of ground_truth_99 entries: {}".format(len(ground)))
lines.append("")
lines.append("Reported totals in summary:")
lines.append("  TP={}, FP={}, FN={}".format(
    summary.get("total_true_positives"),
    summary.get("total_false_positives"),
    summary.get("total_false_negatives")
))
lines.append("Recomputed totals from rows:")
lines.append("  TP={}, FP={}, FN={}".format(sum_tp, sum_fp, sum_fn))
lines.append("")
lines.append("Gold count implied by TP+FN: {}".format(sum_tp + sum_fn))
lines.append("Number of flagged records: {}".format(len(flags)))
lines.append("")
lines.append("Flag counts:")

for issue, count in Counter(flag["issue"] for flag in flags).most_common():
    lines.append("  {}: {}".format(issue, count))

(OUT / "main_benchmark_integrity_summary.txt").write_text("\n".join(lines), encoding="utf-8")

with open(OUT / "main_benchmark_integrity_flags.csv", "w", encoding="utf-8", newline="") as f:
    fieldnames = ["pdf_name", "issue", "ground_truth", "TP", "FP", "FN", "predicted_count", "tokens"]
    writer = csv.DictWriter(f, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(flags)

print("\n".join(lines))
