// Execute ONE complete numbered block in Compass embedded shell. No setup block or assert helper needed.
// Read-only pipelines; no indexes, $out, $merge, source changes or database integration.
// All creation-period bounds use preserved New York local ISO strings and simple collation.
// No UTC-null exclusion. Closure measures retain approved wall-clock hours, not first response.
// Null district keys remain null (display separately as Unassigned); no addresses are returned.

// ============================================================================
// Q1 - Which adverse complaints created in BRONX-02 during 2025 took more than seven days to close?
// Shows: Lists eligible closed cases over 168 wall-clock hours; threshold is exploratory, not an official SLA.
// Dependency: existing nyc_waste_management.service_requests; no other query/view/index required.
{
  const pipeline = [
    {
      "$match": {
        "$and": [
          {
            "dates.created_local": {"$gte": "2025-01-01", "$lt": "2026-01-01"},
            "request_kind": "adverse_complaint"
          },
          {"district_key": "BRONX-02"},
          {"status": "Closed"},
          {"closure_duration_hours": {"$type": "number", "$gt": 168}},
          {"quality.closed_before_created": false, "quality.status_date_conflict": false},
          {"dates.closed_local": {"$type": "string"}}
        ]
      }
    },
    {
      "$project": {
        "_id": 0,
        "request_id": "$_id",
        "district_key": 1,
        "agency_code": "$agency.code",
        "complaint_type": "$problem.complaint_type",
        "created_local": "$dates.created_local",
        "closed_local": "$dates.closed_local",
        "closure_duration_hours": 1
      }
    },
    {"$sort": {"closure_duration_hours": -1, "request_id": 1}}
  ];
  db.getSiblingDB("nyc_waste_management").service_requests.aggregate(
    pipeline, {allowDiskUse: true, collation: {locale: "simple"}}
  );
}

// ============================================================================
// Q2 - Within each responding agency, which districts had the longest average eligible closure durations for adverse complaints created in 2025?
// Shows: Averages ALL eligible durations (including zero and <=168 hours); excluded cases contribute null, not zero.
// Dependency: existing nyc_waste_management.service_requests; no other query/view/index required.
{
  const pipeline = [
    {
      "$match": {"dates.created_local": {"$gte": "2025-01-01", "$lt": "2026-01-01"}, "request_kind": "adverse_complaint"}
    },
    {
      "$set": {
        "eligible": {
          "$and": [
            {"$eq": ["$status", "Closed"]},
            {"$isNumber": "$closure_duration_hours"},
            {"$gte": ["$closure_duration_hours", 0]},
            {"$ne": [{"$ifNull": ["$dates.closed_local", null]}, null]},
            {"$eq": ["$quality.closed_before_created", false]},
            {"$eq": ["$quality.status_date_conflict", false]}
          ]
        }
      }
    },
    {
      "$group": {
        "_id": {"district_key": "$district_key", "agency_code": "$agency.code"},
        "total_adverse_requests": {"$sum": 1},
        "eligible_closed_requests": {"$sum": {"$cond": ["$eligible", 1, 0]}},
        "mean_closure_hours": {"$avg": {"$cond": ["$eligible", "$closure_duration_hours", null]}}
      }
    },
    {
      "$project": {
        "_id": 0,
        "district_key": "$_id.district_key",
        "agency_code": "$_id.agency_code",
        "district_unassigned": {"$eq": ["$_id.district_key", null]},
        "total_adverse_requests": 1,
        "eligible_closed_requests": 1,
        "mean_closure_hours": 1,
        "excluded_from_duration": {"$subtract": ["$total_adverse_requests", "$eligible_closed_requests"]},
        "eligible_closed_pct": {"$multiply": [100, {"$divide": ["$eligible_closed_requests", "$total_adverse_requests"]}]}
      }
    },
    {"$sort": {"agency_code": 1, "district_unassigned": 1, "mean_closure_hours": -1, "district_key": 1}}
  ];
  db.getSiblingDB("nyc_waste_management").service_requests.aggregate(
    pipeline, {allowDiskUse: true, collation: {locale: "simple"}}
  );
}

// ============================================================================
// Q3 - Which districts recorded the most adverse complaints in 2025, and how did their reported volume change from 2024?
// Shows: Counts reports, not confirmed incidents/rates; prior-year zero produces a null percentage change.
// Dependency: existing nyc_waste_management.service_requests; no other query/view/index required.
{
  const pipeline = [
    {
      "$match": {"dates.created_local": {"$gte": "2024-01-01", "$lt": "2026-01-01"}, "request_kind": "adverse_complaint"}
    },
    {
      "$group": {
        "_id": "$district_key",
        "complaints_2024": {"$sum": {"$cond": [{"$lt": ["$dates.created_local", "2025-01-01"]}, 1, 0]}},
        "complaints_2025": {"$sum": {"$cond": [{"$gte": ["$dates.created_local", "2025-01-01"]}, 1, 0]}}
      }
    },
    {
      "$project": {
        "_id": 0,
        "district_key": "$_id",
        "district_unassigned": {"$eq": ["$_id", null]},
        "complaints_2024": 1,
        "complaints_2025": 1,
        "absolute_change": {"$subtract": ["$complaints_2025", "$complaints_2024"]},
        "change_pct": {
          "$cond": [
            {"$eq": ["$complaints_2024", 0]},
            null,
            {
              "$multiply": [100, {"$divide": [{"$subtract": ["$complaints_2025", "$complaints_2024"]}, "$complaints_2024"]}]
            }
          ]
        }
      }
    },
    {"$sort": {"district_unassigned": 1, "complaints_2025": -1, "district_key": 1}}
  ];
  db.getSiblingDB("nyc_waste_management").service_requests.aggregate(
    pipeline, {allowDiskUse: true, collation: {locale: "simple"}}
  );
}

// ============================================================================
// Q4 - How did monthly adverse complaints, service demand and mixed requests vary by district from January 2022 through October 2026?
// Shows: Exports observed district/month/kind counts; null district is Unassigned; absent combinations are not manufactured.
// Dependency: existing nyc_waste_management.service_requests; no other query/view/index required.
{
  const pipeline = [
    {
      "$match": {
        "dates.created_local": {"$gte": "2022-01-01", "$lt": "2026-11-01"},
        "request_kind": {"$in": ["adverse_complaint", "service_demand", "mixed_or_unspecified"]}
      }
    },
    {
      "$group": {
        "_id": {
          "month": {"$substrBytes": ["$dates.created_local", 0, 7]},
          "district_key": "$district_key",
          "request_kind": "$request_kind"
        },
        "request_count": {"$sum": 1}
      }
    },
    {
      "$project": {
        "_id": 0,
        "month": "$_id.month",
        "district_key": "$_id.district_key",
        "district_unassigned": {"$eq": ["$_id.district_key", null]},
        "request_kind": "$_id.request_kind",
        "request_count": 1
      }
    },
    {"$sort": {"month": 1, "district_unassigned": 1, "district_key": 1, "request_kind": 1}}
  ];
  db.getSiblingDB("nyc_waste_management").service_requests.aggregate(
    pipeline, {allowDiskUse: true, collation: {locale: "simple"}}
  );
}

// ============================================================================
// Q5 - What were the most common adverse complaint categories and most detailed available descriptors in each district during 2025?
// Shows: Unwinds stored descriptors, regroups each request once, then selects level 2 or falls back to level 1; level 0/null means no detail.
// Dependency: existing nyc_waste_management.service_requests; no other query/view/index required.
{
  const pipeline = [
    {
      "$match": {"dates.created_local": {"$gte": "2025-01-01", "$lt": "2026-01-01"}, "request_kind": "adverse_complaint"}
    },
    {"$unwind": {"path": "$problem.descriptors", "preserveNullAndEmptyArrays": true}},
    {
      "$group": {
        "_id": "$_id",
        "district_key": {"$first": "$district_key"},
        "agency_code": {"$first": "$agency.code"},
        "complaint_type": {"$first": "$problem.complaint_type"},
        "primary": {"$max": {"$cond": [{"$eq": ["$problem.descriptors.level", 1]}, "$problem.descriptors.value", null]}},
        "secondary": {"$max": {"$cond": [{"$eq": ["$problem.descriptors.level", 2]}, "$problem.descriptors.value", null]}}
      }
    },
    {
      "$set": {
        "descriptor_level": {"$cond": [{"$ne": ["$secondary", null]}, 2, {"$cond": [{"$ne": ["$primary", null]}, 1, 0]}]},
        "descriptor": {"$ifNull": ["$secondary", "$primary"]}
      }
    },
    {
      "$group": {
        "_id": {
          "district_key": "$district_key",
          "agency_code": "$agency_code",
          "complaint_type": "$complaint_type",
          "primary_descriptor": "$primary",
          "descriptor_level": "$descriptor_level",
          "descriptor": "$descriptor"
        },
        "request_count": {"$sum": 1}
      }
    },
    {
      "$project": {
        "_id": 0,
        "district_key": "$_id.district_key",
        "district_unassigned": {"$eq": ["$_id.district_key", null]},
        "agency_code": "$_id.agency_code",
        "complaint_type": "$_id.complaint_type",
        "primary_descriptor": "$_id.primary_descriptor",
        "descriptor_level": "$_id.descriptor_level",
        "descriptor": "$_id.descriptor",
        "request_count": 1
      }
    },
    {
      "$sort": {
        "district_unassigned": 1,
        "district_key": 1,
        "request_count": -1,
        "agency_code": 1,
        "complaint_type": 1,
        "primary_descriptor": 1,
        "descriptor_level": 1,
        "descriptor": 1
      }
    }
  ];
  db.getSiblingDB("nyc_waste_management").service_requests.aggregate(
    pipeline, {allowDiskUse: true, collation: {locale: "simple"}}
  );
}

// ============================================================================
// Q6 - Within the selected 500-metre radius, how many adverse complaints were created in 2025, and which agencies/categories accounted for them?
// Shows: Case-centred drill-down selected before examining results; circles cross district boundaries; missing points are disclosed, not located.
// Dependency: existing nyc_waste_management.service_requests; no other query/view/index required.
// Centre: request 63590751, created 2025-01-01T12:29:40.000, [longitude,latitude]=[-73.885530137308, 40.818229756596].
// Rule: Earliest geolocated adverse request created in BRONX-02 in 2025; local time then string ID; radius 500 m / Earth radius 6378100 m.
// One result envelope contains sorted categories, total and whole-2025 geographic coverage; do not attribute the circle solely to BRONX-02.
{
  const pipeline = [
    {
      "$match": {"dates.created_local": {"$gte": "2025-01-01", "$lt": "2026-01-01"}, "request_kind": "adverse_complaint"}
    },
    {
      "$facet": {
        "coverage": [
          {
            "$group": {
              "_id": null,
              "total": {"$sum": 1},
              "located": {"$sum": {"$cond": [{"$eq": ["$geography.location.type", "Point"]}, 1, 0]}},
              "unassigned": {"$sum": {"$cond": [{"$eq": [{"$ifNull": ["$district_key", null]}, null]}, 1, 0]}}
            }
          }
        ],
        "categories": [
          {
            "$match": {
              "geography.location": {"$geoWithin": {"$centerSphere": [[-73.885530137308, 40.818229756596], 0.00007839325190887568]}}
            }
          },
          {
            "$group": {
              "_id": {"agency_code": "$agency.code", "complaint_type": "$problem.complaint_type"},
              "request_count": {"$sum": 1}
            }
          },
          {
            "$project": {
              "_id": 0,
              "agency_code": "$_id.agency_code",
              "complaint_type": "$_id.complaint_type",
              "request_count": 1
            }
          },
          {"$sort": {"request_count": -1, "agency_code": 1, "complaint_type": 1}}
        ]
      }
    },
    {
      "$set": {
        "coverage": {"$arrayElemAt": ["$coverage", 0]},
        "requests_within_radius": {"$sum": "$categories.request_count"}
      }
    },
    {
      "$project": {
        "_id": 0,
        "centre": {"$literal": [-73.885530137308, 40.818229756596]},
        "centre_request_id": {"$literal": "63590751"},
        "radius_m": {"$literal": 500},
        "earth_radius_m": {"$literal": 6378100},
        "period_start": {"$literal": "2025-01-01"},
        "period_end_exclusive": {"$literal": "2026-01-01"},
        "total_2025_adverse": {"$ifNull": ["$coverage.total", 0]},
        "located_2025_adverse": {"$ifNull": ["$coverage.located", 0]},
        "without_usable_point": {"$subtract": [{"$ifNull": ["$coverage.total", 0]}, {"$ifNull": ["$coverage.located", 0]}]},
        "unassigned_2025_adverse": {"$ifNull": ["$coverage.unassigned", 0]},
        "requests_within_radius": 1,
        "categories": {
          "$map": {
            "input": "$categories",
            "as": "c",
            "in": {
              "agency_code": "$$c.agency_code",
              "complaint_type": "$$c.complaint_type",
              "request_count": "$$c.request_count",
              "share_pct": {"$multiply": [100, {"$divide": ["$$c.request_count", "$requests_within_radius"]}]}
            }
          }
        }
      }
    }
  ];
  db.getSiblingDB("nyc_waste_management").service_requests.aggregate(
    pipeline, {allowDiskUse: true, collation: {locale: "simple"}}
  );
}

