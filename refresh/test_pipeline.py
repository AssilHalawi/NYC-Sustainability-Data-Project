"""Isolated fixtures/replay tests. All scratch files remain inside this project."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import csv
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import pipeline as p

NOW=datetime(2026,11,30,12,tzinfo=timezone.utc)

def request_row(key='1', **changes):
    row=dict(unique_key=key,created_date='2025-01-01T12:00:00',closed_date='2025-01-01T13:00:00',
             status='Closed',agency='DSNY',complaint_type='Missed Collection',descriptor='All',
             borough='BRONX',community_board='02 BRONX',incident_zip='01234')
    row.update(changes); return row

def fixtures():
    ton=dict(month='2025 / 01',borough='Bronx',communitydistrict='02',borough_id='2',
             **{k:'1' for k in p.cleaners.TON_FIELDS})
    bins=dict(dsny_zone='BX',dsny_district='BX02',site_type='PARK',site_location='Synthetic fixture',partner='N/A',paper_bins='1',mgp_bins='2')
    return {'tonnage':[ton],'bins':[bins],'311':[request_row()]}

class Replay:
    """Evaluate the exact SoQL WHERE/ORDER subset against fixture SQLite only."""
    def __init__(self,data):
        self.data=deepcopy(data); self.calls=[]; self.fail_at=None; self.schema_changed=False; self.revision_changed=False
        self.meta={n:json.loads((p.ROOT/'acquisition/outputs'/f'metadata_{n}.json').read_text()) for n in p.DATASETS}
    def read(self,name,params=None,metadata=False):
        self.calls.append((name,params,metadata))
        if len(self.calls)==self.fail_at: raise ConnectionError('fixture interruption')
        if metadata:
            result=deepcopy(self.meta[name])
            if self.schema_changed: result['columns'][0]['dataTypeName']='new_type'
            if self.revision_changed and len(self.calls)>10: result['rowsUpdatedAt']+=1
            return result
        rows=self.data[name]
        fields=list(p.schema(self.meta[name]))+[':updated_at']
        with sqlite3.connect(':memory:') as db:
            db.execute('CREATE TABLE source ('+','.join('"'+f+'" TEXT' for f in fields)+')')
            for r in rows:
                db.execute('INSERT INTO source VALUES ('+','.join('?' for _ in fields)+')',
                           [r.get(f,'2026-11-29T00:00:00.000Z' if f==':updated_at' else None) for f in fields])
            where=params.get('$where','1=1').replace(':updated_at','":updated_at"')
            if params['$select']=='count(*) as n':
                return [{'n':str(db.execute('SELECT count(*) FROM source WHERE '+where).fetchone()[0])}]
            order=params.get('$order','rowid').replace(':updated_at','":updated_at"')
            indexes=db.execute('SELECT rowid FROM source WHERE '+where+' ORDER BY '+order+' LIMIT '+str(params['$limit'])).fetchall()
        return [{**rows[i-1],**({':updated_at':rows[i-1].get(':updated_at','2026-11-29T00:00:00.000Z')} if ':updated_at' in params['$select'] else {})} for i, in indexes]

class PipelineTests(unittest.TestCase):
    def setUp(self):
        cache=p.ROOT/'.cache/refresh'; cache.mkdir(exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=cache); self.root=Path(self.temp.name)
        self.data=fixtures(); self.client=Replay(self.data)
        raw=self.root/'data/raw'; (raw/'service_requests').mkdir(parents=True)
        clean=self.root/'data/clean';(clean/'service_requests').mkdir(parents=True)
        for name,file in [('tonnage','waste_tonnage.csv'),('bins','recycling_bins.csv')]:
            with (raw/file).open('w',newline='',encoding='utf-8') as f:
                writer=csv.DictWriter(f,fieldnames=list(self.data[name][0]));writer.writeheader();writer.writerows(self.data[name])
            frame=(p.cleaners.clean_tonnage if name=='tonnage' else p.cleaners.clean_bins)(self.data[name])
            frame.to_csv(clean/file,index=False)
        (raw/'service_requests/2025-01.jsonl').write_text(p.canonical(self.data['311'][0])+'\n',encoding='utf-8')
        request=json.loads(p.cleaners.clean_311(self.data['311']).to_json(orient='records',date_format='iso',double_precision=15))[0]
        (clean/'service_requests/2025-01.jsonl').write_text(p.canonical(request)+'\n',encoding='utf-8')
        manifest={'tonnage':{'rows':1},'bins':{'rows':1},'311':{'rows':1,'partitions':[{'month':'2025-01','rows':1}]}}
        (clean/'manifest.json').write_text(p.canonical(manifest),encoding='utf-8')
    def tearDown(self): self.temp.cleanup()
    def run_candidate(self,**kwargs):
        return p.run(self.client,self.root,now=kwargs.pop('now',NOW),end='2026-11-01',
                     page_size=kwargs.pop('page_size',1),**kwargs)
    def pointer(self):return (self.root/'refresh/latest_acquisition.json').read_bytes()
    def test_bootstrap_and_repeated_incremental(self):
        _,first=self.run_candidate(); self.assertEqual(first['status'],'success')
        self.assertEqual(first['mode'],'incremental')
        self.assertEqual(first['baseline'],'validated_historical')
        self.assertEqual(first['initial_checkpoint_utc'],'2026-11-25T21:28:12.853Z')
        self.assertEqual(first['acquisition_bounds']['lower_inclusive'],'2026-11-18T21:28:12.853Z')
        _,second=self.run_candidate(now=NOW+timedelta(hours=1))
        self.assertEqual(second['mode'],'incremental');self.assertEqual(second['changes']['311'],dict(new=0,modified=0,unchanged=1,potentially_removed=0))
        self.assertEqual(second['reporting_end_exclusive'],'2026-11-01')
    def test_historical_correction_new_record_and_moved_month(self):
        self.run_candidate(); self.client.data['311'][0]['created_date']='2024-01-01T00:00:00'
        self.client.data['311'].append(request_row('2'))
        _,result=self.run_candidate(now=NOW+timedelta(hours=1))
        self.assertEqual(result['changes']['311']['modified'],1);self.assertEqual(result['changes']['311']['new'],1)
        self.assertEqual({e['month'] for e in result['files']['311']},{'2024-01','2025-01'})

    def test_new_month_is_complete_even_when_record_modification_is_old(self):
        self.run_candidate()
        self.client.data['311'].append(request_row('november',created_date='2026-11-03T12:00:00',
                                                    **{':updated_at':'2020-01-01T00:00:00.000Z'}))
        _,result=p.run(self.client,self.root,now=NOW+timedelta(days=2),end='2026-12-01',page_size=1)
        self.assertEqual(result['changes']['311']['new'],1)
        self.assertEqual(result['monthly_controls']['2026-11'],1)
        full_month=[params for name,params,meta in self.client.calls if name=='311' and not meta and
                    params.get('$order')=='created_date ASC,unique_key ASC']
        self.assertTrue(full_month)

    def test_weekly_run_remains_incremental(self):
        self.run_candidate(); _,result=self.run_candidate(now=NOW+timedelta(days=7))
        self.assertEqual(result['mode'],'incremental')

    def test_manual_full_reconciliation_is_optional(self):
        self.run_candidate(); _,result=self.run_candidate(now=NOW+timedelta(days=7),force_full=True)
        self.assertEqual(result['mode'],'manual_full_reconciliation')
    def test_removal_requires_review_preserves_checkpoint(self):
        self.run_candidate(); prior=self.pointer();self.client.data['311']=[]
        _,result=self.run_candidate(force_full=True)
        self.assertEqual(result['status'],'review_required');self.assertFalse(result['loadable'])
        self.assertEqual(result['records']['311'],1);self.assertEqual(prior,self.pointer())
    def test_interruption_keeps_checkpoint_and_replay_recovers(self):
        self.run_candidate(); prior=self.pointer(); self.client.fail_at=len(self.client.calls)+6
        with self.assertRaises(ConnectionError):self.run_candidate()
        self.assertEqual(prior,self.pointer());self.assertFalse((self.root/'refresh/.acquisition.lock').exists())
        self.client.fail_at=None;self.assertEqual(self.run_candidate()[1]['status'],'success')
    def test_schema_change_stops_before_candidate(self):
        self.client.schema_changed=True
        with self.assertRaisesRegex(p.ValidationError,'schema'):self.run_candidate()
        self.assertFalse((self.root/'refresh/latest_acquisition.json').exists())
    def test_duplicate_requests_rejected(self):
        self.client.data['311']*=2
        with self.assertRaises(p.ValidationError):self.run_candidate(page_size=2)

    def test_duplicate_tonnage_rejected(self):
        self.client.data['tonnage']*=2
        with self.assertRaises(p.ValidationError):self.run_candidate()
    def test_inventory_multiset_preserved(self):
        self.client.data['bins']*=2
        _,result=self.run_candidate();self.assertEqual(result['records']['bins'],2)
        path=self.root/result['files']['bins'][0]['clean']
        self.assertTrue(all(r['repeated_site_group'] for r in p.records([path])))
    def test_invalid_cleaned_values_rejected(self):
        self.client.data['bins'][0]['paper_bins']='-1'
        with self.assertRaises(p.ValidationError):self.run_candidate()
    def test_mapping_schema_change_rejected(self):
        self.client.data['311'][0]['vehicle_type']='NEW'
        with self.assertRaises(p.mapping.DataError):self.run_candidate()
    def test_parent_tampering_rejected(self):
        _,result=self.run_candidate(); (self.root/result['files']['311'][0]['raw']).write_text('tampered')
        with self.assertRaises(p.ValidationError):self.run_candidate()
    def test_source_revision_change_rejected(self):
        self.client.revision_changed=True
        with self.assertRaisesRegex(p.ValidationError,'revision'):self.run_candidate()
    def test_page_limit_not_completion(self):
        with self.assertRaisesRegex(p.ValidationError,'budget'):
            list(p.pages(self.client,'311','1=1',['unique_key'],size=1,max_pages=1))
    def test_timestamp_ties_cross_pages(self):
        self.client.data['311']=[request_row(str(i)) for i in range(5)]
        rows=list(p.pages(self.client,'311','1=1',[':updated_at','unique_key'],size=2,expected=5))
        self.assertEqual([r['unique_key'] for r in rows],list('01234'))
    def test_truncated_count_rejected(self):
        with self.assertRaisesRegex(p.ValidationError,'count'):
            list(p.pages(self.client,'311','1=1',['unique_key'],size=2,expected=10))
    def test_report_end_requires_all_districts_closed_month_and_certification(self):
        ton={(d,'2026-11'):True for d in p.cleaners.DISTRICTS}
        dec=NOW+timedelta(days=2)
        self.assertEqual(p.validated_end('2026-11-01','2026-12-01',ton,['2026-11'],dec),'2026-12-01')
        self.assertEqual(p.validated_end('2026-11-01','2026-12-01',ton,[],dec),'2026-11-01')
        ton.pop(next(iter(ton)));self.assertEqual(p.validated_end('2026-11-01','2026-12-01',ton,['2026-11'],dec),'2026-11-01')
    def test_absence_and_null_hash_differ(self):self.assertNotEqual(p.canonical({}),p.canonical({'x':None}))
    def test_lock_refuses_overlap(self):
        (self.root/'refresh').mkdir();(self.root/'refresh/.acquisition.lock').write_text('fixture')
        with self.assertRaises(FileExistsError):self.run_candidate()
    def test_tonnage_removal_is_held_on_incremental_day(self):
        second=deepcopy(self.client.data['tonnage'][0]);second['communitydistrict']='03'
        self.client.data['tonnage'].append(second);self.run_candidate();prior=self.pointer()
        self.client.data['tonnage'].pop()
        out,result=self.run_candidate()
        self.assertEqual(result['status'],'review_required');self.assertEqual(prior,self.pointer())
        self.assertIn('tonnage',(out/'removal_candidates.jsonl').read_text())
    def test_inventory_removal_has_concrete_multiset_plan(self):
        self.client.data['bins']*=2;self.run_candidate();prior=self.pointer();self.client.data['bins'].pop()
        out,result=self.run_candidate()
        self.assertEqual(result['changes']['bins']['potentially_removed'],1);self.assertEqual(prior,self.pointer())
        self.assertIn('potentially_removed',(out/'change_plan.jsonl').read_text())
    def test_null_modification_timestamp_requires_optional_full_review(self):
        self.client.data['311'][0][':updated_at']=None
        _,incremental=self.run_candidate();self.assertEqual(incremental['changes']['311']['modified'],0)
        with self.assertRaisesRegex(p.ValidationError,'Null modification'):self.run_candidate(force_full=True)
    def test_older_correction_requires_optional_full_reconciliation(self):
        self.run_candidate();self.client.data['311'][0]['status']='Open'
        self.client.data['311'][0][':updated_at']='2026-01-01T00:00:00.000Z'
        _,daily=self.run_candidate(now=NOW+timedelta(hours=1))
        self.assertEqual(daily['changes']['311']['modified'],0)
        _,weekly=self.run_candidate(now=NOW+timedelta(days=7))
        self.assertEqual(weekly['changes']['311']['modified'],0)
        _,manual=self.run_candidate(now=NOW+timedelta(days=7),force_full=True)
        self.assertEqual(manual['changes']['311']['modified'],1)
    def test_scope_exit_cannot_silently_publish(self):
        self.run_candidate();prior=self.pointer();self.client.data['311'][0]['agency']='OTHER'
        _,incremental=self.run_candidate();self.assertEqual(incremental['changes']['311']['potentially_removed'],0)
        self.assertNotEqual(prior,self.pointer())
        _,review=self.run_candidate(force_full=True);self.assertEqual(review['status'],'review_required')
    def test_exclusive_modification_upper_bound(self):
        self.run_candidate(); self.client.data['311'][0]['status']='Open';self.client.data['311'][0][':updated_at']=p.stamp(NOW+timedelta(hours=1))
        _,r=self.run_candidate(now=NOW+timedelta(hours=1));self.assertEqual(r['changes']['311']['modified'],0)
        _,r=self.run_candidate(now=NOW+timedelta(hours=2));self.assertEqual(r['changes']['311']['modified'],1)
    def test_cleaner_equivalence_and_mapping(self):
        _,r=self.run_candidate()
        path=self.root/r['files']['311'][0]['clean'];actual=next(p.records([path]))
        expected=json.loads(p.cleaners.clean_311(self.data['311']).to_json(orient='records',date_format='iso',double_precision=15))[0]
        self.assertEqual(actual,expected)
        doc,_=p.mapping.transform_record(actual,'fixture.jsonl',1);self.assertEqual(p.mapping.reconstruct_record(doc),actual)
    def test_business_identifier_format_normalization(self):
        row=deepcopy(self.data['tonnage'][0]);row['month']='2025-01-01'
        self.assertEqual(p.identity('tonnage',row),p.identity('tonnage',self.data['tonnage'][0]))

    def test_tonnage_formatting_is_unchanged_but_value_change_is_modified(self):
        self.run_candidate();self.client.data['tonnage'][0]['month']='2025-01-01'
        _,same=self.run_candidate();self.assertEqual(same['changes']['tonnage']['modified'],0)
        self.client.data['tonnage'][0]['refusetonscollected']='2.0'
        _,changed=self.run_candidate();self.assertEqual(changed['changes']['tonnage']['modified'],1)
    def test_invalid_reporting_period_and_external_parent_path(self):
        with self.assertRaises(p.ValidationError):p.run(self.client,self.root,now=NOW,end='2026-11-02')
        with self.assertRaises(p.ValidationError):p.project_path(self.root,'../escape')
    def test_same_inputs_produce_same_clean_hashes(self):
        _,a=self.run_candidate();_,b=self.run_candidate()
        self.assertEqual({n:[e['clean_sha256'] for e in es] for n,es in a['files'].items()},
                         {n:[e['clean_sha256'] for e in es] for n,es in b['files'].items()})

class Response:
    def __init__(self,status=200,body=b'[]',headers=None):self.status_code=status;self.body=body;self.headers=headers or {};self.closed=False
    def raise_for_status(self):
        if self.status_code>=400: raise p.requests.HTTPError('SECRET-MUST-NOT-LOG')
    def iter_content(self,n):yield self.body
    def close(self):self.closed=True

class HTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (p.ROOT/'.cache/refresh').mkdir(exist_ok=True)
    def test_retry_timeout_rate_limit_and_token_redaction(self):
        with tempfile.TemporaryDirectory(dir=p.ROOT/'.cache/refresh') as folder:
            session=unittest.mock.Mock();session.headers={}
            session.get.side_effect=[p.requests.Timeout('PRIVATE'),Response(429,headers={'Retry-After':'0'}),Response(body=b'[]')]
            with patch.dict(os.environ,{'SOCRATA_APP_TOKEN':'SECRET-MUST-NOT-LOG'}):
                client=p.Client(folder,session=session,sleep=lambda n:None); self.assertEqual(client.read('311',{}),[])
            self.assertNotIn('SECRET-MUST-NOT-LOG',(Path(folder)/'requests.jsonl').read_text())
            self.assertEqual(len(client.events),3)
    def test_terminal_error_and_byte_cap(self):
        with tempfile.TemporaryDirectory(dir=p.ROOT/'.cache/refresh') as folder:
            session=unittest.mock.Mock();session.headers={};session.get.return_value=Response(400)
            client=p.Client(folder,session=session)
            with self.assertRaises(p.ValidationError):client.read('311',{})
            self.assertEqual(session.get.call_count,1)
            session.get.return_value=Response(body=b'12345');client.max_bytes=3
            with self.assertRaises(p.ValidationError):client.read('311',{})
    def test_long_retry_after_defers(self):
        with tempfile.TemporaryDirectory(dir=p.ROOT/'.cache/refresh') as folder:
            session=unittest.mock.Mock();session.headers={};session.get.return_value=Response(429,headers={'Retry-After':'3600'})
            with self.assertRaisesRegex(p.ValidationError,'defer'):p.Client(folder,session=session).read('311',{})

if __name__=='__main__':
    unittest.main(verbosity=2)
