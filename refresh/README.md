# Phase 6 optional API-driven refresh extension

## Scope and current status

Phase 6 is an optional extension, not a professor-required deliverable. It reuses the project cleaners to acquire source data, validate a versioned candidate, update PostgreSQL and MongoDB safely, publish an immutable integration bundle, and coordinate a manual Power BI Desktop refresh.

A supervised actual backend update and manual Desktop refresh succeeded on December 1, 2026. It used certified candidate `20261130T213437Z-0256b1ab` and published integration bundle `20261201T213340Z-bc88650c`. The user observed a backend runtime of more than two hours. The active updater/workflow state was restored to the demonstrated implementation; restoration changed only recovery metadata and did not access APIs, databases, or the PBIX.

Routine unattended scheduling and further optimization are discontinued. Power BI Desktop remains manual. The complete-new-month correction uses full `created_date, unique_key` pagination and an exact monthly count control for a newly eligible month; the existing fixture passed previously, but this corrected path has not completed a successful live end-to-end run.

## Architecture and evidence

- `pipeline.py` creates versioned raw/clean candidates and preserves source responses, manifests, controls, and removal holds.
- `database_updates.py` applies pinned, validated plans with PostgreSQL staging/upsert, inventory multiset handling, MongoDB replacement/read-back, journals, and recovery guards.
- `workflow.py` coordinates acquisition, update, integration publication, and the manual Desktop hold.
- `database_state/` and `outputs/` contain receipts, plan state, audit evidence, and restoration metadata.

The failed full-volume acquisition `20261202T105026Z-3e9e0f7f` remains immutable evidence only. Its final 311 controls failed, so it is not a certified candidate and must not be applied. The failed run, provisional comparisons, and historical test material are not evidence of a successful refresh.

## Operational boundaries

Original Phase 1 data remains immutable. Repeated writes are guarded by candidate/baseline identity, exact read-back, and recovery state. Source removals require explicit exact approval. A published `latest_acquisition.json` is not a database-applied watermark, and `powerbi_refresh_authorized` is eligibility evidence rather than proof that Desktop refreshed.

Do not run refresh commands against actual services without separate approval, protected credentials, an approved target configuration, and exclusive writers. No Power BI Service, gateway, REST, GUI automation, or Task Scheduler configuration is part of this project’s current scope.

## Reproducibility

Saved fixture and isolated-validation evidence remains under `outputs/`; retained recovery state and the December 1 receipts must be preserved. The extension’s code and results demonstrate one supervised deployment, not a reliability guarantee for recurring operations.
