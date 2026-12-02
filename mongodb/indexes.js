
// 1. Verify existing indexes
{
  db.getSiblingDB("nyc_waste_management").service_requests.getIndexes();
}

// result of shell: [ { v: 2, key: { _id: 1 }, name: '_id_' } ]

// 2. Measure performance before indexing
{
  const c = db.getSiblingDB("nyc_waste_management").service_requests;
  if (c.getIndexes().some(i => i.name !== "_id_")) throw new Error("Baseline requires only _id_; preserve existing indexes and review rather than deleting them");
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
  const options = {allowDiskUse: true, collation: {locale: "simple"}};
  c.explain("executionStats").aggregate(pipeline, options); // warm-up, excluded
  const explains = [];
  for (let trial = 1; trial <= 5; trial++) {
    explains.push(c.explain("executionStats").aggregate(pipeline, options));
  }
  const results = c.aggregate(pipeline, options).toArray();
  globalThis.nycWasteQ1Before = {explains, results};
  globalThis.nycWasteQ1Before;
}




// 3. Create the compound index and add to our MongoDB collection
{
  const c = db.getSiblingDB("nyc_waste_management").service_requests;
  const name = c.createIndex(
    {district_key: 1, request_kind: 1, "dates.created_local": 1},
    {name: "idx_district_kind_created_local", collation: {locale: "simple"}}
  );
  if (name !== "idx_district_kind_created_local") throw new Error("Unexpected index name");
  c.getIndexes();
}
/*result of shell:
[
  { v: 2, key: { _id: 1 }, name: '_id_' },
  {
    v: 2,
    key: { district_key: 1, request_kind: 1, 'dates.created_local': 1 },
    name: 'idx_district_kind_created_local'
  }
]
*/


// 4. Measure performance after indexing
{
  const c = db.getSiblingDB("nyc_waste_management").service_requests;
  if (!c.getIndexes().some(i => i.name === "idx_district_kind_created_local")) throw new Error("Create the approved index first");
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
  const options = {allowDiskUse: true, collation: {locale: "simple"}};
  c.explain("executionStats").aggregate(pipeline, options); // warm-up, excluded
  const explains = [];
  for (let trial = 1; trial <= 5; trial++) {
    explains.push(c.explain("executionStats").aggregate(pipeline, options));
  }
  const results = c.aggregate(pipeline, options).toArray();
  globalThis.nycWasteQ1After = {explains, results};
  globalThis.nycWasteQ1After;
}

// 5. Calculate the performance improvement
{
  const c = db.getSiblingDB("nyc_waste_management").service_requests;
  const indexes = c.getIndexes();
  const index = indexes.find(i => i.name === "idx_district_kind_created_local");
  if (!index || JSON.stringify(index.key) !== JSON.stringify(
    {district_key: 1, request_kind: 1, "dates.created_local": 1}
  )) throw new Error("Approved index key/order not found");
  const before = globalThis.nycWasteQ1Before;
  const after = globalThis.nycWasteQ1After;
  if (!before || !after) throw new Error("Run sections 2 and 4 in this same session first");
  function canonical(value) {
    if (Array.isArray(value)) return value.map(canonical);
    if (value !== null && typeof value === "object") {
      return Object.fromEntries(Object.keys(value).sort().map(k => [k, canonical(value[k])]));
    }
    return value;
  }
  if (JSON.stringify(canonical(before.results)) !== JSON.stringify(canonical(after.results))) {
    throw new Error("Q1 results differ; preserve both outputs and investigate");
  }
  function measure(e) {
    const cursor = e.executionStats ? e : e.stages.find(s => s.$cursor).$cursor;
    const s = cursor.executionStats;
    const stages = [];
    function visit(v) {
      if (v && typeof v === "object") {
        if (typeof v.stage === "string") stages.push(v.stage);
        Object.values(v).forEach(visit);
      }
    }
    visit(cursor.queryPlanner.winningPlan);
    const last = e.stages && e.stages[e.stages.length - 1];
    return {stages, documents: Number(s.totalDocsExamined), keys: Number(s.totalKeysExamined),
      milliseconds: Number(s.executionTimeMillis),
      returned: Number(last && last.nReturned !== undefined ? last.nReturned : s.nReturned)};
  }
  function summarize(explains) {
    const trials = explains.map(measure);
    const times = trials.map(t => t.milliseconds).sort((a, b) => a - b);
    return {trials, medianMs: times[2], minMs: times[0], maxMs: times[4]};
  }
  const b = summarize(before.explains), a = summarize(after.explains);
  if (b.trials.concat(a.trials).some(t => t.returned !== before.results.length)) {
    throw new Error("Explain result counts differ from actual Q1 rows");
  }
  ({indexes, identicalResults: true, beforeRows: before.results.length, afterRows: after.results.length,
    before: b, after: a, documentsReductionPct: b.trials[0].documents === 0 ? null :
      100 * (b.trials[0].documents - a.trials[0].documents) / b.trials[0].documents});
}

//results, i saved the results in the mongodb/outputs/index results/comparison.json

/*
INDEXING PERFORMANCE — PRESENTATION NOTES

- We created a compound index on district_key, request_kind
  and dates.created_local to optimize Q1.

- We executed Q1 five times before and five times after
  indexing using explain("executionStats").

- Five executions reduce the influence of unusual timing
  measurements. We use the median for comparison.

- Before indexing:
  - COLLSCAN: MongoDB scans the entire collection.
  - Median execution time: 2,284 ms.
  - Minimum execution time: 2,166 ms.
  - Maximum execution time: 2,447 ms.

- After indexing:
  - The index narrows the search to relevant documents.
  - Median execution time: 5 ms.
  - Minimum execution time: 5 ms.
  - Maximum execution time: 13 ms.

- Performance improvement:
  - 456.8x speedup in median execution time.
  - 99.78% reduction in median execution time.
  - 99.8792% reduction in documents examined.

- Result consistency:
  - Before indexing: 292 results.
  - After indexing: 292 results.
  - All returned values and their ordering remained identical.

- Conclusion:
  The compound index significantly improved Q1's performance
  without modifying the data or changing the analytical results.

- Limitation:
  Execution times depend on hardware, caching and system workload.
  This improvement is specific to Q1 under our tested conditions.
*/