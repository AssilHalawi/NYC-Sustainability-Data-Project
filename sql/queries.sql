-- pgAdmin Query Tool: highlight one complete section through its final semicolon.
-- Execute VIEW first, then Q1-Q8 individually; use auto-commit for independent execution.
-- Approved reporting periods: calendar 2025; 2024/2025 change; Jan 2022-Oct 2026 trends.
-- Share = 100 * (paper + MGP) / (refuse + paper + MGP), using complete measurements.
-- Inventory is a snapshot; reported bins are not verified unique physical installations.
-- =============================================================================
-- VIEW - Power BI reporting view (execute first)
-- Explanation: exposes one observed district/month with original measurements and NULL-safe collection metrics for later Power BI reporting.
-- Depends on: public.monthly_tonnage, public.districts, public.boroughs.
-- =============================================================================
CREATE OR REPLACE VIEW public.vw_district_monthly_waste AS
SELECT t.district_key, t.month, d.borough_id, b.borough_name, d.district_number,
       t.refuse_tons, t.paper_tons, t.mgp_tons,
       t.residential_organics_tons, t.school_organics_tons, t.leaves_organics_tons,
       t.christmas_tree_tons, t.other_organics_tons,
       (t.refuse_tons IS NOT NULL AND t.paper_tons IS NOT NULL
        AND t.mgp_tons IS NOT NULL) AS core_complete,
       t.paper_tons + t.mgp_tons AS paper_mgp_tons,
       t.refuse_tons + t.paper_tons + t.mgp_tons AS core_collected_tons,
       100 * (t.paper_tons + t.mgp_tons)
           / NULLIF(t.refuse_tons + t.paper_tons + t.mgp_tons, 0) AS collection_share_pct
FROM public.monthly_tonnage t
JOIN public.districts d ON d.district_key = t.district_key
JOIN public.boroughs b ON b.borough_id = d.borough_id;

-- =============================================================================
-- Q1 - Borough collection volumes
-- Question: How much refuse, paper and MGP did each borough collect in 2025?
-- Shows: Shows each borough's 2025 refuse, paper and MGP totals only when all expected district/month measurements are present.
-- View dependency: Base tables only; does not require the view.
-- =============================================================================
SELECT b.borough_name,
       count(t.month) AS observed_district_months,
       12 * count(DISTINCT d.district_key) AS expected_district_months,
       CASE WHEN count(t.month) = 12 * count(DISTINCT d.district_key)
                 AND bool_and(t.refuse_tons IS NOT NULL AND t.paper_tons IS NOT NULL AND t.mgp_tons IS NOT NULL)
            THEN sum(t.refuse_tons) END AS refuse_tons,
       CASE WHEN count(t.month) = 12 * count(DISTINCT d.district_key)
                 AND bool_and(t.refuse_tons IS NOT NULL AND t.paper_tons IS NOT NULL AND t.mgp_tons IS NOT NULL)
            THEN sum(t.paper_tons) END AS paper_tons,
       CASE WHEN count(t.month) = 12 * count(DISTINCT d.district_key)
                 AND bool_and(t.refuse_tons IS NOT NULL AND t.paper_tons IS NOT NULL AND t.mgp_tons IS NOT NULL)
            THEN sum(t.mgp_tons) END AS mgp_tons
FROM public.boroughs b
JOIN public.districts d ON d.borough_id = b.borough_id
LEFT JOIN public.monthly_tonnage t ON t.district_key = d.district_key
    AND t.month >= DATE '2025-01-01' AND t.month < DATE '2026-01-01'
GROUP BY b.borough_id, b.borough_name
ORDER BY refuse_tons DESC NULLS LAST;

-- =============================================================================
-- Q2 - Above-average refuse collection
-- Question: Which districts collected more refuse than the average eligible district in 2025?
-- Shows: Identifies districts above the mean eligible district refuse total in 2025, without interpreting absolute tonnage as per-capita waste generation.
-- View dependency: Base tables only; does not require the view.
-- =============================================================================
WITH annual AS (
    SELECT district_key, sum(refuse_tons) AS refuse_tons
    FROM public.monthly_tonnage
    WHERE month >= DATE '2025-01-01' AND month < DATE '2026-01-01'
    GROUP BY district_key
    HAVING count(*) = 12 AND count(refuse_tons) = 12
), benchmark AS (
    SELECT avg(refuse_tons) AS mean_refuse_tons, count(*) AS eligible_districts FROM annual
)
SELECT d.district_key, b.borough_name, sum(t.refuse_tons) AS refuse_tons,
       round(k.mean_refuse_tons, 2) AS mean_district_refuse_tons, k.eligible_districts
FROM public.monthly_tonnage t
JOIN public.districts d ON d.district_key = t.district_key
JOIN public.boroughs b ON b.borough_id = d.borough_id
CROSS JOIN benchmark k
WHERE t.month >= DATE '2025-01-01' AND t.month < DATE '2026-01-01'
GROUP BY d.district_key, b.borough_name, k.mean_refuse_tons, k.eligible_districts
HAVING count(*) = 12 AND count(t.refuse_tons) = 12
   AND sum(t.refuse_tons) > k.mean_refuse_tons
ORDER BY refuse_tons DESC;

-- =============================================================================
-- Q3 - Collection shares and citywide benchmark
-- Question: Which districts have the lowest 2025 paper+MGP collection shares, and how far are they from the weighted city benchmark?
-- Shows: Orders eligible districts by their 2025 paper+MGP collection share and shows percentage-point gaps from the tonnage-weighted eligible-city benchmark.
-- View dependency: Requires public.vw_district_monthly_waste; execute the VIEW section first.
-- =============================================================================
WITH annual AS (
    SELECT district_key, borough_name, sum(paper_mgp_tons) AS recycled,
           sum(core_collected_tons) AS collected
    FROM public.vw_district_monthly_waste
    WHERE month >= DATE '2025-01-01' AND month < DATE '2026-01-01'
    GROUP BY district_key, borough_name
    HAVING count(*) = 12 AND bool_and(core_complete) AND sum(core_collected_tons) > 0
), benchmark AS (
    SELECT 100 * sum(recycled) / NULLIF(sum(collected),0) AS city_share,
           count(*) AS eligible_districts FROM annual
)
SELECT a.district_key, a.borough_name,
       round(100 * a.recycled / a.collected, 2) AS collection_share_pct,
       round(k.city_share, 2) AS city_share_pct,
       round(100 * a.recycled / a.collected - k.city_share, 2) AS gap_percentage_points,
       k.eligible_districts
FROM annual a CROSS JOIN benchmark k
ORDER BY a.recycled / a.collected, a.district_key;

-- =============================================================================
-- Q4 - Listed recycling inventory
-- Question: How is listed public recycling infrastructure distributed across districts in the available snapshot?
-- Shows: Shows reported inventory coverage and bin counts for every district while retaining repeated-label records and distinguishing no listing from zero infrastructure.
-- View dependency: Base tables only; does not require the view.
-- =============================================================================
WITH records AS (
    SELECT s.*, count(*) OVER (PARTITION BY district_key,site_location) AS label_rows
    FROM public.recycling_sites s
), inventory AS (
    SELECT district_key, count(*) AS listed_records,
           count(DISTINCT site_location) AS distinct_location_labels,
           count(*) FILTER (WHERE label_rows > 1) AS repeated_label_records,
           CASE WHEN count(paper_bins) = count(*) THEN sum(paper_bins) END AS reported_paper_bins,
           CASE WHEN count(mgp_bins) = count(*) THEN sum(mgp_bins) END AS reported_mgp_bins
    FROM records GROUP BY district_key
)
SELECT d.district_key, b.borough_name, coalesce(i.listed_records,0) AS listed_records,
       i.distinct_location_labels, i.repeated_label_records,
       i.reported_paper_bins, i.reported_mgp_bins,
       CASE WHEN i.listed_records IS NULL THEN 'No listing in this snapshot'
            WHEN i.reported_paper_bins IS NULL OR i.reported_mgp_bins IS NULL
                 THEN 'Listed; some bin counts unknown'
            ELSE 'Listed inventory' END AS inventory_coverage,
       (SELECT count(*) FROM public.recycling_sites WHERE district_key IS NULL) AS unassigned_inventory_records
FROM public.districts d
JOIN public.boroughs b ON b.borough_id = d.borough_id
LEFT JOIN inventory i ON i.district_key = d.district_key
ORDER BY d.district_key;

-- =============================================================================
-- Q5 - Year-over-year collection-share change
-- Question: Which districts improved or deteriorated in paper+MGP collection share between 2024 and 2025?
-- Shows: Shows which districts improved or deteriorated in paper+MGP collection share between two complete calendar years, measured in percentage points.
-- View dependency: Requires public.vw_district_monthly_waste; execute the VIEW section first.
-- =============================================================================
WITH annual AS (
    SELECT district_key, borough_name, extract(year FROM month)::integer AS year,
           100 * sum(paper_mgp_tons) / NULLIF(sum(core_collected_tons),0) AS share_pct
    FROM public.vw_district_monthly_waste
    WHERE month >= DATE '2024-01-01' AND month < DATE '2026-01-01'
    GROUP BY district_key, borough_name, extract(year FROM month)
    HAVING count(*) = 12 AND bool_and(core_complete) AND sum(core_collected_tons) > 0
)
SELECT a.district_key, a.borough_name, round(p.share_pct,2) AS share_2024_pct,
       round(a.share_pct,2) AS share_2025_pct,
       round(a.share_pct-p.share_pct,2) AS change_percentage_points
FROM annual a JOIN annual p ON p.district_key = a.district_key AND p.year = 2024
WHERE a.year = 2025
ORDER BY a.share_pct-p.share_pct DESC, a.district_key;

-- =============================================================================
-- Q6 - Within-borough collection-share ranking
-- Question: How do districts rank by 2025 paper+MGP collection share within their borough?
-- Shows: Ranks eligible districts by 2025 paper+MGP collection share within their borough, giving equal exact shares the same rank.
-- View dependency: Base tables only; does not require the view.
-- =============================================================================
WITH annual AS (
    SELECT d.district_key, b.borough_name,
           100 * sum(t.paper_tons+t.mgp_tons)
             / NULLIF(sum(t.refuse_tons+t.paper_tons+t.mgp_tons),0) AS share_pct
    FROM public.monthly_tonnage t
    JOIN public.districts d ON d.district_key = t.district_key
    JOIN public.boroughs b ON b.borough_id = d.borough_id
    WHERE t.month >= DATE '2025-01-01' AND t.month < DATE '2026-01-01'
    GROUP BY d.district_key, b.borough_name
    HAVING count(*) = 12
       AND bool_and(t.refuse_tons IS NOT NULL AND t.paper_tons IS NOT NULL AND t.mgp_tons IS NOT NULL)
       AND sum(t.refuse_tons+t.paper_tons+t.mgp_tons) > 0
)
SELECT district_key, borough_name, round(share_pct,2) AS collection_share_pct,
       dense_rank() OVER (PARTITION BY borough_name ORDER BY share_pct DESC) AS borough_rank
FROM annual
ORDER BY borough_name, borough_rank, district_key;

-- =============================================================================
-- Q7 - Monthly collection trends
-- Question: How have monthly citywide collections and same-calendar-month refuse totals changed from January 2022 through October 2026?
-- Shows: Shows monthly citywide refuse/recyclable totals and same-calendar-month refuse changes from January 2022 through October 2026, guarding incomplete city coverage.
-- View dependency: Requires public.vw_district_monthly_waste; execute the VIEW section first.
-- =============================================================================
WITH monthly AS (
    SELECT month, count(*) AS observed_districts,
           count(*) = (SELECT count(*) FROM public.districts) AND bool_and(core_complete) AS complete,
           sum(refuse_tons) AS refuse, sum(paper_mgp_tons) AS recycled,
           sum(core_collected_tons) AS collected
    FROM public.vw_district_monthly_waste
    WHERE month >= DATE '2022-01-01' AND month < DATE '2026-11-01'
    GROUP BY month
)
SELECT m.month, m.observed_districts, m.complete AS city_month_complete,
       CASE WHEN m.complete THEN m.refuse END AS refuse_tons,
       CASE WHEN m.complete THEN m.recycled END AS paper_mgp_tons,
       CASE WHEN m.complete THEN round(100*m.recycled/NULLIF(m.collected,0),2) END AS collection_share_pct,
       CASE WHEN m.complete AND p.complete
            THEN round(100*(m.refuse-p.refuse)/NULLIF(p.refuse,0),2) END AS refuse_yoy_change_pct
FROM monthly m LEFT JOIN monthly p ON p.month = m.month - INTERVAL '1 year'
ORDER BY m.month;

-- =============================================================================
-- Q8 - Preliminary district screening
-- Question: Which high-refuse, below-benchmark-share districts also have limited listed bins or inventory-coverage gaps?
-- Shows: Screens high-refuse, below-benchmark-share districts against limited listed bins or inventory-coverage gaps without claiming causal service failure or missing infrastructure.
-- View dependency: Requires public.vw_district_monthly_waste; execute the VIEW section first.
-- =============================================================================
WITH annual AS (
    SELECT district_key, borough_name, sum(refuse_tons) AS refuse,
           sum(paper_mgp_tons) AS recycled, sum(core_collected_tons) AS collected
    FROM public.vw_district_monthly_waste
    WHERE month >= DATE '2025-01-01' AND month < DATE '2026-01-01'
    GROUP BY district_key, borough_name
    HAVING count(*) = 12 AND bool_and(core_complete) AND sum(core_collected_tons) > 0
), benchmark AS (
    SELECT avg(refuse) AS mean_refuse, 100*sum(recycled)/NULLIF(sum(collected),0) AS city_share,
           count(*) AS eligible_districts FROM annual
), records AS (
    SELECT s.*, count(*) OVER (PARTITION BY district_key,site_location) AS label_rows
    FROM public.recycling_sites s
), inventory AS (
    SELECT district_key, count(*) AS listed_records,
           count(*) FILTER (WHERE label_rows>1) AS repeated_label_records,
           CASE WHEN count(paper_bins)=count(*) AND count(mgp_bins)=count(*)
                THEN sum(paper_bins+mgp_bins) END AS reported_bins
    FROM records WHERE district_key IS NOT NULL GROUP BY district_key
), inventory_benchmark AS (
    SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY reported_bins) AS median_reported_bins,
           count(reported_bins) AS districts_with_known_bin_counts FROM inventory
)
SELECT a.district_key, a.borough_name, a.refuse AS refuse_tons,
       round(100*a.recycled/a.collected,2) AS collection_share_pct,
       round(k.mean_refuse,2) AS mean_district_refuse_tons,
       round(k.city_share,2) AS city_share_pct, k.eligible_districts,
       coalesce(i.listed_records,0) AS listed_records, i.reported_bins,
       i.repeated_label_records, ib.median_reported_bins, ib.districts_with_known_bin_counts,
       CASE WHEN i.listed_records IS NULL THEN 'Inventory coverage gap: no listing'
            WHEN i.reported_bins IS NULL THEN 'Listed: bin counts need verification'
            ELSE 'Below median reported bins' END AS screening_group
FROM annual a CROSS JOIN benchmark k CROSS JOIN inventory_benchmark ib
LEFT JOIN inventory i ON i.district_key = a.district_key
WHERE a.refuse > k.mean_refuse AND 100*a.recycled/a.collected < k.city_share
  AND (i.listed_records IS NULL OR i.reported_bins IS NULL OR i.reported_bins < ib.median_reported_bins)
ORDER BY screening_group, a.recycled/a.collected, a.refuse DESC;
