"""Versioned acquisition/preparation only. No databases, reporting or scheduling.

Full acquisition requires an explicit CLI --acquire. The default CLI shows help.
An interrupted run is retained as failed; retry starts a new immutable run using
the last successful parent. No partial page is used as a successful checkpoint.
"""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone, date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from email.utils import parsedate_to_datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid
from zoneinfo import ZoneInfo

import requests
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]

def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj

acquisition = module('historical_acquisition', ROOT/'acquisition/extract_311.py')
cleaners = module('shared_cleaners', ROOT/'cleaning/cleaning_functions.py')
mapping = module('existing_mapping', ROOT/'mongodb/load.py')
DATASETS = {'tonnage': 'ebb7-mvp5', 'bins': 'sxx4-xhzg', '311': 'erm2-nwe9'}
HISTORICAL_311_CHECKPOINT = '2026-11-25T21:28:12.853966+00:00'
HISTORICAL_END = '2026-11-01'

class ValidationError(ValueError):
    pass

def require(condition, message):
    if not condition:
        raise ValidationError(message)

def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)

def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

def atomic(path, value):
    path = Path(path)
    temp = path.with_suffix(path.suffix+'.tmp')
    with temp.open('w', encoding='utf-8') as stream:
        stream.write(canonical(value)+'\n'); stream.flush(); os.fsync(stream.fileno())
    os.replace(temp, path)

def quote(value):
    return "'"+str(value).replace("'", "''")+"'"

def utc(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00')) if isinstance(value, str) else value
    require(result.tzinfo is not None, 'UTC boundary must include an offset')
    return result.astimezone(timezone.utc)

def stamp(value):
    return utc(value).isoformat(timespec='milliseconds').replace('+00:00', 'Z')

def project_path(root, relative):
    path = (root/relative).resolve()
    require(path.is_relative_to(root.resolve()), 'Path outside project')
    return path

class Client:
    """Serial SODA2 reads. Never log headers or exception text containing tokens."""
    def __init__(self, folder, attempts=3, timeout=(15, 60), max_requests=20000,
                 max_bytes=32*1024*1024, direct=False, session=None, sleep=time.sleep):
        self.folder = Path(folder); self.folder.mkdir(parents=True, exist_ok=True)
        self.session = session or requests.Session()
        self.session.trust_env = not direct
        self.session.headers['Accept'] = 'application/json'
        token = os.environ.get('SOCRATA_APP_TOKEN')
        if token:
            self.session.headers['X-App-Token'] = token
        self.attempts, self.timeout = attempts, timeout
        self.remaining, self.max_bytes, self.sleep = max_requests, max_bytes, sleep
        self.events = []

    def read(self, name, params=None, metadata=False):
        ds = DATASETS[name]
        url = 'https://data.cityofnewyork.us/'+('api/views/'+ds+'.json' if metadata else 'resource/'+ds+'.json')
        for attempt in range(self.attempts):
            require(self.remaining > 0, 'Request budget exhausted')
            self.remaining -= 1
            event = dict(dataset=name, url=url, params=params, attempt=attempt+1,
                         started_utc=stamp(datetime.now(timezone.utc)))
            response = None
            retry = False
            try:
                response = self.session.get(url, params=params, timeout=self.timeout, stream=True)
                event['status'] = response.status_code
                if response.status_code == 429 or 500 <= response.status_code < 600:
                    retry = True
                    raise requests.HTTPError()
                response.raise_for_status()
                body = bytearray()
                for chunk in response.iter_content(65536):
                    body.extend(chunk)
                    require(len(body) <= self.max_bytes, 'Response byte limit exceeded')
                data = json.loads(body, parse_constant=lambda _: (_ for _ in ()).throw(ValidationError('Nonfinite JSON')))
                require(isinstance(data, dict if metadata else list), 'Unexpected response shape')
                filename = f'{len(self.events):06}.json'
                (self.folder/filename).write_bytes(body)
                event.update(file=filename, bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
                return data
            except (requests.RequestException, ValueError) as error:
                event['error_type'] = type(error).__name__
                retry = retry or isinstance(error, (requests.Timeout, requests.ConnectionError))
                if not retry or attempt+1 == self.attempts:
                    raise ValidationError('API request failed; see safe request receipt') from None
                wait = 2**(attempt+1)
                header = response.headers.get('Retry-After') if response is not None else None
                if header:
                    try:
                        wait = float(header) if header.isdigit() else (parsedate_to_datetime(header)-datetime.now(timezone.utc)).total_seconds()
                    except (ValueError, TypeError, OverflowError):
                        pass
                # Do not retry before a long server-requested delay. Defer the run.
                require(wait <= 120, 'Retry-After exceeds bounded wait; defer run')
                event['retry_wait_seconds'] = max(0, wait)
                self.sleep(max(0, wait))
            finally:
                if response is not None:
                    response.close()
                event['finished_utc'] = stamp(datetime.now(timezone.utc))
                self.events.append(event)
                with (self.folder/'requests.jsonl').open('a', encoding='utf-8') as stream:
                    stream.write(canonical(event)+'\n')

def schema(meta):
    return {c['fieldName']:c['dataTypeName'] for c in meta['columns']}

def count(client, name, where):
    rows = client.read(name, {'$select':'count(*) as n', '$where':where})
    require(len(rows)==1, 'Invalid count result')
    return int(rows[0]['n'])

def after_clause(fields, values):
    return '('+' OR '.join('('+' AND '.join([*(f'{f} = {quote(v)}' for f,v in zip(fields[:i],values[:i])),
                                                  f'{fields[i]} > {quote(values[i])}'])+')' for i in range(len(fields)))+')'

def pages(client, name, where, fields, size=1000, max_pages=20000, expected=None):
    """Validated keyset pages; never treat a row/page limit as completion."""
    require(1 <= size <= 50000 and max_pages > 0, 'Invalid page limits')
    previous = None; total = 0
    for _ in range(max_pages):
        query = where if previous is None else f'({where}) AND {after_clause(fields, previous)}'
        rows = client.read(name, {'$select':'*, :updated_at', '$where':query,
                                  '$order':','.join(f+' ASC' for f in fields), '$limit':size})
        require(len(rows)<=size, 'Oversized page')
        for record in rows:
            values = tuple(record.get(f) for f in fields)
            require(all(isinstance(v,str) and v for v in values), 'Missing cursor field')
            key = tuple(utc(v) if f==':updated_at' else v for f,v in zip(fields,values))
            prior_key = None if previous is None else tuple(utc(v) if f==':updated_at' else v for f,v in zip(fields,previous))
            require(prior_key is None or key > prior_key, 'Duplicate or unordered pagination key')
            previous = values; total += 1
            yield record
        if len(rows)<size:
            require(expected is None or total==expected, 'Incomplete download/count mismatch')
            return
    raise ValidationError('Page budget reached before completion')

def public(record):
    return {k:v for k,v in record.items() if k not in {':id',':updated_at',':created_at'}}

def identity(name, record):
    if name=='311':
        require(isinstance(record.get('unique_key'),str) and record['unique_key'], 'Invalid string request ID')
        return record['unique_key']
    if name=='tonnage':
        # Normalize identifiers only; preserve original measurements in payload.
        import re
        month=re.fullmatch(r'(\d{4})\s*[/\-]\s*(\d{1,2})(?:-01)?',str(record.get('month','')).strip())
        district=cleaners.district_key(record.get('borough'),record.get('communitydistrict'))
        require(month is not None and district is not None,'Invalid tonnage business key')
        require(1<=int(month[2])<=12,'Invalid month')
        return canonical([district,f'{month[1]}-{int(month[2]):02}-01'])
    return canonical(record)  # Inventory is a multiset, not unique sites.

def records(paths):
    for path in paths:
        if path.suffix=='.csv':
            import csv
            with path.open(encoding='utf-8-sig',newline='') as stream:
                for row in csv.DictReader(stream):
                    yield {k.lower().replace(' ','_'):v for k,v in row.items()}
        else:
            with path.open(encoding='utf-8') as stream:
                for line in stream:
                    yield json.loads(line)

def historical(root):
    return {name:[str(p.relative_to(root)).replace('\\','/') for p in paths] for name,paths in {
        'tonnage':[root/'data/raw/waste_tonnage.csv'], 'bins':[root/'data/raw/recycling_bins.csv'],
        '311':sorted((root/'data/raw/service_requests').glob('????-??.jsonl'))}.items()}

def historical_state(root):
    """Validated Phase 1 data as the initial incremental acquisition baseline."""
    clean=json.loads((root/'data/clean/manifest.json').read_text(encoding='utf-8'))
    receipt=ROOT/'acquisition/outputs/acquisition_receipt.json'
    history=ROOT/'acquisition/outputs/query_history.jsonl'
    acquired=json.loads(receipt.read_text(encoding='utf-8'))
    require(acquired['scope_hash']==acquisition.scope_hash(),'Historical acquisition scope differs')
    if root.resolve()==ROOT.resolve():
        require(acquired['rows']==clean['311']['rows'],'Historical acquisition row count differs')
    events=[json.loads(line) for line in history.read_text(encoding='utf-8').splitlines()]
    require(any(e.get('utc')==HISTORICAL_311_CHECKPOINT and e.get('status')==200 for e in events),
            'Historical modification checkpoint evidence missing')
    files={};records={}
    for name,stem in [('tonnage','waste_tonnage.csv'),('bins','recycling_bins.csv')]:
        entry={'raw':'data/raw/'+stem,'clean':'data/clean/'+stem,'rows':clean[name]['rows'],'month':None,'format':'csv'}
        for kind in ['raw','clean']:
            path=root/entry[kind];entry[kind+'_sha256']=digest(path);entry[kind+'_bytes']=path.stat().st_size
        files[name]=[entry];records[name]=entry['rows']
    files['311']=[];monthly={}
    for part in clean['311']['partitions']:
        entry={'raw':f"data/raw/service_requests/{part['month']}.jsonl",
               'clean':f"data/clean/service_requests/{part['month']}.jsonl",
               'rows':part['rows'],'month':part['month'],'format':'historical_jsonl'}
        for kind in ['raw','clean']:
            path=root/entry[kind];entry[kind+'_sha256']=digest(path);entry[kind+'_bytes']=path.stat().st_size
        files['311'].append(entry);monthly[part['month']]=part['rows']
    records['311']=sum(monthly.values())
    return {'files':files,'records':records,'monthly_controls':monthly,
            'watermark_utc':stamp(utc(HISTORICAL_311_CHECKPOINT)),
            'acquisition_end_exclusive':HISTORICAL_END,'reporting_end_exclusive':HISTORICAL_END,
            'checkpoint_source':{'query_history':'acquisition/outputs/query_history.jsonl',
                'query_history_sha256':digest(history),'receipt':'acquisition/outputs/acquisition_receipt.json',
                'receipt_sha256':digest(receipt)},'coverage_gap_start_utc':stamp(utc(HISTORICAL_311_CHECKPOINT))}

def normalized_tonnage_map(items):
    """Batch existing cleaning rules so harmless CSV/API formatting compares equal."""
    items=list(items);records=[json.loads(payload) for _,payload in items]
    frame=cleaners.clean_tonnage(records)
    require(len(frame)==len(records) and not frame.invalid_month.any() and not frame.invalid_measurement.any()
            and frame.district_key.notna().all(),'Invalid tonnage comparison row')
    values=json.loads(frame.to_json(orient='records',date_format='iso',double_precision=15))
    return {key:value for (key,_),value in zip(items,values)}

def tonnage_equal(old_payload,new_payload,old_clean,new_clean):
    """Treat added API decimal precision as formatting, while retaining real changes."""
    if old_clean==new_clean:return True
    old_raw=json.loads(old_payload)
    for field in old_clean:
        if old_clean.get(field)==new_clean.get(field):continue
        if field not in cleaners.TON_FIELDS:return False
        try:
            source=Decimal(str(old_raw[field]));old=Decimal(str(old_clean[field]));new=Decimal(str(new_clean[field]))
            quantum=Decimal(1).scaleb(source.as_tuple().exponent)
        except (KeyError,TypeError,InvalidOperation):
            return False
        if new.quantize(quantum,rounding=ROUND_HALF_UP)!=old:return False
    return True

def tonnage_comparison(db):
    old_payload=dict(db.execute('SELECT key,payload FROM old WHERE dataset=? ORDER BY key',('tonnage',)))
    new_payload=dict(db.execute('SELECT key,payload FROM incoming WHERE dataset=? ORDER BY key',('tonnage',)))
    old=normalized_tonnage_map(old_payload.items());incoming=normalized_tonnage_map(new_payload.items())
    changed={key for key,value in incoming.items() if key in old and
             not tonnage_equal(old_payload[key],new_payload[key],old[key],value)}
    return dict(new=sum(key not in old for key in incoming),modified=len(changed),
                unchanged=sum(key in old and key not in changed for key in incoming),
                potentially_removed=sum(key not in incoming for key in old)),changed

def ingest(db, table, name, source, allowed):
    n=0
    for supplied in source:
        row=public(supplied)
        require(set(row)<=set(allowed), 'Unknown public field requires schema review')
        key=identity(name,row)
        if name=='bins':
            key += '#'+str(n)
        try:
            db.execute(f'INSERT INTO {table} VALUES (?,?,?)',(name,key,canonical(row)))
        except sqlite3.IntegrityError:
            raise ValidationError('Duplicate input business key') from None
        n+=1
    return n

def changes(db, name, full):
    old=dict(db.execute('SELECT key,payload FROM old WHERE dataset=?',(name,))) if name=='bins' else None
    if name=='bins':
        a=Counter(old.values()); b=Counter(p for p, in db.execute('SELECT payload FROM incoming WHERE dataset=?',(name,)))
        return dict(new=sum((b-a).values()), modified=0, unchanged=sum((a&b).values()), potentially_removed=sum((a-b).values()))
    if name=='tonnage':
        return tonnage_comparison(db)[0]
    sql=' FROM incoming i LEFT JOIN old o ON i.dataset=o.dataset AND i.key=o.key WHERE i.dataset=?'
    new=db.execute('SELECT count(*)'+sql+' AND o.key IS NULL',(name,)).fetchone()[0]
    modified=db.execute('SELECT count(*)'+sql+' AND o.key IS NOT NULL AND i.payload<>o.payload',(name,)).fetchone()[0]
    same=db.execute('SELECT count(*)'+sql+' AND i.payload=o.payload',(name,)).fetchone()[0]
    removed=db.execute('SELECT count(*) FROM old o LEFT JOIN incoming i ON i.dataset=o.dataset AND i.key=o.key WHERE o.dataset=? AND i.key IS NULL',(name,)).fetchone()[0] if full else 0
    if not full:
        same += db.execute('SELECT count(*) FROM old WHERE dataset=?',(name,)).fetchone()[0]-modified-same
    return dict(new=new,modified=modified,unchanged=same,potentially_removed=removed)

def write_prepared(db, root, raw, clean, reusable_311=None, dirty_311=None):
    outputs={}; stats={}; months=Counter(); ton_months={}
    for name, cleaner in [('tonnage',cleaners.clean_tonnage),('bins',cleaners.clean_bins),('311',cleaners.clean_311)]:
        outputs[name]=[] if name!='311' else [dict(e) for e in (reusable_311 or []) if e['month'] not in (dirty_311 or set())]
        stats[name]=sum(e['rows'] for e in outputs[name])
        # Complete inventory must be cleaned together to flag repeated listings.
        chunk_size=100000 if name=='bins' else 5000
        cursor=db.execute('SELECT payload FROM current WHERE dataset=? ORDER BY key',(name,))
        handles={}
        try:
            while True:
                batch=cursor.fetchmany(chunk_size)
                if not batch: break
                rows=[json.loads(r[0]) for r in batch]
                if name=='311' and dirty_311 is not None:
                    rows=[r for r in rows if r['created_date'][:7] in dirty_311]
                    if not rows:continue
                frame=cleaner(rows)
                require(len(frame)==len(rows), 'Cleaner changed record count')
                if name=='tonnage':
                    require(not frame.invalid_month.any() and not frame.invalid_measurement.any() and frame.district_key.notna().all(),'Invalid tonnage candidate')
                    for r in frame.to_dict('records'):
                        key=(r['district_key'],r['month'].strftime('%Y-%m'))
                        require(key not in ton_months,'Duplicate cleaned district/month')
                        ton_months[key]=all(pd.notna(r[k]) for k in cleaners.TON_FIELDS[:3])
                elif name=='bins':
                    require(not frame.invalid_bin_count.any() and frame.site_type.notna().all() and frame.site_location.notna().all(),'Invalid inventory candidate')
                else:
                    require(not frame.input_invalid.any() and not frame.request_kind.eq('unclassified_review').any(),'Invalid/unclassified request candidate')
                prepared=json.loads(frame.to_json(orient='records',date_format='iso',double_precision=15,force_ascii=False))
                for original, converted in zip(rows,prepared):
                    label=converted['created_date'][:7] if name=='311' else name
                    if label not in handles:
                        rp=raw/(label+'.jsonl'); cp=clean/(label+'.jsonl')
                        handles[label]=(rp.open('x',encoding='utf-8'), cp.open('x',encoding='utf-8'),rp,cp)
                        outputs[name].append({'raw':rp.relative_to(root).as_posix(),'clean':cp.relative_to(root).as_posix(),'month':label if name=='311' else None,'rows':0})
                    rh,ch,rp,cp=handles[label]
                    if name=='311':
                        # Pure reversible mapping validation: no MongoClient is constructed.
                        mapping.transform_record(converted,cp.relative_to(root).as_posix(),months[label]+1)
                        months[label]+=1
                    rh.write(canonical(original)+'\n'); ch.write(canonical(converted)+'\n')
                    stats[name]+=1
                    next(p for p in outputs[name] if p['raw']==rp.relative_to(root).as_posix())['rows']+=1
        finally:
            for rh,ch,_,_ in handles.values():
                rh.close(); ch.close()
        for entry in outputs[name]:
            for kind in ['raw','clean']:
                path=root/entry[kind]; entry[kind+'_sha256']=digest(path);entry[kind+'_bytes']=path.stat().st_size
    return outputs,stats,months,ton_months

def validated_end(previous, requested, ton_months, certified, now):
    current=date.fromisoformat(previous); stop=date.fromisoformat(requested)
    require(current.day==stop.day==1 and current<=stop,'Invalid whole-month reporting bounds')
    while current<stop:
        label=current.strftime('%Y-%m')
        keys={d for (d,m),complete in ton_months.items() if m==label and complete}
        if current>=now.astimezone(ZoneInfo('America/New_York')).date().replace(day=1) or keys!=cleaners.DISTRICTS or label not in certified:
            break
        current=date(current.year+(current.month==12),current.month%12+1,1)
    return current.isoformat()

def run(client, root=ROOT, now=None, end=None, force_full=False, page_size=1000):
    """Complete run or retain failed/review candidate. No removal-approval bypass."""
    root=Path(root).resolve(); now=utc(now or datetime.now(timezone.utc))
    end=end or now.astimezone(ZoneInfo('America/New_York')).date().replace(day=1).isoformat()
    require(date.fromisoformat(end).day==1 and '2026-11-01'<=end<=now.astimezone(ZoneInfo('America/New_York')).date().replace(day=1).isoformat(),'Invalid acquisition end')
    base=root/'refresh'; base.mkdir(exist_ok=True)
    pointer=base/'latest_acquisition.json'; lock=base/'.acquisition.lock'
    with lock.open('x') as stream: stream.write(canonical({'pid':os.getpid(),'started_utc':stamp(now)}))
    run_id=now.strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:8]
    out=base/'outputs'/run_id; out.mkdir(parents=True)
    raw=root/'data/raw/refresh'/run_id; clean=root/'data/clean/refresh'/run_id
    raw.mkdir(parents=True); clean.mkdir(parents=True)
    report=dict(status='running',run_id=run_id,started_utc=stamp(now),schema_version=1,
                reporting_start='2022-01-01',acquisition_end_exclusive=end,databases_accessed=False)
    if hasattr(client,'folder'):
        report['http_evidence_directory']=client.folder.resolve().relative_to(root).as_posix()
    try:
        state=json.loads(pointer.read_text()) if pointer.exists() else None
        parent=None
        if state:
            mp=project_path(root,state['manifest']); require(digest(mp)==state['sha256'],'Parent manifest hash mismatch')
            parent=json.loads(mp.read_text()); require(parent['status']=='success','Invalid parent state')
            require(end>=parent['acquisition_end_exclusive'] and now>=utc(parent['watermark_utc']),'Acquisition bounds cannot move backward')
            require(parent['scope_sha256']==acquisition.scope_hash(),'Scope changed; explicit review required')
            for entries in parent['files'].values():
                for entry in entries:
                    for kind in ['raw','clean']:
                        require(digest(project_path(root,entry[kind]))==entry[kind+'_sha256'],'Parent data hash mismatch')
        baseline=parent or historical_state(root)
        full=force_full
        report.update(mode='manual_full_reconciliation' if full else 'incremental',parent=state,
                      baseline='candidate' if parent else 'validated_historical',
                      initial_checkpoint_utc=None if parent else baseline['watermark_utc'],
                      checkpoint_coverage_gap='Changes/deletions before the initial overlap may be undetected' if not parent else None,
                      scope_sha256=acquisition.scope_hash(),code_sha256={str(p.relative_to(ROOT)):digest(p) for p in [Path(__file__),ROOT/'cleaning/cleaning_functions.py',ROOT/'mongodb/load.py',ROOT/'acquisition/extract_311.py']})
        atomic(out/'run.json',report)
        prior_paths={n:[e['raw'] for e in es] for n,es in baseline['files'].items()}
        input_hashes={p:digest(project_path(root,p)) for paths in prior_paths.values() for p in paths}
        report['input_sha256']=input_hashes
        expected_schema={n:schema(json.loads((ROOT/'acquisition/outputs'/f'metadata_{n}.json').read_text())) for n in DATASETS}
        metas={n:client.read(n,metadata=True) for n in DATASETS}
        require(all(schema(metas[n])==expected_schema[n] for n in DATASETS),'Public schema changed; review required')
        scratch=project_path(root,'.cache/refresh/'+run_id+'.sqlite')
        scratch.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(scratch)) as db:
            for table in ['old','incoming','current']:
                db.execute(f'CREATE TABLE {table}(dataset TEXT,key TEXT,payload TEXT,PRIMARY KEY(dataset,key)) WITHOUT ROWID')
            for name,paths in prior_paths.items():
                ingest(db,'old',name,records([project_path(root,p) for p in paths]),expected_schema[name])
            bounds={}
            for name in DATASETS:
                where='1=1'
                fields=['month','borough','communitydistrict']
                if name=='311':
                    where=f"({acquisition.predicate()}) AND created_date >= '2022-01-01T00:00:00' AND created_date < {quote(end+'T00:00:00')}"
                    all_where=where
                    if full:
                        require(count(client,name,where+' AND :updated_at IS NULL')==0,'Null modification timestamp requires full-source review')
                    fields=['unique_key'] if full else [':updated_at','unique_key']
                    if not full:
                        lower=stamp(utc(baseline['watermark_utc'])-timedelta(days=7))
                        # Keep modification pagination separate from newly eligible
                        # months. A :updated_at cursor cannot certify a complete
                        # creation month when source update ordering changes.
                        prior_end=min(baseline['acquisition_end_exclusive'],end)
                        modified_where=where+f" AND created_date < {quote(prior_end+'T00:00:00')} AND :updated_at >= {quote(lower)} AND :updated_at < {quote(stamp(now))}"
                        ingest(db,'incoming',name,pages(client,name,modified_where,[':updated_at','unique_key'],page_size),expected_schema[name])
                        new_months=[]; start=date.fromisoformat(prior_end); stop=date.fromisoformat(end)
                        while start<stop:
                            nxt=date(start.year+(start.month==12),start.month%12+1,1)
                            month_where=where+f" AND created_date >= {quote(start.isoformat()+'T00:00:00')} AND created_date < {quote(nxt.isoformat()+'T00:00:00')}"
                            expected=count(client,name,month_where)
                            ingest(db,'incoming',name,pages(client,name,month_where,['created_date','unique_key'],page_size,expected=expected),expected_schema[name])
                            new_months.append({'month':start.strftime('%Y-%m'),'rows':expected})
                            start=nxt
                        bounds=dict(lower_inclusive=lower,upper_exclusive=stamp(now),complete_new_months=new_months)
                        continue
                # Socrata may time out while evaluating count(*) over the long
                # approved 311 predicate plus :updated_at. Incremental 311 is
                # therefore certified by keyset order, a final short page, a
                # fixed upper timestamp and unchanged dataset revision. Complete
                # snapshots retain exact before/after count reconciliation.
                incremental_311 = name=='311' and not full
                before=None if incremental_311 else count(client,name,where)
                require(before is None or before>0 or name=='311','Unexpected empty complete structured snapshot')
                if name=='bins':
                    require(before<=100000,'Inventory exceeds single-response bound')
                    data=client.read(name,{'$select':'*', '$where':where, '$order':'dsny_zone,dsny_district,site_location,site_type,partner,paper_bins,mgp_bins','$limit':before+1})
                    require(len(data)==before,'Incomplete inventory')
                    incoming=iter(data)
                else:
                    incoming=pages(client,name,where,fields,page_size,expected=before)
                ingest(db,'incoming',name,incoming,expected_schema[name])
                if before is not None:
                    require(count(client,name,where)==before,'Source count changed during acquisition')
            tonnage_summary,tonnage_changed=tonnage_comparison(db)
            report['changes']={n:(tonnage_summary if n=='tonnage' else changes(db,n,n!='311' or full)) for n in DATASETS}
            removed=sum(c['potentially_removed'] for c in report['changes'].values())
            with (out/'change_plan.jsonl').open('x',encoding='utf-8') as stream:
                for name,key,old_payload,new_payload in db.execute('SELECT i.dataset,i.key,o.payload,i.payload FROM incoming i LEFT JOIN old o ON i.dataset=o.dataset AND i.key=o.key WHERE i.dataset<>\'bins\' AND (o.key IS NULL OR i.payload<>o.payload)'):
                    if name=='tonnage' and old_payload is not None and key not in tonnage_changed:continue
                    stream.write(canonical({'dataset':name,'key':key,'change':'new' if old_payload is None else 'modified',
                        'before_sha256':hashlib.sha256(old_payload.encode()).hexdigest() if old_payload else None,
                        'after_sha256':hashlib.sha256(new_payload.encode()).hexdigest()})+'\n')
                old_bins=Counter(r[0] for r in db.execute("SELECT payload FROM old WHERE dataset='bins'"))
                new_bins=Counter(r[0] for r in db.execute("SELECT payload FROM incoming WHERE dataset='bins'"))
                for kind,diff in [('new',new_bins-old_bins),('potentially_removed',old_bins-new_bins)]:
                    for payload,n in diff.items():
                        stream.write(canonical({'dataset':'bins','change':kind,'row':json.loads(payload),'occurrences':n,'approval':'required' if kind=='potentially_removed' else None})+'\n')
            # Retain old missing records until manual review, never silently remove them.
            db.execute('INSERT INTO current SELECT * FROM old')
            for name in DATASETS:
                if name=='bins':
                    db.execute('DELETE FROM current WHERE dataset=?',(name,))
                db.execute('INSERT OR REPLACE INTO current SELECT * FROM incoming WHERE dataset=?',(name,))
            if full or report['changes']['tonnage']['potentially_removed']:
                # Save IDs only, never public incident addresses. No target deletion occurs.
                with (out/'removal_candidates.jsonl').open('x',encoding='utf-8') as stream:
                    for name,key in db.execute('SELECT o.dataset,o.key FROM old o LEFT JOIN incoming i ON o.dataset=i.dataset AND o.key=i.key WHERE i.key IS NULL AND o.dataset<>\'bins\''):
                        if name=='311' and not full:continue
                        stream.write(canonical({'dataset':name,'key':key,'approval':'required'})+'\n')
            dirty=set()
            for old_payload,new_payload in db.execute("SELECT o.payload,i.payload FROM incoming i LEFT JOIN old o ON o.dataset=i.dataset AND o.key=i.key WHERE i.dataset='311' AND (o.key IS NULL OR o.payload<>i.payload)"):
                if old_payload:dirty.add(json.loads(old_payload)['created_date'][:7])
                dirty.add(json.loads(new_payload)['created_date'][:7])
            files,stats,month_counts,ton_months=write_prepared(db,root,raw,clean,baseline['files']['311'],dirty)
            # Only newly admitted months require live full-month controls. Historical
            # months retain their validated baseline counts and receive delta updates.
            monthly_controls=dict(baseline['monthly_controls']);certified=list(monthly_controls)
            start=date.fromisoformat(baseline['acquisition_end_exclusive']); stop=date.fromisoformat(end)
            while start<stop:
                nxt=date(start.year+(start.month==12),start.month%12+1,1); label=start.strftime('%Y-%m')
                where=f"({acquisition.predicate()}) AND created_date >= {quote(start.isoformat()+'T00:00:00')} AND created_date < {quote(nxt.isoformat()+'T00:00:00')}"
                observed=count(client,'311',where);monthly_controls[label]=observed
                if observed==month_counts[label]: certified.append(label)
                start=nxt
            require(all(monthly_controls[m]==next(e['rows'] for e in files['311'] if e['month']==m) for m in monthly_controls
                        if m>=baseline['acquisition_end_exclusive'][:7]),'New monthly request count mismatch')
            after={n:client.read(n,metadata=True) for n in DATASETS}
            require(all((schema(after[n]),after[n].get('rowsUpdatedAt'))==(schema(metas[n]),metas[n].get('rowsUpdatedAt')) for n in DATASETS),'Source revision changed; candidate not certified')
            require(all(digest(project_path(root,p))==h for p,h in input_hashes.items()),'Parent inputs changed during run')
            previous_end=baseline['reporting_end_exclusive']
            report.update(status='review_required' if removed else 'success',files=files,records=stats,
                watermark_utc=stamp(now),last_full_reconciliation_utc=stamp(now) if full else baseline.get('last_full_reconciliation_utc'),
                reporting_end_exclusive=validated_end(previous_end,end,ton_months,certified,now),
                acquisition_bounds=bounds,monthly_controls=monthly_controls,source_revisions={n:metas[n].get('rowsUpdatedAt') for n in DATASETS},
                completed_utc=stamp(datetime.now(timezone.utc)),removals_approved=False,loadable=not bool(removed),
                note='Candidate only; acquisition watermark is not a database-applied watermark')
            if hasattr(client,'folder'):
                report['http_evidence']={p.relative_to(root).as_posix():digest(p) for p in client.folder.glob('*') if p.is_file()}
            db.commit()
        scratch.unlink()  # Only this run's closed disposable project-local work index.
        atomic(out/'manifest.json',report); atomic(out/'run.json',report)
        if not removed:
            atomic(pointer,{'manifest':(out/'manifest.json').relative_to(root).as_posix(),'sha256':digest(out/'manifest.json')})
        return out,report
    except BaseException as error:
        report.update(status='failed',error_type=type(error).__name__,error=str(error) if isinstance(error,ValidationError) else 'See error type; private messages suppressed')
        atomic(out/'run.json',report)
        raise
    finally:
        lock.unlink()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--acquire',action='store_true',help='Explicit full-volume acquisition/preparation, no DB writes')
    parser.add_argument('--end',help='Exclusive creation month; defaults to current New York month start')
    parser.add_argument('--reconcile',action='store_true')
    parser.add_argument('--direct',action='store_true',help='Bypass inherited proxy only on an approved direct network')
    parser.add_argument('--page-size',type=int,default=1000)
    args=parser.parse_args()
    if not args.acquire:
        parser.print_help();return 0
    requests_folder=ROOT/'refresh/outputs'/('http-'+uuid.uuid4().hex)
    client=Client(requests_folder,direct=args.direct)
    try:
        folder,report=run(client,end=args.end,force_full=args.reconcile,page_size=args.page_size)
        print(canonical({'run':folder.relative_to(ROOT).as_posix(),'status':report['status']}))
        return 0 if report['status']=='success' else 2
    except Exception as error:
        print('Acquisition/preparation stopped:',type(error).__name__)
        return 1

if __name__=='__main__':
    raise SystemExit(main())
