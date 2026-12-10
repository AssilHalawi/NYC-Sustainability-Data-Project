# Phase 5 Power BI dashboard

The completed Power BI report is `NYC_Waste_Management.pbix`. Its final PDF export is `NYC_Waste_Management.pdf`. The report contains three pages: **Waste & Recycling**, **Sanitation & Services**, and **District Priorities**.

## Model and data sources

Power BI reads the PostgreSQL reporting view and imports MongoDB-derived request and inventory results from the integration bundle. `connections.m` documents the PostgreSQL reference/view queries and uses `integration/outputs/latest.json` to locate the current bundle rather than a hard-coded run.

The model contains `DimDistrict`, `DimDate`, `FactWaste`, `FactRequests`, `FactInventory`, and a disconnected `RefreshInfo` table. Relationships run from dimensions to facts. Inventory has no date relationship. `UNASSIGNED` is a model-only district member used in citywide request totals and excluded from district maps.

For a local refresh, configure PostgreSQL credentials in Power BI Desktop, keep privacy checks enabled, confirm that the integration bundle is complete, refresh, save, and close Desktop. Do not refresh while a backend data update is running.

`refresh_desktop.ps1` performs the refresh without clicking. It refreshes the open report through Desktop's local Analysis Services engine and checks that the report shows the current bundle. It does not save the PBIX. `integration/auto_integrate.py` runs it after each automatic publication; see `integration/README.md`.

## DAX, theme, and geography

`measures.dax` documents the measure definitions available from the report work: 12 original measures and seven Page 3 measures whose expressions were recorded from Desktop. It also identifies five proposed checklist measures as unconfirmed. Four displayed expressions were not recovered from the PBIX and are intentionally not reconstructed here: Total refuse collected, Total paper collected, Total MGP collected, and Adverse complaints display.

`theme.json` is the report theme. `geography/community_districts.geojson` is the 59-district Shape Map file derived from the official NYC community-district source.

## Analytical context and limits

For 2025, the reference results are 3.47 million core tons, a 16.9% weighted recycling share, 206,650 adverse complaints, a mean eligible closure time of 193.5 hours, and 14 districts in the priority screen. The screen combines below-benchmark recycling share with above-median adverse complaints; it is a prioritization aid, not a causal or per-capita finding.

The report shows 749 bins as reported inventory counts: 354 paper and 395 MGP listings. They are not a verified count of current physical infrastructure. The PDF records the delivered page layouts but cannot show all interactive states available in Power BI Desktop.
