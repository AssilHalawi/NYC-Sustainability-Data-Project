# Phase 3 MongoDB

## Status and original analytical snapshot

Phase 3 is complete. The original analytical snapshot is the cleaned January 2022-October 2026 311 dataset: 1,051,360 documents in `nyc_waste_management.service_requests`. Actual schema/loading, six query exports, and the approved index benchmark were completed and then checked offline against retained evidence.

## Files and document design

- `schema.js` defines the collection validator.
- `load.py` maps cleaned JSONL, validates documents, loads in batches, and performs read-back checks.
- `queries.js` contains six commented, independent analytical queries.
- `indexes.js` contains the exact Q1 before/after `explain("executionStats")` benchmark.
- `outputs/` contains import, query, index, and final-audit evidence. The local-only historical archive verifier (`outputs/compass_fix_verify.py`) and its `outputs/archive_verification.json` receipt are excluded from submission; they are not loading, query, or indexing evidence.

Requests retain original string IDs, source fields, nested `problem`/descriptor content, local timestamp strings, conservative UTC conversion, and optional geography. Embedding fits the request-centered data because descriptors and dates belong to one request; a separate reference collection would add joins without improving this analysis.

## Reproduce on an approved local MongoDB instance

```powershell
python -B mongodb/load.py --check-only
mongosh 'mongodb://localhost:27017' --file mongodb/schema.js
python -B mongodb/load.py --load --uri 'mongodb://localhost:27017'
python -B mongodb/load.py --verify-only --uri 'mongodb://localhost:27017'
```

Run Q1-Q6 in Compass or `mongosh` using complete blocks from `queries.js`. The queries cover comparison/logical filters, projections, sort, match/group/sort aggregation, descriptor-array `$unwind`, and a geo query. Use the preserved scripts and save any new output outside retained original evidence.

For the index exercise, follow the five sections of `indexes.js` in one quiet session: baseline, warm-up/five measured explains, create the approved compound index, repeated measurements, then equality/summary checks. Do not drop any existing index to recreate a baseline.

## Verified results

The actual audit matched six ordered exports with row counts 292, 240, 60, 6,944, 3,689, and 1. Q2-Q5 reconcile 206,650 2025 adverse requests, including unassigned requests where appropriate. The approved compound index reduced documents examined from 1,051,360 to 1,270 and actual median server time from 2,284 ms to 5 ms while retaining 292 identical ordered Q1 results.

## Limits

Twenty-five ambiguous timestamp values retain local strings with null UTC. Unassigned districts and missing coordinates are preserved. Do not treat saved actual exports as a reason to rerun schema, load, queries, or indexing on an actual server without approval.
