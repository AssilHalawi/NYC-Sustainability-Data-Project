# Phase 2 PostgreSQL

PostgreSQL stores the structured part of the project: district-month collection tonnage and the recycling-bin inventory. The tonnage source covers 1990 through October 2026; the reporting analysis uses January 2022 through October 2026 to match the 311 period. The inventory source contains 76 listings.

## Files

- `erd.png` shows the relational design.
- `schema.sql` creates the `boroughs`, `districts`, `monthly_tonnage`, and `recycling_sites` tables with keys and constraints.
- `load.sql` stages and validates cleaned CSV data before committing the load.
- `queries.sql` creates `vw_district_monthly_waste` and contains eight commented analytical queries.
- `query results/` contains the eight saved CSV query exports.

There is no `sql/outputs/` directory in this submission; the saved SQL outputs are in `sql/query results/`.

## Create, load, and query a local database

Run these commands from the project root after installing PostgreSQL and placing the cleaned datasets in `data/clean/`. Replace the role name if your local PostgreSQL installation requires one.

```powershell
createdb -U postgres nyc_waste_management
psql -U postgres -d nyc_waste_management -f sql/schema.sql
psql -U postgres -d nyc_waste_management -f sql/load.sql
```

If `createdb` is unavailable, connect to the default `postgres` database in pgAdmin or `psql` and create an empty database named `nyc_waste_management`, then run the final two commands. `load.sql` uses `psql` `\copy` commands with paths relative to the project root, so it must be launched from that directory.

Open `sql/queries.sql` in pgAdmin or another PostgreSQL client. Execute the reporting-view section first, then execute Q1 through Q8 one complete statement at a time. Q3, Q5, Q7, and Q8 depend on `vw_district_monthly_waste`; Q1, Q2, Q4, and Q6 query base tables.

## Design and limitations

`districts` supplies the shared 59 district keys. `monthly_tonnage` is keyed by district and month. `recycling_sites` preserves individual source listings because the source has no stable identifier for a physical site. The loader rejects invalid or duplicate staged input rather than silently omitting it.

The eight queries cover borough volumes, above-average refuse, recycling shares, listed infrastructure, year-over-year change, within-borough ranking, monthly trends, and a preliminary district screen. Tonnage is not per-capita waste generation, and the inventory is a source snapshot rather than a verified census of infrastructure.
