-- Execute with psql; no credentials belong in this file.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path = public, pg_temp;

CREATE TABLE IF NOT EXISTS public.boroughs (
    borough_id SMALLINT PRIMARY KEY CHECK (borough_id BETWEEN 1 AND 5),
    borough_name TEXT NOT NULL UNIQUE,
    CHECK (borough_name = CASE borough_id WHEN 1 THEN 'MANHATTAN'
        WHEN 2 THEN 'BRONX' WHEN 3 THEN 'BROOKLYN' WHEN 4 THEN 'QUEENS'
        WHEN 5 THEN 'STATEN ISLAND' END)
);

CREATE TABLE IF NOT EXISTS public.districts (
    district_key TEXT PRIMARY KEY,
    borough_id SMALLINT NOT NULL REFERENCES public.boroughs ON DELETE RESTRICT,
    district_number SMALLINT NOT NULL,
    UNIQUE (borough_id, district_number),
    CHECK (district_number BETWEEN 1 AND CASE borough_id
        WHEN 1 THEN 12 WHEN 2 THEN 12 WHEN 3 THEN 18 WHEN 4 THEN 14 WHEN 5 THEN 3 END),
    CHECK (district_key = (CASE borough_id WHEN 1 THEN 'MANHATTAN'
        WHEN 2 THEN 'BRONX' WHEN 3 THEN 'BROOKLYN' WHEN 4 THEN 'QUEENS'
        WHEN 5 THEN 'STATEN ISLAND' END) || '-' || lpad(district_number::text, 2, '0'))
);

CREATE TABLE IF NOT EXISTS public.monthly_tonnage (
    district_key TEXT REFERENCES public.districts ON DELETE RESTRICT,
    month DATE CHECK (isfinite(month) AND extract(day FROM month) = 1),
    refuse_tons NUMERIC CHECK (refuse_tons >= 0 AND refuse_tons NOT IN ('NaN'::numeric, 'Infinity'::numeric, '-Infinity'::numeric)),
    paper_tons NUMERIC CHECK (paper_tons >= 0 AND paper_tons NOT IN ('NaN'::numeric, 'Infinity'::numeric, '-Infinity'::numeric)),
    mgp_tons NUMERIC CHECK (mgp_tons >= 0 AND mgp_tons NOT IN ('NaN'::numeric, 'Infinity'::numeric, '-Infinity'::numeric)),
    residential_organics_tons NUMERIC CHECK (residential_organics_tons >= 0 AND residential_organics_tons NOT IN ('NaN'::numeric, 'Infinity'::numeric, '-Infinity'::numeric)),
    school_organics_tons NUMERIC CHECK (school_organics_tons >= 0 AND school_organics_tons NOT IN ('NaN'::numeric, 'Infinity'::numeric, '-Infinity'::numeric)),
    leaves_organics_tons NUMERIC CHECK (leaves_organics_tons >= 0 AND leaves_organics_tons NOT IN ('NaN'::numeric, 'Infinity'::numeric, '-Infinity'::numeric)),
    christmas_tree_tons NUMERIC CHECK (christmas_tree_tons >= 0 AND christmas_tree_tons NOT IN ('NaN'::numeric, 'Infinity'::numeric, '-Infinity'::numeric)),
    other_organics_tons NUMERIC CHECK (other_organics_tons >= 0 AND other_organics_tons NOT IN ('NaN'::numeric, 'Infinity'::numeric, '-Infinity'::numeric)),
    PRIMARY KEY (district_key, month)
);

CREATE TABLE IF NOT EXISTS public.recycling_sites (
    site_record_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    district_key TEXT REFERENCES public.districts ON DELETE RESTRICT,
    site_type TEXT NOT NULL CHECK (site_type = btrim(site_type) AND site_type <> ''),
    site_location TEXT NOT NULL CHECK (site_location = btrim(site_location) AND site_location <> ''),
    partner TEXT CHECK (partner = btrim(partner) AND partner <> ''),
    paper_bins INTEGER CHECK (paper_bins >= 0),
    mgp_bins INTEGER CHECK (mgp_bins >= 0)
);
COMMIT;
