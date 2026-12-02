# Phase 5 Power BI dashboard

## Status and deliverables

Phase 5 is complete through user-confirmed Desktop construction, interaction audit, and manual refresh, with offline artifact checks. The final report file is `NYC_Waste_Management.pbix`. Two retained page-complete PDF exports are `NYC_Waste_Management_before_1st_refresh.pdf` and `NYC_Waste_Management_after_1st_refresh.pdf`; select and name one verified final export before submission.

Power BI reads the PostgreSQL reporting view directly and imports MongoDB-derived request/inventory results from the validated integration bundle. The completed pages are **Waste & Recycling**, **Sanitation & Services**, and **District Priorities**.

## Model and refresh

`connections.m` documents PostgreSQL reference/view queries and one Folder.Files lookup of `integration/outputs/latest.json`. It expects the current validated bundle, not a hard-coded run. The model has `DimDistrict`, `DimDate`, `FactWaste`, `FactRequests`, `FactInventory`, and disconnected `RefreshInfo`; relationships are single-direction dimension-to-fact. Inventory has no date relationship. `UNASSIGNED` is a model-only member for citywide requests and is excluded from district maps.

For a local refresh, configure local PostgreSQL credentials, keep privacy checks enabled, verify the validated bundle receipt/hashes, refresh, save, and close Desktop. The demonstrated December 1, 2026 manual refresh used bundle `20261201T213340Z-bc88650c`. Do not refresh while a backend update is running.

## DAX and geography evidence boundary

`measures.dax` preserves 12 original user-confirmed measure definitions and seven exact user-confirmed Page 3 definitions. It also labels five checklist proposals as unconfirmed; they must not be represented as verified implemented expressions. Four PBIX-bound expressions remain unrecovered and are explicitly unknown: **Total refuse collected**, **Total paper collected**, **Total MGP collected**, and **Adverse complaints display**. Do not guess or reconstruct them without Desktop confirmation.

`geography/community_districts.geojson` is the 59-key Shape Map derivative of the official NYC community-district source. `theme.json` is the prepared report theme. `outputs/phase5_closure_audit.json` records the offline closure evidence and its verification boundary.

## Verified baseline and limitations

For 2025, verified reference results are 3,473,165.6 core tons, 16.9015436523% weighted recycling share, 206,650 adverse complaints, 193.488160 mean eligible closure hours, and 14 priority-screen districts. The screening uses below-benchmark recycling share and above-median adverse complaints; it is not causal, per-capita, or a bin-installation recommendation. The 749 listed bins are a current available snapshot.

The PDF cannot demonstrate every interactive state. User confirmation supports Desktop interactions; static inspection supports page count, visual types, slicers, map assets, and baseline output. Report/slides/contributions remain separate submission deliverables.
