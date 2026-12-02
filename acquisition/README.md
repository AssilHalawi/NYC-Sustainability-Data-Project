# Phase 1 source acquisition

## Purpose and retained snapshot

This folder documents the approved historical snapshot used by the project. It is evidence of source selection and scope, not an instruction to replace project data with current API responses.

| Dataset | Official source | Retained source snapshot |
| --- | --- | --- |
| DSNY monthly tonnage | https://data.cityofnewyork.us/d/ebb7-mvp5 | 25,355 rows, January 2022-October 2026 |
| Public recycling bins | https://data.cityofnewyork.us/d/sxx4-xhzg | 76 listings, one inventory snapshot |
| NYC 311 Service Requests | https://data.cityofnewyork.us/d/erm2-nwe9 | 1,051,360 scoped requests, January 2022-October 2026 |

`source_investigation.ipynb` is an executed offline review of saved official metadata and the approved scope. `scope.json` records the topic, period, and source choices. `outputs/` preserves retrieval metadata, category/descriptor inventories, district/geography information, counts, receipt, and query history. Counts describe the recorded snapshot, not today’s live API.

## Historical extraction

`extract_311.py` was used for the original historical acquisition. Its `--sample` mode is a bounded live query only; it does not reproduce the retained production snapshot. Do not rerun extraction for final submission unless a new acquisition is separately approved.

The Phase 6 refresh design supersedes the earlier statement that no incremental acquisition exists. It uses a seven-day `:updated_at` overlap for previously acquired months and complete `created_date, unique_key` pagination with an exact count control for newly eligible months. That later design is optional and does not change this Phase 1 snapshot. The latest complete-new-month correction has fixture evidence but no successful live end-to-end verification.

## Reproducibility and archive

Raw project files are in `data/raw/`; corresponding cleaned copies and manifests are in `data/clean/`. `archive/previous_work.zip` retains prior combined notebooks, original samples, and maintenance history. The cleaning notebooks now read their extracted historical baseline directly from `cleaning/migration_baseline.json`. The archive and its MongoDB archive-verification artifacts are retained locally for historical provenance but are excluded from the submission repository.

The notebooks can be reopened with the preserved local data and relative paths. They are not a promise that a current API call will return the same response, count, or schema. Exact retrieval parameters, timestamps, retries, and historical failures are retained as evidence in `outputs/` and the archive.
