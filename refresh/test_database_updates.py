"""Real isolated PostgreSQL/MongoDB tests. Never use ports 5432/27017.

Modes start/test/stop are explicit. Server data, commands, logs, fixture
candidates and update journals remain project-local. No production CLI invoked.
"""
import argparse
from copy import deepcopy
from datetime import timedelta
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import unittest
from unittest.mock import patch
import uuid

import database_updates as u
import test_pipeline as fixtures

ROOT=u.ROOT;CACHE=u.CACHE;OUT=ROOT/'refresh/outputs/phase64'
PGBIN=Path('C:/Program Files/PostgreSQL/18/bin')

def command(args,name):
    with (OUT/(name+'.log')).open('w',encoding='utf-8') as f:
        result=subprocess.run([str(a) for a in args],stdout=f,stderr=f,cwd=ROOT)
    u.p.atomic(OUT/(name+'.json'),{'command':[str(a) for a in args],'exit_code':result.returncode})
    if result.returncode:raise RuntimeError(name+' failed; see saved log')

def port_open(port):
    try:
        with socket.create_connection(('127.0.0.1',port),timeout=.3):return True
    except OSError:return False

def start():
    OUT.mkdir(parents=True,exist_ok=True);CACHE.mkdir(parents=True,exist_ok=True)
    assert not port_open(55432) and not port_open(55433),'Preserve existing servers; review before startup'
    if not (CACHE/'postgres/PG_VERSION').exists():
        command([PGBIN/'initdb.exe','-D',CACHE/'postgres','-U','postgres','-A','trust','--encoding=UTF8','--locale=C'],'initdb')
    else:
        assert (OUT/'initdb.json').exists() and (CACHE/'postgres/PG_VERSION').read_text().strip()=='18','Unrecognized test cluster'
    command([PGBIN/'pg_ctl.exe','-D',CACHE/'postgres','-l',OUT/'postgres.log','-o','-h 127.0.0.1 -p 55432','-w','start'],'postgres_start')
    (CACHE/'mongo').mkdir(exist_ok=True)
    args=['C:/Program Files/MongoDB/Server/9.0/bin/mongod.exe','--dbpath',str(CACHE/'mongo'),'--bind_ip','127.0.0.1','--port','55433','--logpath',str(OUT/'mongo.log'),'--wiredTigerCacheSizeGB','0.25']
    with (OUT/'mongo_start.log').open('ab') as f:process=subprocess.Popen(args,stdout=f,stderr=f,creationflags=subprocess.CREATE_NO_WINDOW)
    u.p.atomic(OUT/'mongo_start.json',{'command':args,'pid':process.pid})
    for _ in range(60):
        if port_open(55433):break
        if process.poll() is not None:raise RuntimeError('MongoDB exited')
        time.sleep(.5)
    else:raise RuntimeError('MongoDB startup timeout')
    # Initialize only this guarded fresh cluster using existing schema definitions.
    with u.psycopg.connect(**(u.PG|{'dbname':'postgres'}),autocommit=True) as conn:
        assert Path(conn.execute('SHOW data_directory').fetchone()[0]).resolve()==(CACHE/'postgres').resolve()
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname=%s",('phase64_test',)).fetchone():
            conn.execute('CREATE DATABASE phase64_test')
    with u.psycopg.connect(**u.PG,autocommit=True) as conn:
        text=(ROOT/'sql/schema.sql').read_text();conn.execute('\n'.join(x for x in text.splitlines() if not x.startswith('\\')))
        text=(ROOT/'sql/load.sql').read_text();refs='INSERT INTO public.boroughs'+text.split('INSERT INTO public.boroughs',1)[1].split('DO $$',1)[0]
        conn.execute(refs)
    with u.MongoClient(u.MONGO_URI,serverSelectionTimeoutMS=5000) as client:
        options=client.admin.command('getCmdLineOpts')['parsed'];assert Path(options['storage']['dbPath']).resolve()==(CACHE/'mongo').resolve()
        if 'service_requests' in client.phase64_test.list_collection_names():
            u.p.mapping.checked_collection(client,'phase64_test','service_requests')
        else:
            client.phase64_test.create_collection('service_requests',validator={'$jsonSchema':u.p.mapping.SCHEMA},validationLevel='strict',validationAction='error')
    print('Started fresh isolated PostgreSQL/MongoDB on 55432/55433',flush=True)

def stop():
    if port_open(55433):
        with u.MongoClient(u.MONGO_URI,serverSelectionTimeoutMS=2000) as client:
            options=client.admin.command('getCmdLineOpts')['parsed'];assert Path(options['storage']['dbPath']).resolve()==(CACHE/'mongo').resolve()
            try:client.admin.command('shutdown',force=False)
            except u.p.mapping.PyMongoError:pass
    if port_open(55432):command([PGBIN/'pg_ctl.exe','-D',CACHE/'postgres','-m','fast','-w','stop'],'postgres_stop')
    for _ in range(30):
        if not port_open(55432) and not port_open(55433):break
        time.sleep(.3)
    assert not port_open(55432) and not port_open(55433)
    u.p.atomic(OUT/'shutdown.json',{'postgres_stopped':True,'mongo_stopped':True})
    print('Isolated servers stopped',flush=True)

class Updates(unittest.TestCase):
    def setUp(self):
        self.case=fixtures.PipelineTests('test_bootstrap_and_repeated_incremental');self.case.setUp()
        self.root=self.case.root
        self.case.client.data['311']=[fixtures.request_row(str(i)) for i in range(3)]
        self.case.client.data['bins']*=2
        self.bdir,self.bm=self.case.run_candidate();self.baseline=self.bdir/'manifest.json'
        self.base_sha=u.p.digest(self.baseline)
        self.state_dir=self.root/'refresh/database_state'
        self.conn,self.client,self.coll=u.guarded_connect()
        with self.conn.transaction():
            self.conn.execute('TRUNCATE public.monthly_tonnage,public.recycling_sites RESTART IDENTITY')
            self.conn.execute('DROP TABLE IF EXISTS public.refresh_control')
        self.coll.delete_many({});self.client.phase64_test.refresh_control.delete_many({})
        with u.closing(u.sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE new(name TEXT,key TEXT,value TEXT,PRIMARY KEY(name,key))')
            u.materialize(db,'new',self.bm,self.root);u.postgres_apply(self.conn,db)
            docs=[doc for _,doc in u.rows(db,'new','311')]
            if docs:self.coll.insert_many(docs)
        self.case.client.data['tonnage'][0]['refusetonscollected']='9.5'
        self.case.client.data['311'][0]['closed_date']='2025-01-01T14:00:00'
        self.case.client.data['311'].append(fixtures.request_row('new'))
        self.cdir,self.cm=self.case.run_candidate(now=fixtures.NOW+timedelta(hours=1));self.candidate=self.cdir/'manifest.json'
        self.cand_sha=u.p.digest(self.candidate)
        self.retain=OUT/('case-'+uuid.uuid4().hex[:8]+'.zip')
    def tearDown(self):
        self.conn.close();self.client.close()
        import zipfile
        with zipfile.ZipFile(self.retain,'x',zipfile.ZIP_DEFLATED) as z:
            z.writestr('test.json',json.dumps({'test':self._testMethodName,'source':'Synthetic fixtures, not NYC observations'}))
            for path in self.root.rglob('*'):
                if path.is_file():z.write(path,path.relative_to(self.root).as_posix())
        with zipfile.ZipFile(self.retain) as z:self.assertIsNone(z.testzip())
        self.case.tearDown()
    def apply(self,**kwargs):
        return u.apply(self.candidate,self.cand_sha,self.baseline,self.base_sha,root=self.root,state_dir=self.state_dir,batch_size=1,**kwargs)
    def state(self):return u.read_json(self.state_dir/'state.json')
    def clone_rows(self,m,name,raw_rows):
        m=deepcopy(m);tag='reviewed-fixture-'+uuid.uuid4().hex
        rp=self.root/'data/raw/refresh'/tag/(name+'.jsonl');cp=self.root/'data/clean/refresh'/tag/(name+'.jsonl')
        rp.parent.mkdir(parents=True);cp.parent.mkdir(parents=True)
        cleaner={'311':u.p.cleaners.clean_311,'tonnage':u.p.cleaners.clean_tonnage,'bins':u.p.cleaners.clean_bins}[name]
        prepared=json.loads(cleaner(raw_rows).to_json(orient='records',date_format='iso',double_precision=15)) if raw_rows else []
        rp.write_text(''.join(u.p.canonical(r)+'\n' for r in raw_rows),encoding='utf-8')
        cp.write_text(''.join(u.p.canonical(r)+'\n' for r in prepared),encoding='utf-8')
        entry={'raw':rp.relative_to(self.root).as_posix(),'clean':cp.relative_to(self.root).as_posix(),'rows':len(prepared),'month':'2025-01' if name=='311' else None}
        for kind,path in [('raw',rp),('clean',cp)]:entry[kind+'_sha256']=u.p.digest(path);entry[kind+'_bytes']=path.stat().st_size
        m['files'][name]=[entry];m['records'][name]=len(prepared)
        if name=='311':m['monthly_controls']={k:len(prepared) if k=='2025-01' else 0 for k in m['monthly_controls']}
        target=self.root/'refresh/outputs'/tag/'manifest.json';target.parent.mkdir(parents=True)
        u.p.atomic(target,m);return target,m
    def approval(self):
        plans=list((self.state_dir/'runs').glob('*/plan.json'));self.assertEqual(len(plans),1)
        plan=u.read_json(plans[0]);return {'approved':True,**{k:plan[k] for k in ['baseline_sha256','candidate_sha256','removal_sha256']},'authority':'SYNTHETIC TEST ONLY'}
    def test_new_corrections_repeat_and_bin_multiplicity(self):
        result=self.apply();self.assertEqual(result['status'],'ready')
        self.assertEqual(self.coll.count_documents({}),4)
        self.assertEqual(self.conn.execute('SELECT refuse_tons FROM monthly_tonnage').fetchone()[0],u.Decimal('9.5'))
        before=self.conn.execute('SELECT * FROM recycling_sites ORDER BY site_record_id').fetchall()
        self.apply();self.assertEqual(before,self.conn.execute('SELECT * FROM recycling_sites ORDER BY site_record_id').fetchall())
        self.assertEqual(len(before),2);self.assertTrue(self.state()['integration_eligible'])
        self.assertFalse(self.state()['integration_publication_authorized'])
        plan=next((self.state_dir/'runs').glob('*/plan.sqlite'))
        with u.closing(u.sqlite3.connect(plan)) as db:
            self.assertEqual(u.fingerprints(db,'actual'),u.fingerprints(db,'new'))
    def test_postgres_commit_then_failure_recovers(self):
        def fail(phase):
            if phase=='after_postgres':raise RuntimeError('Synthetic lost process')
        with self.assertRaises(RuntimeError):self.apply(failpoint=fail)
        self.assertEqual(self.state()['status'],'updating');self.assertFalse(self.state()['mongo_verified'])
        self.assertEqual(self.apply()['status'],'ready')
    def test_partial_mongo_failure_and_replay(self):
        def fail(phase):
            if phase=='mongo_batch':raise ConnectionError('Synthetic uncertain batch result')
        with self.assertRaises(ConnectionError):self.apply(failpoint=fail)
        self.assertFalse(self.state()['integration_eligible']);self.assertEqual(self.apply()['status'],'ready')
    def test_keyboard_interrupt_recovery(self):
        def fail(phase):
            if phase=='after_mongo':raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):self.apply(failpoint=fail)
        self.assertEqual(self.apply()['status'],'ready')
    def test_postgres_constraint_failure_preserves_baseline(self):
        with patch.object(u,'postgres_apply',side_effect=u.psycopg.OperationalError('fixture unavailable')):
            with self.assertRaises(u.psycopg.OperationalError):self.apply()
        self.assertEqual(self.conn.execute('SELECT refuse_tons FROM monthly_tonnage').fetchone()[0],u.Decimal('1'))
        self.assertEqual(self.apply()['status'],'ready')
    def test_precommit_sql_error_rolls_back(self):
        original=u.postgres_apply
        def broken(conn,db):
            with conn.transaction():
                conn.execute('UPDATE monthly_tonnage SET refuse_tons=99')
                conn.execute("INSERT INTO monthly_tonnage(district_key,month,refuse_tons) VALUES('BRONX-02','2025-01-01',-1)")
        with patch.object(u,'postgres_apply',side_effect=broken):
            with self.assertRaises(u.psycopg.Error):self.apply()
        self.assertEqual(self.conn.execute('SELECT refuse_tons FROM monthly_tonnage').fetchone()[0],u.Decimal('1'))
        self.assertEqual(self.apply()['status'],'ready')
    def test_value_only_baseline_drift_blocks(self):
        self.coll.update_one({'_id':'0'},{'$set':{'status':'Open'}})
        with self.assertRaises(u.p.ValidationError):self.apply()
        self.assertFalse((self.state_dir/'state.json').exists())
    def test_postgres_baseline_drift_blocks(self):
        self.conn.execute('UPDATE monthly_tonnage SET refuse_tons=88')
        with self.assertRaises(u.p.ValidationError):self.apply()
    def test_invalid_hash_before_connection(self):
        with patch.object(u,'guarded_connect',side_effect=AssertionError('Must not connect')):
            with self.assertRaises(u.p.ValidationError):u.apply(self.candidate,'bad',self.baseline,self.base_sha,root=self.root)
    def test_changed_file_before_connection(self):
        entry=self.cm['files']['311'][0];(self.root/entry['clean']).write_text('corrupt')
        with patch.object(u,'guarded_connect',side_effect=AssertionError('Must not connect')):
            with self.assertRaises(u.p.ValidationError):self.apply()
    def test_duplicate_clean_records_rejected_even_with_new_hash(self):
        entry=self.cm['files']['311'][0];path=self.root/entry['clean'];path.write_text(path.read_text()*2)
        entry['clean_sha256']=u.p.digest(path);entry['clean_bytes']=path.stat().st_size
        u.p.atomic(self.candidate,self.cm);self.cand_sha=u.p.digest(self.candidate)
        with self.assertRaises(u.p.ValidationError):self.apply()
    def test_pending_plan_blocks_different_candidate(self):
        with self.assertRaises(RuntimeError):self.apply(failpoint=lambda x: (_ for _ in ()).throw(RuntimeError()) if x=='after_postgres' else None)
        with self.assertRaises(u.p.ValidationError):u.apply(self.baseline,self.base_sha,self.baseline,self.base_sha,root=self.root,state_dir=self.state_dir)
        self.assertEqual(self.apply()['status'],'ready')
    def test_recovery_detects_unrelated_manual_change(self):
        with self.assertRaises(RuntimeError):self.apply(failpoint=lambda x: (_ for _ in ()).throw(RuntimeError()) if x=='after_postgres' else None)
        self.coll.update_one({'_id':'1'},{'$set':{'resolution_description':'Unplanned change'}})
        with self.assertRaises(u.p.ValidationError):self.apply()
        self.assertFalse(self.state()['integration_eligible'])
    def test_review_candidate_and_gate(self):
        m=deepcopy(self.cm);m['status']='review_required';u.p.atomic(self.candidate,m);self.cand_sha=u.p.digest(self.candidate)
        with self.assertRaises(u.p.ValidationError):self.apply()
        self.assertFalse((self.state_dir/'state.json').exists())
    def test_guard_blocks_integration_without_connection(self):
        self.apply()
        sys.path.insert(0,str(ROOT/'integration'));import integration
        with patch.object(integration,'read_postgres',side_effect=AssertionError('Must not connect')):
            with self.assertRaises(integration.ValidationError):integration.run({},'invalid','2022-01-01','2026-11-01',refresh_state=self.state_dir/'state.json')
        with self.assertRaises(u.p.ValidationError):u.reporting_guard(self.state_dir/'state.json')
    def test_unapproved_then_explicit_request_removal(self):
        self.candidate,self.cm=self.clone_rows(self.cm,'311',[r for r in self.case.client.data['311'] if r['unique_key']!='2'])
        self.cand_sha=u.p.digest(self.candidate)
        with self.assertRaisesRegex(u.p.ValidationError,'approval required'):self.apply()
        self.assertIsNotNone(self.coll.find_one({'_id':'2'}))
        approval=self.approval();wrong=approval|{'candidate_sha256':'wrong'}
        with self.assertRaises(u.p.ValidationError):self.apply(approval=wrong)
        self.apply(approval=approval);self.assertIsNone(self.coll.find_one({'_id':'2'}));self.apply()
    def test_inventory_removal_preserves_remaining_multiplicity(self):
        self.candidate,self.cm=self.clone_rows(self.cm,'bins',self.case.client.data['bins'][:1]);self.cand_sha=u.p.digest(self.candidate)
        with self.assertRaises(u.p.ValidationError):self.apply()
        self.assertEqual(self.conn.execute('SELECT count(*) FROM recycling_sites').fetchone()[0],2)
        self.apply(approval=self.approval());self.assertEqual(self.conn.execute('SELECT count(*) FROM recycling_sites').fetchone()[0],1)
    def test_approved_tonnage_key_removal(self):
        raw=list(u.p.records([self.root/self.bm['files']['tonnage'][0]['raw']]))
        extra=deepcopy(raw[0]);extra['communitydistrict']='03';raw.append(extra)
        self.baseline,self.bm=self.clone_rows(self.bm,'tonnage',raw);self.base_sha=u.p.digest(self.baseline)
        self.conn.execute("INSERT INTO monthly_tonnage SELECT 'BRONX-03',month,"+','.join(u.TON)+" FROM monthly_tonnage WHERE district_key='BRONX-02'")
        with self.assertRaises(u.p.ValidationError):self.apply()
        self.apply(approval=self.approval());self.assertEqual(self.conn.execute('SELECT count(*) FROM monthly_tonnage').fetchone()[0],1)
    def test_hard_exit_leaves_lock_and_durable_recovery(self):
        code="import os,sys;sys.path.insert(0,'refresh');import database_updates as u;u.apply(*sys.argv[1:5],root=u.Path(sys.argv[5]),state_dir=u.Path(sys.argv[6]),batch_size=1,failpoint=lambda x:os._exit(73) if x=='after_postgres' else None)"
        result=subprocess.run([sys.executable,'-B','-c',code,str(self.candidate),self.cand_sha,str(self.baseline),self.base_sha,str(self.root),str(self.state_dir)],cwd=ROOT,capture_output=True,text=True)
        (self.root/'hard_exit.json').write_text(json.dumps({'exit_code':result.returncode,'stdout':result.stdout,'stderr':result.stderr}),encoding='utf-8')
        self.assertEqual(result.returncode,73);self.assertTrue((self.state_dir/'.update.lock').exists())
        self.assertEqual(self.state()['status'],'updating')
        # Child has exited; clear only its known stale fixture lock.
        (self.state_dir/'.update.lock').unlink();self.assertEqual(self.apply()['status'],'ready')
    def test_real_ordered_bulk_validator_failure_recovers(self):
        from pymongo import ReplaceOne
        from pymongo.errors import BulkWriteError
        def partial(coll,documents,output):
            coll.bulk_write([ReplaceOne({'_id':documents[0]['_id']},documents[0],upsert=True),
                             ReplaceOne({'_id':'invalid-fixture'},{'_id':'invalid-fixture','wrong':True},upsert=True)],ordered=True)
        with patch.object(u.p.mapping,'write_batch',side_effect=partial):
            with self.assertRaises(BulkWriteError):self.apply()
        self.assertIsNone(self.coll.find_one({'_id':'invalid-fixture'}))
        self.assertFalse(self.state()['integration_eligible']);self.assertEqual(self.apply()['status'],'ready')
    def test_extra_unplanned_document_blocks(self):
        row=fixtures.request_row('unplanned');prepared=json.loads(u.p.cleaners.clean_311(row).to_json(orient='records',date_format='iso',double_precision=15))[0]
        doc,_=u.p.mapping.transform_record(prepared,'fixture.jsonl',1);self.coll.insert_one(doc)
        with self.assertRaises(u.p.ValidationError):self.apply()
    def test_next_candidate_uses_applied_lineage(self):
        self.apply();self.case.client.data['311'][0]['closed_date']='2025-01-01T15:00:00'
        folder,m=self.case.run_candidate(now=fixtures.NOW+timedelta(hours=2));new=folder/'manifest.json'
        state=u.apply(new,u.p.digest(new),self.candidate,self.cand_sha,root=self.root,state_dir=self.state_dir)
        self.assertEqual(state['status'],'ready');self.assertEqual(self.coll.find_one({'_id':'0'})['closure_duration_hours'],3.0)
    def test_recovery_plan_checksum_drift_blocks(self):
        with self.assertRaises(RuntimeError):self.apply(failpoint=lambda x: (_ for _ in ()).throw(RuntimeError()) if x=='after_postgres' else None)
        plan=next((self.state_dir/'runs').glob('*/plan.sqlite'))
        with u.closing(u.sqlite3.connect(plan)) as db:
            with db:db.execute("UPDATE new SET value='null' WHERE name='311'")
        with self.assertRaises(u.p.ValidationError):self.apply()
    def test_original_csv_baseline_adapter_offline(self):
        # Read/hash original source evidence only; no actual database access.
        original=u.historical_baseline(ROOT)
        original['files']['311']=[];original['records']['311']=0;original['monthly_controls']={}
        with u.closing(u.sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE old(name TEXT,key TEXT,value TEXT,PRIMARY KEY(name,key))')
            u.materialize(db,'old',original,ROOT)
            self.assertEqual(db.execute("SELECT count(*) FROM old WHERE name='tonnage'").fetchone()[0],25355)
            self.assertEqual(db.execute("SELECT count(*) FROM old WHERE name='bins'").fetchone()[0],76)
    def test_schema_drift_after_enrollment_blocks(self):
        self.apply();self.conn.execute('ALTER TABLE public.monthly_tonnage DROP CONSTRAINT monthly_tonnage_month_check')
        try:
            with self.assertRaises(u.p.ValidationError):self.apply()
        finally:
            self.conn.execute('ALTER TABLE public.monthly_tonnage ADD CONSTRAINT monthly_tonnage_month_check CHECK(isfinite(month) AND extract(day from month)=1)')
    def test_gate_change_mid_integration_preserves_pointer(self):
        sys.path.insert(0,str(ROOT/'integration'));import integration
        state=self.root/'gate.json';u.p.atomic(state,{'status':'ready','postgres_verified':True,'mongo_verified':True,'integration_publication_authorized':True})
        output=self.root/'publication';output.mkdir();pointer=output/'latest.json';pointer.write_text('previous validated publication')
        def change_gate(*args,**kwargs):
            u.p.atomic(state,{'status':'updating','integration_publication_authorized':False});return []
        with patch.object(integration,'verify_sources',return_value=({},{})),patch.object(integration,'read_postgres',return_value={'read_only':'on'}),patch.object(integration,'read_mongo',side_effect=change_gate),patch.object(integration,'integrate',return_value=([],[],[{'district_key':'BRONX-02'}],{})):
            with self.assertRaises(RuntimeError):integration.run({},'fixture','2022-01-01','2026-11-01',output=output,refresh_state=state)
        self.assertEqual(pointer.read_text(),'previous validated publication')
    def test_alternate_state_cannot_steal_pending_database_update(self):
        with self.assertRaises(RuntimeError):self.apply(failpoint=lambda x: (_ for _ in ()).throw(RuntimeError()) if x=='after_postgres' else None)
        with self.assertRaises(u.p.ValidationError):u.apply(self.candidate,self.cand_sha,self.baseline,self.base_sha,root=self.root,state_dir=self.root/'other_state')
        self.assertEqual(self.apply()['status'],'ready')
    def test_integer_overflow_rejected_before_connection(self):
        raw=deepcopy(self.case.client.data['bins']);raw[0]['paper_bins']='3000000000'
        self.candidate,self.cm=self.clone_rows(self.cm,'bins',raw);self.cand_sha=u.p.digest(self.candidate)
        with patch.object(u,'guarded_connect',side_effect=AssertionError('Must not connect')):
            with self.assertRaises(u.p.ValidationError):self.apply()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['start','test','stop']);args=parser.parse_args()
    if args.mode=='start':start()
    elif args.mode=='stop':stop()
    else:
        suite=unittest.defaultTestLoader.loadTestsFromTestCase(Updates)
        with (OUT/'tests.log').open('w',encoding='utf-8') as stream:
            result=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
        u.p.atomic(OUT/'tests.json',{'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'success':result.wasSuccessful()})
        print((OUT/'tests.log').read_text(),flush=True);sys.exit(0 if result.wasSuccessful() else 1)
