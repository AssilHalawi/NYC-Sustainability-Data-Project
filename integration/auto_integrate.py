"""Automatic re-integration watcher (Phase 4 extension).

Keeps the integration CSVs in step with the databases without anyone running
integration.py by hand:

* MongoDB: if the server runs as a replica set, a change stream wakes the watcher
  as soon as a request is inserted, updated or deleted. On a standalone server it
  falls back to checking every --interval seconds.
* PostgreSQL: checked every --interval seconds.

Each check reads exactly what integration.py reads (same SQL, same MongoDB
pipeline, read-only) and compares it with the bundle that outputs/latest.json
points to. Only when the data differs does it call integration.run(), so every
new bundle passes the same validation and is published with the same atomic
pointer swap that Power BI already follows. Nothing is written to either database.

Coverage modes:
  live       (default) monthly request counts are certified from the database
             itself, so inserted and deleted requests are accepted. Each bundle's
             run.json records coverage_source = "live_database".
  certified  original behaviour: counts must equal the validated Phase 1
             manifest, so only edits that keep monthly counts are accepted.

The watcher pauses while the Phase 6 refresh workflow or a Power BI Desktop
refresh hold is active, and never runs two integrations at once.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import integration as ig  # noqa: E402  (same folder; reuses every query and check)

ROOT = ig.ROOT
DEFAULT_OUTPUT = ROOT / 'integration/outputs'
DEFAULT_STATE = ROOT / 'integration/auto_integration'
REFRESH_STATE = ROOT / 'refresh/database_state'


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


class Journal:
    """Append-only JSON-lines log plus a small status file. Never stores credentials."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.log_path = self.folder / 'watcher.log'
        self.status_path = self.folder / 'status.json'
        self.status = {}
        if self.status_path.exists():
            try:
                self.status = json.loads(self.status_path.read_text(encoding='utf-8'))
            except ValueError:
                self.status = {}

    def log(self, event, **fields):
        record = {'utc': now(), 'event': event, **fields}
        with self.log_path.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(record, default=str) + '\n')
        print(json.dumps(record, default=str), flush=True)

    def save(self, **fields):
        self.status.update(fields, updated_utc=now())
        temporary = self.status_path.with_suffix('.tmp')
        temporary.write_text(json.dumps(self.status, indent=2, default=str) + '\n', encoding='utf-8')
        temporary.replace(self.status_path)


def single_instance(folder):
    """Hold an OS file lock for the watcher's lifetime (released automatically on exit/crash)."""
    handle = (Path(folder) / '.watcher.lock').open('a+')
    handle.seek(0)
    try:
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise SystemExit('Another auto-integration watcher is already running.') from None
    return handle


def busy_reason(output):
    """Another component owns the data or the pointer right now: wait, never interfere."""
    checks = ((REFRESH_STATE / '.cycle.lock', 'refresh workflow running'),
              (REFRESH_STATE / '.update.lock', 'refresh database update running'),
              (REFRESH_STATE / 'desktop_hold.json', 'Power BI Desktop refresh hold active'),
              (Path(output) / '.run.lock', 'an integration run is in progress (or a crashed run left .run.lock)'))
    for path, reason in checks:
        if path.exists():
            return reason
    try:  # the Phase 6 state must authorise publication (same gate integration.run applies)
        ig.refresh_publication_guard(REFRESH_STATE / 'state.json')
    except ig.ValidationError as error:
        return str(error)
    return None


def normalise(value):
    """Same JSON form integration.save_json writes (Decimals/dates become exact strings)."""
    return json.loads(json.dumps(value, default=ig.json_value))


def same(a, b):
    """Structural equality; floats compared with a tolerance because MongoDB $sum of
    doubles can differ in the last bits between scans of identical data."""
    if isinstance(a, float) or isinstance(b, float):
        return (isinstance(a, (int, float)) and isinstance(b, (int, float))
                and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-6))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b


def fingerprint(snapshot):
    def rounded(value):
        if isinstance(value, float):
            return round(value, 6)
        if isinstance(value, dict):
            return {k: rounded(v) for k, v in value.items()}
        if isinstance(value, list):
            return [rounded(v) for v in value]
        return value
    return hashlib.sha256(json.dumps(rounded(snapshot), sort_keys=True).encode()).hexdigest()


class Settings:
    def __init__(self, args):
        missing = [k for k in ('PGHOST', 'PGPORT', 'PGDATABASE', 'PGUSER', 'MONGODB_URI') if not os.environ.get(k)]
        if missing:
            raise SystemExit('Set ' + ', '.join(missing) + ' (see integration/README.md).')
        self.pg = {'host': os.environ['PGHOST'], 'port': os.environ['PGPORT'],
                   'user': os.environ['PGUSER'], 'dbname': os.environ['PGDATABASE']}
        if args.ask_password:
            import getpass
            self.pg['password'] = getpass.getpass('PostgreSQL password: ')
        self.mongo_uri = os.environ['MONGODB_URI']
        self.mongo_database = os.environ.get('MONGODB_DATABASE', 'nyc_waste_management')
        self.mongo_collection = os.environ.get('MONGODB_COLLECTION', 'service_requests')


class LiveCoverage:
    """Plugs into integration.run(managed=...): request coverage is certified from the
    live collection instead of the Phase 1 manifest. Every other check still applies,
    and a write that lands between counting and extraction fails the run safely."""

    def __init__(self, settings):
        self.settings = settings
        self.root = ROOT

    def sources(self, months):
        from pymongo import MongoClient
        last = months[-1]
        start, end = months[0], last.replace(year=last.year + (last.month == 12), month=last.month % 12 + 1)
        with MongoClient(self.settings.mongo_uri, serverSelectionTimeoutMS=10000,
                         appname='sustainability-auto-integration') as client:
            coll = client[self.settings.mongo_database][self.settings.mongo_collection]
            counts = {row['_id']: row['n'] for row in coll.aggregate([
                {'$match': {'dates.created_local': {'$gte': str(start), '$lt': str(end)}}},
                {'$group': {'_id': {'$substrBytes': ['$dates.created_local', 0, 7]}, 'n': {'$sum': 1}}}],
                allowDiskUse=True, collation={'locale': 'simple'}, maxTimeMS=120000)}
        return {m: counts.get(str(m)[:7]) or None for m in months}, {}

    def receipt_fields(self):
        return {'coverage_source': 'live_database', 'automatic_integration': True}

    def validate_extracted(self, pg, groups):
        return None

    def before_publish(self):
        return None


class Watcher:
    def __init__(self, args, settings, journal):
        self.args, self.settings, self.journal = args, settings, journal
        self.output = Path(args.output).resolve()
        self.start, self.end = args.start, args.end
        self.stream_supported = None

    # ---- bundle helpers -------------------------------------------------------------
    def latest_bundle(self):
        pointer = self.output / 'latest.json'
        if not pointer.exists():
            return None
        folder = self.output / json.loads(pointer.read_text(encoding='utf-8'))['run']
        return folder if (folder / 'run.json').exists() else None

    def period(self):
        if self.start and self.end:
            return self.start, self.end
        bundle = self.latest_bundle()
        if bundle is None:
            raise SystemExit('No published bundle yet: pass --start and --end (YYYY-MM-01).')
        receipt = json.loads((bundle / 'run.json').read_text(encoding='utf-8'))
        return self.start or receipt['period_start'], self.end or receipt['period_end_exclusive']

    # ---- one check ---------------------------------------------------------------------
    def read_snapshot(self, start, end):
        pg = ig.read_postgres(self.settings.pg, start, end)
        groups = ig.read_mongo(self.settings.mongo_uri, self.settings.mongo_database,
                               self.settings.mongo_collection, start, end)
        return normalise({'districts': pg['districts'], 'waste': pg['waste'], 'inventory': pg['inventory']}), \
            normalise(groups)

    def bundle_matches(self, bundle, pg, groups):
        try:
            saved_pg = json.loads((bundle / 'postgres_result.json').read_text(encoding='utf-8'))
            saved_groups = json.loads((bundle / 'mongo_result.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return False
        return same({k: saved_pg.get(k) for k in pg}, pg) and same(saved_groups, groups)

    def check(self, trigger):
        reason = busy_reason(self.output)
        if reason:
            self.journal.log('waiting', trigger=trigger, reason=reason)
            return 'busy'
        start, end = self.period()
        try:
            pg, groups = self.read_snapshot(start, end)
        except Exception as error:  # driver text can contain hosts/credentials: log the type only
            self.journal.log('read_failed', trigger=trigger, error_type=type(error).__name__)
            self.journal.save(last_result='read_failed')
            return 'error'
        bundle = self.latest_bundle()
        if bundle is not None and self.bundle_matches(bundle, pg, groups):
            self.journal.log('up_to_date', trigger=trigger, bundle=bundle.name)
            self.journal.save(last_check_utc=now(), last_result='up_to_date', current_bundle=bundle.name)
            return 'up_to_date'
        state_print = fingerprint([self.args.coverage, start, end, pg, groups])
        if state_print == self.journal.status.get('failed_fingerprint'):
            self.journal.log('unchanged_since_failure', trigger=trigger)
            return 'failed'
        return self.publish(trigger, start, end, state_print)

    def publish(self, trigger, start, end, state_print):
        self.journal.log('change_detected', trigger=trigger, previous_bundle=getattr(self.latest_bundle(), 'name', None))
        managed = LiveCoverage(self.settings) if self.args.coverage == 'live' else None
        existing = {p.name for p in (self.output / 'runs').glob('*')}
        try:
            folder, checks = ig.run(self.settings.pg, self.settings.mongo_uri, start, end, self.output,
                                    self.settings.mongo_database, self.settings.mongo_collection, managed=managed)
        except Exception as error:
            detail = self.failed_receipt(existing)
            if isinstance(error, ig.ValidationError):  # authored without credentials, e.g. refresh guard
                detail.setdefault('validation_error', str(error))
            self.journal.log('integration_rejected', trigger=trigger, error_type=type(error).__name__, **detail)
            # Only a data verdict is final for this exact state; connection/guard problems are retried.
            data_verdict = detail.get('failed_phase') in ('source_validation', 'integration_validation')
            self.journal.save(last_check_utc=now(), last_result='integration_rejected', last_failure=detail,
                              failed_fingerprint=state_print if data_verdict else None)
            return 'failed'
        self.journal.log('published', trigger=trigger, bundle=folder.name, coverage=self.args.coverage,
                         grid_rows=checks.get('grid_rows'), request_total=checks.get('request_total'))
        self.journal.save(last_check_utc=now(), last_result='published', current_bundle=folder.name,
                          last_published_utc=now(), failed_fingerprint=None)
        self.prune()
        self.hook(folder)
        return 'published'

    def failed_receipt(self, existing):
        """Safe receipt of the run this attempt created (none if it was refused before starting)."""
        runs = sorted(p for p in (self.output / 'runs').glob('*/run.json') if p.parent.name not in existing)
        for path in reversed(runs):
            receipt = json.loads(path.read_text(encoding='utf-8'))
            if receipt.get('status') == 'failed':
                return {'bundle': path.parent.name, 'failed_phase': receipt.get('failed_phase'),
                        'validation_error': receipt.get('validation_error')}
        return {}

    def prune(self):
        """Keep the newest --keep automatic bundles; never touch manual/managed ones or the live one."""
        if self.args.keep <= 0:
            return
        live = self.latest_bundle()
        automatic = []
        for receipt_path in sorted((self.output / 'runs').glob('*/run.json')):
            try:
                receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
            except ValueError:
                continue
            if receipt.get('automatic_integration'):
                automatic.append(receipt_path.parent)
        for folder in automatic[:-self.args.keep]:
            if live is not None and folder.resolve() == live.resolve():
                continue
            for item in folder.iterdir():
                item.unlink()
            folder.rmdir()
            self.journal.log('pruned', bundle=folder.name)

    def hook(self, folder):
        """Optional command run after each publication, e.g. a Power BI Desktop refresh."""
        if not self.args.on_publish:
            return
        env = dict(os.environ, AUTO_INTEGRATION_RUN=str(folder), AUTO_INTEGRATION_OUTPUT=str(self.output))
        env.pop('PGPASSWORD', None)
        try:
            result = subprocess.run(self.args.on_publish, shell=True, env=env, timeout=self.args.hook_timeout)
            self.journal.log('hook_finished', exit_code=result.returncode)
        except subprocess.TimeoutExpired:
            self.journal.log('hook_timeout', seconds=self.args.hook_timeout)

    # ---- loop ----------------------------------------------------------------------------
    def change_stream(self):
        """Open a change stream; standalone servers do not support them (polling then covers MongoDB)."""
        if self.args.no_change_stream or self.stream_supported is False:
            return None, None
        from pymongo import MongoClient
        from pymongo.errors import OperationFailure, PyMongoError
        client = None
        try:
            client = MongoClient(self.settings.mongo_uri, serverSelectionTimeoutMS=10000,
                                 appname='sustainability-auto-integration-watch')
            stream = client[self.settings.mongo_database][self.settings.mongo_collection].watch(max_await_time_ms=1000)
            if self.stream_supported is not True:
                self.journal.log('change_stream_open')
            self.stream_supported = True
            return client, stream
        except PyMongoError as error:
            if client is not None:
                client.close()
            if isinstance(error, OperationFailure) and self.stream_supported is None:
                self.stream_supported = False  # e.g. standalone server: stop retrying
            self.journal.log('change_stream_unavailable', error_type=type(error).__name__,
                             fallback='polling every %s s' % self.args.interval)
            return None, None

    def run_forever(self):
        self.stream_supported = None
        client, stream = self.change_stream()
        self.journal.log('started', mode='change stream + polling' if stream else 'polling',
                         interval_seconds=self.args.interval, coverage=self.args.coverage,
                         output=str(self.output.relative_to(ROOT)))
        self.check('startup')
        last = time.monotonic()
        while True:
            triggered = False
            if stream is not None:
                try:
                    if stream.try_next() is not None:
                        triggered = True
                        quiet_since = time.monotonic()
                        while time.monotonic() - quiet_since < self.args.settle:  # let bulk writes finish
                            if stream.try_next() is not None:
                                quiet_since = time.monotonic()
                except Exception as error:
                    self.journal.log('change_stream_lost', error_type=type(error).__name__)
                    try:
                        client.close()
                    except Exception:
                        pass
                    client, stream = None, None
            else:
                time.sleep(1)
                if not self.args.no_change_stream and time.monotonic() - last >= self.args.interval:
                    client, stream = self.change_stream()  # retry, e.g. after MongoDB restarted
            if triggered:
                self.check('mongodb_change')
                last = time.monotonic()
            elif time.monotonic() - last >= self.args.interval:
                self.check('scheduled_poll')
                last = time.monotonic()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--interval', type=int, default=60, help='Seconds between polls (default 60)')
    parser.add_argument('--settle', type=int, default=10,
                        help='Seconds without MongoDB events before integrating (default 10)')
    parser.add_argument('--coverage', choices=['live', 'certified'], default='live')
    parser.add_argument('--start', help='First month YYYY-MM-01 (default: same as the current bundle)')
    parser.add_argument('--end', help='Exclusive month YYYY-MM-01 (default: same as the current bundle)')
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--state-dir', type=Path, default=DEFAULT_STATE)
    parser.add_argument('--keep', type=int, default=20,
                        help='Automatic bundles to keep; older automatic ones are removed (0 = keep all)')
    parser.add_argument('--on-publish', help='Command to run after each new bundle (e.g. Power BI refresh)')
    parser.add_argument('--hook-timeout', type=int, default=900)
    parser.add_argument('--no-change-stream', action='store_true', help='Poll only')
    parser.add_argument('--once', action='store_true', help='Run a single check and exit')
    parser.add_argument('--ask-password', action='store_true', help='Prompt once for the PostgreSQL password')
    args = parser.parse_args()
    if not Path(args.output).resolve().is_relative_to(ROOT):
        raise SystemExit('--output must stay inside the project (Power BI reads integration/outputs).')
    settings = Settings(args)
    journal = Journal(args.state_dir)
    lock = single_instance(args.state_dir)  # noqa: F841  (held until exit)
    watcher = Watcher(args, settings, journal)

    def stop(*_):
        raise KeyboardInterrupt
    if hasattr(signal, 'SIGTERM'):
        signal.signal(signal.SIGTERM, stop)  # e.g. service manager / kill: stop cleanly between checks
    try:
        if args.once:
            return 0 if watcher.check('manual') in ('up_to_date', 'published') else 1
        watcher.run_forever()
    except KeyboardInterrupt:
        journal.log('stopped')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
