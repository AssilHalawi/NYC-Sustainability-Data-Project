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

## Automatic re-integration

`auto_integrate.py` removes the manual step between the databases and Power BI. It runs in the background on the computer that hosts PostgreSQL and MongoDB. Whenever the data that `integration.py` reads changes, it reruns the integration, so new CSVs are published without anyone running a command.

How it works:

1. **Detect.** With a MongoDB replica set, a change stream reports inserts, updates and deletes in `service_requests` immediately. The watcher waits until writes have been quiet for 10 seconds, so a bulk load becomes one rebuild. On a standalone MongoDB server, and always for PostgreSQL, it checks every 60 seconds.
2. **Compare.** It runs the same read-only SQL and MongoDB pipeline as `integration.py` and compares the result with the bundle that `outputs/latest.json` points to. If nothing changed, nothing is written.
3. **Publish.** If something changed, it calls `integration.run()`. The new bundle passes the same validation and is published with the same atomic `latest.json` swap that Power BI follows. If validation fails, the pointer is not moved and Power BI keeps the last valid bundle.
4. **Notify.** `--on-publish` can run a command after each new bundle, for example one that refreshes the open Power BI Desktop report.

Start it in PowerShell after setting the same variables as `integration.py`. Use `PGPASSFILE` (or `--ask-password`), so no password appears in a command:

```powershell
$env:PGHOST = '127.0.0.1'
$env:PGPORT = '5432'
$env:PGDATABASE = 'nyc_waste_management'
$env:PGUSER = 'YOUR_READ_ONLY_ROLE'
$env:PGPASSFILE = "$env:APPDATA\postgresql\pgpass.conf"
$env:MONGODB_URI = 'mongodb://127.0.0.1:27017'
python -B integration/auto_integrate.py
```

Useful options:

| Option | Meaning |
|---|---|
| `--once` | Run one check, publish if needed, then exit. |
| `--interval 60` | Seconds between polls. |
| `--settle 10` | Seconds without MongoDB writes before rebuilding. |
| `--coverage live` | Default. Monthly request counts are certified from the live database, so inserted and deleted requests are accepted. Each bundle records `coverage_source: live_database` in `run.json`. |
| `--coverage certified` | The original rule: monthly counts must equal the validated Phase 1 manifest. |
| `--on-publish "<command>"` | Run a command after each new bundle. The bundle folder is passed in `AUTO_INTEGRATION_RUN`. |
| `--keep 20` | Keep the newest 20 automatic bundles. Manual and refresh-workflow bundles, and the live bundle, are never removed. |

Safety rules:

- The watcher only reads from the databases.
- It waits while the Phase 6 refresh workflow, a database update or a Power BI Desktop refresh hold is active. It also waits while the Phase 6 state does not authorise publication.
- Only one watcher can run at a time, and only one integration runs at a time.
- A rejected state is not retried until the data changes again. Connection problems are retried.
- The log (`auto_integration/watcher.log`) and status (`auto_integration/status.json`) record events and error types only, never connection strings or passwords.

Tested on December 10, 2026, against local test copies of both databases. PostgreSQL was loaded with the real cleaned tonnage and bin data. MongoDB held 1,051,360 synthetic requests reproducing the published monthly aggregates. Results:

- A MongoDB update, insert and delete each produced a new bundle with the expected CSV change.
- A PostgreSQL tonnage update did the same.
- Unchanged data produced no new bundle.
- With a change stream, a MongoDB write reached a published bundle in about 7 seconds. Polling-only mode picked up a PostgreSQL change within one interval.
- Every published bundle passed the same pointer, receipt, hash and header checks that `powerbi/connections.m` applies.
- Blocking cases behaved as intended: a refresh hold, an unauthorised refresh state, a rejected run and a second watcher instance were each blocked, and the pointer never moved.

Power BI Desktop still reloads only when its model is refreshed. Use `--on-publish` to trigger that refresh on the same Windows computer.
