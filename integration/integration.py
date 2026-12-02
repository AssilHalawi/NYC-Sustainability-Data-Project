"""Read-only district/month reporting. Run from CLI or import in the notebook.

No loading, cleaning, scheduling or database writes occur here. Run only after
upstream loading is complete, with no concurrent writers to either database.
"""
import argparse
import csv
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import uuid

ROOT = Path(__file__).resolve().parents[1]
KINDS = ('adverse_complaint', 'service_demand', 'mixed_or_unspecified')
COUNTS = ('adverse_requests', 'service_demand_requests', 'mixed_requests')
REQUEST_COLUMNS = (*COUNTS, 'total_requests', 'eligible_closed_requests',
                   'excluded_from_duration', 'closure_hours_sum', 'mean_closure_hours',
                   'eligible_closed_pct', 'requests_coverage_complete')
MONTHLY_COLUMNS = ('district_key', 'month', 'borough_name', 'district_number',
                   'refuse_tons', 'paper_tons', 'mgp_tons', 'paper_mgp_tons',
                   'core_collected_tons', 'collection_share_pct', 'tonnage_observed',
                   'core_complete', *REQUEST_COLUMNS)
UNASSIGNED_COLUMNS = ('district_key', 'month', *REQUEST_COLUMNS)
WASTE_SQL = """SELECT * FROM public.vw_district_monthly_waste
WHERE month >= %s AND month < %s ORDER BY month, district_key"""
DISTRICT_SQL = """SELECT d.district_key, b.borough_name, d.district_number
FROM public.districts d JOIN public.boroughs b USING (borough_id)
ORDER BY d.district_key"""
# Same grouping/NULL rules as SQL Q4. Unassigned inventory is retained separately.
INVENTORY_SQL = """WITH records AS (
 SELECT s.*, count(*) OVER (PARTITION BY district_key, site_location) AS label_rows
 FROM public.recycling_sites s)
SELECT district_key, count(*) AS listed_records,
 count(DISTINCT site_location) AS distinct_location_labels,
 count(*) FILTER (WHERE label_rows > 1) AS repeated_label_records,
 CASE WHEN count(paper_bins)=count(*) THEN sum(paper_bins) END AS reported_paper_bins,
 CASE WHEN count(mgp_bins)=count(*) THEN sum(mgp_bins) END AS reported_mgp_bins
FROM records GROUP BY district_key ORDER BY district_key NULLS LAST"""


class ValidationError(ValueError):
    """A deliberately safe message authored by this module, without credentials."""


def require(condition, message):
    if not condition:
        raise ValidationError(message)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def json_value(value):
    if isinstance(value, (date, datetime, Decimal)):
        return str(value)  # Exact SQL decimals are never coerced to binary float.
    raise TypeError(type(value).__name__)


def save_json(path, value):
    path.write_text(json.dumps(value, indent=2, default=json_value,
                               allow_nan=False) + '\n', encoding='utf-8')


def months_between(start, end):
    start, end = date.fromisoformat(str(start)), date.fromisoformat(str(end))
    require(start.day == end.day == 1 and start < end,
            'Period must contain whole months, with an exclusive end.')
    result = []
    while start < end:
        result.append(start)
        start = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    return result


def monthly_pipeline(start, end):
    """Q4 local creation-month/kind grouping + Q2 adverse closure eligibility.

    Group every kind first: unknown classifications cause validation failure,
    rather than disappearing behind Q4's approved-kind filter.
    """
    eligible = {'$and': [
        {'$eq': ['$request_kind', 'adverse_complaint']},
        {'$eq': ['$status', 'Closed']}, {'$isNumber': '$closure_duration_hours'},
        {'$gte': ['$closure_duration_hours', 0]},
        {'$ne': [{'$ifNull': ['$dates.closed_local', None]}, None]},
        {'$eq': ['$quality.closed_before_created', False]},
        {'$eq': ['$quality.status_date_conflict', False]}]}
    return [
        {'$match': {'dates.created_local': {'$gte': str(start), '$lt': str(end)}}},
        {'$set': {'eligible': eligible}},
        {'$group': {'_id': {
            'month': {'$substrBytes': ['$dates.created_local', 0, 7]},
            'district_key': '$district_key', 'request_kind': '$request_kind'},
            'request_count': {'$sum': 1},
            'eligible_closed_requests': {'$sum': {'$cond': ['$eligible', 1, 0]}},
            'closure_hours_sum': {'$sum': {'$cond': ['$eligible', '$closure_duration_hours', 0]}}}},
        {'$sort': {'_id.month': 1, '_id.district_key': 1, '_id.request_kind': 1}}]


def read_postgres(settings, start, end):
    import psycopg
    from psycopg.rows import dict_row
    # libpq supports PGPASSFILE/PGPASSWORD. Never save settings or exception text.
    with psycopg.connect(**settings, row_factory=dict_row, connect_timeout=10) as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        conn.execute("SET LOCAL statement_timeout = '120s'")
        return {
            'districts': conn.execute(DISTRICT_SQL).fetchall(),
            'waste': conn.execute(WASTE_SQL, (start, end)).fetchall(),
            'inventory': conn.execute(INVENTORY_SQL).fetchall(),
            'version': conn.info.server_version,
            'read_only': conn.execute('SHOW transaction_read_only').fetchone()['transaction_read_only']}


def read_mongo(uri, database, collection, start, end):
    from pymongo import MongoClient
    from pymongo.read_concern import ReadConcern
    with MongoClient(uri, serverSelectionTimeoutMS=10000, appname='sustainability-integration') as client:
        coll = client[database].get_collection(collection, read_concern=ReadConcern('majority'))
        return list(coll.aggregate(monthly_pipeline(start, end), allowDiskUse=True,
                                   collation={'locale': 'simple'}, maxTimeMS=120000))


def verify_sources(manifest_path, months):
    """Coverage comes from the validated upstream manifest, not observed groups.

    Hash prepared inputs so a stale manifest cannot silently certify coverage.
    Future acquisition/loading must publish a fresh validated manifest first.
    """
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    require(manifest.get('all_checks_pass') is True, 'Upstream validation is incomplete.')
    parts = manifest['311']['partitions']
    require(len({p['month'] for p in parts}) == len(parts), 'Duplicate manifest months.')
    available = {p['month']: p for p in parts}
    coverage, hashes = {}, {str(manifest_path.relative_to(ROOT)): digest(manifest_path)}
    for name in ('data/clean/waste_tonnage.csv', 'data/clean/recycling_bins.csv'):
        hashes[name] = digest(ROOT / name)
    for month in months:
        label = str(month)[:7]
        if label not in available:
            coverage[month] = None
            continue
        part = available[label]
        path = ROOT / 'data/clean/service_requests' / (label + '.jsonl')
        require(path.stat().st_size == part['bytes'] and digest(path) == part['sha256'],
                'Prepared 311 partition does not match its manifest.')
        coverage[month] = part['rows']
        hashes[str(path.relative_to(ROOT))] = part['sha256']
    return coverage, hashes


def request_rows(groups, district_keys, months, coverage):
    """Pivot only after unique-key checks; zeros require certified coverage."""
    observed, monthly_totals, seen = {}, dict.fromkeys(months, 0), set()
    for group in groups:
        key = group['_id']
        month = date.fromisoformat(key['month'] + '-01')
        district, kind = key.get('district_key'), key.get('request_kind')
        require(month in monthly_totals and (district is None or district in district_keys),
                'Unexpected request month or district.')
        require(kind in KINDS, 'Unreviewed request classification.')
        triple = (district, month, kind)
        require(triple not in seen, 'Duplicate request aggregate key.')
        seen.add(triple)
        n, eligible = group['request_count'], group['eligible_closed_requests']
        hours = Decimal(str(group['closure_hours_sum']))
        require(type(n) is int and type(eligible) is int and 0 <= eligible <= n and n > 0,
                'Invalid request counts.')
        require(hours.is_finite() and hours >= 0 and (eligible > 0 or hours == 0),
                'Invalid duration numerator.')
        require(kind == KINDS[0] or (eligible == 0 and hours == 0),
                'Non-adverse duration entered adverse metric.')
        row = observed.setdefault((district, month), dict.fromkeys(COUNTS, 0) |
                                  {'eligible_closed_requests': 0, 'closure_hours_sum': Decimal(0)})
        row[COUNTS[KINDS.index(kind)]] = n
        row['eligible_closed_requests'] += eligible
        row['closure_hours_sum'] += hours
        monthly_totals[month] += n
    for month, expected in coverage.items():
        require(expected is None or monthly_totals[month] == expected,
                'MongoDB monthly count differs from validated source coverage.')
        require(expected is not None or monthly_totals[month] == 0,
                'Requests exist outside certified source coverage.')

    def build(district, month):
        if coverage[month] is None:
            return dict.fromkeys(REQUEST_COLUMNS) | {'requests_coverage_complete': False}
        row = observed.get((district, month), dict.fromkeys(COUNTS, 0) |
                           {'eligible_closed_requests': 0, 'closure_hours_sum': Decimal(0)}).copy()
        n = row['eligible_closed_requests']
        row.update(total_requests=sum(row[c] for c in COUNTS),
                   excluded_from_duration=row['adverse_requests'] - n,
                   mean_closure_hours=row['closure_hours_sum'] / n if n else None,
                   eligible_closed_pct=Decimal(100) * n / row['adverse_requests']
                   if row['adverse_requests'] else None, requests_coverage_complete=True)
        return row

    assigned = {(d, m): build(d, m) for m in months for d in sorted(district_keys)}
    unassigned = [dict(district_key=None, month=m, **build(None, m)) for m in months]
    return assigned, unassigned, monthly_totals


def integrate(pg, groups, months, coverage):
    districts = {d['district_key']: d for d in pg['districts']}
    require(len(districts) == len(pg['districts']) and len(districts) > 0,
            'District reference is empty or duplicated.')
    waste = {}
    for row in pg['waste']:
        key = (row['district_key'], row['month'])
        require(key[0] in districts and key[1] in months and key not in waste,
                'Invalid or duplicated waste key.')
        require(all(row[k] == districts[key[0]][k] for k in ('borough_name', 'district_number')),
                'Waste geography differs from district reference.')
        core = [row[c] for c in ('refuse_tons', 'paper_tons', 'mgp_tons')]
        require(all(v is None or (v.is_finite() and v >= 0) for v in core), 'Invalid tonnage.')
        complete = all(v is not None for v in core)
        recycled = core[1] + core[2] if core[1] is not None and core[2] is not None else None
        collected = sum(core) if complete else None
        share = Decimal(100) * recycled / collected if collected else None
        require(row['core_complete'] == complete and row['paper_mgp_tons'] == recycled
                and row['core_collected_tons'] == collected, 'Reporting view totals differ.')
        require((share is None and row['collection_share_pct'] is None) or
                (share is not None and abs(share - row['collection_share_pct']) < Decimal('1e-12')),
                'Reporting view share differs.')
        waste[key] = row
    assigned, unassigned, totals = request_rows(groups, districts, months, coverage)
    rows = []
    for (district, month), requests in assigned.items():
        source = waste.get((district, month))
        row = dict.fromkeys(MONTHLY_COLUMNS)
        row.update(districts[district], month=month, tonnage_observed=source is not None,
                   core_complete=False, **requests)
        if source:
            row.update({c: source[c] for c in MONTHLY_COLUMNS if c in source})
        rows.append(row)
    inventory = {r['district_key']: r for r in pg['inventory']}
    require(len(inventory) == len(pg['inventory']) and all(k is None or k in districts for k in inventory),
            'Invalid inventory key.')
    snapshot = []
    for district in list(sorted(districts)) + ([None] if None in inventory else []):
        found = inventory.get(district)
        row = {'district_key': district, 'borough_name': districts.get(district, {}).get('borough_name'),
               'listed_records': 0, 'distinct_location_labels': None, 'repeated_label_records': None,
               'reported_paper_bins': None, 'reported_mgp_bins': None}
        if found:
            row.update(found)
            require(row['listed_records'] > 0 and all(row[c] is None or row[c] >= 0 for c in
                    ('reported_paper_bins', 'reported_mgp_bins')), 'Invalid inventory count.')
        row['inventory_coverage'] = ('No listing in this snapshot' if not found else
            'Listed; some bin counts unknown' if row['reported_paper_bins'] is None or
            row['reported_mgp_bins'] is None else 'Listed inventory')
        snapshot.append(row)
    checks = {'districts': len(districts), 'months': len(months), 'grid_rows': len(rows),
              'observed_waste_rows': len(waste),
              'core_complete_rows': sum(r['core_complete'] for r in rows),
              'certified_request_months': sum(n is not None for n in coverage.values()),
              'request_total': sum(totals.values()),
              'unassigned_requests': sum(r['total_requests'] or 0 for r in unassigned),
              'inventory_records': sum(r['listed_records'] for r in snapshot),
              'monthly_request_counts_match_manifest': True,
              'unique_keys_and_one_to_one_join': True, 'view_metrics_match': True}
    require(len(rows) == len(districts) * len(months), 'Grid row count differs.')
    require(sum(r['total_requests'] or 0 for r in rows) + checks['unassigned_requests'] == checks['request_total'],
            'Request totals changed during joining.')
    return rows, unassigned, snapshot, checks


def write_csv(path, rows, columns):
    with path.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction='raise')
        writer.writeheader()
        writer.writerows(rows)  # None -> empty field; zero remains zero.


def refresh_publication_guard(state_path):
    """Phase 6 fail-closed gate. Missing state preserves historical operation.

    Updater readiness alone never authorizes publication. Candidate-manifest
    integration and any BI refresh are a separately approved next milestone.
    """
    state_path = Path(state_path)
    require(not (state_path.parent / 'desktop_hold.json').exists(), 'Desktop refresh hold active.')
    if state_path.exists():
        state = json.loads(state_path.read_text(encoding='utf-8'))
        require(state.get('status') == 'ready' and state.get('postgres_verified') is True
                and state.get('mongo_verified') is True
                and state.get('integration_publication_authorized') is True,
                'Database refresh publication is not authorized.')


def run(settings, mongo_uri, start, end, output=ROOT / 'integration/outputs',
        mongo_database='nyc_waste_management', mongo_collection='service_requests',
        refresh_state=None, managed=None):
    refresh_state = Path(refresh_state or ROOT / 'refresh/database_state/state.json')
    refresh_publication_guard(refresh_state)
    months = months_between(start, end)
    output = Path(output).resolve()
    require(output.is_relative_to(ROOT), 'All outputs must stay inside the project.')
    output.mkdir(parents=True, exist_ok=True)
    lock = output / '.run.lock'
    # Exclusive publication lock; a crash leaves it for explicit recovery.
    with lock.open('x', encoding='utf-8') as handle:
        handle.write(str(os.getpid()))
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
    folder = output / 'runs' / run_id
    phase = 'source_validation'
    receipt = {'status': 'running', 'started_utc': datetime.now(timezone.utc).isoformat(),
               'period_start': str(months[0]), 'period_end_exclusive': str(end),
               'schema_version': 1, 'implementation_sha256': digest(Path(__file__)),
               'database_access': 'direct read-only', 'concurrent_writers_supported': False,
               'postgres_database': settings.get('dbname'), 'mongo_database': mongo_database,
               'mongo_collection': mongo_collection}
    try:
        folder.mkdir(parents=True)
        if managed is None:
            coverage, hashes = verify_sources(ROOT / 'data/clean/manifest.json', months)
            source_root = ROOT
        else:
            coverage, hashes = managed.sources(months)
            source_root = managed.root
            receipt.update(managed.receipt_fields())
        receipt['source_hashes'] = hashes
        save_json(folder / 'queries.json', {'districts_sql': DISTRICT_SQL, 'waste_sql': WASTE_SQL,
            'inventory_sql': INVENTORY_SQL, 'parameters': [str(start), str(end)],
            'mongo_pipeline': monthly_pipeline(start, end),
            'mongo_options': {'allowDiskUse': True, 'collation': {'locale': 'simple'}, 'maxTimeMS': 120000}})
        phase = 'postgres_extraction'
        pg = read_postgres(settings, start, end)
        require(pg['read_only'] == 'on', 'PostgreSQL transaction is not read-only.')
        save_json(folder / 'postgres_result.json', pg)
        phase = 'mongo_extraction'
        groups = read_mongo(mongo_uri, mongo_database, mongo_collection, start, end)
        save_json(folder / 'mongo_result.json', groups)
        if managed is not None:
            managed.validate_extracted(pg, groups)
        phase = 'integration_validation'
        rows, unassigned, inventory, checks = integrate(pg, groups, months, coverage)
        # Detect upstream publication changing during extraction.
        require(all(digest(source_root / name) == h for name, h in hashes.items()), 'Upstream files changed during run.')
        phase = 'output_generation'
        write_csv(folder / 'district_monthly.csv', rows, MONTHLY_COLUMNS)
        write_csv(folder / 'unassigned_monthly.csv', unassigned, UNASSIGNED_COLUMNS)
        write_csv(folder / 'inventory_snapshot.csv', inventory, list(inventory[0]))
        save_json(folder / 'validation.json', checks)
        receipt.update(status='success', completed_utc=datetime.now(timezone.utc).isoformat(),
                       validation=checks, output_sha256={p.name: digest(p) for p in folder.glob('*.csv')})
        save_json(folder / 'run.json', receipt)
        # One atomic pointer publishes the entire validated bundle together.
        pointer = output / ('latest-' + run_id + '.tmp')
        refresh_publication_guard(refresh_state)
        if managed is not None:
            managed.before_publish()
        save_json(pointer, {'run': folder.relative_to(output).as_posix(), 'schema_version': 1,
                            'completed_utc': receipt['completed_utc'], 'output_sha256': receipt['output_sha256']})
        pointer.replace(output / 'latest.json')
        return folder, checks
    except Exception as error:
        receipt.update(status='failed', failed_phase=phase, error_type=type(error).__name__,
                       completed_utc=datetime.now(timezone.utc).isoformat())
        if isinstance(error, ValidationError):
            receipt['validation_error'] = str(error)
        # Driver messages can include credentials/hosts; never persist them.
        if folder.exists():
            save_json(folder / 'run.json', receipt)
        raise RuntimeError('Integration failed in ' + phase + '; see safe run receipt.') from None
    finally:
        lock.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start', required=True, help='First month, YYYY-MM-01')
    parser.add_argument('--end', required=True, help='Exclusive month, YYYY-MM-01')
    parser.add_argument('--output', type=Path, default=ROOT / 'integration/outputs')
    parser.add_argument('--ask-password', action='store_true', help='Prompt privately for PostgreSQL password')
    args = parser.parse_args()
    try:
        require(os.environ.get('PGHOST') and os.environ.get('PGPORT') and os.environ.get('PGDATABASE')
                and os.environ.get('PGUSER') and os.environ.get('MONGODB_URI'),
                'Set PGHOST, PGPORT, PGDATABASE, PGUSER and MONGODB_URI explicitly.')
        settings = {k: os.environ['PG' + k.upper()] for k in ('host', 'port', 'user')}
        settings['dbname'] = os.environ['PGDATABASE']
        if args.ask_password:
            import getpass
            settings['password'] = getpass.getpass('PostgreSQL password: ')
        folder, checks = run(settings, os.environ['MONGODB_URI'], args.start, args.end, args.output,
                             os.environ.get('MONGODB_DATABASE', 'nyc_waste_management'),
                             os.environ.get('MONGODB_COLLECTION', 'service_requests'))
        print(json.dumps({'status': 'success', 'run': str(folder.relative_to(ROOT)), 'validation': checks}, indent=2))
        return 0
    except Exception as error:
        print('Integration stopped (' + type(error).__name__ + '). Check settings or safe run receipt.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
