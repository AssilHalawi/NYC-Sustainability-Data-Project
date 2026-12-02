"""Phase 6.4: guarded isolated updates, exact reconciliation and forward recovery.

Actual local targets require explicit configuration. Never call the historical loaders' CLI. Both stores must
be exclusively owned by cooperating writers while a plan is active. A journal
permits replay of that SAME plan, not acceptance of a new baseline after failure.
"""
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import sqlite3

import psycopg
from bson import json_util
from pymongo import MongoClient
from pymongo.write_concern import WriteConcern
import pipeline as p

ROOT=p.ROOT
PG=dict(host='127.0.0.1',port=55432,dbname='phase64_test',user='postgres')
MONGO_URI='mongodb://127.0.0.1:55433/?retryWrites=false'
MONGO_DATABASE='phase64_test'
ACTUAL_CONFIG=None
CACHE=ROOT/'.cache/refresh64'
TON=('refuse_tons','paper_tons','mgp_tons','residential_organics_tons','school_organics_tons',
     'leaves_organics_tons','christmas_tree_tons','other_organics_tons')
SITE=('district_key','site_type','site_location','partner','paper_bins','mgp_bins')

def encode(value):
    return json_util.dumps(value,sort_keys=True,separators=(',',':'),json_options=json_util.CANONICAL_JSON_OPTIONS)

def decode(value):
    return json_util.loads(value,json_options=json_util.CANONICAL_JSON_OPTIONS.with_options(tz_aware=True,tzinfo=timezone.utc))

def number(value):
    if value is None:return None
    d=Decimal(str(value));p.require(d.is_finite() and d>=0,'Invalid quantity')
    return format(d,'f').rstrip('0').rstrip('.') if '.' in format(d,'f') else format(d,'f')

def ton_row(r):
    p.require(r.get('invalid_month') is False and r.get('invalid_measurement') is False,'Invalid tonnage flags')
    day=date.fromisoformat(r['month'][:10]);p.require(day.day==1,'Invalid month start')
    p.require(r['district_key'] in p.cleaners.DISTRICTS,'Invalid district')
    return [r['district_key'],day.isoformat(),*[number(r[k]) for k in p.cleaners.TON_FIELDS]]

def site_row(r):
    p.require(r.get('invalid_bin_count') is False,'Invalid bin flag')
    p.require(r['district_key'] is None or r['district_key'] in p.cleaners.DISTRICTS,'Invalid inventory district')
    result=[r.get(k) for k in SITE]
    p.require(all(isinstance(v,str) and v.strip()==v and v for v in result[1:3]),'Invalid site labels')
    for value in result[4:]:p.require(value is None or type(value) is int and 0<=value<=2147483647,'Invalid PostgreSQL integer count')
    return result

def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'),object_pairs_hook=p.mapping.strict_pairs,parse_constant=p.mapping.reject_constant)

def manifest(path, expected_hash, root):
    path=p.project_path(root,path)
    p.require(p.digest(path)==expected_hash,'Manifest checksum mismatch')
    m=read_json(path)
    p.require(m.get('schema_version')==1 and m.get('status')=='success' and m.get('loadable') is True,'Candidate not approved for preparation use')
    p.require(m.get('scope_sha256')==p.acquisition.scope_hash(),'Scope mismatch')
    p.require(m.get('reporting_start')=='2022-01-01','Reporting start changed')
    p.require(set(m['files'])==set(p.DATASETS),'Incomplete dataset manifest')
    paths=set()
    for name,parts in m['files'].items():
        if name!='311':p.require(len(parts)==1,'Structured snapshot must be one complete partition')
        total=0;months=set()
        for entry in parts:
            p.require(type(entry['rows']) is int and entry['rows']>=0,'Invalid rows')
            if name=='311':
                p.require(entry['month'] not in months,'Repeated monthly partition');months.add(entry['month'])
            for kind in ['raw','clean']:
                file=p.project_path(root,entry[kind]);p.require(file not in paths,'Repeated manifest path');paths.add(file)
                p.require(file.stat().st_size==entry[kind+'_bytes'] and p.digest(file)==entry[kind+'_sha256'],'Input bytes/checksum mismatch')
            total+=entry['rows']
        p.require(total==m['records'][name],'Manifest record count mismatch')
        p.require(total>0 or name=='311','Empty structured candidate')
    return path,m

def put(db,table,name,key,value):
    try:db.execute(f'INSERT INTO {table} VALUES(?,?,?)',(name,key,encode(value)))
    except sqlite3.IntegrityError:raise p.ValidationError('Duplicate candidate key') from None

def materialize(db,table,m,root):
    """Recheck retained values against existing cleaners before any connection."""
    for name,parts in m['files'].items():
        bins=Counter();n=0;month_counts=Counter()
        for entry in parts:
            raw=list(p.records([root/entry['raw']])) if name!='311' else None
            if name!='311':
                cleaner=p.cleaners.clean_tonnage if name=='tonnage' else p.cleaners.clean_bins
                expected=json.loads(cleaner(raw).to_json(orient='records',date_format='iso',double_precision=15))
            if name!='311' and entry.get('format')=='csv':
                types={'communitydistrict':'string','borough_id':'string'} if name=='tonnage' else {'paper_bins':'Int64','mgp_bins':'Int64'}
                frame=p.pd.read_csv(root/entry['clean'],dtype=types,keep_default_na=False,na_values=[''])
                if name=='tonnage':frame['month']=p.pd.to_datetime(frame.month)
                prepared=json.loads(frame.to_json(orient='records',date_format='iso',double_precision=15))
            else:
                prepared=list(p.records([root/entry['clean']])) if name!='311' else None
            # Stream requests in the exact existing cleaner chunk size.
            if name=='311':
                # Historical preparation used pandas JSON parsing (dtype=False),
                # whose nested float decoding differs from Python json. Reuse
                # that exact input path for the historical baseline only.
                if entry.get('format')=='historical_jsonl':
                    import itertools
                    raw_iter=itertools.chain.from_iterable(frame.to_dict(orient='records') for frame in p.pd.read_json(root/entry['raw'],lines=True,chunksize=10000,convert_dates=False,dtype=False))
                else:
                    raw_iter=iter(p.records([root/entry['raw']]))
                clean_iter=iter(p.records([root/entry['clean']]))
                import itertools
                count=0
                while True:
                    raw_chunk=list(itertools.islice(raw_iter,5000)); clean_chunk=list(itertools.islice(clean_iter,5000))
                    p.require(len(raw_chunk)==len(clean_chunk),'Raw/clean lengths differ')
                    if not raw_chunk:break
                    expected=json.loads(p.cleaners.clean_311(raw_chunk).to_json(orient='records',date_format='iso',double_precision=15))
                    for supplied,calculated,raw_row in zip(clean_chunk,expected,raw_chunk):
                        # Optional all-null fields may originate in an adjoining
                        # acquisition chunk. Do not discard any non-null field.
                        p.require(all(supplied.get(k)==v for k,v in calculated.items()) and all(k in calculated or v is None for k,v in supplied.items()),'Cleaner equivalence failed')
                        p.require(set(raw_row)<=set(supplied),'Source field was dropped')
                        p.require('2022-01-01'<=supplied['created_date'][:10]<m.get('acquisition_end_exclusive','2026-11-01'),'Request outside approved creation period')
                        count+=1; n+=1
                        p.require(supplied['created_date'][:7]==entry['month'],'Wrong creation partition')
                        p.require(not supplied['input_invalid'] and supplied['request_kind']!='unclassified_review','Invalid request')
                        doc,_=p.mapping.transform_record(supplied,entry['clean'],count)
                        put(db,table,name,doc['_id'],doc);month_counts[entry['month']]+=1
                p.require(count==entry['rows'],'Partition row mismatch')
            else:
                p.require(prepared==expected and len(prepared)==entry['rows'],'Cleaner/row equivalence failed')
                for r in prepared:
                    n+=1
                    value=ton_row(r) if name=='tonnage' else site_row(r)
                    key=encode(value[:2]) if name=='tonnage' else hashlib.sha256(encode(value).encode()).hexdigest()
                    if name=='bins':bins[key]+=1;key+='#'+str(bins[key])
                    put(db,table,name,key,value)
        p.require(n==m['records'][name],'Actual candidate count mismatch')
        if name=='311':
            p.require(all(month_counts[k]==v for k,v in m['monthly_controls'].items()) and set(month_counts)<=set(m['monthly_controls']),'Monthly source reconciliation mismatch')

def rows(db,table,name):
    for key,value in db.execute(f'SELECT key,value FROM {table} WHERE name=? ORDER BY key',(name,)):
        yield key,decode(value)

def historical_baseline(root=ROOT):
    """Describe original raw/clean files without changing them or connecting.

    Caller saves/hashes this descriptor for explicit adoption. Historical
    MongoDB file/line provenance remains exactly the original cleaner output.
    """
    root=Path(root);original=read_json(root/'data/clean/manifest.json')
    p.require(original.get('all_checks_pass') is True,'Historical cleaning not validated')
    result={'schema_version':1,'status':'success','loadable':True,'reporting_start':'2022-01-01',
            'scope_sha256':p.acquisition.scope_hash(),'files':{},'records':{},'monthly_controls':{}}
    for name,stem in [('tonnage','waste_tonnage.csv'),('bins','recycling_bins.csv')]:
        result['records'][name]=original[name]['rows'];entry={'raw':'data/raw/'+stem,'clean':'data/clean/'+stem,'rows':original[name]['rows'],'format':'csv','month':None}
        for k in ['raw','clean']:
            entry[k+'_sha256']=p.digest(root/entry[k]);entry[k+'_bytes']=(root/entry[k]).stat().st_size
        result['files'][name]=[entry]
    result['records']['311']=original['311']['rows'];result['files']['311']=[]
    for part in original['311']['partitions']:
        entry={'raw':f"data/raw/service_requests/{part['month']}.jsonl",'clean':f"data/clean/service_requests/{part['month']}.jsonl",'rows':part['rows'],'month':part['month'],'format':'historical_jsonl'}
        for k in ['raw','clean']:
            entry[k+'_sha256']=p.digest(root/entry[k]);entry[k+'_bytes']=(root/entry[k]).stat().st_size
        p.require(entry['clean_sha256']==part['sha256'],'Historical clean hash mismatch')
        result['files']['311'].append(entry);result['monthly_controls'][part['month']]=part['rows']
    for path,h in original['raw_hashes'].items():p.require(p.digest(p.project_path(root,path))==h,'Historical raw hash mismatch')
    return result

def fingerprints(db,table):
    result={}
    for n in p.DATASETS:
        h=hashlib.sha256()
        for k,v in db.execute(f'SELECT key,value FROM {table} WHERE name=? ORDER BY key',(n,)):
            h.update((k+'\n'+v+'\n').encode())
        result[n]=h.hexdigest()
    return result

def guarded_connect():
    """Verify explicitly selected local server identities before any mutation."""
    conn=psycopg.connect(**PG,autocommit=True,connect_timeout=5)
    client=None
    try:
        p.require(conn.execute('SELECT current_database()').fetchone()[0]==PG['dbname'],'Wrong PostgreSQL database')
        expected_pg=Path(ACTUAL_CONFIG['postgres_data_directory'] if ACTUAL_CONFIG else CACHE/'postgres').resolve()
        p.require(conn.execute('SHOW port').fetchone()[0]==str(PG['port']) and Path(conn.execute('SHOW data_directory').fetchone()[0]).resolve()==expected_pg,'Unexpected PostgreSQL target')
        client=MongoClient(MONGO_URI,serverSelectionTimeoutMS=5000,connectTimeoutMS=5000)
        options=client.admin.command('getCmdLineOpts')['parsed']
        p.require(options['net']['port']==int(ACTUAL_CONFIG['mongo_port'] if ACTUAL_CONFIG else 55433) and Path(options['storage']['dbPath']).resolve()==Path(ACTUAL_CONFIG['mongo_data_directory'] if ACTUAL_CONFIG else CACHE/'mongo').resolve(),'Unexpected MongoDB target')
        coll=p.mapping.checked_collection(client,MONGO_DATABASE,'service_requests').with_options(write_concern=WriteConcern(w=1,j=True))
        return conn,client,coll
    except BaseException:
        conn.close()
        if client:client.close()
        raise

def schema_signature(conn):
    columns=conn.execute("SELECT table_name,column_name,data_type,is_nullable FROM information_schema.columns WHERE table_schema='public' AND table_name IN ('boroughs','districts','monthly_tonnage','recycling_sites') ORDER BY table_name,ordinal_position").fetchall()
    constraints=conn.execute("SELECT conrelid::regclass::text,contype,pg_get_constraintdef(oid) FROM pg_constraint WHERE connamespace='public'::regnamespace AND conrelid IN ('boroughs'::regclass,'districts'::regclass,'monthly_tonnage'::regclass,'recycling_sites'::regclass) ORDER BY 1,2,3").fetchall()
    p.require(len(columns)==22 and sum(r[1]=='p' for r in constraints)==4 and sum(r[1]=='f' for r in constraints)==3 and sum(r[1]=='c' for r in constraints)==18,'Unexpected relational schema')
    p.require({r[0] for r in conn.execute('SELECT district_key FROM public.districts')}==p.cleaners.DISTRICTS and conn.execute('SELECT count(*) FROM public.boroughs').fetchone()[0]==5,'District reference differs')
    return hashlib.sha256(encode([columns,constraints]).encode()).hexdigest()

def snapshot(conn,coll,db,table):
    db.execute(f'DELETE FROM {table}')
    for r in conn.execute('SELECT district_key,month,'+','.join(TON)+' FROM public.monthly_tonnage ORDER BY district_key,month'):
        value=[r[0],r[1].isoformat(),*[number(v) for v in r[2:]]]
        put(db,table,'tonnage',encode(value[:2]),value)
    counter=Counter()
    for r in conn.execute('SELECT '+','.join(SITE)+' FROM public.recycling_sites ORDER BY site_record_id'):
        value=list(r);key=hashlib.sha256(encode(value).encode()).hexdigest();counter[key]+=1
        put(db,table,'bins',key+'#'+str(counter[key]),value)
    for doc in coll.find({}):put(db,table,'311',doc['_id'],doc)

def compare(db,table='actual',allowed=('old',)):
    """Full equality; during recovery each whole request can be old OR new."""
    p.require(set(allowed)<= {'old','new'},'Invalid recovery policy')
    for name in ['tonnage','bins']:
        actual=dict(db.execute(f'SELECT key,value FROM {table} WHERE name=?',(name,)))
        p.require(any(actual==dict(db.execute(f'SELECT key,value FROM {a} WHERE name=?',(name,))) for a in allowed),'PostgreSQL baseline drift')
    # PostgreSQL datasets commit together; do not allow a mixed SQL generation.
    p.require(any(all(list(db.execute(f'SELECT key,value FROM {table} WHERE name=? ORDER BY key',(n,)))==list(db.execute(f'SELECT key,value FROM {a} WHERE name=? ORDER BY key',(n,))) for n in ['tonnage','bins']) for a in allowed),'Mixed PostgreSQL generation')
    for key,value in db.execute(f"SELECT key,value FROM {table} WHERE name='311'"):
        options=[db.execute(f"SELECT value FROM {a} WHERE name='311' AND key=?",(key,)).fetchone() for a in allowed]
        p.require(any(v and v[0]==value for v in options),'MongoDB baseline drift')
    for key, in db.execute("SELECT key FROM new WHERE name='311' UNION SELECT key FROM old WHERE name='311'"):
        actual=db.execute(f"SELECT value FROM {table} WHERE name='311' AND key=?",(key,)).fetchone()
        options=[db.execute(f"SELECT value FROM {a} WHERE name='311' AND key=?",(key,)).fetchone() for a in allowed]
        p.require(actual in options,'Missing MongoDB baseline record')

def removal_plan(db):
    plan=[]
    for name in ['tonnage','311']:
        for key, in db.execute('SELECT o.key FROM old o LEFT JOIN new n ON o.name=n.name AND o.key=n.key WHERE o.name=? AND n.key IS NULL ORDER BY o.key',(name,)):
            plan.append({'dataset':name,'key':key})
    a=Counter(encode(v) for _,v in rows(db,'old','bins'));b=Counter(encode(v) for _,v in rows(db,'new','bins'))
    plan += [{'dataset':'bins','row_sha256':hashlib.sha256(v.encode()).hexdigest(),'occurrences':n} for v,n in sorted((a-b).items())]
    return plan

def postgres_apply(conn,db):
    """Existing load.sql staging/upsert/multiset pattern, inside one transaction."""
    with conn.transaction():
        conn.execute("SET LOCAL synchronous_commit=on")
        conn.execute('LOCK TABLE public.boroughs,public.districts,public.monthly_tonnage,public.recycling_sites IN SHARE ROW EXCLUSIVE MODE')
        conn.execute('CREATE TEMP TABLE refresh_tonnage (LIKE public.monthly_tonnage INCLUDING ALL) ON COMMIT DROP')
        with conn.cursor() as cur:
            for _,r in rows(db,'new','tonnage'):
                cur.execute('INSERT INTO refresh_tonnage VALUES ('+','.join(['%s']*10)+')',r)
        assignments=','.join(f'{c}=EXCLUDED.{c}' for c in TON)
        conn.execute('INSERT INTO public.monthly_tonnage SELECT * FROM refresh_tonnage ON CONFLICT(district_key,month) DO UPDATE SET '+assignments)
        conn.execute('DELETE FROM public.monthly_tonnage t WHERE NOT EXISTS(SELECT FROM refresh_tonnage s WHERE s.district_key=t.district_key AND s.month=t.month)')
        current=Counter(encode(list(r)) for r in conn.execute('SELECT '+','.join(SITE)+' FROM public.recycling_sites'))
        expected=Counter(encode(v) for _,v in rows(db,'new','bins'))
        if current!=expected:
            conn.execute('DELETE FROM public.recycling_sites')
            with conn.cursor() as cur:
                for _,r in rows(db,'new','bins'):cur.execute('INSERT INTO public.recycling_sites('+','.join(SITE)+') VALUES('+','.join(['%s']*6)+')',r)
        actual_ton=[encode([r[0],r[1].isoformat(),*[number(v) for v in r[2:]]]) for r in conn.execute('SELECT district_key,month,'+','.join(TON)+' FROM public.monthly_tonnage')]
        p.require(Counter(actual_ton)==Counter(encode(v) for _,v in rows(db,'new','tonnage')),'Transactional tonnage reconciliation failed')
        p.require(Counter(encode(list(r)) for r in conn.execute('SELECT '+','.join(SITE)+' FROM public.recycling_sites'))==expected,'Transactional inventory reconciliation failed')

def apply(candidate,candidate_sha,baseline,baseline_sha,*,root=ROOT,state_dir=None,approval=None,batch_size=500,failpoint=lambda phase:None,after_ready=None):
    """No token/password/URI in arguments; explicit local target identity guards.

    A removal approval is an explicit mapping bound to BOTH manifests and the
    exact plan hash. This is an authorization receipt, not authentication.
    """
    root=Path(root).resolve();state_dir=Path(state_dir or root/'refresh/database_state').resolve()
    p.require(state_dir.is_relative_to(root),'State outside project')
    p.require(1<=batch_size<=5000,'Invalid batch size')
    candidate,cm=manifest(candidate,candidate_sha,root);baseline,bm=manifest(baseline,baseline_sha,root)
    state_dir.mkdir(parents=True,exist_ok=True); lock=state_dir/'.update.lock'
    with lock.open('x') as f:f.write(p.canonical({'pid':os.getpid(),'candidate':candidate_sha}))
    conn=client=None; journal=None
    try:
        p.require(not (state_dir/'desktop_hold.json').exists(),'Desktop refresh hold active')
        state_file=state_dir/'state.json';previous=read_json(state_file) if state_file.exists() else None
        p.require(not previous or previous.get('target_identity')==ACTUAL_CONFIG,'Target configuration changed')
        p.require(not previous or previous.get('powerbi_refresh_status')!='running','Power BI refresh lease is active')
        pending=previous and previous['status']!='ready'
        if pending:p.require(previous['candidate_sha256']==candidate_sha and previous['baseline_sha256']==baseline_sha,'Recover the pending candidate first')
        elif previous:p.require(baseline_sha==previous['candidate_sha256'] or candidate_sha==previous['candidate_sha256'],'Database-applied lineage mismatch')
        if previous:p.require(previous.get('updater_sha256')==p.digest(Path(__file__)),'Updater changed; recovery requires review')
        plan_id=hashlib.sha256((baseline_sha+candidate_sha).encode()).hexdigest()[:24]
        folder=state_dir/'runs'/plan_id;folder.mkdir(parents=True,exist_ok=True)
        journal=sqlite3.connect(folder/'plan.sqlite')
        for table in ['old','new','actual']:
            journal.execute(f'CREATE TABLE IF NOT EXISTS {table}(name TEXT,key TEXT,value TEXT,PRIMARY KEY(name,key)) WITHOUT ROWID')
        if not (folder/'plan.json').exists():
            for table,m in [('old',bm),('new',cm)]:
                journal.execute(f'DELETE FROM {table}');materialize(journal,table,m,root)
            journal.commit()
            removals=removal_plan(journal)
            plan={'baseline_sha256':baseline_sha,'candidate_sha256':candidate_sha,'removals':removals,
                  'removal_sha256':hashlib.sha256(p.canonical(removals).encode()).hexdigest(),
                  'expected':fingerprints(journal,'new'),'baseline':fingerprints(journal,'old')}
            p.atomic(folder/'plan.json',plan)
        else:
            plan=read_json(folder/'plan.json')
            p.require(plan['baseline_sha256']==baseline_sha and plan['candidate_sha256']==candidate_sha,'Plan identity mismatch')
            p.require(plan['expected']==fingerprints(journal,'new') and plan['baseline']==fingerprints(journal,'old'),'Recovery plan corrupted')
        if plan['removals']:
            if approval is None and (folder/'removal_approval.json').exists():
                approval=read_json(folder/'removal_approval.json')
            p.require(approval is not None and approval.get('approved') is True and all(approval.get(k)==plan[k] for k in ['baseline_sha256','candidate_sha256','removal_sha256']),'Explicit exact removal approval required; see plan.json')
            p.atomic(folder/'removal_approval.json',approval)
        # Hash/revalidation happens on every invocation, even recovery.
        manifest(candidate,candidate_sha,root);manifest(baseline,baseline_sha,root)
        conn,client,coll=guarded_connect()
        conn.execute('SELECT pg_advisory_lock(640064)')
        signature=schema_signature(conn)
        if previous:p.require(previous['postgres_schema_sha256']==signature,'Relational schema changed')
        pgmark=conn.execute('SELECT candidate_sha256,status FROM public.refresh_control WHERE id=1').fetchone() if conn.execute("SELECT to_regclass('public.refresh_control')").fetchone()[0] else None
        mm=client[MONGO_DATABASE].refresh_control.find_one({'_id':'pipeline'})
        marks=[pgmark,(mm['candidate_sha256'],mm['status']) if mm else None]
        if pending:
            p.require(all(mark is None or mark[1] in ['blocked','ready'] and mark[0] in [baseline_sha,candidate_sha] and (mark[1]!='blocked' or mark[0]==candidate_sha) for mark in marks),'Database control belongs to another update')
        elif any(marks):
            p.require(all(mark and mark[1]=='ready' for mark in marks) and marks[0][0]==marks[1][0] and marks[0][0] in [baseline_sha,candidate_sha],'Pending/mismatched database control; recover original journal')
        # All baseline verification precedes target writes, including control writes.
        with conn.transaction():
            conn.execute('LOCK TABLE public.monthly_tonnage,public.recycling_sites IN SHARE ROW EXCLUSIVE MODE')
            snapshot(conn,coll,journal,'actual');compare(journal,allowed=('old','new') if pending or previous and candidate_sha==previous['candidate_sha256'] else ('old',))
        state={'status':'updating','candidate_sha256':candidate_sha,'baseline_sha256':baseline_sha,'plan':folder.relative_to(root).as_posix(),
               'updater_sha256':p.digest(Path(__file__)),
               'postgres_schema_sha256':signature,'postgres_verified':False,'mongo_verified':False,
               'integration_eligible':False,'integration_publication_authorized':False,'powerbi_refresh_authorized':False,
               'target_identity':ACTUAL_CONFIG,'postgres_target':PG['dbname']+':'+str(PG['port']),'mongo_target':MONGO_DATABASE}
        p.atomic(state_file,state)
        conn.execute('CREATE TABLE IF NOT EXISTS public.refresh_control(id INTEGER PRIMARY KEY CHECK(id=1),candidate_sha256 TEXT NOT NULL,status TEXT NOT NULL)')
        conn.execute("INSERT INTO public.refresh_control VALUES(1,%s,'blocked') ON CONFLICT(id) DO UPDATE SET candidate_sha256=EXCLUDED.candidate_sha256,status='blocked'",(candidate_sha,))
        control=client[MONGO_DATABASE].refresh_control.with_options(write_concern=WriteConcern(w=1,j=True))
        control.replace_one({'_id':'pipeline'},{'_id':'pipeline','candidate_sha256':candidate_sha,'status':'blocked'},upsert=True)
        failpoint('before_postgres')
        sql_already_applied=all(list(journal.execute("SELECT key,value FROM actual WHERE name=? ORDER BY key",(n,)))==list(journal.execute("SELECT key,value FROM new WHERE name=? ORDER BY key",(n,))) for n in ['tonnage','bins'])
        if not sql_already_applied:postgres_apply(conn,journal)
        state['postgres_verified']=True;p.atomic(state_file,state);failpoint('after_postgres')
        batch=[]
        for key,doc in rows(journal,'new','311'):
            # Full replacements preserve field removals/nulls; unchanged documents
            # in the SAME candidate are skipped. Prior provenance paths may change.
            actual=coll.find_one({'_id':key})
            if actual!=doc:batch.append(doc)
            if len(batch)>=batch_size:
                p.mapping.write_batch(coll,batch,folder);p.mapping.compare_batch(coll,batch)
                batch=[];failpoint('mongo_batch')
        if batch:
            p.mapping.write_batch(coll,batch,folder);p.mapping.compare_batch(coll,batch);failpoint('mongo_batch')
        for item in plan['removals']:
            if item['dataset']=='311':coll.delete_one({'_id':item['key']})
        failpoint('after_mongo')
        snapshot(conn,coll,journal,'actual');compare(journal,allowed=('new',))
        manifest(candidate,candidate_sha,root);manifest(baseline,baseline_sha,root)
        journal.commit()  # Persist the exact final read-back before readiness.
        failpoint('after_reconcile')
        conn.execute("UPDATE public.refresh_control SET status='ready' WHERE id=1 AND candidate_sha256=%s",(candidate_sha,))
        control.update_one({'_id':'pipeline','candidate_sha256':candidate_sha},{'$set':{'status':'ready'}})
        state.update(status='ready',mongo_verified=True,integration_eligible=True,completed_utc=p.stamp(datetime.now(timezone.utc)),verified=plan['expected'])
        p.atomic(folder/'success.json',state);p.atomic(state_file,state)
        if after_ready is not None:
            return after_ready(conn,client,coll,journal,state)
        return state
    except BaseException as error:
        if journal:journal.commit()
        if 'folder' in locals():p.atomic(folder/'last_error.json',{'error_type':type(error).__name__,'private_message_suppressed':True})
        raise
    finally:
        if journal:journal.close()
        if conn:conn.close()
        if client:client.close()
        lock.unlink()

def reporting_guard(state_file=ROOT/'refresh/database_state/state.json'):
    """Fail closed once refresh updates are enrolled. No BI refresh is performed."""
    state_file=Path(state_file)
    if state_file.exists():
        s=read_json(state_file)
        p.require(s.get('status')=='ready' and s.get('postgres_verified') is True and s.get('mongo_verified') is True and s.get('integration_publication_authorized') is True,'Database refresh publication is not authorized')

if __name__=='__main__':
    print('Test-only module. No actual-server CLI; see refresh/README.md.')
