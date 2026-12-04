# Phase 1 cleaning and validation

We profiled the raw data, created cleaned copies, and documented each cleaning decision. Raw source files remain unchanged in `data/raw/`; the resulting files are in `data/clean/`.

## Files

- `data_profiling.ipynb` profiles raw row counts, types, missingness, duplicates, ranges, categories, outliers, and coverage.
- `data_profile.md` and `profiling_summary.json` contain the profiling results.
- `data_preparation.ipynb` applies the reusable cleaners and validates the cleaned outputs.
- `cleaning_functions.py` contains the reusable preparation functions.
- `cleaning_log.csv` records each issue, action, affected rows, and justification.
- `cleaning_charts.png` shows the three before/after demonstrations.
- `migration_baseline.json` provides the saved baseline hashes and comparison values used by the preparation notebook.

## Inputs and outputs

`data_preparation.ipynb` reads the following project files directly:

- `data/raw/waste_tonnage.csv` and `data/raw/recycling_bins.csv`;
- monthly raw 311 JSONL files in `data/raw/service_requests/`;
- existing cleaned CSV and monthly JSONL files in `data/clean/`, which it compares before replacing; and
- `cleaning/migration_baseline.json` for raw-hash and baseline comparisons.

It writes validated cleaned copies to `data/clean/` and updates `data/clean/manifest.json`. The notebook is independent of `data_profiling.ipynb`: it does not require notebook variables from the profiling work. Re-running it requires the raw files, the existing cleaned files, `migration_baseline.json`, and the Python packages in `requirements.txt`.

## Cleaning decisions

No source record was silently dropped or imputed. Invalid, missing, or uncertain values are preserved or flagged so later users can assess their effect.

- Tonnage fields are parsed into usable district-month measures; invalid dates or measurements are flagged.
- Recycling-bin listings retain source labels and count limitations. A listing is not proof of one unique, current physical bin.
- For 311 data, IDs and ZIP codes remain strings; dates, numeric fields, and selected categories are standardized. Missing districts and coordinate pairs remain missing rather than being inferred.
- `district_key` standardizes the 59 regular borough-district identifiers used across sources. ZIP codes, precincts, council districts, special boards, and unmatched source labels are not used as replacements.

## Before and after evidence

`cleaning_charts.png` documents three distinct operations: closure-duration eligibility, district-key standardization, and parsing of comma-formatted numeric values. The district-key chart compares native source identifiers with the validated shared key; it does not claim to recover missing geography. `cleaning_log.csv` and `data_preparation.ipynb` give the detailed row counts and justifications.

The cleaned 311 dataset contains 58 monthly files. It retains 15,990 requests without an assigned district and 12,831 requests without a coordinate pair. These are source limitations, not values introduced by cleaning.
