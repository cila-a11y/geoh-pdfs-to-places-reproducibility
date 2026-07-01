import json
import unicodedata
from pathlib import Path

BASE = Path("work")
OUT = Path("outputs/audit")
OUT.mkdir(parents=True, exist_ok=True)

src = BASE / "benchmark_papers" / "benchmark_results_sanitised.json"
dst = OUT / "benchmark_results_minimally_corrected.json"

with open(src, "r", encoding="utf-8") as f:
    data = json.load(f)

def strip_accents(s):
    return "".join(
        c for c in unicodedata.normalize("NFD", str(s))
        if unicodedata.category(c) != "Mn"
    )

def is_no_location_label(text):
    low = strip_accents(str(text or "").lower())
    return "sem localizacoes" in low

corrections = []

for r in data["results"]:
    gt = r.get("ground_truth", "")
    if is_no_location_label(gt):
        old_tp = int(r.get("true_positive", 0))
        old_fp = int(r.get("false_positive", 0))
        old_fn = int(r.get("false_negative", 0))
        pred_count = len(r.get("predicted_truth", []))

        new_tp = 0
        new_fn = 0
        new_fp = pred_count

        if (old_tp, old_fp, old_fn) != (new_tp, new_fp, new_fn):
            corrections.append({
                "pdf_name": r["pdf_name"],
                "ground_truth": gt,
                "predicted_count": pred_count,
                "old_TP": old_tp,
                "old_FP": old_fp,
                "old_FN": old_fn,
                "new_TP": new_tp,
                "new_FP": new_fp,
                "new_FN": new_fn,
            })
            r["true_positive"] = new_tp
            r["false_positive"] = new_fp
            r["false_negative"] = new_fn

total_tp = sum(int(r.get("true_positive", 0)) for r in data["results"])
total_fp = sum(int(r.get("false_positive", 0)) for r in data["results"])
total_fn = sum(int(r.get("false_negative", 0)) for r in data["results"])
total_gold = total_tp + total_fn

precision = total_tp / (total_tp + total_fp) if (total_tp + total_fp) else 0.0
recall = total_tp / total_gold if total_gold else 0.0
f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0

data["summary"]["total_true_positives"] = total_tp
data["summary"]["total_false_positives"] = total_fp
data["summary"]["total_false_negatives"] = total_fn
data["summary"]["total_gold"] = total_gold
data["summary"]["precision"] = precision
data["summary"]["recall"] = recall
data["summary"]["F1"] = f1
data["summary"]["note"] = (
    "Minimally corrected version: records labelled 'sem localizações' "
    "were forced to TP=0 and FN=0; all predictions in those records "
    "were counted as FP."
)

with open(dst, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

with open(OUT / "minimal_benchmark_corrections.json", "w", encoding="utf-8") as f:
    json.dump(corrections, f, ensure_ascii=False, indent=2)

print("Corrections:", len(corrections))
for c in corrections:
    print(c)

print("")
print("Corrected totals:")
print("TP:", total_tp)
print("FP:", total_fp)
print("FN:", total_fn)
print("Gold:", total_gold)
print("Precision:", precision)
print("Recall:", recall)
print("F1:", f1)
