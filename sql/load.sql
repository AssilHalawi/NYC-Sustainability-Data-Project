-- Run from the project root with psql (not pgAdmin Query Tool).
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path = public, pg_temp;
SET LOCAL datestyle = 'ISO, YMD';

CREATE TEMP TABLE stage_tonnage (
    month DATE, borough TEXT, communitydistrict TEXT,
    refusetonscollected NUMERIC, papertonscollected NUMERIC, mgptonscollected NUMERIC,
    resorganicstons NUMERIC, schoolorganictons NUMERIC, leavesorganictons NUMERIC,
    xmastreetons NUMERIC, otherorganicstons NUMERIC, borough_id SMALLINT,
    invalid_month BOOLEAN, invalid_measurement BOOLEAN, district_key TEXT
) ON COMMIT DROP;
CREATE TEMP TABLE stage_sites (
    dsny_zone TEXT, dsny_district TEXT, site_type TEXT, site_location TEXT,
    partner TEXT, paper_bins INTEGER, mgp_bins INTEGER, invalid_bin_count BOOLEAN,
    district_key TEXT, repeated_site_group BOOLEAN
) ON COMMIT DROP;

-- HEADER MATCH checks names and order; unquoted empty fields become NULL.
\copy stage_tonnage FROM 'data/clean/waste_tonnage.csv' WITH (FORMAT csv, HEADER MATCH, NULL '', ENCODING 'UTF8')
\copy stage_sites FROM 'data/clean/recycling_bins.csv' WITH (FORMAT csv, HEADER MATCH, NULL '', ENCODING 'UTF8')

-- Serialize cooperating loads and prevent concurrent target writes during validation.
LOCK TABLE public.boroughs, public.districts, public.monthly_tonnage,
    public.recycling_sites IN SHARE ROW EXCLUSIVE MODE;

INSERT INTO public.boroughs VALUES
    (1,'MANHATTAN'), (2,'BRONX'), (3,'BROOKLYN'), (4,'QUEENS'), (5,'STATEN ISLAND')
ON CONFLICT (borough_id) DO NOTHING;
INSERT INTO public.districts (district_key, borough_id, district_number)
SELECT b.borough_name || '-' || lpad(n::text,2,'0'), b.borough_id, n
FROM public.boroughs b
CROSS JOIN LATERAL generate_series(1, CASE b.borough_id
    WHEN 1 THEN 12 WHEN 2 THEN 12 WHEN 3 THEN 18 WHEN 4 THEN 14 WHEN 5 THEN 3 END) AS n
ON CONFLICT (district_key) DO NOTHING;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM stage_tonnage) OR NOT EXISTS (SELECT FROM stage_sites) THEN
        RAISE EXCEPTION 'Empty input: refusing an incomplete load or inventory replacement';
    END IF;
    IF EXISTS (SELECT FROM stage_tonnage WHERE invalid_month IS DISTINCT FROM false
        OR invalid_measurement IS DISTINCT FROM false)
       OR EXISTS (SELECT FROM stage_sites WHERE invalid_bin_count IS DISTINCT FROM false) THEN
        RAISE EXCEPTION 'Flagged invalid input requires review; no rows will be silently skipped';
    END IF;
    IF EXISTS (SELECT FROM stage_tonnage GROUP BY district_key, month HAVING count(*) > 1) THEN
        RAISE EXCEPTION 'Duplicate district/month in input';
    END IF;
    IF EXISTS (
        SELECT FROM stage_tonnage s LEFT JOIN public.districts d USING (district_key)
        LEFT JOIN public.boroughs b ON b.borough_id = d.borough_id
        WHERE d.district_key IS NULL OR s.borough IS DISTINCT FROM b.borough_name
           OR s.borough_id IS DISTINCT FROM d.borough_id
           OR s.communitydistrict IS DISTINCT FROM lpad(d.district_number::text,2,'0')
    ) THEN
        RAISE EXCEPTION 'Tonnage district/borough aliases disagree with the approved key';
    END IF;
    IF EXISTS (
        SELECT FROM stage_sites s LEFT JOIN public.districts d USING (district_key)
        WHERE s.district_key IS NOT NULL AND (d.district_key IS NULL
          OR d.borough_id IS DISTINCT FROM CASE s.dsny_zone
             WHEN 'MAN' THEN 1 WHEN 'BX' THEN 2 WHEN 'BKN' THEN 3 WHEN 'BKS' THEN 3
             WHEN 'QE' THEN 4 WHEN 'QW' THEN 4 WHEN 'SI' THEN 5 END
          OR s.dsny_district IS DISTINCT FROM (CASE s.dsny_zone
             WHEN 'MAN' THEN 'M' WHEN 'BX' THEN 'BX' WHEN 'BKN' THEN 'BK' WHEN 'BKS' THEN 'BK'
             WHEN 'QE' THEN 'QE' WHEN 'QW' THEN 'QW' WHEN 'SI' THEN 'SI' END)
             || lpad(d.district_number::text,2,'0'))
    ) THEN
        RAISE EXCEPTION 'Site district/zone aliases disagree with the approved key';
    END IF;
    IF EXISTS (
        SELECT FROM (SELECT repeated_site_group,
            count(*) OVER (PARTITION BY dsny_zone, dsny_district, site_location) > 1 AS expected
            FROM stage_sites) s WHERE repeated_site_group IS DISTINCT FROM expected
    ) THEN
        RAISE EXCEPTION 'Repeated-site evidence disagrees with source grouping';
    END IF;
END $$;

INSERT INTO public.monthly_tonnage (district_key, month,
    refuse_tons, paper_tons, mgp_tons, residential_organics_tons, school_organics_tons, leaves_organics_tons, christmas_tree_tons, other_organics_tons)
SELECT district_key, month, refusetonscollected, papertonscollected, mgptonscollected, resorganicstons, schoolorganictons, leavesorganictons, xmastreetons, otherorganicstons
FROM stage_tonnage
ON CONFLICT (district_key, month) DO UPDATE SET
    refuse_tons = EXCLUDED.refuse_tons,
    paper_tons = EXCLUDED.paper_tons,
    mgp_tons = EXCLUDED.mgp_tons,
    residential_organics_tons = EXCLUDED.residential_organics_tons,
    school_organics_tons = EXCLUDED.school_organics_tons,
    leaves_organics_tons = EXCLUDED.leaves_organics_tons,
    christmas_tree_tons = EXCLUDED.christmas_tree_tons,
    other_organics_tons = EXCLUDED.other_organics_tons;

-- No stable site API identifier is supplied: refresh the complete current inventory.
-- DELETE/INSERT is transactional; generated record IDs are not physical-site identities.
DELETE FROM public.recycling_sites;
INSERT INTO public.recycling_sites
    (district_key, site_type, site_location, partner, paper_bins, mgp_bins)
SELECT district_key, site_type, site_location, partner, paper_bins, mgp_bins
FROM stage_sites;

-- Exact bidirectional multiset comparisons preserve NULLs and repeated records.
DO $$
BEGIN
    IF EXISTS (
        (SELECT district_key, month, refusetonscollected, papertonscollected, mgptonscollected, resorganicstons, schoolorganictons, leavesorganictons, xmastreetons, otherorganicstons FROM stage_tonnage
         EXCEPT ALL SELECT t.* FROM public.monthly_tonnage t
         JOIN stage_tonnage s USING (district_key,month))
        UNION ALL
        (SELECT t.* FROM public.monthly_tonnage t JOIN stage_tonnage s USING (district_key,month)
         EXCEPT ALL SELECT district_key, month, refusetonscollected, papertonscollected, mgptonscollected, resorganicstons, schoolorganictons, leavesorganictons, xmastreetons, otherorganicstons FROM stage_tonnage)
    ) THEN
        RAISE EXCEPTION 'Exact tonnage reconciliation failed';
    END IF;
    IF EXISTS (
        (SELECT district_key,site_type,site_location,partner,paper_bins,mgp_bins FROM stage_sites
         EXCEPT ALL SELECT district_key,site_type,site_location,partner,paper_bins,mgp_bins FROM public.recycling_sites)
        UNION ALL
        (SELECT district_key,site_type,site_location,partner,paper_bins,mgp_bins FROM public.recycling_sites
         EXCEPT ALL SELECT district_key,site_type,site_location,partner,paper_bins,mgp_bins FROM stage_sites)
    ) THEN
        RAISE EXCEPTION 'Exact site reconciliation failed';
    END IF;
END $$;

SELECT 'boroughs' AS table_name, count(*) AS rows FROM public.boroughs
UNION ALL SELECT 'districts',count(*) FROM public.districts
UNION ALL SELECT 'monthly_tonnage',count(*) FROM public.monthly_tonnage
UNION ALL SELECT 'recycling_sites',count(*) FROM public.recycling_sites;
SELECT
    sum(refuse_tons) AS refuse_tons, count(*) FILTER (WHERE refuse_tons IS NULL) AS refuse_tons_nulls,
    sum(paper_tons) AS paper_tons, count(*) FILTER (WHERE paper_tons IS NULL) AS paper_tons_nulls,
    sum(mgp_tons) AS mgp_tons, count(*) FILTER (WHERE mgp_tons IS NULL) AS mgp_tons_nulls,
    sum(residential_organics_tons) AS residential_organics_tons, count(*) FILTER (WHERE residential_organics_tons IS NULL) AS residential_organics_tons_nulls,
    sum(school_organics_tons) AS school_organics_tons, count(*) FILTER (WHERE school_organics_tons IS NULL) AS school_organics_tons_nulls,
    sum(leaves_organics_tons) AS leaves_organics_tons, count(*) FILTER (WHERE leaves_organics_tons IS NULL) AS leaves_organics_tons_nulls,
    sum(christmas_tree_tons) AS christmas_tree_tons, count(*) FILTER (WHERE christmas_tree_tons IS NULL) AS christmas_tree_tons_nulls,
    sum(other_organics_tons) AS other_organics_tons, count(*) FILTER (WHERE other_organics_tons IS NULL) AS other_organics_tons_nulls
FROM public.monthly_tonnage;
SELECT sum(paper_bins) AS paper_bins, sum(mgp_bins) AS mgp_bins,
    count(*) FILTER (WHERE partner IS NULL) AS missing_partners
FROM public.recycling_sites;
COMMIT;
\echo Load committed: exact staged values and record multiplicities verified.
