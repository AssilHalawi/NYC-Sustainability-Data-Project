# Phase 1 cleaning and validation

## Workflow

1. Run `data_profiling.ipynb` against `data/raw/`. It profiles counts, types, missingness, duplicates, ranges, categories, outliers, and coverage without changing data.
2. Read `data_profile.md` and `profiling_summary.json` for the executed results.
3. Run `data_preparation.ipynb`. It calls the reusable cleaners in `cleaning_functions.py`, validates cleaned copies, and records operations in `cleaning_log.csv`.
4. Check `data/clean/manifest.json`, `before_after_charts.png`, and the notebook’s before/after section.

The notebooks are independent: the preparation notebook does not rely on variables produced by the profiling notebook. They use relative paths from either the project root or this folder. Re-running them requires the retained raw files, supported Python packages, and enough disk space; it does not re-download APIs or load databases.

## Outputs and documented decisions

The cleaned tonnage and bin CSVs are in `data/clean/`; 311 is retained as 58 monthly JSONL files. No source records were silently dropped or imputed. The cleaning log records an observed issue, action, affected rows, and justification.

- Tonnage: district/month measures are parsed; invalid month/measurement conditions are flagged rather than discarded.
- Bins: district interpretation, repeated labels, and invalid counts are retained as explicit fields. A listing is not proof of a unique physical installation.
- 311: IDs and ZIPs remain strings; reviewed dates/numbers/categories are standardized; chronology, ZIP, and source-quality limitations are flagged. The 15,990 unassigned districts and 12,831 missing coordinate pairs remain missing rather than being inferred.
- District key: only the 59 regular borough-district keys (for example, `BRONX-02`) are used for cross-source comparison. ZIPs, precincts, council districts, special boards, and literal source labels are not substitutes. A matching key does not prove spatial agreement or stable historical boundaries.

## Before/after evidence and district standardization

`before_after_charts.png` contains three separate operations: closure-duration eligibility, precinct sentinel-to-null conversion, and usable comma-formatted numeric parsing. Its middle panel is a **district-key encoding comparison**, not a recovery of missing geography. It compares literal native identifiers before mapping with validated shared `district_key` values after mapping. The chart’s record counts are records belonging to shared districts, not cross-dataset joins.

`cleaning_log.csv` and the district-standardization tables in `data_preparation.ipynb` are the authority for row counts and justifications. Review them before changing any rule. Both current notebooks read `cleaning/migration_baseline.json` directly for historical raw-hash comparison; its bytes match the retained `migration_baseline.json` archive entry. The archive and its separate MongoDB archive-verification artifacts are retained locally for historical provenance but are excluded from submission. Neither is a cleaning-notebook runtime dependency.

## Evidence and limits

The preparation notebook shows three actual before/after results. Duplicate and outlier investigations are documented even where values were retained. Raw hashes, cleaned hashes, classification checks, and district-key equivalence checks are recorded in the manifests and executed outputs. JSON dates are serialized as ISO strings; database loaders restore appropriate database types.

AI assistance is disclosed in the root README. Students must understand and defend every cleaning decision.
