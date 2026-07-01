import json
import re
import csv
import unicodedata
from pathlib import Path
from difflib import SequenceMatcher
from PyPDF2 import PdfFileReader

BASE = Path("work")
OUT = Path("outputs/baseline")
OUT.mkdir(parents=True, exist_ok=True)

PAPERS_DIR = BASE / "benchmark_papers" / "papers"
GROUND_PATH = BASE / "benchmark_papers" / "ground_truth_99.json"
BENCHMARK_ORIGINAL = BASE / "benchmark_papers" / "benchmark_results_sanitised.json"
BENCHMARK_CORRECTED = Path("outputs/audit/benchmark_results_minimally_corrected.json")

FEATURE_WORDS = [
    "Area", "Basin", "Bay", "Beach", "Canyon", "Cape", "Catchment", "Cave",
    "Channel", "City", "Coast", "County", "Craton", "Creek", "Delta",
    "Desert", "District", "Fault", "Field", "Formation", "Geopark",
    "Glacier", "Highlands", "Hill", "Island", "Islands", "Lake", "Massif",
    "Mine", "Mountain", "Mountains", "Ocean", "Ophiolite", "Park",
    "Peninsula", "Plateau", "Pluton", "Province", "Quarry", "Range",
    "Region", "Reserve", "River", "Sea", "Shield", "Site", "Terrane",
    "Valley", "Village", "Volcano", "Archipelago", "Complex"
]

NEGATIVE_WORDS = [
    "abstract", "introduction", "methods", "results", "discussion", "conclusion",
    "references", "acknowledgements", "acknowledgments", "author", "university",
    "department", "journal", "copyright", "publisher", "elsevier", "springer",
    "wiley", "figure", "table", "supplementary", "funding", "declaration",
    "license", "doi", "email", "editor", "reviewer"
]

def strip_accents(s):
    return "".join(
        ch for ch in unicodedata.normalize("NFD", str(s))
        if unicodedata.category(ch) != "Mn"
    )

def norm(s):
    s = unicodedata.normalize("NFC", str(s))
    s = strip_accents(s).lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\b(the|of|and|in|at|near|from|region|area|site|study|zone|system)\b", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def no_location_label(text):
    return "sem localizacoes" in strip_accents(str(text or "").lower())

def clean_candidate(s):
    s = unicodedata.normalize("NFC", str(s))
    s = re.sub(r"\s+", " ", s)
    return s.strip(" ,;:.()[]{}")

def is_bad_candidate(s):
    if not s or len(s) < 3:
        return True
    low = s.lower()
    if any(w in low for w in NEGATIVE_WORDS):
        return True
    if re.search(r"\b(et al|fig|table|supplement|doi|http|www|vol|pp)\b", low):
        return True
    if len(s.split()) > 10:
        return True
    if sum(ch.isdigit() for ch in s) > 6:
        return True
    return False

def extract_text_from_pdf(pdf_path):
    text_parts = []
    error = ""
    try:
        with open(str(pdf_path), "rb") as f:
            reader = PdfFileReader(f, strict=False)
            n = reader.getNumPages()
            for i in range(n):
                try:
                    page = reader.getPage(i)
                    text_parts.append(page.extractText() or "")
                except Exception as e:
                    error += " page_{}_error={};".format(i, e)
    except Exception as e:
        error = str(e)
    return "\n".join(text_parts), error

def remove_references_tail(text):
    low = text.lower()
    cut_positions = []
    for marker in ["\nreferences\n", "\nacknowledgements\n", "\nacknowledgments\n", "\ndeclarations\n"]:
        idx = low.find(marker)
        if idx > 0:
            cut_positions.append(idx)
    if cut_positions:
        return text[:min(cut_positions)]
    return text

def extract_candidates(text):
    text = remove_references_tail(text)
    candidates = []
    feature_re = "|".join(re.escape(w) for w in FEATURE_WORDS)

    pat1 = re.compile(
        r"\b(?:[A-Z][A-Za-zÀ-ÖØ-öø-ÿ'’\-\.\d]*\s+){{0,5}}[A-Z][A-Za-zÀ-ÖØ-öø-ÿ'’\-\.\d]*\s+(?:{})\b".format(feature_re)
    )
    candidates.extend(m.group(0) for m in pat1.finditer(text))

    pat2 = re.compile(
        r"\b(?:{})\s+of\s+(?:[A-Z][A-Za-zÀ-ÖØ-öø-ÿ'’\-\.\d]*\s*){{1,5}}".format(feature_re)
    )
    candidates.extend(m.group(0) for m in pat2.finditer(text))

    pat3 = re.compile(
        r"([A-Z][A-Za-zÀ-ÖØ-öø-ÿ'’\-\s]{2,60})\s*\(?\s*\d{1,3}[°º]\s*\d{0,2}"
    )
    candidates.extend(m.group(1) for m in pat3.finditer(text))

    out = []
    seen = set()
    for c in candidates:
        c = clean_candidate(c)
        k = norm(c)
        if is_bad_candidate(c) or not k:
            continue
        if k not in seen:
            seen.add(k)
            out.append(c)
    return out

def split_gold_items(s):
    t = unicodedata.normalize("NFC", str(s or ""))
    if no_location_label(t):
        return []
    t = re.sub(r"\([^)]*\d+[°º][^)]*\)", " ", t)
    t = re.sub(r"\d{1,3}[°º][^,;]*", " ", t)
    raw = re.split(r";|/|\n|,\s+(?=[A-ZÀ-ÖØ-Þ])", t)
    return [clean_candidate(x) for x in raw if clean_candidate(x)]

def sim(a, b):
    a = norm(a)
    b = norm(b)
    if not a or not b:
        return 0.0
    direct = SequenceMatcher(None, a, b).ratio()
    at = set(a.split())
    bt = set(b.split())
    overlap = len(at & bt) / float(max(len(at), len(bt))) if at and bt else 0.0
    containment = 1.0 if (a in b or b in a) and min(len(a), len(b)) >= 4 else 0.0
    return max(direct, overlap, containment)

def match_predictions(preds, gold_items, max_gold_count):
    matched = set()
    tp = 0
    fp = 0
    details = []

    for p in preds:
        best_i = None
        best_s = 0.0
        for i, g in enumerate(gold_items):
            if i in matched:
                continue
            score = sim(p, g)
            if score > best_s:
                best_s = score
                best_i = i

        if best_i is not None and best_s >= 0.82 and tp < max_gold_count:
            matched.add(best_i)
            tp += 1
            details.append({"prediction": p, "match": gold_items[best_i], "score": round(best_s, 3), "decision": "TP"})
        else:
            fp += 1
            details.append({"prediction": p, "match": None, "score": round(best_s, 3), "decision": "FP"})

    fn = max(max_gold_count - tp, 0)
    return tp, fp, fn, details

def load_gold_counts(path):
    with open(path, "r", encoding="utf-8") as f:
        benchmark = json.load(f)
    return {
        r["pdf_name"]: int(r.get("true_positive", 0)) + int(r.get("false_negative", 0))
        for r in benchmark["results"]
    }

def run_baseline(label, gold_counts, ground, extracted_cache, errors_cache):
    rows = []
    results = {}

    for idx, pdf_name in enumerate(sorted(gold_counts), start=1):
        print("[{}][{}/99] {}".format(label, str(idx).zfill(3), pdf_name))

        if pdf_name in extracted_cache:
            preds = extracted_cache[pdf_name]
            err = errors_cache.get(pdf_name, "")
        else:
            text, err = extract_text_from_pdf(PAPERS_DIR / pdf_name)
            preds = extract_candidates(text)
            extracted_cache[pdf_name] = preds
            errors_cache[pdf_name] = err

        gt_string = ground.get(pdf_name, "")
        gold_items = split_gold_items(gt_string)
        gold_count = gold_counts[pdf_name]

        tp, fp, fn, details = match_predictions(preds, gold_items, gold_count)

        rows.append({
            "pdf_name": pdf_name,
            "gold_count": gold_count,
            "predicted_count": len(preds),
            "TP": tp,
            "FP": fp,
            "FN": fn,
            "gold_string": gt_string,
            "gold_items_parsed": "|".join(gold_items),
            "predicted_truth": "|".join(preds),
        })

        results[pdf_name] = {
            "ground_truth": gt_string,
            "gold_count": gold_count,
            "gold_items_parsed": gold_items,
            "predicted_truth": preds,
            "TP": tp,
            "FP": fp,
            "FN": fn,
            "details": details,
            "extraction_error": err,
        }

    total_tp = sum(r["TP"] for r in rows)
    total_fp = sum(r["FP"] for r in rows)
    total_fn = sum(r["FN"] for r in rows)
    total_gold = sum(r["gold_count"] for r in rows)

    precision = total_tp / float(total_tp + total_fp) if (total_tp + total_fp) else 0.0
    recall = total_tp / float(total_gold) if total_gold else 0.0
    f1 = 2 * precision * recall / float(precision + recall) if (precision + recall) else 0.0

    summary = {
        "label": label,
        "method": "non_llm_pypdf_regex_geographic_phrase_baseline",
        "pdf_backend": "PyPDF2 1.26.0",
        "total_papers": len(rows),
        "total_gold": total_gold,
        "TP": total_tp,
        "FP": total_fp,
        "FN": total_fn,
        "precision": precision,
        "recall": recall,
        "F1": f1,
        "matching": "deterministic lexical matching with SequenceMatcher and token overlap",
        "notes": [
            "No LLM is used for candidate extraction.",
            "This is a deliberately simple baseline, not an optimised gazetteer or NER system.",
            "Results should be interpreted as a lower-bound non-LLM reference."
        ],
    }

    with open(OUT / ("baseline_nonllm_pypdf_{}_summary.json".format(label)), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    with open(OUT / ("baseline_nonllm_pypdf_{}_predictions.json".format(label)), "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "results": results}, f, ensure_ascii=False, indent=2)

    with open(OUT / ("baseline_nonllm_pypdf_{}_per_article.csv".format(label)), "w", encoding="utf-8", newline="") as f:
        fieldnames = ["pdf_name", "gold_count", "predicted_count", "TP", "FP", "FN", "gold_string", "gold_items_parsed", "predicted_truth"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary

def main():
    with open(GROUND_PATH, "r", encoding="utf-8") as f:
        ground = json.load(f)

    original_counts = load_gold_counts(BENCHMARK_ORIGINAL)

    summaries = []

    extracted_cache = {}
    errors_cache = {}

    summaries.append(run_baseline("original_gold", original_counts, ground, extracted_cache, errors_cache))

    if BENCHMARK_CORRECTED.exists():
        corrected_counts = load_gold_counts(BENCHMARK_CORRECTED)
        summaries.append(run_baseline("minimal_corrected_gold", corrected_counts, ground, extracted_cache, errors_cache))
    else:
        print("No corrected benchmark found; skipped minimal_corrected_gold")

    with open(OUT / "baseline_nonllm_pypdf_dual_summary.json", "w", encoding="utf-8") as f:
        json.dump(summaries, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
