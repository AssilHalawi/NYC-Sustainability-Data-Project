# Phase 4 integration and SQL versus MongoDB comparison

## Status

Phase 4 is complete. The integration combines PostgreSQL collection/inventory results with MongoDB request results by `district_key` and local creation month. The required one-page comparison is `sql_mongodb_comparison.docx`. Power BI consumes the PostgreSQL reporting view and the validated request/inventory bundle.

## Files and environment

- `integration.py` - reusable read-only extraction, validation, transformation, join, and publication module with CLI.
- `integration.ipynb` - explanatory notebook using the same functions.
- `outputs/latest.json` - pointer to the current validated bundle.
- `outputs/runs/` - immutable published runs.
- `outputs/actual_integration_audit.json` - audit of the original actual run.

Set these variables privately before a local run:

```powershell
$env:PGHOST = '127.0.0.1'
$env:PGPORT = '5432'
$env:PGDATABASE = 'nyc_waste_management'
$env:PGUSER = 'YOUR_READ_ONLY_ROLE'
$env:MONGODB_URI = 'mongodb://127.0.0.1:27017'
python -B integration/integration.py --start 2022-01-01 --end 2026-11-01 --ask-password
```

`PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, and `MONGODB_URI` are required. `MONGODB_DATABASE` and `MONGODB_COLLECTION` optionally override `nyc_waste_management` and `service_requests`. The password prompt is private; never place credentials in source, arguments, logs, or versioned files.

## Runs and expected outputs

The original completed Phase 4 actual run is `20261128T160721Z-78a2d5dc`; its audit verifies 3,422 assigned district-month rows, 58 unassigned monthly rows, 59 inventory districts, 76 listed records, and all 1,051,360 requests. The refreshed successful Phase 6 run is `20261201T213340Z-bc88650c`, which is the target of the current `latest.json` and supports the manually refreshed dashboard. These are separate immutable bundles; do not describe the original run as the refreshed run.

Every successful run writes `district_monthly.csv`, `inventory_snapshot.csv`, `unassigned_monthly.csv`, query/validation receipts, and hashes before `latest.json` moves. Run only after upstream loads finish and while no other writer can change either source database.

## Interpretation and limits

`district_key` covers 59 regular districts. Requests without a district are retained separately and must not be attributed to a borough. Tonnage is not imputed; inventory rows are listings, not verified installations. See the comparison document for project-specific reasons SQL fits constrained relational measures while MongoDB fits nested 311 requests.

`outputs/isolated_tests/` is retained development validation, not a final-submission dependency. It demonstrates isolated behavior but should not be used as evidence of an actual run when the actual audit/bundles are available.
