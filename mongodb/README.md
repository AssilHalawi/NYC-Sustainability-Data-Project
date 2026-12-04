# Phase 3 MongoDB

MongoDB stores the cleaned January 2022 through October 2026 311 dataset in `nyc_waste_management.service_requests`. The saved scope contains 1,051,360 documents.

## Document design

Each request preserves its original string ID, source fields, local timestamp strings, conservative UTC conversion, optional geography, and nested request information. The embedded array is `problem.descriptors`: each item stores a descriptor `level` and `value`. The parent `problem` document also stores `complaint_type` when available.

Embedding fits this request-centered dataset because descriptors, dates, and related fields belong to one request and are normally retrieved with it. A separate descriptor collection would require joins without improving the project queries.

## Files

- `schema.js` defines the collection validator.
- `load.py` maps monthly cleaned JSONL files, validates documents, loads batches, and performs read-back checks.
- `queries.js` contains six independent, commented queries.
- `indexes.js` contains the Q1 index benchmark procedure.
- `query results/` contains the saved Q1-Q6 exports; `outputs/` contains saved import, query, and index results.

## Import instructions

Run the following from the project root against a local MongoDB instance. The commands create or replace the project collection according to `schema.js`, so use a local database intended for this project.

```powershell
python -B mongodb/load.py --check-only
mongosh 'mongodb://localhost:27017' --file mongodb/schema.js
python -B mongodb/load.py --load --uri 'mongodb://localhost:27017'
python -B mongodb/load.py --verify-only --uri 'mongodb://localhost:27017'
```

Run complete Q1-Q6 blocks from `queries.js` in Compass or `mongosh`. Together, they demonstrate comparison and logical filters, projection and sorting, `$match`/`$group`/`$sort` aggregation, `$unwind` on `problem.descriptors`, and a geographic query.

## Index benchmark

`indexes.js` measures Q1 before and after the compound index on `district_key`, `request_kind`, and `dates.created_local`. The recorded result returned the same 292 ordered rows, reduced documents examined from 1,051,360 to 1,270, and reduced median server time from 2,284 ms to 5 ms.

To reproduce the before/after comparison, use a fresh test database where this compound index is not already present. Run the baseline, warm-up and measured explains, create the index, then repeat the measurements as organized in `indexes.js`. Do not drop indexes from a database merely to recreate a baseline.

## Limitations

Twenty-five ambiguous timestamp values retain their local timestamp string with null UTC. Unassigned districts and missing coordinates are preserved. The saved query totals include 206,650 adverse requests created in 2025 where the relevant query definition includes unassigned requests.
