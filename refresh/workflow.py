"""Phase 6.5 orchestration: candidate -> guarded updates -> integrated bundle.

No scheduler or Power BI automation. Actual local targets require explicit
configuration and enablement; isolated defaults remain guarded. A managed publication retains the update
file/advisory locks and SQL SHARE locks until its receipt/authorization is saved.
"""
from collections import defaultdict
from contextlib import closing
import csv
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import math
import os
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

import database_updates as u
p=u.p
reporting=p.module('managed_reporting',p.ROOT/'integration/integration.py')
INVENTORY_COLUMNS=('district_key','borough_name','listed_records','distinct_location_labels',
                   'repeated_label_records','reported_paper_bins','reported_mgp_bins','inventory_coverage')

def complete_period(m,journal):
    """Recheck the contiguous whole-month window, never trust a stale end label."""
    start=date(2022,1,1)
    cap=min(date.fromisoformat(m['reporting_end_exclusive']),date.fromisoformat(m['acquisition_end_exclusive']),
            datetime.now(ZoneInfo('America/New_York')).date().replace(day=1))
    complete=defaultdict(set)
    for _,row in u.rows(journal,'new','tonnage'):
        if all(v is not None for v in row[2:5]):complete[row[1][:7]].add(row[0])
    end=start
    while end<cap:
        month=end.strftime('%Y-%m')
        n=m['monthly_controls'].get(month)
        if complete[month]!=p.cleaners.DISTRICTS or type(n) is not int or n<0:break
        end=date(end.year+(end.month==12),end.month%12+1,1)
    p.require(end>start,'No complete contiguous reporting month from January 2022')
    return start.isoformat(),end.isoformat()

def expression(value,doc):
    """Evaluate ONLY the existing pipeline's small eligibility expression.

    This reads the expression from monthly_pipeline instead of copying the
    closure policy. Unsupported future operators fail for explicit review.
    """
    if isinstance(value,str) and value.startswith('$'):
        result=doc
        for key in value[1:].split('.'):
            if not isinstance(result,dict):return None
            result=result.get(key)
        return result
    if isinstance(value,list):return [expression(v,doc) for v in value]
    if not isinstance(value,dict):return value
    p.require(len(value)==1,'Unsupported eligibility expression')
    op,args=next(iter(value.items()));args=expression(args,doc)
    if op=='$and':return all(args)
    if op=='$eq':return args[0]==args[1]
    if op=='$ne':return args[0]!=args[1]
    if op=='$ifNull':return args[0] if args[0] is not None else args[1]
    if op=='$isNumber':return type(args) in (int,float)
    if op=='$gte':return args[0] is not None and args[1] is not None and args[0]>=args[1]
    raise p.ValidationError('Unsupported eligibility operator')

def bundle(output,candidate_sha,period,expected):
    """Verify the current immutable bundle, or return None for an older version."""
    pointer=output/'latest.json'
    if not pointer.exists():return None
    latest=u.read_json(pointer);relative=latest['run']
    p.require(relative.startswith('runs/') and len(relative.split('/'))==2 and '..' not in relative and '\\' not in relative,'Unsafe published path')
    folder=p.project_path(output,relative);receipt=u.read_json(folder/'run.json')
    if receipt.get('upstream_candidate_sha256')!=candidate_sha:return None
    p.require(receipt['status']=='success' and receipt['schema_version']==latest['schema_version']==1,'Invalid bundle receipt')
    p.require(receipt['implementation_sha256']==p.digest(Path(reporting.__file__)),'Published integration implementation changed; review required')
    p.require(receipt['completed_utc']==latest['completed_utc'] and receipt['output_sha256']==latest['output_sha256'],'Bundle receipt/pointer mismatch')
    p.require(receipt['validation']==u.read_json(folder/'validation.json'),'Bundle validation mismatch')
    p.require((receipt['period_start'],receipt['period_end_exclusive'])==period and receipt['database_fingerprints']==expected,'Bundle version/period mismatch')
    schemas={'district_monthly.csv':reporting.MONTHLY_COLUMNS,'unassigned_monthly.csv':reporting.UNASSIGNED_COLUMNS,'inventory_snapshot.csv':INVENTORY_COLUMNS}
    p.require(set(latest['output_sha256'])==set(schemas),'Unexpected bundle files')
    for name,columns in schemas.items():
        file=folder/name;p.require(p.digest(file)==latest['output_sha256'][name],'Published CSV checksum mismatch')
        with file.open(encoding='utf-8',newline='') as stream:p.require(tuple(next(csv.reader(stream)))==tuple(columns),'Power BI CSV contract changed')
    return {'run':relative,'pointer_sha256':p.digest(pointer),'output_sha256':latest['output_sha256'],'completed_utc':latest['completed_utc']}

class Managed:
    def __init__(self,root,path,sha,m,journal,conn,client,coll,state,state_file,period,failpoint):
        self.root,self.path,self.sha,self.m=root,path,sha,m
        self.journal,self.conn,self.client,self.coll=journal,conn,client,coll
        self.state,self.state_file,self.period,self.failpoint=state,state_file,period,failpoint
        self.expected=u.fingerprints(journal,'new')

    def verify(self):
        p.require(p.digest(self.path)==self.sha,'Candidate manifest changed')
        disk=u.read_json(self.state_file)
        p.require(disk['status']=='ready' and disk['candidate_sha256']==self.sha and disk['postgres_verified'] and disk['mongo_verified'],'Database update pending or different version')
        pg=self.conn.execute('SELECT candidate_sha256,status FROM public.refresh_control WHERE id=1').fetchone()
        mongo=self.client[u.MONGO_DATABASE].refresh_control.find_one({'_id':'pipeline'})
        p.require(pg==(self.sha,'ready') and mongo and mongo['candidate_sha256']==self.sha and mongo['status']=='ready','Database version markers inconsistent')
        p.require(u.schema_signature(self.conn)==disk['postgres_schema_sha256'],'PostgreSQL schema changed')
        p.require(self.expected==disk['verified'],'Pinned ledger differs from applied version')
        u.snapshot(self.conn,self.coll,self.journal,'actual');u.compare(self.journal,allowed=('new',))
        p.require(u.fingerprints(self.journal,'actual')==self.expected,'Exact database version mismatch')
        u.manifest(self.path,self.sha,self.root)

    def sources(self,months):
        hashes={self.path.relative_to(self.root).as_posix():self.sha}
        for parts in self.m['files'].values():
            for entry in parts:
                for kind in ['raw','clean']:hashes[entry[kind]]=entry[kind+'_sha256']
        coverage={month:self.m['monthly_controls'][str(month)[:7]] for month in months}
        return coverage,hashes

    def receipt_fields(self):
        return {'upstream_candidate_sha256':self.sha,'database_fingerprints':self.expected,
                'candidate_manifest':self.path.relative_to(self.root).as_posix(),'managed_refresh':True}

    def validate_extracted(self,pg,groups):
        start,end=self.period
        wanted={(r[0],date.fromisoformat(r[1])):r for _,r in u.rows(self.journal,'new','tonnage') if start<=r[1]<end}
        p.require(len(pg['waste'])==len(wanted),'Extracted waste grain differs from candidate')
        seen=set()
        for row in pg['waste']:
            key=(row['district_key'],row['month']);p.require(key in wanted and key not in seen,'Unexpected extracted waste key');seen.add(key)
            for column,value in zip(u.TON,wanted[key][2:]):
                p.require(row[column]==(Decimal(value) if value is not None else None),'View measurements differ from pinned candidate')
        eligible=reporting.monthly_pipeline(start,end)[1]['$set']['eligible']
        expected=defaultdict(lambda:[0,0,Decimal(0)])
        for _,doc in u.rows(self.journal,'new','311'):
            created=doc['dates']['created_local']
            if not start<=created<end:continue
            key=(created[:7],doc['district_key'],doc['request_kind']);entry=expected[key];entry[0]+=1
            if expression(eligible,doc):entry[1]+=1;entry[2]+=Decimal(str(doc['closure_duration_hours']))
        seen=set()
        for g in groups:
            ident=g['_id'];key=(ident['month'],ident.get('district_key'),ident['request_kind'])
            p.require(key in expected and key not in seen,'Unexpected request aggregate key');seen.add(key)
            values=expected[key]
            p.require(g['request_count']==values[0] and g['eligible_closed_requests']==values[1] and math.isclose(g['closure_hours_sum'],float(values[2]),rel_tol=1e-12,abs_tol=1e-8),'Extracted request aggregate differs from candidate')
        p.require(seen==set(expected),'Missing request aggregates')
        self.failpoint('after_extraction')

    def before_publish(self):
        self.failpoint('before_publication')
        self.verify()

def integrate_locked(conn,client,coll,journal,state,*,root,state_dir,output,path,sha,m,failpoint):
    state_file=state_dir/'state.json'
    period=complete_period(m,journal)
    managed=Managed(root,path,sha,m,journal,conn,client,coll,state,state_file,period,failpoint)
    with conn.transaction():
        # Same advisory lock as updater remains held on this connection.
        # SQL SHARE locks additionally exclude ordinary SQL fact/reference writes.
        conn.execute('LOCK TABLE public.boroughs,public.districts,public.monthly_tonnage,public.recycling_sites,public.refresh_control IN SHARE MODE')
        try:
            state.update(integration_status='running',integration_eligible=False,integration_publication_authorized=False,powerbi_refresh_authorized=False)
            p.atomic(state_file,state)
            managed.verify()
            state['integration_eligible']=True;p.atomic(state_file,state)
            previous=bundle(output,sha,period,managed.expected)
            if previous is None:
                # Never silently shorten an already-published reporting window.
                if (output/'latest.json').exists():
                    old=u.read_json(output/u.read_json(output/'latest.json')['run']/'run.json')
                    p.require(old['period_start']==period[0] and old['period_end_exclusive']<=period[1],'Reporting window regression requires review')
                state['integration_publication_authorized']=True;p.atomic(state_file,state)
                failpoint('before_integration')
                reporting.run(u.PG,u.MONGO_URI,*period,output=output,mongo_database=u.MONGO_DATABASE,
                              refresh_state=state_file,managed=managed)
                failpoint('after_publication')
                previous=bundle(output,sha,period,managed.expected)
            managed.verify()
            p.require(previous is not None,'No verified publication')
            journal.commit()
            state.update(integration_status='success',integration_eligible=True,integration_publication_authorized=True,
                         powerbi_refresh_authorized=True,powerbi_refresh_status='authorized',
                         integration_bundle=previous,reporting_start=period[0],reporting_end_exclusive=period[1],
                         integration_output=output.relative_to(root).as_posix(),powerbi_candidate_sha256=sha)
            p.atomic(state_file,state)
            p.atomic(state_dir/'integration_success.json',state)
            return state
        except BaseException as error:
            state.update(integration_status='failed',integration_eligible=False,integration_publication_authorized=False,powerbi_refresh_authorized=False,
                         integration_error_type=type(error).__name__)
            p.atomic(state_file,state)
            raise

def ready_retry(path,sha,m,*,root,state_dir,output,failpoint,after_verified=None):
    """Integration-only retry; no acquisition and no database updates."""
    lock=state_dir/'.update.lock'
    with lock.open('x') as f:f.write(p.canonical({'pid':os.getpid(),'candidate':sha,'stage':'integration'}))
    conn=client=None
    try:
        state=u.read_json(state_dir/'state.json')
        p.require(state['status']=='ready' and state['candidate_sha256']==sha,'Database version is not ready')
        p.require(state.get('powerbi_refresh_status')!='running','Power BI refresh lease is active')
        p.require(state.get('target_identity')==u.ACTUAL_CONFIG,'Target configuration changed')
        p.require(state['updater_sha256']==p.digest(Path(u.__file__)),'Updater version changed')
        state.update(integration_status='checking',integration_eligible=False,integration_publication_authorized=False,powerbi_refresh_authorized=False)
        p.atomic(state_dir/'state.json',state)
        folder=p.project_path(root,state['plan']);plan=u.read_json(folder/'plan.json')
        p.require(plan['candidate_sha256']==sha,'Wrong recovery plan')
        conn,client,coll=u.guarded_connect();conn.execute('SELECT pg_advisory_lock(640064)')
        with closing(sqlite3.connect(folder/'plan.sqlite')) as journal:
            result=integrate_locked(conn,client,coll,journal,state,root=root,state_dir=state_dir,
                                    output=output,path=path,sha=sha,m=m,failpoint=failpoint)
            if after_verified is not None:after_verified(result)
            return result
    finally:
        if conn:conn.close()
        if client:client.close()
        lock.unlink()

def run_cycle(client=None,*,candidate=None,candidate_sha=None,baseline=None,baseline_sha=None,
              root=p.ROOT,state_dir=None,output=None,end=None,approval=None,failpoint=lambda phase:None):
    """Acquire when needed, update/recover, then automatically integrate.

    Interrupted tickets resume their pinned candidate without reacquisition.
    The CLI explicitly enables actual local targets; injection supports fixture replay.
    """
    root=Path(root).resolve();state_dir=Path(state_dir or root/'refresh/database_state').resolve()
    output_explicit=output is not None
    output=Path(output or root/'integration/outputs').resolve()
    p.require(state_dir.is_relative_to(root) and output.is_relative_to(root),'Output/state outside project')
    p.require(u.ACTUAL_CONFIG is not None or not output.is_relative_to(p.ROOT/'integration/outputs'),'Isolated workflow cannot publish into actual reporting output')
    state_dir.mkdir(parents=True,exist_ok=True)
    cycle_lock=state_dir/'.cycle.lock'
    with cycle_lock.open('x') as f:f.write(p.canonical({'pid':os.getpid(),'started_utc':p.stamp(datetime.now(timezone.utc))}))
    ticket_path=state_dir/'workflow.json';ticket=None
    try:
        p.require(not (state_dir/'desktop_hold.json').exists(),'Desktop refresh hold active')
        previous=u.read_json(ticket_path) if ticket_path.exists() else None
        if previous and previous['status'] in ['updating','failed']:
            pinned_output=p.project_path(root,previous['output'])
            p.require(not output_explicit or output==pinned_output,'Pending workflow output is pinned')
            output=pinned_output
            p.require(u.ACTUAL_CONFIG is not None or not output.is_relative_to(p.ROOT/'integration/outputs'),'Isolated output cannot use actual reporting')
            p.require(candidate is None or candidate_sha==previous['candidate_sha256'],'Resume the pending workflow candidate first')
            candidate=root/previous['candidate'];candidate_sha=previous['candidate_sha256']
            baseline=root/previous['baseline'];baseline_sha=previous['baseline_sha256']
        output.mkdir(parents=True,exist_ok=True)
        if candidate is None:
            p.require(client is not None,'An acquisition client or pinned candidate is required')
            _,m=p.run(client,root=root,end=end)
            candidate=root/'refresh/outputs'/m['run_id']/'manifest.json';candidate_sha=p.digest(candidate)
        path,m=u.manifest(candidate,candidate_sha,root)
        p.require(baseline is not None and baseline_sha is not None,'Pinned database baseline required')
        baseline,bm=u.manifest(baseline,baseline_sha,root)
        ticket={'status':'updating','candidate':path.relative_to(root).as_posix(),'candidate_sha256':candidate_sha,
                'baseline':baseline.relative_to(root).as_posix(),'baseline_sha256':baseline_sha,'output':output.relative_to(root).as_posix()}
        p.atomic(ticket_path,ticket)
        failpoint('after_acquisition')
        state_file=state_dir/'state.json';state=u.read_json(state_file) if state_file.exists() else None
        if state and state['status']=='ready' and state['candidate_sha256']==candidate_sha:
            result=ready_retry(path,candidate_sha,m,root=root,state_dir=state_dir,output=output,failpoint=failpoint)
        else:
            def automatic(conn,mongo,coll,journal,state):
                return integrate_locked(conn,mongo,coll,journal,state,root=root,state_dir=state_dir,output=output,
                                        path=path,sha=candidate_sha,m=m,failpoint=failpoint)
            result=u.apply(path,candidate_sha,baseline,baseline_sha,root=root,state_dir=state_dir,approval=approval,
                           after_ready=automatic,failpoint=failpoint)
        ticket['status']='complete';ticket['bundle']=result['integration_bundle'];p.atomic(ticket_path,ticket)
        return result
    except BaseException as error:
        if ticket is not None:
            ticket.update(status='failed',error_type=type(error).__name__);p.atomic(ticket_path,ticket)
        raise
    finally:cycle_lock.unlink()

def configure(path,allow_actual):
    """Nonsecret target file plus process environment; never print credentials."""
    p.require(allow_actual,'Actual mode requires --allow-actual and separate operator approval')
    cfg=u.read_json(p.project_path(p.ROOT,path))
    required={'postgres_host','postgres_port','postgres_database','postgres_user','postgres_data_directory',
              'mongo_host','mongo_port','mongo_database','mongo_data_directory'}
    p.require(set(cfg)==required,'Configuration fields differ from documented contract')
    p.require(cfg['postgres_host'] in ('localhost','127.0.0.1') and cfg['mongo_host'] in ('localhost','127.0.0.1'),'Only local deployment supported')
    p.require(type(cfg['postgres_port']) is int and type(cfg['mongo_port']) is int and cfg['postgres_port']!=55432 and cfg['mongo_port']!=55433,'Actual ports must be explicit and distinct from tests')
    p.require(all(isinstance(cfg[k],str) and cfg[k] for k in required-{'postgres_port','mongo_port'}),'Invalid configuration')
    # PostgreSQL libpq reads PGPASSWORD/PGPASSFILE. Mongo credentials remain only in memory.
    uri=os.environ.get('MONGODB_URI','')
    from urllib.parse import urlsplit
    parsed=urlsplit(uri)
    p.require(parsed.scheme=='mongodb' and parsed.hostname==cfg['mongo_host'] and (parsed.port or 27017)==cfg['mongo_port'],'Mongo URI does not match approved local target')
    u.PG=dict(host=cfg['postgres_host'],port=cfg['postgres_port'],dbname=cfg['postgres_database'],user=cfg['postgres_user'])
    u.MONGO_URI=uri;u.MONGO_DATABASE=cfg['mongo_database'];u.ACTUAL_CONFIG=cfg
    return cfg


def desktop(action,*,state_dir=None,root=p.ROOT,confirmed=False,outcome='success'):
    """Persistent hold: survives terminal exit; no Power BI automation."""
    root=Path(root).resolve();state_dir=Path(state_dir or root/'refresh/database_state').resolve()
    p.require(state_dir.is_relative_to(root),'State outside project')
    state_dir.mkdir(parents=True,exist_ok=True)
    with (state_dir/'.cycle.lock').open('x') as stream:stream.write(p.canonical({'pid':os.getpid(),'stage':'desktop'}))
    try:
        hold=state_dir/'desktop_hold.json';state_file=state_dir/'state.json'
        if action=='begin-refresh':
            p.require(not hold.exists(),'Desktop hold already active')
            state=u.read_json(state_file);ticket=u.read_json(state_dir/'workflow.json')
            p.require(ticket['status']=='complete' and state['status']=='ready' and state['integration_status']=='success' and state['powerbi_refresh_authorized'],'Backend is not complete')
            # Existing retry rechecks exact database content and cached bundle, without updates.
            path,m=u.manifest(root/ticket['candidate'],ticket['candidate_sha256'],root)
            record={}
            def persist_hold(verified):
                record.update(candidate_sha256=verified['candidate_sha256'],bundle=verified['integration_bundle'],output=ticket['output'],started_utc=p.stamp(datetime.now(timezone.utc)))
                p.atomic(hold,record) # Still holding updater mutex/advisory lock.
                verified['powerbi_refresh_status']='running';p.atomic(state_file,verified)
            ready_retry(path,ticket['candidate_sha256'],m,root=root,state_dir=state_dir,output=root/ticket['output'],failpoint=lambda phase:None,after_verified=persist_hold)
            return record
        p.require(confirmed,'Confirm Desktop finished or cancellation fully stopped with --confirm-stopped')
        record=u.read_json(hold);state=u.read_json(state_file)
        p.require(state.get('target_identity')==u.ACTUAL_CONFIG,'Target configuration changed')
        p.require(state['candidate_sha256']==record['candidate_sha256'],'Held candidate changed')
        pointer=root/record['output']/'latest.json'
        p.require(p.digest(pointer)==record['bundle']['pointer_sha256'],'Held pointer changed')
        for name,sha in record['bundle']['output_sha256'].items():
            p.require(p.digest(root/record['output']/record['bundle']['run']/name)==sha,'Held CSV changed')
        conn=client=None
        try:
            conn,client,coll=u.guarded_connect();conn.execute('SELECT pg_advisory_lock(640064)')
            with closing(sqlite3.connect(root/state['plan']/'plan.sqlite')) as journal:
                u.snapshot(conn,coll,journal,'actual');u.compare(journal,allowed=('new',))
                p.require(u.fingerprints(journal,'actual')==state['verified'],'Held database version changed')
        finally:
            if conn:conn.close()
            if client:client.close()
        record.update(outcome=outcome,ended_utc=p.stamp(datetime.now(timezone.utc)))
        p.atomic(state_dir/'desktop_last.json',record)
        state['powerbi_refresh_status']='completed' if outcome=='success' else 'failed';p.atomic(state_file,state)
        hold.unlink();return record
    finally:(state_dir/'.cycle.lock').unlink()


def main():
    import argparse,uuid
    parser=argparse.ArgumentParser(description='Backend and protected manual Desktop refresh')
    parser.add_argument('command',choices=['backend','begin-refresh','end-refresh'])
    parser.add_argument('--config',required=True,help='Project-relative nonsecret local target JSON')
    parser.add_argument('--allow-actual',action='store_true')
    parser.add_argument('--baseline');parser.add_argument('--baseline-sha')
    parser.add_argument('--end');parser.add_argument('--confirm-stopped',action='store_true')
    parser.add_argument('--outcome',choices=['success','failed'],default='success')
    args=parser.parse_args()
    try:
        configure(args.config,args.allow_actual)
        if args.command!='backend':
            result=desktop(args.command,confirmed=args.confirm_stopped,outcome=args.outcome)
            print(p.canonical(result));return 0
        state_dir=p.ROOT/'refresh/database_state'
        baseline=args.baseline;sha=args.baseline_sha
        if (state_dir/'state.json').exists():
            state=u.read_json(state_dir/'state.json')
            if state['status']=='ready':ticket=u.read_json(state_dir/'workflow.json');baseline=ticket['candidate'];sha=state['candidate_sha256']
        p.require(baseline is not None and sha is not None,'First deployment needs approved baseline and SHA')
        client=p.Client(p.ROOT/'refresh/outputs'/('http-'+uuid.uuid4().hex))
        result=run_cycle(client,baseline=baseline,baseline_sha=sha,end=args.end)
        print(p.canonical({'status':'backend_complete','candidate_sha256':result['candidate_sha256'],'bundle':result['integration_bundle']}));return 0
    except Exception as error:
        print('Stopped:',type(error).__name__,'(private details suppressed; inspect durable receipts)');return 1


if __name__=='__main__':
    raise SystemExit(main())
