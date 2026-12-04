# Phase 6 API refresh extension

Phase 6 is an optional extension to the university project. It uses the NYC Open Data APIs to prepare updated data, apply the same cleaning rules, update PostgreSQL and MongoDB, publish a new integration bundle, and then allow a manual Power BI Desktop refresh.

## Workflow

- `pipeline.py` retrieves the three source datasets, creates versioned raw and cleaned candidates, runs validations, and records manifests and source controls.
- `database_updates.py` applies a validated candidate to PostgreSQL and MongoDB, checks the results, and records recovery information.
- `workflow.py` coordinates acquisition, database update, integration publication, and the manual Desktop refresh hold.

The workflow uses full daily snapshots for tonnage and bins. For 311, it revisits recently modified records and performs a weekly complete reconciliation. When a newly eligible month is added, the script uses full `created_date, unique_key` pagination and checks the API's monthly count before advancing the reporting period. Source removals require explicit review.

## December 1 result

On December 1, 2026, a supervised backend refresh completed and Power BI Desktop was refreshed manually. It published integration bundle `20261201T213340Z-bc88650c`. The backend process took more than two hours.

Power BI Desktop refresh remains manual. Unattended scheduling was discontinued, and this project does not use Power BI Service, a gateway, REST refresh, GUI automation, or Windows Task Scheduler. The new-month acquisition correction has passed fixture testing but has not yet completed a successful live end-to-end run.

## Operating the workflow locally

Use protected local credentials and a configuration that identifies the intended local PostgreSQL and MongoDB targets. Run the backend only when no other process is writing to either database:

```powershell
python -B refresh/workflow.py backend --end YYYY-MM-01
```

After the backend reports completion, start the Desktop refresh hold, refresh and save the PBIX manually, close Power BI Desktop, and then end the hold:

```powershell
python -B refresh/workflow.py begin-refresh
python -B refresh/workflow.py end-refresh --confirm-stopped
```

The hold prevents another backend update while Power BI Desktop is reading the databases and integration bundle. `latest_acquisition.json` describes an acquisition candidate; it does not by itself show that a database update or Power BI refresh has occurred.

## Limitations

Original Phase 1 source files remain unchanged. The workflow is designed to avoid duplicate updates through candidate identity checks, database read-back, and recovery state, but the December 1 demonstration does not establish reliability for recurring unattended operation. API availability, execution time, source corrections, and the unverified new-month path remain operational risks.
