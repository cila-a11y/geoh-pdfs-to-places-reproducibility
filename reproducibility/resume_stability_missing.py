import csv
import json
import math
import os
import re
import time
import unicodedata
from pathlib import Path
from difflib import SequenceMatcher
from PyPDF2 import PdfFileReader
import urllib.request
import urllib.error

SUBSET = Path("outputs/stability/stability_subset_20.csv")
PDF_DIR = Path("work/benchmark_papers/papers")
OUT_DIR = Path("outputs/stability")
RAW_DIR = OUT_DIR / "raw"
RAW_DIR.mkdir(parents=True, exist_ok=True)

PRED_LONG = OUT_DIR / "stability_predictions_long.csv"
PER_ARTICLE = OUT_DIR / "stability_per_article_metrics.csv"
PER_RUN = OUT_DIR / "stability_per_run_metrics.csv"

API_KEY = os.environ.get("GROQ_API_KEY", "")
API_URL = os.environ.get("GROQ_API_URL", "https://api.groq.com/openai/v1/chat/completions")
MODEL = os.environ.get("GEOH_STABILITY_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct")
RUNS = int(os.environ.get("STABILITY_RUNS", "3"))
TEMPERATURE = float(os.environ.get("STABILITY_TEMPERATURE", "0.0"))
MAX_OUTPUT_TOKENS = int(os.environ.get("STABILITY_MAX_OUTPUT_TOKENS", "2000"))
MAX_CONTEXT_CHARS = int(os.environ.get("STABILITY_MAX_CONTEXT_CHARS", "40000"))
PERCENTILE = float(os.environ.get("STABILITY_PERCENTILE", "0.70"))
SLEEP_SECONDS = float(os.environ.get("STABILITY_SLEEP_SECONDS", "1.0"))

if not API_KEY:
    raise RuntimeError("GROQ_API_KEY is not set. Load private/groq.env before running.")

SYSTEM_PROMPT = (
    "Your job is to extract the researched locations from an excerpt of a geological "
    "research paper. Return the research locations in JSON. Pay attention to the "
    "importance score: give a higher score to locations that are central to the paper "
    "and a lower score to locations that are mentioned only in passing."
)

USER_PROMPT_TEMPLATE = """Extract the terrestrial study localities from the article excerpt below.

Use this definition:
A study locality is a concrete place-tied toponym on Earth where the reported research was conducted.
Examples include field areas, rivers, mountains, caves, mines, islands, basins, outcrops, parks, settlements, or named sampling areas.

Exclude:
- author affiliations and institutional addresses;
- publisher locations;
- generic geological or geographic background terms;
- stratigraphic, lithodemic, taxonomic, institutional, laboratory, or collection names unless they are clearly used as study localities;
- non-Earth locations.

Return valid JSON only, using this schema:
{{
  "locations": [
    {{"name": "locality name, country if clear", "importance_score": 0}}
  ]
}}

Use integer importance_score values from 0 to 10:
0 = not a terrestrial study locality;
1-3 = incidental or background mention;
4-6 = related contextual place but not central;
7-8 = important locality or secondary field area;
9-10 = central study locality or main field/sampling area.

Article excerpt:
\"\"\"
{context}
\"\"\"
"""

KEYWORDS = [
    "study area", "study site", "field area", "sampling site", "sample location",
    "province of", "district of", "county of", "city of", "town of", "village of",
    "basin", "formation", "complex", "range",
    "outcrop at", "exposed at", "collected from", "located in", "situated in",
    "region of", "area of", "coordinates", "latitude", "longitude"
]

def strip_accents(s):
    return "".join(
        c for c in unicodedata.normalize("NFD", str(s))
        if unicodedata.category(c) != "Mn"
    )

def norm_text(s):
    s = strip_accents(str(s).lower())
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def norm_key(s):
    return norm_text(s)

def no_location_label(s):
    low = norm_text(s)
    return "sem localizacoes" in low

def tokens(s):
    return set(t for t in norm_text(s).split() if len(t) >= 3)

def match_score(a, b):
    na = norm_text(a)
    nb = norm_text(b)
    if not na or not nb:
        return 0.0

    seq = SequenceMatcher(None, na, nb).ratio()

    ta = tokens(a)
    tb = tokens(b)
    if ta and tb:
        overlap = len(ta & tb) / float(min(len(ta), len(tb)))
    else:
        overlap = 0.0

    contains = 0.0
    if len(na) >= 5 and len(nb) >= 5 and (na in nb or nb in na):
        contains = 0.75

    return max(seq, overlap, contains)

def parse_gold_candidates(text):
    if no_location_label(text):
        return []

    text = str(text or "").strip()
    if not text:
        return []

    candidates = [text]

    tmp = text
    for sep in [";", "/", " and "]:
        tmp = tmp.replace(sep, ";")

    for part in tmp.split(";"):
        part = part.strip(" ,.")
        if part:
            candidates.append(part)
            # Also add comma chunks to help lexical matching, but keep the full phrase too.
            for c in part.split(","):
                c = c.strip(" ,.")
                if len(c) >= 3:
                    candidates.append(c)

    seen = set()
    out = []
    for c in candidates:
        k = norm_key(c)
        if k and k not in seen:
            out.append(c)
            seen.add(k)
    return out

def extract_pdf_text(pdf_path):
    parts = []
    with open(str(pdf_path), "rb") as f:
        reader = PdfFileReader(f)
        try:
            if reader.isEncrypted:
                reader.decrypt("")
        except Exception:
            pass

        try:
            n = reader.getNumPages()
        except Exception:
            return ""

        for i in range(n):
            try:
                page = reader.getPage(i)
                txt = page.extractText()
            except Exception:
                txt = ""
            if txt:
                parts.append(txt)

    return "\n".join(parts)

def prepare_context(text):
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return ""

    abstract_like = text[:5000]
    lower = text.lower()
    intervals = []

    for kw in KEYWORDS:
        for m in re.finditer(re.escape(kw), lower):
            intervals.append((max(0, m.start() - 4000), min(len(text), m.end() + 4000)))

    if not intervals:
        return text[:MAX_CONTEXT_CHARS]

    intervals = sorted(intervals)
    merged = []
    for a, b in intervals:
        if not merged or a > merged[-1][1]:
            merged.append([a, b])
        else:
            merged[-1][1] = max(merged[-1][1], b)

    contexts = []
    for a, b in merged:
        contexts.append(text[a:b])

    combined = abstract_like + "\n\n" + "\n\n".join(contexts)
    combined = re.sub(r"\s+", " ", combined).strip()
    return combined[:MAX_CONTEXT_CHARS]

def request_llm(context):
    user_prompt = USER_PROMPT_TEMPLATE.format(context=context)

    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt}
        ],
        "temperature": TEMPERATURE,
        "max_tokens": MAX_OUTPUT_TOKENS,
        "response_format": {"type": "json_object"}
    }

    return post_payload(payload)

def post_payload(payload):
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Authorization": "Bearer " + API_KEY,
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "GEOH-PDFs-to-Places-stability/1.0"
    }

    last_error = None

    for attempt in range(5):
        req = urllib.request.Request(API_URL, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                data = json.loads(raw)
                return data["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            last_error = "HTTP {}: {}".format(e.code, err_body[:1000])

            # Some OpenAI-compatible backends may reject response_format.
            if e.code in (400, 422) and "response_format" in payload:
                payload2 = dict(payload)
                payload2.pop("response_format", None)
                body2 = json.dumps(payload2).encode("utf-8")
                req2 = urllib.request.Request(API_URL, data=body2, headers=headers, method="POST")
                with urllib.request.urlopen(req2, timeout=180) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                    data = json.loads(raw)
                    return data["choices"][0]["message"]["content"]

            if e.code in (429, 500, 502, 503, 504):
                time.sleep(5 * (attempt + 1))
                continue
            raise RuntimeError(last_error)
        except Exception as e:
            last_error = repr(e)
            time.sleep(5 * (attempt + 1))

    raise RuntimeError("LLM request failed after retries: {}".format(last_error))

def extract_json_from_text(text):
    text = str(text or "").strip()

    try:
        return json.loads(text)
    except Exception:
        pass

    # Try object
    a = text.find("{")
    b = text.rfind("}")
    if a >= 0 and b > a:
        try:
            return json.loads(text[a:b+1])
        except Exception:
            pass

    # Try array
    a = text.find("[")
    b = text.rfind("]")
    if a >= 0 and b > a:
        try:
            return json.loads(text[a:b+1])
        except Exception:
            pass

    return {"locations": []}

def as_score(x):
    try:
        return float(x)
    except Exception:
        return 10.0

def coerce_locations(parsed):
    out = []

    if isinstance(parsed, list):
        seq = parsed
    elif isinstance(parsed, dict):
        if isinstance(parsed.get("locations"), list):
            locs = parsed.get("locations")
            if locs and isinstance(locs[0], dict):
                seq = locs
            else:
                scores = parsed.get("importance_scores") or parsed.get("scores") or []
                for i, name in enumerate(locs):
                    score = scores[i] if i < len(scores) else 10
                    out.append({"name": str(name), "importance_score": as_score(score)})
                seq = []
        elif isinstance(parsed.get("localities"), list):
            seq = parsed.get("localities")
        elif isinstance(parsed.get("results"), list):
            seq = parsed.get("results")
        else:
            seq = []
    else:
        seq = []

    for item in seq:
        if isinstance(item, str):
            out.append({"name": item, "importance_score": 10.0})
        elif isinstance(item, dict):
            name = (
                item.get("name")
                or item.get("location")
                or item.get("locality")
                or item.get("toponym")
                or item.get("place")
                or ""
            )
            score = (
                item.get("importance_score")
                or item.get("importance")
                or item.get("score")
                or item.get("salience")
                or 10
            )
            if name:
                out.append({"name": str(name), "importance_score": as_score(score)})

    # Deduplicate by normalised name, keeping maximum score and first readable label.
    by_key = {}
    for x in out:
        name = x["name"].strip()
        if not name:
            continue
        k = norm_key(name)
        if not k:
            continue
        score = as_score(x.get("importance_score", 10))
        if k not in by_key:
            by_key[k] = {"name": name, "importance_score": score}
        else:
            by_key[k]["importance_score"] = max(by_key[k]["importance_score"], score)

    return list(by_key.values())

def percentile_threshold(scores, p):
    if not scores:
        return 0.0
    vals = sorted(scores)
    if len(vals) == 1:
        return vals[0]
    idx = (len(vals) - 1) * p
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return vals[lo]
    frac = idx - lo
    return vals[lo] + frac * (vals[hi] - vals[lo])

def filter_by_percentile(locations):
    if not locations:
        return []
    scores = [as_score(x.get("importance_score", 10)) for x in locations]
    thr = percentile_threshold(scores, PERCENTILE)
    kept = [x for x in locations if as_score(x.get("importance_score", 10)) >= thr]
    kept = sorted(kept, key=lambda x: (-as_score(x.get("importance_score", 10)), x["name"]))
    return kept

def evaluate_predictions(pred_names, gold_text, gold_count):
    gold_count = int(gold_count)

    if gold_count == 0 or no_location_label(gold_text):
        return 0, len(pred_names), 0

    gold_candidates = parse_gold_candidates(gold_text)
    used = set()
    tp = 0

    for pred in pred_names:
        best_i = None
        best_s = 0.0
        for i, g in enumerate(gold_candidates):
            if i in used:
                continue
            s = match_score(pred, g)
            if s > best_s:
                best_s = s
                best_i = i

        if best_i is not None and best_s >= 0.70 and tp < gold_count:
            used.add(best_i)
            tp += 1

    fp = max(0, len(pred_names) - tp)
    fn = max(0, gold_count - tp)
    return tp, fp, fn

def metric(tp, fp, fn):
    p = tp / float(tp + fp) if (tp + fp) else 0.0
    r = tp / float(tp + fn) if (tp + fn) else 0.0
    f1 = 2 * p * r / float(p + r) if (p + r) else 0.0
    return p, r, f1


# Resume-only main: process missing run/PDF pairs without deleting previous outputs.

import csv
import json
import time
from pathlib import Path

pred_fields = [
    "run", "pdf_name", "stratum", "gold_count",
    "prediction_rank", "predicted_name", "importance_score", "normalised_name"
]

article_fields = [
    "run", "pdf_name", "stratum", "gold_count",
    "n_predictions", "TP", "FP", "FN", "precision", "recall", "F1",
    "approx_input_chars"
]

run_fields = [
    "run", "n_pdfs", "gold", "TP", "FP", "FN", "precision", "recall", "F1"
]

with open(SUBSET, "r", encoding="utf-8") as f:
    subset = list(csv.DictReader(f))

# Ensure files exist with headers if needed.
if not PRED_LONG.exists():
    with open(PRED_LONG, "w", newline="", encoding="utf-8") as f:
        csv.DictWriter(f, fieldnames=pred_fields).writeheader()

if not PER_ARTICLE.exists():
    with open(PER_ARTICLE, "w", newline="", encoding="utf-8") as f:
        csv.DictWriter(f, fieldnames=article_fields).writeheader()

existing_rows = list(csv.DictReader(open(PER_ARTICLE, encoding="utf-8"))) if PER_ARTICLE.exists() else []
done = {(int(r["run"]), r["pdf_name"]) for r in existing_rows}

missing = []
for run in range(1, RUNS + 1):
    for row in subset:
        key = (run, row["pdf_name"])
        if key not in done:
            missing.append((run, row))

print("Missing run/PDF pairs:", len(missing))
for run, row in missing:
    print("  run", run, row["pdf_name"])

resume_records = []

for run, row in missing:
    pdf_name = row["pdf_name"]
    gold_count = int(row["gold_count"])
    gold_text = row.get("ground_truth", "")
    stratum = row.get("stratum", "")

    print("[resume][run {}] {}".format(run, pdf_name))

    pdf_path = PDF_DIR / pdf_name
    text = extract_pdf_text(pdf_path)
    context = prepare_context(text)

    if not context:
        raw_text = ""
        parsed = {"locations": []}
        locations = []
    else:
        raw_text = request_llm(context)
        parsed = extract_json_from_text(raw_text)
        locations = coerce_locations(parsed)
        locations = filter_by_percentile(locations)

    pred_names = [x["name"] for x in locations]
    tp, fp, fn = evaluate_predictions(pred_names, gold_text, gold_count)
    pr, re_, f1 = metric(tp, fp, fn)

    resume_records.append({
        "run": run,
        "pdf_name": pdf_name,
        "gold_count": gold_count,
        "stratum": stratum,
        "raw_response": raw_text,
        "parsed": parsed,
        "filtered_locations": locations,
        "TP": tp,
        "FP": fp,
        "FN": fn,
        "precision": pr,
        "recall": re_,
        "F1": f1,
        "approx_input_chars": len(context)
    })

    with open(PRED_LONG, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=pred_fields)
        for j, x in enumerate(locations, start=1):
            w.writerow({
                "run": run,
                "pdf_name": pdf_name,
                "stratum": stratum,
                "gold_count": gold_count,
                "prediction_rank": j,
                "predicted_name": x["name"],
                "importance_score": x.get("importance_score", ""),
                "normalised_name": norm_key(x["name"])
            })

    with open(PER_ARTICLE, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=article_fields)
        w.writerow({
            "run": run,
            "pdf_name": pdf_name,
            "stratum": stratum,
            "gold_count": gold_count,
            "n_predictions": len(pred_names),
            "TP": tp,
            "FP": fp,
            "FN": fn,
            "precision": "{:.6f}".format(pr),
            "recall": "{:.6f}".format(re_),
            "F1": "{:.6f}".format(f1),
            "approx_input_chars": len(context)
        })

    print("[resume][run {}] {} TP={} FP={} FN={} P={:.6f} R={:.6f} F1={:.6f}".format(
        run, pdf_name, tp, fp, fn, pr, re_, f1
    ))

    time.sleep(SLEEP_SECONDS)

# Save resume raw records.
RAW_DIR.mkdir(parents=True, exist_ok=True)
with open(RAW_DIR / "stability_resume_missing.json", "w", encoding="utf-8") as f:
    json.dump(resume_records, f, ensure_ascii=False, indent=2)

# Rebuild per-run metrics from the completed per-article file.
article_rows = list(csv.DictReader(open(PER_ARTICLE, encoding="utf-8")))

with open(PER_RUN, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=run_fields)
    w.writeheader()

    for run in range(1, RUNS + 1):
        rr = [r for r in article_rows if int(r["run"]) == run]
        tp = sum(int(r["TP"]) for r in rr)
        fp = sum(int(r["FP"]) for r in rr)
        fn = sum(int(r["FN"]) for r in rr)
        gold = sum(int(r["gold_count"]) for r in rr)
        pr, re_, f1 = metric(tp, fp, fn)

        w.writerow({
            "run": run,
            "n_pdfs": len(rr),
            "gold": gold,
            "TP": tp,
            "FP": fp,
            "FN": fn,
            "precision": "{:.6f}".format(pr),
            "recall": "{:.6f}".format(re_),
            "F1": "{:.6f}".format(f1)
        })

        print("[recomputed run {}] n={} TP={} FP={} FN={} P={:.6f} R={:.6f} F1={:.6f}".format(
            run, len(rr), tp, fp, fn, pr, re_, f1
        ))

print("Resume completed.")
