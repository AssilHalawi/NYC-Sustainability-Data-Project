# NYC Sustainability Data Project

## Municipal waste, recycling, and sanitation services in New York City

This university data science project examines how New York City can use waste collection, recycling infrastructure, and 311 service-request data to identify districts for closer waste-management and recycling-service review.

**Guiding question:** *Which NYC districts should be prioritized for waste management and recycling improvements based on collected waste, recycling performance, sanitation complaints and public recycling infrastructure?*

The project follows the course pipeline: acquisition and cleaning, PostgreSQL, MongoDB, integrated analysis, and an interactive Power BI report. The analysis supports investigation and prioritization; it does not make causal claims or prescribe installations.

## Objectives

- Profile and clean reproducible copies of three public NYC datasets while preserving original files.
- Store district-month tonnage and recycling-site inventory in PostgreSQL, and semi-structured 311 requests in MongoDB.
- Use a shared district key to combine collection, infrastructure, and service-demand results.
- Present district-level patterns and limitations in Power BI.

## Data sources and scope

| Source | Use | Reporting period / count |
| --- | --- | --- |
| [DSNY monthly tonnage](https://data.cityofnewyork.us/d/ebb7-mvp5) | PostgreSQL district-month collection measures | Source snapshot: 25,355 rows; dashboard reporting period: January 2022-October 2026. |
| [Public recycling bins](https://data.cityofnewyork.us/d/sxx4-xhzg) | PostgreSQL available-inventory snapshot | Source snapshot: 76 listings; no monthly reporting period. |
| [NYC 311 Service Requests](https://data.cityofnewyork.us/d/erm2-nwe9) | MongoDB requests and integrated monthly request measures | Source and dashboard reporting period: January 2022-October 2026; 1,051,360 scoped records. |

The preserved project snapshot is the evidence base. The public portals can change, so downloading their current contents alone does not recreate the submitted snapshot. Source scope, retrieval evidence, and field metadata are in `acquisition/`.

## Data access and integrity

- Original inputs: `data/raw/waste_tonnage.csv`, `data/raw/recycling_bins.csv`, and `data/raw/service_requests/YYYY-MM.jsonl`.
- Cleaned copies: `data/clean/waste_tonnage.csv`, `data/clean/recycling_bins.csv`, and `data/clean/service_requests/YYYY-MM.jsonl`.
- `data/clean/manifest.json` records cleaned-output validation and hashes; the raw 311 manifest records 1,051,360 records.
- Do not overwrite, edit, or delete raw data. Cleaning operates on copies and preserves documented limitations.

Large data files are included locally. If the project is shared without them, obtain the retained project snapshot from the team rather than treating a fresh portal download as identical data.

## Project structure

```text
data/           Original and cleaned project datasets and manifests
acquisition/    Source investigation, approved scope, and extraction evidence
cleaning/       Profiling/preparation notebooks, reusable cleaners, log, and evidence
sql/            ERD, PostgreSQL schema, loader, analytical queries, and outputs
mongodb/        MongoDB schema, loader, queries, index benchmark, and outputs
integration/    Cross-database integration and SQL-vs-MongoDB comparison
powerbi/        PBIX, PDF export, Power Query M, DAX documentation, map, and evidence
refresh/        Optional API-driven refresh extension and retained evidence
PROJECT_LOG.md  Detailed dated project history
REQUIREMENTS_TRACKER.md  Requirement traceability
```

Each phase folder contains a README with evidence paths, assumptions, and limitations. Its `outputs/` folder preserves evidence; it is not an instruction to rerun APIs or databases without review.

## Prerequisites

Run commands from the project root in PowerShell or a comparable shell.

- Python 3.11 (the recorded environment used Python 3.11.4)
- PostgreSQL 18 with `psql` or pgAdmin (the verified isolated environment used PostgreSQL 18.7)
- MongoDB Community Server/Compass or `mongosh` (verified environment: MongoDB 9.0.4)
- Power BI Desktop on Windows
- Jupyter Notebook/Lab

Install dependencies into a project-local directory:

```powershell
python -m pip install --target .local_packages -r requirements.txt
$env:PYTHONPATH = ".local_packages"
```

`requirements.txt` pins the packages used for pandas, Jupyter, PostgreSQL, MongoDB, mapping, and validation. Credentials are deliberately not stored in this repository; supply them through your local client, prompt, or secure local configuration.

## Reproduction guide

The repository contains saved successful evidence, but a fresh end-to-end run has **not** been performed for this README. Reproduction should use approved local database targets and follow this order.

### 1. Review source scope and clean the data

Read `acquisition/README.md` and `acquisition/scope.json`. Historical acquisition is already preserved; do not rerun external extraction merely to reproduce the analysis.

Open and run in order:

1. `cleaning/data_profiling.ipynb` - reads raw files and records counts, types, missingness, duplicates, ranges, categories, outliers, and coverage.
2. `cleaning/data_preparation.ipynb` - calls `cleaning/cleaning_functions.py`, validates clean copies, and records three before/after cleaning demonstrations.

Review `cleaning/data_profile.md`, `cleaning/profiling_summary.json`, `cleaning/cleaning_log.csv`, and `cleaning/before_after_charts.png`. The log records the issue, action, rows affected, and justification.

### 2. Create and load PostgreSQL

Create an empty local database named `nyc_waste_management` (or substitute your local name). Execute the supplied SQL in this order:

```powershell
psql -d nyc_waste_management -f sql/schema.sql
psql -d nyc_waste_management -f sql/load.sql
```

The loader uses relative paths to cleaned CSVs and validates staged values before committing. Expected tables are `boroughs`, `districts`, `monthly_tonnage`, and `recycling_sites`; `districts` contains 59 standard district keys. In `sql/queries.sql`, create `vw_district_monthly_waste` first, then execute Q1-Q8 individually. In pgAdmin, select each complete statement; Q3, Q5, Q7, and Q8 require the view.

See `sql/README.md` and the saved query results for exact interpretation and expected output structure. Prior results do not prove that a new local load succeeded.

### 3. Create and load MongoDB

The collection is `nyc_waste_management.service_requests`. For a new approved local instance, use the documented sequence:

```powershell
python -B mongodb/load.py --check-only
mongosh 'mongodb://localhost:27017' --file mongodb/schema.js
python -B mongodb/load.py --load --uri 'mongodb://localhost:27017'
python -B mongodb/load.py --verify-only --uri 'mongodb://localhost:27017'
```

The loader maps monthly cleaned JSONL to documents while retaining original string request IDs, nested problem/descriptors, local timestamps, and conservative UTC conversion. `mongodb/queries.js` contains Q1-Q6; `mongodb/indexes.js` documents the approved Q1 compound-index benchmark. Follow `mongodb/README.md` for manual Compass/mongosh execution and preserve new results separately from retained evidence.

### 4. Run the integrated analysis

After both databases have been loaded and are stable, set the required connection variables. Do not put passwords in a command, source file, or committed configuration.

```powershell
$env:PGHOST = '127.0.0.1'
$env:PGPORT = '5432'
$env:PGDATABASE = 'nyc_waste_management'
$env:PGUSER = 'YOUR_READ_ONLY_ROLE'
$env:MONGODB_URI = 'mongodb://127.0.0.1:27017'
```

`PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, and `MONGODB_URI` are required. `MONGODB_DATABASE` and `MONGODB_COLLECTION` are optional overrides; their defaults are `nyc_waste_management` and `service_requests`. Run the read-only integration with a private password prompt:

```powershell
python -B integration/integration.py --start 2022-01-01 --end 2026-11-01 --ask-password
```

The command writes an immutable run under `integration/outputs/runs/` and updates `integration/outputs/latest.json` only after validation. It produces district-month, request, and inventory results. Do not run it while upstream writers are active. The retained actual run contains 3,422 assigned district-month rows, 58 unassigned monthly request rows, a 59-district inventory snapshot, and all 1,051,360 requests.

`district_key` is the integration key. PostgreSQL defines the 59 regular districts; MongoDB preserves `district_key` per request and retains unassigned requests separately rather than assigning them to a borough. Read `integration/README.md` and `integration/sql_mongodb_comparison.docx` before interpreting combined outputs.

### 5. Open Power BI

Open `powerbi/NYC_Waste_Management.pbix` in Power BI Desktop. Two retained PDF exports are present: `powerbi/NYC_Waste_Management_before_1st_refresh.pdf` and `powerbi/NYC_Waste_Management_after_1st_refresh.pdf`. Before submission, the team must select the final verified export and give it one clear final filename.

For a local reconstruction, follow `powerbi/README.md`:

- Configure PostgreSQL view/reference queries in `powerbi/connections.m` for your local database.
- Point the bundle query to validated `integration/outputs/latest.json`, not a hard-coded run.
- Use `powerbi/measures.dax`, `powerbi/theme.json`, and `powerbi/geography/community_districts.geojson` as documented.
- Maintain single-direction dimension-to-fact relationships. Inventory is a current snapshot and has no date relationship.

The pages are **Waste & Recycling**, **Sanitation & Services**, and **District Priorities**. They include cards, trend and comparison visuals, matrix, Shape Map, scatter plot, synchronized slicers, and a plain-language insight panel.

## Design summary

PostgreSQL holds normalized, structured district/month tonnage and inventory data. It separates boroughs, districts, measurements, and inventory records with primary/foreign keys and validation constraints. MongoDB holds 311 requests because a request naturally contains nested descriptors, dates, location, and variable source fields. This preserves useful semi-structured content without forcing it into a wide relational table.

The shared `district_key` links regular districts across stores. `UNASSIGNED` is a Power BI model member for citywide request totals only; it is excluded from district maps and cannot be attributed to a borough.

## Key findings and limitations

For the retained 2025 baseline:

- Weighted paper-plus-MGP collection share: **16.9015436523%**.
- Core collected waste: **3,473,165.6 tons**; adverse complaints: **206,650**.
- The screening definition identified **14** districts with below-benchmark recycling share and above-median adverse complaints; the first three by adverse volume were **BROOKLYN-01**, **BROOKLYN-03**, and **BROOKLYN-05**.
- Available recycling inventory listed **749 bins** (354 paper and 395 MGP). This is a snapshot, not proof of unique physical installations or historical 2025 coverage.

Interpret results carefully: collection tonnage is not per-capita waste generation; 311 complaints reflect reporting behavior as well as service conditions; district screens are prioritization prompts, not causal conclusions; and unassigned requests remain in citywide totals but not district comparisons. The final report should include these limitations and evidence-based recommendations.

## Optional Phase 6 API refresh extension

`refresh/` is an optional extension, not a professor-required deliverable. It reuses the project cleaners and adds guarded acquisition, reconciliation, database-update, recovery, and integration-publication logic.

A supervised actual backend deployment and manual Power BI Desktop refresh succeeded on December 1, 2026 using a certified candidate and preserved integration bundle. The backend took more than two hours. A later complete-new-month acquisition correction has saved fixture evidence, but has **not** completed a successful live end-to-end refresh. Routine reliability, recurring scheduling, and historical reconciliation must not be claimed as demonstrated. Automatic scheduling was discontinued; Power BI Desktop refresh remains manual.

Do not execute refresh commands against actual databases or external APIs without separate approval and credentials. `refresh/README.md` is retained team operational evidence, not a required final-submission workflow.

## Submission deliverables

Included project deliverables are raw/clean data, cleaning evidence, SQL files and ERD, MongoDB schema/loading/query/index evidence, integration output and comparison, the final PBIX, and two retained dashboard PDF exports.

Professor-required items still pending:

- `report.pdf` - 8-12 page written report
- `slides.pdf` - final slides for the 10-minute presentation
- `contributions.md` - actual team contributions, signed by all members
- One clearly identified final dashboard PDF export covering all report pages

The final submission may be one zipped folder or a GitHub repository. Preserve the required relative locations: `data/raw/`, `data/clean/`, `cleaning/`, `sql/`, `mongodb/`, and `powerbi/`.

## References and academic integrity

Dataset links are listed above. Phase READMEs cite relevant external documentation. Students must understand and defend every cleaning decision, query, measure, limitation, and insight.

AI assistance was used for code generation/refactoring, debugging, execution support, and documentation drafting. This is disclosed candidly: the assignment explicitly permits AI for debugging and explanations when disclosed, but broader AI-generated implementation should be clarified with the instructor before submission. No authorship, contribution, or signature is inferred by this README.

For detailed traceability, see `PROJECT_LOG.md`, `REQUIREMENTS_TRACKER.md`, and the README in each phase folder.


## Dataset Downloads

The raw and cleaned datasets are available through [GitHub Releases](https://github.com/AssilHalawi/NYC-Sustainability-Data-Project/releases/tag/v1.0).

| Dataset | Download | Extraction directory |
|---|---|---|
| Raw data | [raw_data.zip](https://github.com/AssilHalawi/NYC-Sustainability-Data-Project/releases/download/v1.0/raw_data.zip) | `data/raw/` |
| Cleaned data | [cleaned_data.zip](https://github.com/AssilHalawi/NYC-Sustainability-Data-Project/releases/download/v1.0/cleaned_data.zip) | `data/clean/` |

Extract the contents of each archive directly into its corresponding directory, preserving the original folder structure. Avoid creating an additional nested folder.

Access requires permission to view this private repository.

### Optional Phase 6 Refresh Data

The following archives contain the data from the successful API-driven refresh demonstration.

| Dataset | Download | Extraction directory |
|---|---|---|
| Refresh raw data | [refresh_raw.zip](https://github.com/AssilHalawi/NYC-Sustainability-Data-Project/releases/download/v1.0/refresh_raw.zip) | `data/raw/refresh/` |
| Refresh cleaned data | [refresh_clean.zip](https://github.com/AssilHalawi/NYC-Sustainability-Data-Project/releases/download/v1.0/refresh_clean.zip) | `data/clean/refresh/` |

Preserve the original run directory `20261130T213437Z-0256b1ab` when extracting.

These archives supplement the original datasets. Routine automated refresh scheduling was discontinued following the successful manual demonstration.