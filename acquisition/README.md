# Phase 1 acquisition

We used three NYC Open Data sources for the municipal waste and recycling project:

| Dataset | Purpose | Coverage in the saved source snapshot |
| --- | --- | --- |
| DSNY monthly tonnage | District-month collection measures for PostgreSQL | 1990 through October 2026; the analysis uses January 2022 through October 2026 |
| Public recycling bins | Available recycling-inventory snapshot for PostgreSQL | 76 source listings |
| NYC 311 Service Requests | Waste-related service requests for MongoDB | January 2022 through October 2026; 1,051,360 scoped requests |

The analytical question is: **Which NYC districts should be prioritized for waste management and recycling improvements based on collected waste, recycling performance, sanitation complaints, and public recycling infrastructure?**

## Contents

- `scope.json` records the selected datasets, scope, and filtering choices.
- `source_investigation.ipynb` reviews saved source metadata and the selected scope.
- `extract_311.py` is the historical 311 acquisition script.
- `outputs/` contains saved metadata, category and descriptor inventories, district information, monthly counts, and request history for the recorded snapshot.

## Data location and reproducibility

Untouched source files are stored in `data/raw/`; cleaned copies and their manifest are in `data/clean/`. The 311 files are monthly JSONL files under `data/raw/service_requests/` and `data/clean/service_requests/`. Large raw and cleaned 311 files are distributed separately through the repository release described in the root README.

The saved source snapshot, rather than a new live API request, is the basis for the submitted analysis. Public portal contents can change over time, so a new extraction may return different counts or fields. The cleaning notebooks use the saved files and do not call the APIs.

## Scope notes

The full tonnage source begins in 1990, but the shared reporting period begins in January 2022 because this is the period covered by the selected 311 data. Recycling-bin listings are an inventory snapshot, not a historical monthly series. A bin listing represents available source inventory; it does not establish the number or condition of physical installations.
