import json
import csv
import re
import unicodedata
from pathlib import Path

BASE = Path("work")
OUT = Path("outputs/audit")
OUT.mkdir(parents=True, exist_ok=True)

ground_path = BASE / "benchmark_papers" / "ground_truth_99.json"
benchmark_path = BASE / "benchmark_papers" / "benchmark_results_sanitised.json"

with open(ground_path, "r", encoding="utf-8") as f:
    ground = json.load(f)

with open(benchmark_path, "r", encoding="utf-8") as f:
    benchmark = json.load(f)

bench_by_pdf = {r["pdf_name"]: r for r in benchmark["results"]}

def strip_accents(s):
    return "".join(
        c for c in unicodedata.normalize("NFD", str(s))
        if unicodedata.category(c) != "Mn"
    )

def norm(s):
    return strip_accents(str(s or "").lower())

def count_candidate_items(text):
    t = str(text or "")
    low = norm(t)

    if "sem localizacoes" in low:
        return 0

    # Remove coordinate blocks.
    t = re.sub(r"\([^)]*\d+[°º][^)]*\)", " ", t)
    t = re.sub(r"\d{1,3}[°º][^,;]*", " ", t)

    # Split on separators commonly used in the file.
    parts = re.split(r";|/|\n|,\s+(?=[A-ZÀ-ÖØ-Þ])", t)
    parts = [p.strip(" ,;:.()[]{}") for p in parts if p.strip(" ,;:.()[]{}")]
    return len(parts)

flags = []

for pdf, gt in sorted(ground.items()):
    r = bench_by_pdf.get(pdf, {})
    tp = int(r.get("true_positive", 0))
    fp = int(r.get("false_positive", 0))
    fn = int(r.get("false_negative", 0))
    tokens = int(r.get("approx_input_token_count", 0))
    pred_count = len(r.get("predicted_truth", []))
    gold_count_old = tp + fn
    candidate_count = count_candidate_items(gt)
    low = norm(gt)

    issues = []

    if "sem localizacoes" in low and gold_count_old > 0:
        issues.append("NO_LOCATION_BUT_GOLD_COUNT_POSITIVE")

    if "sem localizacoes" in low and tp > 0:
        issues.append("NO_LOCATION_BUT_TRUE_POSITIVES")

    if "estudo mundial" in low:
        issues.append("GLOBAL_STUDY_LABEL")

    if "diversos pontos" in low:
        issues.append("DIVERSOS_PONTOS_LABEL")

    if tokens == 0 and gold_count_old > 0:
        issues.append("ZERO_TOKENS_WITH_GOLD")

    if candidate_count != gold_count_old and "sem localizacoes" not in low:
        issues.append("PARSED_GOLD_COUNT_DIFFERS_FROM_TP_PLUS_FN")

    if issues:
        flags.append({
            "pdf_name": pdf,
            "ground_truth": gt,
            "old_gold_count_TP_plus_FN": gold_count_old,
            "parsed_candidate_count": candidate_count,
            "TP": tp,
            "FP": fp,
            "FN": fn,
            "predicted_count": pred_count,
            "tokens": tokens,
            "issues": "|".join(issues),
        })

with open(OUT / "gold_quality_flags.csv", "w", encoding="utf-8", newline="") as f:
    fieldnames = [
        "pdf_name", "ground_truth", "old_gold_count_TP_plus_FN",
        "parsed_candidate_count", "TP", "FP", "FN",
        "predicted_count", "tokens", "issues"
    ]
    writer = csv.DictWriter(f, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(flags)

summary = []
summary.append("Gold quality audit")
summary.append("=" * 40)
summary.append(f"Ground truth entries: {len(ground)}")
summary.append(f"Flagged entries: {len(flags)}")
summary.append("")
summary.append("Flagged records:")
for row in flags:
    summary.append(
        f"{row['pdf_name']}: {row['issues']} | "
        f"gold_old={row['old_gold_count_TP_plus_FN']} | "
        f"parsed={row['parsed_candidate_count']} | "
        f"TP={row['TP']} FP={row['FP']} FN={row['FN']} | "
        f"GT={row['ground_truth']}"
    )

(OUT / "gold_quality_summary.txt").write_text("\n".join(summary), encoding="utf-8")

print("\n".join(summary))
