# Phase 4 integration and SQL versus MongoDB comparison

The integration combines PostgreSQL collection and inventory results with MongoDB 311 results by `district_key` and local request-creation month. `sql_mongodb_comparison.docx` is the required one-page comparison of the two database approaches.

## Files

- `integration.py` is the reusable read-only extraction, validation, transformation, join, and publication module.
- `integration.ipynb` explains the same process using the module functions.
- `outputs/latest.json` points to the current validated integration bundle.
- `outputs/runs/` holds immutable result bundles.
- `outputs/actual_integration_audit.json` summarizes the original integration run.

## Configure PostgreSQL and MongoDB

Create a local PostgreSQL role with permission to read the project tables and reporting view. Set the connection details privately in PowerShell; do not place passwords in source code, command history, or committed configuration.

```powershell
$env:PGHOST = '127.0.0.1'
$env:PGPORT = '5432'
$env:PGDATABASE = 'nyc_waste_management'
$env:PGUSER = 'YOUR_READ_ONLY_ROLE'
$env:MONGODB_URI = 'mongodb://127.0.0.1:27017'
python -B integration/integration.py --start 2022-01-01 --end 2026-11-01 --ask-password
```

`PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, and `MONGODB_URI` are required. `MONGODB_DATABASE` and `MONGODB_COLLECTION` are optional overrides; the defaults are `nyc_waste_management` and `service_requests`. `--ask-password` prompts for the PostgreSQL password without placing it on the command line. Run integration only after database loads finish and while no other process is writing to either database.

## Results

Each successful run creates `district_monthly.csv`, `inventory_snapshot.csv`, `unassigned_monthly.csv`, query and validation receipts, and hashes before updating `outputs/latest.json`.

The original project run, `20261128T160721Z-78a2d5dc`, contains 3,422 assigned district-month rows, 58 unassigned monthly rows, 59 inventory districts, 76 listed records, and all 1,051,360 requests. The refreshed run, `20261201T213340Z-bc88650c`, was produced after the December 1 refresh and is the bundle targeted by `outputs/latest.json`. These are separate result bundles.

## Interpretation and limitations

The 59 regular `district_key` values link the two stores. Requests without a district remain in `unassigned_monthly.csv` and must not be attributed to a borough. Tonnage is not imputed. Inventory counts are source listings, not verified physical installations. The comparison document explains why constrained district-month measures fit PostgreSQL and nested 311 requests fit MongoDB.
