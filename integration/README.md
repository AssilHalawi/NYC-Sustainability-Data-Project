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

### Power BI Desktop refresh hook

`powerbi/refresh_desktop.ps1` refreshes the report that is open in Power BI Desktop, so nobody needs to click Refresh. Desktop runs a local Analysis Services engine for the open report. The script finds that engine's port (`msmdsrv.port.txt`, for both the Microsoft Store and installer versions of Desktop) and selects the model that contains `RefreshInfo` and `FactRequests`. It asks for a full refresh through the Tabular Object Model, which is the same refresh as Home > Refresh. It then runs a DAX query to check two things: that `RefreshInfo[Run]` names the bundle just published, and that `SUM(FactRequests[total_requests])` equals that bundle's validated `request_total`.

- It never saves `NYC_Waste_Management.pbix`. Save in Desktop yourself if you want to keep a refreshed copy.
- It holds no credentials. Desktop uses its own stored data-source credentials.
- Exit codes: `0` means refreshed and verified; `2` means Desktop or this report is not open; `1` means any other failure. A failed refresh never changes the CSVs, because the bundle is already published and valid.
- Each step is written to `auto_integration/powerbi_refresh.log`. The watcher log records `hook_finished` with the exit code.
- Libraries: the Microsoft TOM and ADOMD.NET client DLLs (NuGet `Microsoft.AnalysisServices.retail.amd64` and `Microsoft.AnalysisServices.AdomdClient.retail.amd64` 19.84.1, Microsoft-signed) are kept in the git-ignored `.local_packages/tom/`. To restore them, download both packages from nuget.org and copy their `lib/net45/*.dll` files there. Nothing is installed system-wide.

### Starting the watcher

`integration/start_auto_integration.cmd` sets the non-secret settings, points `PGPASSFILE` to `%APPDATA%\postgresql\pgpass.conf` and starts the watcher with the Power BI hook. Each user types the PostgreSQL password into that pgpass file once; it never appears in the script.

**Current setting: manual start.** On December 10, 2026, the logon task was tested and then removed at the project owner's request, so the watcher no longer starts when the laptop starts. To run it, double-click `start_auto_integration.cmd`, or run it from the project folder, and leave its window open. To stop it, close the window.

To make it start at logon again (optional), run this once in a PowerShell window opened with **Run as administrator**:

```powershell
$a = New-ScheduledTaskAction -Execute "`"$PWD\integration\start_auto_integration.cmd`"" -WorkingDirectory "$PWD"
$t = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
Register-ScheduledTask -TaskName "NYC Waste Auto Integration" -Action $a -Trigger $t -Force
Start-ScheduledTask -TaskName "NYC Waste Auto Integration"
```

Run it from the project folder. Do not use `schtasks /Create /TR` for this path. The project path contains spaces, and Windows PowerShell 5.1 drops the inner quotes, so the task fails with `0x80070002` (file not found). To stop the watcher, close its console window, or run `schtasks /End /TN "NYC Waste Auto Integration"`. To remove the logon task, run `schtasks /Delete /TN "NYC Waste Auto Integration" /F`. For automatic dashboard updates, keep two things running: the watcher, and Power BI Desktop with `NYC_Waste_Management.pbix` open. When Desktop is closed, bundles are still published, and the report shows them at the next manual refresh.

### Actual run on the project computer (December 10, 2026)

- The first `--once` check against the actual databases returned `up_to_date` for bundle `20261201T213340Z-bc88650c`. A full comparison takes about 31 seconds.
- MongoDB runs standalone, so the watcher polls every 60 seconds. The change stream was not enabled, because converting the server to a replica set was not carried out.
- Live test: one October 2026 BRONX-01 adverse request was changed from `Closed` to `In Progress`.
  - Bundle `20261210T142726Z-52db0a45` changed only that district-month row: eligible closed requests went from 213 to 212, and requests excluded from duration from 3 to 4.
  - Power BI Desktop was refreshed and verified 77 seconds after the database write.
- Restoring the exact original value produced bundle `20261210T142857Z-ad11ee44`, verified in Desktop 73 seconds after the write. Its three CSVs are byte-identical to the December 1 bundle, and the restored document is identical to the original.
- Each Desktop model refresh took 3–7 seconds. Evidence: `outputs/auto_integration_live_test.json`.
- Expect up to about 60 seconds of polling delay plus about 15 seconds for comparison, integration and refresh. A change stream would remove most of the polling delay.

### Coexistence with the Phase 6 workflow

The watcher pauses while the Phase 6 backend, a database update or a Desktop refresh hold is active, so the two never publish at the same time. `refresh/database_state/state.json` still records the last bundle that the Phase 6 workflow published. Automatic bundles carry no Phase 6 candidate identity, so the workflow's next backend or `begin-refresh` treats them as an older version. It then reruns the same integration and publishes its own managed bundle, and does not fail.
