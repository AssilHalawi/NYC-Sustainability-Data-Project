"""Isolated end-to-end replay tests; no live HTTP or actual-server connections."""
from copy import deepcopy
from datetime import timedelta
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
import uuid
import zipfile

import workflow as w
u=w.u;p=w.p;ROOT=p.ROOT;OUT=ROOT/'refresh/outputs/phase65'
import test_database_updates as old_tests
import test_pipeline as fixtures

def data():
    result=fixtures.fixtures();result['tonnage']=[]
    boroughs={'MANHATTAN':1,'BRONX':2,'BROOKLYN':3,'QUEENS':4,'STATEN ISLAND':5}
    for month in ['2022 / 01','2022 / 02']:
        for district in sorted(p.cleaners.DISTRICTS):
            borough,n=district.rsplit('-',1)
            result['tonnage'].append(dict(month=month,borough=borough.title(),communitydistrict=n,borough_id=str(boroughs[borough]),**{f:'1' for f in p.cleaners.TON_FIELDS}))
    result['bins']*=2
    def row(key,**kwargs):return fixtures.request_row(key,created_date='2022-01-01T12:00:00',closed_date='2022-01-01T13:00:00',**kwargs)
    result['311']=[row('0'),row('1',borough='Unspecified',community_board='00 Unspecified'),
                   row('2',complaint_type='Litter Basket Request'),row('3',complaint_type='Seasonal Collection')]
    return result

class Flow(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.PipelineTests('test_bootstrap_and_repeated_incremental');self.fixture.setUp();self.root=self.fixture.root
        initial=data();raw=self.root/'data/raw'
        for name,filename in [('tonnage','waste_tonnage.csv'),('bins','recycling_bins.csv')]:
            with (raw/filename).open('w',encoding='utf-8',newline='') as f:
                writer=csv.DictWriter(f,fieldnames=list(initial[name][0]));writer.writeheader();writer.writerows(initial[name])
        (raw/'service_requests/2025-01.jsonl').unlink() # Newly created synthetic fixture only.
        (raw/'service_requests/2022-01.jsonl').write_text(''.join(p.canonical(r)+'\n' for r in initial['311']),encoding='utf-8')
        self.api=fixtures.Replay(initial)
        self.baseline_dir,self.baseline_m=p.run(self.api,self.root,now=fixtures.NOW,end='2026-11-01',page_size=17)
        self.baseline=self.baseline_dir/'manifest.json';self.baseline_sha=p.digest(self.baseline)
        self.conn,self.mongo,self.coll=u.guarded_connect()
        with self.conn.transaction():
            self.conn.execute('TRUNCATE public.monthly_tonnage,public.recycling_sites RESTART IDENTITY')
            self.conn.execute('DROP TABLE IF EXISTS public.refresh_control')
            sql=(ROOT/'sql/queries.sql').read_text();view='CREATE OR REPLACE VIEW'+sql.split('CREATE OR REPLACE VIEW',1)[1].split(';',1)[0]+';'
            self.conn.execute(view)
        self.coll.delete_many({});self.mongo.phase64_test.refresh_control.delete_many({})
        with u.closing(u.sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE new(name TEXT,key TEXT,value TEXT,PRIMARY KEY(name,key))')
            u.materialize(db,'new',self.baseline_m,self.root);u.postgres_apply(self.conn,db)
            self.coll.insert_many([v for _,v in u.rows(db,'new','311')])
        for row in self.api.data['tonnage']:
            if (row['month'],row['borough'],row['communitydistrict'])==('2022 / 01','Bronx','02'):row['refusetonscollected']='9.5'
        self.api.data['311'][0]['closed_date']='2022-01-01T14:00:00'
        self.api.data['311'].append(fixtures.request_row('new',created_date='2022-01-01T12:00:00',closed_date='2022-01-01T13:00:00'))
        self.state_dir=self.root/'refresh/database_state';self.output=self.root/'integration/outputs'
        self.archive=OUT/('case-'+uuid.uuid4().hex[:8]+'.zip')
    def tearDown(self):
        self.conn.close();self.mongo.close()
        with zipfile.ZipFile(self.archive,'x',zipfile.ZIP_DEFLATED) as z:
            z.writestr('test.json',json.dumps({'test':self._testMethodName,'source':'Synthetic acquisition-to-integration replay only'}))
            for file in self.root.rglob('*'):
                if file.is_file():z.write(file,file.relative_to(self.root).as_posix())
        with zipfile.ZipFile(self.archive) as z:self.assertIsNone(z.testzip())
        self.fixture.tearDown()
    def cycle(self,**kwargs):
        return w.run_cycle(self.api,baseline=self.baseline,baseline_sha=self.baseline_sha,root=self.root,
                           state_dir=self.state_dir,output=self.output,end='2026-11-01',**kwargs)
    def state(self):return u.read_json(self.state_dir/'state.json')
    def retry(self,**kwargs):
        ticket=u.read_json(self.state_dir/'workflow.json')
        return w.run_cycle(candidate=self.root/ticket['candidate'],candidate_sha=ticket['candidate_sha256'],
                           baseline=self.baseline,baseline_sha=self.baseline_sha,root=self.root,state_dir=self.state_dir,output=self.output,**kwargs)
    def folder(self):return self.output/u.read_json(self.output/'latest.json')['run']
    def test_success_and_historical_correction_values(self):
        state=self.cycle();self.assertTrue(state['powerbi_refresh_authorized'])
        self.assertEqual(state['reporting_end_exclusive'],'2022-03-01')
        with (self.folder()/'district_monthly.csv').open(newline='',encoding='utf-8') as f:rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),118)
        row=next(r for r in rows if r['district_key']=='BRONX-02' and r['month']=='2022-01-01')
        self.assertEqual(u.Decimal(row['refuse_tons']),u.Decimal('9.5'))
        self.assertEqual(row['adverse_requests'],'2');self.assertEqual(u.Decimal(row['mean_closure_hours']),u.Decimal('1.5'))
        with (self.folder()/'unassigned_monthly.csv').open(newline='',encoding='utf-8') as f:unknown=list(csv.DictReader(f))
        self.assertEqual(unknown[0]['adverse_requests'],'1')
        self.assertEqual(self.coll.count_documents({}),5)
    def test_repeated_run_reuses_bundle_without_acquisition_or_updates(self):
        self.cycle();before=(self.output/'latest.json').read_bytes();calls=len(self.api.calls)
        with patch.object(p,'run',side_effect=AssertionError('No acquisition')),patch.object(u,'apply',side_effect=AssertionError('No updates')):
            state=self.retry()
        self.assertEqual(calls,len(self.api.calls));self.assertEqual(before,(self.output/'latest.json').read_bytes());self.assertTrue(state['powerbi_refresh_authorized'])
    def test_integration_failure_resumes_without_updates(self):
        with self.assertRaises(RuntimeError):
            with patch.object(w.reporting,'read_mongo',side_effect=RuntimeError('Synthetic extraction failure')):self.cycle()
        self.assertEqual(self.state()['status'],'ready');self.assertFalse(self.state()['powerbi_refresh_authorized'])
        with patch.object(p,'run',side_effect=AssertionError('No acquisition')),patch.object(u,'apply',side_effect=AssertionError('No updates')):
            self.assertTrue(self.retry()['powerbi_refresh_authorized'])
    def test_partial_database_failure_then_complete_workflow_recovery(self):
        def fail(phase):
            if phase=='after_postgres':raise RuntimeError('Synthetic DB interruption')
        with self.assertRaises(RuntimeError):self.cycle(failpoint=fail)
        self.assertFalse((self.output/'latest.json').exists());self.assertFalse(self.state()['powerbi_refresh_authorized'])
        with patch.object(p,'run',side_effect=AssertionError('No repeat acquisition')),patch.object(u,'postgres_apply',side_effect=AssertionError('Already reconciled SQL must not be rewritten')):self.assertTrue(self.retry()['powerbi_refresh_authorized'])
    def test_failure_before_publication_preserves_previous_pointer(self):
        self.cycle();before=(self.output/'latest.json').read_bytes()
        self.api.data['311'][0]['closed_date']='2022-01-01T15:00:00'
        previous=u.read_json(self.state_dir/'workflow.json');self.baseline=self.root/previous['candidate'];self.baseline_sha=previous['candidate_sha256']
        def fail(phase):
            if phase=='before_publication':raise RuntimeError('Synthetic publication interruption')
        with self.assertRaises(RuntimeError):self.cycle(failpoint=fail)
        self.assertEqual(before,(self.output/'latest.json').read_bytes());self.assertFalse(self.state()['powerbi_refresh_authorized'])
        self.assertTrue(self.retry()['powerbi_refresh_authorized'])
        self.assertNotEqual(before,(self.output/'latest.json').read_bytes())
    def test_after_publication_before_acknowledgement_recovers_bundle(self):
        def fail(phase):
            if phase=='after_publication':raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):self.cycle(failpoint=fail)
        before=(self.output/'latest.json').read_bytes();self.assertFalse(self.state()['powerbi_refresh_authorized'])
        with patch.object(w.reporting,'run',side_effect=AssertionError('Do not republish')),patch.object(u,'apply',side_effect=AssertionError('Do not reapply')):self.retry()
        self.assertEqual(before,(self.output/'latest.json').read_bytes())
    def test_persisted_mongo_drift_blocks_publication(self):
        def corrupt(phase):
            if phase=='before_publication':self.coll.update_one({'_id':'0'},{'$set':{'status':'Open'}})
        with self.assertRaises(RuntimeError):self.cycle(failpoint=corrupt)
        self.assertFalse((self.output/'latest.json').exists());self.assertFalse(self.state()['powerbi_refresh_authorized'])
    def test_transient_mongo_aggregate_change_is_detected(self):
        original=w.reporting.read_mongo
        def wrong(*args,**kwargs):
            groups=original(*args,**kwargs);groups[0]['request_count']+=1;return groups
        with patch.object(w.reporting,'read_mongo',side_effect=wrong):
            with self.assertRaises(RuntimeError):self.cycle()
        self.assertFalse((self.output/'latest.json').exists())
    def test_real_transient_mongo_change_cannot_publish_wrong_aggregates(self):
        original=w.reporting.read_mongo
        def transient(*args,**kwargs):
            old=self.coll.find_one({'_id':'0'})
            try:
                self.coll.update_one({'_id':'0'},{'$set':{'closure_duration_hours':99.0}})
                return original(*args,**kwargs)
            finally:self.coll.replace_one({'_id':'0'},old)
        with patch.object(w.reporting,'read_mongo',side_effect=transient):
            with self.assertRaises(RuntimeError):self.cycle()
        self.assertFalse((self.output/'latest.json').exists());self.assertFalse(self.state()['powerbi_refresh_authorized'])
    def test_concurrent_updater_and_sql_writer_blocked(self):
        checked=[]
        def check(phase):
            if phase!='before_publication':return
            ticket=u.read_json(self.state_dir/'workflow.json')
            with self.assertRaises(FileExistsError):u.apply(self.root/ticket['candidate'],ticket['candidate_sha256'],self.baseline,self.baseline_sha,root=self.root,state_dir=self.state_dir)
            with u.psycopg.connect(**u.PG,autocommit=True) as other:
                self.assertFalse(other.execute('SELECT pg_try_advisory_lock(640064)').fetchone()[0])
                other.execute("SET lock_timeout='100ms'")
                with self.assertRaises(u.psycopg.errors.LockNotAvailable):other.execute('UPDATE monthly_tonnage SET refuse_tons=refuse_tons')
            checked.append(True)
        self.cycle(failpoint=check);self.assertTrue(checked)
    def test_inconsistent_database_marker_blocks_retry(self):
        self.cycle();self.mongo.phase64_test.refresh_control.update_one({'_id':'pipeline'},{'$set':{'candidate_sha256':'wrong'}})
        with self.assertRaises(p.ValidationError):self.retry()
        self.assertFalse(self.state()['powerbi_refresh_authorized'])
    def test_tampered_bundle_cannot_authorize_refresh(self):
        self.cycle();(self.folder()/'district_monthly.csv').write_text('tampered')
        with self.assertRaises(p.ValidationError):self.retry()
        self.assertFalse(self.state()['powerbi_refresh_authorized'])
    def test_complete_new_month_extends_period(self):
        self.cycle();previous=u.read_json(self.state_dir/'workflow.json');self.baseline=self.root/previous['candidate'];self.baseline_sha=previous['candidate_sha256']
        extra=[dict(r,month='2022 / 03') for r in self.api.data['tonnage'] if r['month']=='2022 / 02']
        self.api.data['tonnage'].extend(extra)
        state=self.cycle();self.assertEqual(state['reporting_end_exclusive'],'2022-04-01')
        with (self.folder()/'district_monthly.csv').open(newline='',encoding='utf-8') as f:self.assertEqual(len(list(csv.DictReader(f))),177)
    def test_incomplete_month_does_not_advance_period(self):
        extra=[dict(r,month='2022 / 03') for r in self.api.data['tonnage'] if r['month']=='2022 / 02'][:-1]
        self.api.data['tonnage'].extend(extra)
        self.assertEqual(self.cycle()['reporting_end_exclusive'],'2022-03-01')
    def test_pending_retry_cannot_change_output(self):
        with patch.object(w.reporting,'read_mongo',side_effect=RuntimeError('fixture failure')):
            with self.assertRaises(RuntimeError):self.cycle()
        with self.assertRaises(p.ValidationError):w.run_cycle(root=self.root,state_dir=self.state_dir,output=self.root/'different_output')
        with patch.object(p,'run',side_effect=AssertionError('No reacquisition')):
            result=w.run_cycle(root=self.root,state_dir=self.state_dir)
        self.assertTrue(result['powerbi_refresh_authorized'])
    def test_existing_powerbi_connection_contract(self):
        self.cycle();m=(ROOT/'powerbi/connections.m').read_text(encoding='utf-8')
        import re
        requests=m.split('// QUERY: FactRequests',1)[1].split('// QUERY:',1)[0]
        columns=re.search(r'Columns=\{(.*?)\}',requests,re.S).group(1)
        requested=re.findall(r'"([^\"]+)"',columns)
        self.assertTrue(set(requested)<=set(w.reporting.MONTHLY_COLUMNS))
        self.assertTrue(set(requested)<=set(w.reporting.UNASSIGNED_COLUMNS))
        inventory=m.split('// QUERY: FactInventory',1)[1].split('// QUERY:',1)[0]
        selected=re.search(r'Table.SelectColumns\(Key,\{(.*?)\}',inventory,re.S).group(1)
        self.assertTrue(set(re.findall(r'"([^\"]+)"',selected))<=set(w.INVENTORY_COLUMNS))
        self.assertIn('Receipt[schema_version] = 1',m);self.assertIn('ReadBinary("latest.json")',m)
        self.assertIn('Item="vw_district_monthly_waste"',m)
    def test_powerbi_lease_blocks_new_updates(self):
        self.cycle();state=self.state();state['powerbi_refresh_status']='running';p.atomic(self.state_dir/'state.json',state)
        with self.assertRaises(p.ValidationError):self.retry()
    def test_hard_exit_after_publication_and_recovery(self):
        # First acquire a candidate, then invoke the actual workflow in a child.
        folder,m=p.run(self.api,self.root,now=fixtures.NOW+timedelta(hours=2),end='2026-11-01');candidate=folder/'manifest.json'
        code="import sys,os;sys.path.insert(0,'refresh');import workflow as w;w.run_cycle(candidate=sys.argv[1],candidate_sha=sys.argv[2],baseline=sys.argv[3],baseline_sha=sys.argv[4],root=w.Path(sys.argv[5]),state_dir=w.Path(sys.argv[6]),output=w.Path(sys.argv[7]),failpoint=lambda phase:os._exit(74) if phase=='after_publication' else None)"
        child=subprocess.run([sys.executable,'-B','-c',code,str(candidate),p.digest(candidate),str(self.baseline),self.baseline_sha,str(self.root),str(self.state_dir),str(self.output)],cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(child.returncode,74);self.assertTrue((self.state_dir/'.update.lock').exists())
        self.assertFalse(self.state()['powerbi_refresh_authorized']);before=(self.output/'latest.json').read_bytes()
        # Confirmed-dead child only. Server connections release advisory/SQL locks.
        (self.state_dir/'.update.lock').unlink();(self.state_dir/'.cycle.lock').unlink()
        self.retry();self.assertEqual(before,(self.output/'latest.json').read_bytes())

def lifecycle(mode):
    old_tests.OUT=OUT/'servers';old_tests.OUT.mkdir(parents=True,exist_ok=True)
    if mode=='start' and (u.CACHE/'postgres/PG_VERSION').exists():
        source=ROOT/'refresh/outputs/phase64/initdb.json'
        p.atomic(old_tests.OUT/'initdb.json',{'reused_from':str(source.relative_to(ROOT)),'source_sha256':p.digest(source),'initialization_performed':False})
    getattr(old_tests,mode)()

def tests():
    OUT.mkdir(parents=True,exist_ok=True)
    with (OUT/'tests.log').open('w',encoding='utf-8') as stream:
        result=unittest.TextTestRunner(stream=stream,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Flow))
    p.atomic(OUT/'tests.json',{'tests':result.testsRun,'errors':len(result.errors),'failures':len(result.failures),'success':result.wasSuccessful()})
    print((OUT/'tests.log').read_text(),flush=True)
    return result.wasSuccessful()

def regressions():
    # Keep every prior phase's receipts intact; redirect the existing harness.
    old_tests.OUT=OUT/'regression64';old_tests.OUT.mkdir(parents=True,exist_ok=True)
    with (old_tests.OUT/'tests.log').open('w',encoding='utf-8') as stream:
        result=unittest.TextTestRunner(stream=stream,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(old_tests.Updates))
    previous=subprocess.run([sys.executable,'-B','refresh/test_pipeline.py'],cwd=ROOT,capture_output=True,text=True)
    (OUT/'acquisition_regression.log').write_text(previous.stdout+previous.stderr,encoding='utf-8')
    p.atomic(OUT/'regressions.json',{'database_tests':result.testsRun,'database_success':result.wasSuccessful(),
                                 'acquisition_tests':32,'acquisition_exit_code':previous.returncode})
    print('Database regressions:',result.wasSuccessful(),'acquisition exit:',previous.returncode,flush=True)
    return result.wasSuccessful() and previous.returncode==0

if __name__=='__main__':
    if sys.argv[1] in ['start','stop']:lifecycle(sys.argv[1])
    elif sys.argv[1]=='test':sys.exit(0 if tests() else 1)
    elif sys.argv[1]=='regressions':sys.exit(0 if regressions() else 1)
