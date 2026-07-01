# PDF-to-Places Reproducibility Package

This repository contains reproducibility material for the revised Geoheritage manuscript:

**From PDFs to Places: A Semi-Automated, Auditable Workflow to Map Study Localities for Geoheritage Inventories**

The repository provides scripts, audited annotations, final metrics, and LaTeX-ready tables used in the revised manuscript. It does not redistribute article PDFs.

## Repository contents

- `src/`: selected source code from the original PDF-to-places workflow.
- `reproducibility/`: scripts used for benchmark audit, non-LLM baseline, metric recomputation, and repeated-run stability checks.
- `data/`: benchmark manifest and annotation files.
- `results/final_metrics/`: final audited metric files.
- `results/tables/`: LaTeX tables used in the revised manuscript.
- `results/stability/`: repeated-run stability outputs on the stratified 20-PDF subset.
- `docs/`: supplementary documentation.

## What is not included

The 99 article PDFs are not redistributed because copyright and publisher licences vary. To reproduce PDF extraction, users should place legally obtained PDFs in a local folder using the file names listed in `data/benchmark_manifest_99.csv`.

API keys and `.env` files are not included. Use `.env.example` as a template.

## Final audited benchmark

The final audited benchmark contains:

- 99 PDFs
- 241 terrestrial study-locality records

Main audited LLM workflow:

- TP = 135
- FP = 216
- FN = 106
- Precision = 0.385
- Recall = 0.560
- F1 = 0.456

Simple non-LLM baseline:

- TP = 42
- FP = 470
- FN = 199
- Precision = 0.082
- Recall = 0.174
- F1 = 0.112

## Repeated-run stability check

A repeated-run stability check was conducted on a stratified subset of 20 PDFs from the audited benchmark. Three independent runs were performed with the same prompt configuration and deterministic post-processing.

Summary:

- Precision: mean = 0.364, SD = 0.032
- Recall: mean = 0.355, SD = 0.054
- F1: mean = 0.359, SD = 0.042
- Mean pairwise Jaccard similarity between prediction sets = 0.549
- Articles with identical prediction sets in all three runs = 6/20

These results show non-negligible run-to-run variability and support the interpretation of the workflow as an auditable triage tool rather than as a deterministic automatic extractor.

## Main reproducibility scripts

The main scripts are in `reproducibility/`:

- `create_minimally_corrected_benchmark.py`
- `baseline_nonllm_pypdf_dual.py`
- `audit_and_correct_all_evaluations.py`
- `select_stability_subset_20.py`
- `run_stability_llm_subset.py`
- `resume_stability_missing.py`
- `summarise_stability.py`

## Notes on historical results

Several historical `result*_alternative.json` files were not included as final manuscript results because their full experimental provenance could not be recovered. The revised manuscript reports only audited results with clear provenance.

## Citation

Please cite the associated Geoheritage manuscript when using this repository.
