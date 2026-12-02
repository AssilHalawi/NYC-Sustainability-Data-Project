# Phase 2 PostgreSQL

## Status and snapshot

Phase 2 is complete. The original analytical snapshot uses cleaned tonnage for January 2022-October 2026 (25,355 source rows) and the 76-listing recycling-bin snapshot. Actual schema/loading, validation, view creation, and Q1-Q8 execution were user-confirmed; saved query exports were independently reconciled with verified results.

## Files

- `erd.png` - ER diagram for `boroughs`, `districts`, `monthly_tonnage`, and `recycling_sites`.
- `schema.sql` - 3NF-oriented tables, primary/foreign keys, `NOT NULL`, `UNIQUE`, and `CHECK` constraints.
- `load.sql` - staged, transactional load from `data/clean/` with validation and reconciliation.
- `queries.sql` - reporting view plus eight commented analytical queries.
- `outputs/` and `query results/` - retained execution and audit evidence.

## Reproduce on an approved local PostgreSQL 18 database

From the project root, create an empty database and run:

```powershell
psql -d nyc_waste_management -f sql/schema.sql
psql -d nyc_waste_management -f sql/load.sql
```

Then open `queries.sql` in pgAdmin or another PostgreSQL client. Execute the VIEW section first, then Q1-Q8 individually with auto-commit. Select an entire CTE statement when a query begins with `WITH`. Q3, Q5, Q7, and Q8 use `vw_district_monthly_waste`; Q1, Q2, Q4, and Q6 read base tables.

## Design and results

`districts` is the common 59-key reference table. `monthly_tonnage` is keyed by district/month; `recycling_sites` retains individual listed records because the source does not supply a stable physical-site identifier. The loader rejects invalid/duplicate staged inputs rather than silently skipping them.

The eight queries address borough volumes, above-average refuse, recycling shares, listed infrastructure, year-over-year change, within-borough rank, monthly trends, and preliminary screening. Each query contains its question, explanation, and dependency. Saved results are evidence for the original snapshot; rerun results may differ if data or configuration changes.

## Limits

Collection tonnage is not per-capita generation. The inventory is a snapshot; no listing means no listing in the source, not zero infrastructure. Do not connect to or alter an actual database without separate authorization.
