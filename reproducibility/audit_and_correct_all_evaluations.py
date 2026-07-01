import csv
import json
import hashlib
import unicodedata
from pathlib import Path

ROOT = Path(".")
CANONICAL = Path("outputs/audit/benchmark_results_minimally_corrected.json")
OUT = Path("outputs/audit_all")
OUT.mkdir(parents=True, exist_ok=True)

SKIP_DIR_PARTS = {
    ".git",
    "__pycache__",
    "venv_geoh",
    "baseline",
    "audit_all",
}

def norm_name(x):
    x = str(x or "").strip()
    x = unicodedata.normalize("NFC", x)
    return x

def strip_accents(s):
    return "".join(
        c for c in unicodedata.normalize("NFD", str(s))
        if unicodedata.category(c) != "Mn"
    )

def is_no_location_label(text):
    low = strip_accents(str(text or "").lower())
    return "sem localizacoes" in low

def safe_int(x, default=0):
    try:
        if x is None:
            return default
        return int(x)
    except Exception:
        return default

def get_records(data):
    if isinstance(data, dict) and isinstance(data.get("results"), list):
        return data["results"]
    if isinstance(data, list):
        return data
    return None

def get_pdf_name(r):
    return norm_name(
        r.get("pdf_name")
        or r.get("paper_name")
        or r.get("file_name")
        or r.get("filename")
        or ""
    )

def get_tp(r):
    if "true_positive" in r:
        return safe_int(r.get("true_positive"))
    if "TP" in r:
        return safe_int(r.get("TP"))
    return None

def get_fp(r):
    if "false_positive" in r:
        return safe_int(r.get("false_positive"))
    if "FP" in r:
        return safe_int(r.get("FP"))
    return None

def get_fn(r):
    if "false_negative" in r:
        return safe_int(r.get("false_negative"))
    if "FN" in r:
        return safe_int(r.get("FN"))
    return None

def pred_count(r):
    for k in [
        "predicted_truth",
        "locations",
        "location_names",
        "predicted_locations",
        "predictions",
    ]:
        v = r.get(k)
        if isinstance(v, list):
            return len(v), k
    tp = get_tp(r)
    fp = get_fp(r)
    if tp is not None and fp is not None:
        return tp + fp, "TP_plus_FP"
    return 0, "missing"

def is_json_result_file(path):
    if path.suffix.lower() != ".json":
        return False
    parts = set(path.parts)
    if parts.intersection(SKIP_DIR_PARTS):
        return False
    return True

def metrics(tp, fp, fn):
    p = tp / (tp + fp) if (tp + fp) else 0.0
    r = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * p * r / (p + r) if (p + r) else 0.0
    return p, r, f1

# Canonical audited gold, per article
with open(CANONICAL, "r", encoding="utf-8") as f:
    canonical_data = json.load(f)

canonical_records = canonical_data["results"]

canonical_gold = {}
canonical_gt = {}
canonical_no_loc = {}

for r in canonical_records:
    name = get_pdf_name(r)
    gold = safe_int(r.get("true_positive")) + safe_int(r.get("false_negative"))
    canonical_gold[name] = gold
    canonical_gt[name] = r.get("ground_truth", "")
    canonical_no_loc[name] = (gold == 0) or is_no_location_label(r.get("ground_truth", ""))

canonical_total_gold = sum(canonical_gold.values())

if canonical_total_gold != 241:
    raise RuntimeError("Unexpected canonical total gold: %s" % canonical_total_gold)

all_metrics = []
all_article_rows = []
skipped = []

json_files = sorted([p for p in ROOT.rglob("*.json") if is_json_result_file(p)])

for path in json_files:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        skipped.append({
            "source_path": str(path),
            "reason": "json_read_error: %s" % e,
        })
        continue

    records = get_records(data)
    if not records:
        skipped.append({
            "source_path": str(path),
            "reason": "no_result_records",
        })
        continue

    # Check whether this looks like an evaluation file
    usable = []
    for r in records:
        if not isinstance(r, dict):
            continue
        name = get_pdf_name(r)
        tp = get_tp(r)
        fp = get_fp(r)
        fn = get_fn(r)
        if name and tp is not None and fp is not None and fn is not None:
            usable.append(r)

    if len(usable) < 20:
        skipped.append({
            "source_path": str(path),
            "reason": "too_few_evaluation_records",
        })
        continue

    total_tp = 0
    total_fp = 0
    total_fn = 0

    n_used = 0
    n_outside = 0
    n_changed = 0
    n_no_location_corrections = 0
    n_fp_recomputed = 0
    n_tp_capped = 0

    rel = str(path)
    file_hash = hashlib.md5(rel.encode("utf-8")).hexdigest()[:10]

    for r in usable:
        name = get_pdf_name(r)

        if name not in canonical_gold:
            n_outside += 1
            continue

        old_tp = get_tp(r)
        old_fp = get_fp(r)
        old_fn = get_fn(r)
        pc, pc_source = pred_count(r)

        gold = canonical_gold[name]

        # Minimal logical correction: no-location papers cannot have TP or FN.
        if canonical_no_loc[name]:
            new_tp = 0
        else:
            new_tp = old_tp

        # Keep TP logically bounded by the audited article-level gold.
        if new_tp > gold:
            new_tp = gold
            n_tp_capped += 1

        # FP is recomputed from the number of predictions whenever possible.
        new_fp = max(0, pc - new_tp)

        # FN is recomputed against the canonical audited gold.
        new_fn = max(0, gold - new_tp)

        if canonical_no_loc[name] and (old_tp != 0 or old_fn != 0 or old_fp != new_fp):
            n_no_location_corrections += 1

        if old_fp != new_fp:
            n_fp_recomputed += 1

        if (old_tp, old_fp, old_fn) != (new_tp, new_fp, new_fn):
            n_changed += 1

        total_tp += new_tp
        total_fp += new_fp
        total_fn += new_fn
        n_used += 1

        all_article_rows.append({
            "source_path": rel,
            "pdf_name": name,
            "canonical_gold": gold,
            "prediction_count": pc,
            "prediction_count_source": pc_source,
            "old_TP": old_tp,
            "old_FP": old_fp,
            "old_FN": old_fn,
            "corrected_TP": new_tp,
            "corrected_FP": new_fp,
            "corrected_FN": new_fn,
            "changed": int((old_tp, old_fp, old_fn) != (new_tp, new_fp, new_fn)),
            "canonical_no_location": int(canonical_no_loc[name]),
        })

    if n_used == 0:
        skipped.append({
            "source_path": str(path),
            "reason": "no_records_matching_canonical_99",
        })
        continue

    p, r, f1 = metrics(total_tp, total_fp, total_fn)

    all_metrics.append({
        "source_path": rel,
        "records_in_file": len(usable),
        "records_used_in_canonical_99": n_used,
        "records_outside_canonical_99": n_outside,
        "gold": total_tp + total_fn,
        "TP": total_tp,
        "FP": total_fp,
        "FN": total_fn,
        "precision": "%.6f" % p,
        "recall": "%.6f" % r,
        "F1": "%.6f" % f1,
        "changed_article_records": n_changed,
        "no_location_corrections": n_no_location_corrections,
        "fp_recomputed_records": n_fp_recomputed,
        "tp_capped_records": n_tp_capped,
    })

# Sort by source path for traceability
all_metrics = sorted(all_metrics, key=lambda x: x["source_path"])

metric_path = OUT / "corrected_experiment_metrics.csv"
article_path = OUT / "corrected_experiment_per_article.csv"
skipped_path = OUT / "skipped_json_files.csv"
summary_path = OUT / "audit_all_summary.json"

with open(metric_path, "w", newline="", encoding="utf-8") as f:
    fieldnames = [
        "source_path",
        "records_in_file",
        "records_used_in_canonical_99",
        "records_outside_canonical_99",
        "gold",
        "TP",
        "FP",
        "FN",
        "precision",
        "recall",
        "F1",
        "changed_article_records",
        "no_location_corrections",
        "fp_recomputed_records",
        "tp_capped_records",
    ]
    w = csv.DictWriter(f, fieldnames=fieldnames)
    w.writeheader()
    for row in all_metrics:
        w.writerow(row)

with open(article_path, "w", newline="", encoding="utf-8") as f:
    fieldnames = [
        "source_path",
        "pdf_name",
        "canonical_gold",
        "prediction_count",
        "prediction_count_source",
        "old_TP",
        "old_FP",
        "old_FN",
        "corrected_TP",
        "corrected_FP",
        "corrected_FN",
        "changed",
        "canonical_no_location",
    ]
    w = csv.DictWriter(f, fieldnames=fieldnames)
    w.writeheader()
    for row in all_article_rows:
        w.writerow(row)

with open(skipped_path, "w", newline="", encoding="utf-8") as f:
    fieldnames = ["source_path", "reason"]
    w = csv.DictWriter(f, fieldnames=fieldnames)
    w.writeheader()
    for row in skipped:
        w.writerow(row)

summary = {
    "canonical_source": str(CANONICAL),
    "canonical_total_gold": canonical_total_gold,
    "canonical_n_articles": len(canonical_gold),
    "n_json_files_scanned": len(json_files),
    "n_evaluation_files_corrected": len(all_metrics),
    "n_skipped_json_files": len(skipped),
    "outputs": {
        "metrics": str(metric_path),
        "per_article": str(article_path),
        "skipped": str(skipped_path),
    },
    "correction_rule": (
        "All metrics are recomputed against the audited 99-article gold set. "
        "Articles with zero audited gold have TP=0 and FN=0. FP is recomputed "
        "as prediction_count minus corrected TP whenever predictions are available. "
        "FN is recomputed as audited article-level gold minus corrected TP. "
        "Original files are not overwritten."
    ),
}

with open(summary_path, "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)

print(json.dumps(summary, ensure_ascii=False, indent=2))
print("")
print("Corrected metric file:")
print(metric_path)
print("")
print("Top corrected evaluations by F1:")
for row in sorted(all_metrics, key=lambda x: float(x["F1"]), reverse=True)[:20]:
    print(
        row["F1"],
        "P=" + row["precision"],
        "R=" + row["recall"],
        "TP=" + str(row["TP"]),
        "FP=" + str(row["FP"]),
        "FN=" + str(row["FN"]),
        row["source_path"],
    )
