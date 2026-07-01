import csv
import json
import statistics
import unicodedata
import re
from pathlib import Path

OUT_DIR = Path("outputs/stability")
SUBSET = OUT_DIR / "stability_subset_20.csv"
PER_RUN = OUT_DIR / "stability_per_run_metrics.csv"
PRED_LONG = OUT_DIR / "stability_predictions_long.csv"

SUMMARY_JSON = OUT_DIR / "stability_summary.json"
SUMMARY_TXT = OUT_DIR / "stability_summary.txt"
TABLE_TEX = OUT_DIR / "table_stability_subset.tex"

def strip_accents(s):
    return "".join(
        c for c in unicodedata.normalize("NFD", str(s))
        if unicodedata.category(c) != "Mn"
    )

def norm(s):
    s = strip_accents(str(s).lower())
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def as_float(x):
    try:
        return float(x)
    except Exception:
        return 0.0

def mean_sd_min_max(vals):
    vals = [float(v) for v in vals]
    return {
        "mean": statistics.mean(vals) if vals else 0.0,
        "sd": statistics.stdev(vals) if len(vals) > 1 else 0.0,
        "min": min(vals) if vals else 0.0,
        "max": max(vals) if vals else 0.0,
    }

def jaccard(a, b):
    if not a and not b:
        return 1.0
    u = a | b
    if not u:
        return 1.0
    return len(a & b) / float(len(u))

subset = list(csv.DictReader(open(SUBSET, encoding="utf-8")))
run_rows = list(csv.DictReader(open(PER_RUN, encoding="utf-8")))

runs = sorted(set(int(r["run"]) for r in run_rows))
pdfs = [r["pdf_name"] for r in subset]

pred_sets = {}
for pdf in pdfs:
    pred_sets[pdf] = {}
    for run in runs:
        pred_sets[pdf][run] = set()

if PRED_LONG.exists():
    for r in csv.DictReader(open(PRED_LONG, encoding="utf-8")):
        pdf = r["pdf_name"]
        run = int(r["run"])
        name = r.get("normalised_name") or norm(r.get("predicted_name", ""))
        if pdf in pred_sets and run in pred_sets[pdf] and name:
            pred_sets[pdf][run].add(name)

pairwise = []
identical_all = 0

for pdf in pdfs:
    sets = [pred_sets[pdf][run] for run in runs]
    for i in range(len(sets)):
        for j in range(i + 1, len(sets)):
            pairwise.append(jaccard(sets[i], sets[j]))
    if len(set(frozenset(s) for s in sets)) == 1:
        identical_all += 1

summary = {
    "n_pdfs": len(pdfs),
    "runs": len(runs),
    "metrics": {
        "precision": mean_sd_min_max([as_float(r["precision"]) for r in run_rows]),
        "recall": mean_sd_min_max([as_float(r["recall"]) for r in run_rows]),
        "F1": mean_sd_min_max([as_float(r["F1"]) for r in run_rows]),
        "TP": mean_sd_min_max([as_float(r["TP"]) for r in run_rows]),
        "FP": mean_sd_min_max([as_float(r["FP"]) for r in run_rows]),
        "FN": mean_sd_min_max([as_float(r["FN"]) for r in run_rows]),
    },
    "prediction_set_stability": {
        "mean_pairwise_jaccard": statistics.mean(pairwise) if pairwise else 0.0,
        "sd_pairwise_jaccard": statistics.stdev(pairwise) if len(pairwise) > 1 else 0.0,
        "min_pairwise_jaccard": min(pairwise) if pairwise else 0.0,
        "max_pairwise_jaccard": max(pairwise) if pairwise else 0.0,
        "articles_identical_in_all_runs": identical_all,
        "articles_identical_in_all_runs_fraction": identical_all / float(len(pdfs)) if pdfs else 0.0,
    },
    "run_rows": run_rows,
}

with open(SUMMARY_JSON, "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)

with open(SUMMARY_TXT, "w", encoding="utf-8") as f:
    f.write("Stability check on stratified 20-PDF subset\n")
    f.write("Runs: {}\n".format(len(runs)))
    f.write("PDFs: {}\n\n".format(len(pdfs)))

    f.write("Run-level metrics\n")
    f.write("run\tTP\tFP\tFN\tprecision\trecall\tF1\n")
    for r in run_rows:
        f.write("{run}\t{TP}\t{FP}\t{FN}\t{precision}\t{recall}\t{F1}\n".format(**r))

    f.write("\nSummary\n")
    for m in ["precision", "recall", "F1"]:
        x = summary["metrics"][m]
        f.write("{}: mean={:.6f}, sd={:.6f}, min={:.6f}, max={:.6f}\n".format(
            m, x["mean"], x["sd"], x["min"], x["max"]
        ))

    s = summary["prediction_set_stability"]
    f.write("\nPrediction-set stability\n")
    f.write("mean pairwise Jaccard = {:.6f}\n".format(s["mean_pairwise_jaccard"]))
    f.write("sd pairwise Jaccard = {:.6f}\n".format(s["sd_pairwise_jaccard"]))
    f.write("articles identical in all runs = {} / {} ({:.3f})\n".format(
        s["articles_identical_in_all_runs"],
        len(pdfs),
        s["articles_identical_in_all_runs_fraction"]
    ))

with open(TABLE_TEX, "w", encoding="utf-8") as f:
    f.write("\\begin{table}[!htbp]\n")
    f.write("\\centering\n")
    f.write("\\caption{Repeated-run stability check on a stratified 20-PDF subset.}\n")
    f.write("\\label{tab:stability_subset}\n")
    f.write("\\begin{tabular}{lrrrr}\n")
    f.write("\\hline\n")
    f.write("Metric & Mean & SD & Min & Max \\\\\n")
    f.write("\\hline\n")
    for label in ["precision", "recall", "F1"]:
        x = summary["metrics"][label]
        f.write("{} & {:.3f} & {:.3f} & {:.3f} & {:.3f} \\\\\n".format(
            label.capitalize() if label != "F1" else "$F_1$",
            x["mean"], x["sd"], x["min"], x["max"]
        ))
    s = summary["prediction_set_stability"]
    f.write("Pairwise Jaccard & {:.3f} & {:.3f} & {:.3f} & {:.3f} \\\\\n".format(
        s["mean_pairwise_jaccard"],
        s["sd_pairwise_jaccard"],
        s["min_pairwise_jaccard"],
        s["max_pairwise_jaccard"]
    ))
    f.write("\\hline\n")
    f.write("\\end{tabular}\n")
    f.write("\\end{table}\n")

print(open(SUMMARY_TXT, encoding="utf-8").read())
print("Saved:", SUMMARY_JSON)
print("Saved:", SUMMARY_TXT)
print("Saved:", TABLE_TEX)
