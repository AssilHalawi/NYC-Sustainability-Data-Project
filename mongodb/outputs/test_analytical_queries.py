"""Saved query-generation/testing evidence; never connects to port 27017.

prepare writes the six reviewable JSON-literal pipelines before database execution.
start/stop manage only the previously isolated project-local server on 55433.
test checks the full cached dataset, executes exact JS-captured pipelines, and
independently calculates expected results from flat cleaned JSONL source records.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'mongodb/outputs/analytical_tests'
OUT.mkdir(exist_ok=True)
STATE = ROOT / '.cache/mongodb/analytical_queries_state.json'
UTC = timezone.utc
YEAR = {'dates.created_local': {'$gte':'2025-01-01', '$lt':'2026-01-01'}, 'request_kind':'adverse_complaint'}
ELIGIBLE = {'$and':[
    {'$eq':['$status','Closed']}, {'$isNumber':'$closure_duration_hours'},
    {'$gte':['$closure_duration_hours',0]}, {'$ne':[{'$ifNull':['$dates.closed_local',None]},None]},
    {'$eq':['$quality.closed_before_created',False]}, {'$eq':['$quality.status_date_conflict',False]}]}
UNASSIGNED = {'$eq':[{'$ifNull':['$district_key',None]},None]}


def save(path, value):
    path.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')


def flat_records():
    manifest = json.loads((ROOT/'data/clean/manifest.json').read_text())
    for part in manifest['311']['partitions']:
        path = ROOT/'data/clean/service_requests'/(part['month']+'.jsonl')
        digest = hashlib.sha256()
        count = 0
        with path.open('rb',buffering=1024*1024) as handle:
            for count,line in enumerate(handle,1):
                digest.update(line)
                yield json.loads(line)
        assert digest.hexdigest() == part['sha256'] and count == part['rows']
        assert path.stat().st_size == part['bytes']


def prepare():
    # January is the first acquired month of 2025. Select by actual local time,
    # not file order, category popularity, or the eventual radius-query results.
    with (ROOT/'data/clean/service_requests/2025-01.jsonl').open(encoding='utf-8') as handle:
        candidates = (json.loads(line) for line in handle)
        anchor = min((r for r in candidates if r['district_key']=='BRONX-02'
                      and r['request_kind']=='adverse_complaint' and r.get('location') is not None),
                     key=lambda r:(r['created_date'],r['unique_key']))
    params = {'centre_request_id':anchor['unique_key'],'centre_created_local':anchor['created_date'],
              'centre':anchor['location']['coordinates'],'radius_m':500,'earth_radius_m':6378100,
              'selection_rule':'Earliest geolocated adverse request created in BRONX-02 in 2025; local time then string ID'}
    save(OUT/'parameters.json',params)
    pipes = []
    pipes.append([
        {'$match':{'$and':[YEAR,{'district_key':'BRONX-02'}, {'status':'Closed'},
            {'closure_duration_hours':{'$type':'number','$gt':168}},
            {'quality.closed_before_created':False,'quality.status_date_conflict':False},
            {'dates.closed_local':{'$type':'string'}}]}},
        {'$project':{'_id':0,'request_id':'$_id','district_key':1,'agency_code':'$agency.code',
                     'complaint_type':'$problem.complaint_type','created_local':'$dates.created_local',
                     'closed_local':'$dates.closed_local','closure_duration_hours':1}},
        {'$sort':{'closure_duration_hours':-1,'request_id':1}}
    ])
    pipes.append([
        {'$match':YEAR}, {'$set':{'eligible':ELIGIBLE}},
        {'$group':{'_id':{'district_key':'$district_key','agency_code':'$agency.code'},
          'total_adverse_requests':{'$sum':1},'eligible_closed_requests':{'$sum':{'$cond':['$eligible',1,0]}},
          'mean_closure_hours':{'$avg':{'$cond':['$eligible','$closure_duration_hours',None]}}}},
        {'$project':{'_id':0,'district_key':'$_id.district_key','agency_code':'$_id.agency_code',
          'district_unassigned':{'$eq':['$_id.district_key',None]},'total_adverse_requests':1,
          'eligible_closed_requests':1,'mean_closure_hours':1,
          'excluded_from_duration':{'$subtract':['$total_adverse_requests','$eligible_closed_requests']},
          'eligible_closed_pct':{'$multiply':[100,{'$divide':['$eligible_closed_requests','$total_adverse_requests']}]}}},
        {'$sort':{'agency_code':1,'district_unassigned':1,'mean_closure_hours':-1,'district_key':1}}
    ])
    pipes.append([
        {'$match':{'dates.created_local':{'$gte':'2024-01-01','$lt':'2026-01-01'},'request_kind':'adverse_complaint'}},
        {'$group':{'_id':'$district_key',
          'complaints_2024':{'$sum':{'$cond':[{'$lt':['$dates.created_local','2025-01-01']},1,0]}},
          'complaints_2025':{'$sum':{'$cond':[{'$gte':['$dates.created_local','2025-01-01']},1,0]}}}},
        {'$project':{'_id':0,'district_key':'$_id','district_unassigned':{'$eq':['$_id',None]},
          'complaints_2024':1,'complaints_2025':1,'absolute_change':{'$subtract':['$complaints_2025','$complaints_2024']},
          'change_pct':{'$cond':[{'$eq':['$complaints_2024',0]},None,
            {'$multiply':[100,{'$divide':[{'$subtract':['$complaints_2025','$complaints_2024']},'$complaints_2024']}] }]}}},
        {'$sort':{'district_unassigned':1,'complaints_2025':-1,'district_key':1}}
    ])
    pipes.append([
        {'$match':{'dates.created_local':{'$gte':'2022-01-01','$lt':'2026-11-01'},
          'request_kind':{'$in':['adverse_complaint','service_demand','mixed_or_unspecified']}}},
        {'$group':{'_id':{'month':{'$substrBytes':['$dates.created_local',0,7]},
          'district_key':'$district_key','request_kind':'$request_kind'},'request_count':{'$sum':1}}},
        {'$project':{'_id':0,'month':'$_id.month','district_key':'$_id.district_key',
          'district_unassigned':{'$eq':['$_id.district_key',None]},'request_kind':'$_id.request_kind','request_count':1}},
        {'$sort':{'month':1,'district_unassigned':1,'district_key':1,'request_kind':1}}
    ])
    # Unwind the STORED array; the first group restores exactly one row per ID.
    # Primary descriptor remains part of the category context even when level 2 wins.
    pipes.append([
        {'$match':YEAR},
        {'$unwind':{'path':'$problem.descriptors','preserveNullAndEmptyArrays':True}},
        {'$group':{'_id':'$_id','district_key':{'$first':'$district_key'},'agency_code':{'$first':'$agency.code'},
          'complaint_type':{'$first':'$problem.complaint_type'},
          'primary':{'$max':{'$cond':[{'$eq':['$problem.descriptors.level',1]},'$problem.descriptors.value',None]}},
          'secondary':{'$max':{'$cond':[{'$eq':['$problem.descriptors.level',2]},'$problem.descriptors.value',None]}}}},
        {'$set':{'descriptor_level':{'$cond':[{'$ne':['$secondary',None]},2,{'$cond':[{'$ne':['$primary',None]},1,0]}]},
                 'descriptor':{'$ifNull':['$secondary','$primary']}}},
        {'$group':{'_id':{'district_key':'$district_key','agency_code':'$agency_code','complaint_type':'$complaint_type',
          'primary_descriptor':'$primary','descriptor_level':'$descriptor_level','descriptor':'$descriptor'},'request_count':{'$sum':1}}},
        {'$project':{'_id':0,'district_key':'$_id.district_key','district_unassigned':{'$eq':['$_id.district_key',None]},
          'agency_code':'$_id.agency_code','complaint_type':'$_id.complaint_type','primary_descriptor':'$_id.primary_descriptor',
          'descriptor_level':'$_id.descriptor_level','descriptor':'$_id.descriptor','request_count':1}},
        {'$sort':{'district_unassigned':1,'district_key':1,'request_count':-1,'agency_code':1,'complaint_type':1,
                  'primary_descriptor':1,'descriptor_level':1,'descriptor':1}}
    ])
    pipes.append([
        {'$match':YEAR},
        {'$facet':{
          'coverage':[{'$group':{'_id':None,'total':{'$sum':1},
            'located':{'$sum':{'$cond':[{'$eq':['$geography.location.type','Point']},1,0]}},
            'unassigned':{'$sum':{'$cond':[UNASSIGNED,1,0]}}}}],
          'categories':[{'$match':{'geography.location':{'$geoWithin':{'$centerSphere':[params['centre'],params['radius_m']/params['earth_radius_m']]}}}},
            {'$group':{'_id':{'agency_code':'$agency.code','complaint_type':'$problem.complaint_type'},'request_count':{'$sum':1}}},
            {'$project':{'_id':0,'agency_code':'$_id.agency_code','complaint_type':'$_id.complaint_type','request_count':1}},
            {'$sort':{'request_count':-1,'agency_code':1,'complaint_type':1}}]}},
        {'$set':{'coverage':{'$arrayElemAt':['$coverage',0]},'requests_within_radius':{'$sum':'$categories.request_count'}}},
        {'$project':{'_id':0,'centre':{'$literal':params['centre']},'centre_request_id':{'$literal':params['centre_request_id']},
          'radius_m':{'$literal':params['radius_m']},'earth_radius_m':{'$literal':params['earth_radius_m']},
          'period_start':{'$literal':'2025-01-01'},'period_end_exclusive':{'$literal':'2026-01-01'},
          'total_2025_adverse':{'$ifNull':['$coverage.total',0]},'located_2025_adverse':{'$ifNull':['$coverage.located',0]},
          'without_usable_point':{'$subtract':[{'$ifNull':['$coverage.total',0]},{'$ifNull':['$coverage.located',0]}]},
          'unassigned_2025_adverse':{'$ifNull':['$coverage.unassigned',0]},'requests_within_radius':1,
          'categories':{'$map':{'input':'$categories','as':'c','in':{'agency_code':'$$c.agency_code',
            'complaint_type':'$$c.complaint_type','request_count':'$$c.request_count',
            'share_pct':{'$multiply':[100,{'$divide':['$$c.request_count','$requests_within_radius']}]}}}}}}
    ])
    questions = [
      'Which adverse complaints created in BRONX-02 during 2025 took more than seven days to close?',
      'Within each responding agency, which districts had the longest average eligible closure durations for adverse complaints created in 2025?',
      'Which districts recorded the most adverse complaints in 2025, and how did their reported volume change from 2024?',
      'How did monthly adverse complaints, service demand and mixed requests vary by district from January 2022 through October 2026?',
      'What were the most common adverse complaint categories and most detailed available descriptors in each district during 2025?',
      'Within the selected 500-metre radius, how many adverse complaints were created in 2025, and which agencies/categories accounted for them?']
    explanations = [
      'Lists eligible closed cases over 168 wall-clock hours; threshold is exploratory, not an official SLA.',
      'Averages ALL eligible durations (including zero and <=168 hours); excluded cases contribute null, not zero.',
      'Counts reports, not confirmed incidents/rates; prior-year zero produces a null percentage change.',
      'Exports observed district/month/kind counts; null district is Unassigned; absent combinations are not manufactured.',
      'Unwinds stored descriptors, regroups each request once, then selects level 2 or falls back to level 1; level 0/null means no detail.',
      'Case-centred drill-down selected before examining results; circles cross district boundaries; missing points are disclosed, not located.']
    header = ('// Execute ONE complete numbered block in Compass embedded shell. No setup block or assert helper needed.\n'
              '// Read-only pipelines; no indexes, $out, $merge, source changes or database integration.\n'
              '// All creation-period bounds use preserved New York local ISO strings and simple collation.\n'
              '// No UTC-null exclusion. Closure measures retain approved wall-clock hours, not first response.\n'
              '// Null district keys remain null (display separately as Unassigned); no addresses are returned.\n\n')
    for i,pipe in enumerate(pipes):
        header += f'// ============================================================================\n// Q{i+1} - {questions[i]}\n// Shows: {explanations[i]}\n'
        header += '// Dependency: existing nyc_waste_management.service_requests; no other query/view/index required.\n'
        if i==5:
            header += f"// Centre: request {params['centre_request_id']}, created {params['centre_created_local']}, [longitude,latitude]={params['centre']}.\n// Rule: {params['selection_rule']}; radius 500 m / Earth radius 6378100 m.\n// One result envelope contains sorted categories, total and whole-2025 geographic coverage; do not attribute the circle solely to BRONX-02.\n"
        header += '{\n  const pipeline = '+json.dumps(pipe,indent=2,ensure_ascii=False)+';\n'
        header += '  db.getSiblingDB("nyc_waste_management").service_requests.aggregate(\n    pipeline, {allowDiskUse: true, collation: {locale: "simple"}}\n  );\n}\n\n'
    target = ROOT/'mongodb/queries.js'
    assert not target.exists(), 'Do not overwrite user queries'
    target.write_text(header,encoding='utf-8')
    print(json.dumps(params,indent=2))


def source_expected(params):
    """Independent flat-record calculations: no transformation or pipeline reuse."""
    q1=[]; q2=defaultdict(lambda:[0,0,Decimal(0)]); q3=defaultdict(lambda:[0,0]); q4=Counter(); q5=Counter(); q6=Counter()
    total=located=unassigned=within=0; closest_boundary=float('inf')
    lat0=math.radians(params['centre'][1]); lon0=math.radians(params['centre'][0])
    for r in flat_records():
        date=r['created_date']; district=r['district_key']; kind=r['request_kind']; agency=r.get('agency'); complaint=r.get('complaint_type')
        if '2022-01-01'<=date<'2026-11-01' and kind in ('adverse_complaint','service_demand','mixed_or_unspecified'):
            q4[(date[:7],district,kind)]+=1
        if kind!='adverse_complaint':continue
        if '2024-01-01'<=date<'2026-01-01':q3[district][int(date[:4])-2024]+=1
        if not '2025-01-01'<=date<'2026-01-01':continue
        total+=1; unassigned+=district is None
        hours=r['closure_duration_hours']
        eligible=(r['status']=='Closed' and type(hours) in (int,float) and hours>=0 and r.get('closed_date') is not None
                  and r['closed_before_created'] is False and r['status_date_conflict'] is False)
        stats=q2[(district,agency)];stats[0]+=1
        if eligible:
            stats[1]+=1;stats[2]+=Decimal(str(hours))
            if district=='BRONX-02' and hours>168:
                q1.append(dict(request_id=r['unique_key'],district_key=district,agency_code=agency,complaint_type=complaint,
                               created_local=date,closed_local=r['closed_date'],closure_duration_hours=hours))
        primary=r.get('descriptor');secondary=r.get('descriptor_2')
        level=2 if secondary is not None else 1 if primary is not None else 0
        q5[(district,agency,complaint,primary,level,secondary if secondary is not None else primary)]+=1
        point=r.get('location')
        if point is not None:
            lon,lat=map(math.radians,point['coordinates']);located+=1
            a=math.sin((lat-lat0)/2)**2+math.cos(lat0)*math.cos(lat)*math.sin((lon-lon0)/2)**2
            distance=2*params['earth_radius_m']*math.asin(math.sqrt(min(1,max(0,a))))
            closest_boundary=min(closest_boundary,abs(distance-params['radius_m']))
            if distance<=params['radius_m']:within+=1;q6[(agency,complaint)]+=1
    def text(v):return '' if v is None else v
    q1.sort(key=lambda r:(-r['closure_duration_hours'],r['request_id']))
    rows2=[dict(district_key=d,agency_code=a,district_unassigned=d is None,total_adverse_requests=s[0],eligible_closed_requests=s[1],
                excluded_from_duration=s[0]-s[1],eligible_closed_pct=100*s[1]/s[0],mean_closure_hours=float(s[2]/s[1]) if s[1] else None) for (d,a),s in q2.items()]
    rows2.sort(key=lambda r:(text(r['agency_code']),r['district_unassigned'], -(r['mean_closure_hours'] if r['mean_closure_hours'] is not None else -float('inf')),text(r['district_key'])))
    rows3=[dict(district_key=d,district_unassigned=d is None,complaints_2024=c[0],complaints_2025=c[1],absolute_change=c[1]-c[0],
                change_pct=100*(c[1]-c[0])/c[0] if c[0] else None) for d,c in q3.items()]
    rows3.sort(key=lambda r:(r['district_unassigned'],-r['complaints_2025'],text(r['district_key'])))
    rows4=[dict(month=m,district_key=d,district_unassigned=d is None,request_kind=k,request_count=n) for (m,d,k),n in q4.items()]
    rows4.sort(key=lambda r:(r['month'],r['district_unassigned'],text(r['district_key']),r['request_kind']))
    rows5=[dict(district_key=d,district_unassigned=d is None,agency_code=a,complaint_type=c,primary_descriptor=p,
                descriptor_level=l,descriptor=v,request_count=n) for (d,a,c,p,l,v),n in q5.items()]
    rows5.sort(key=lambda r:(r['district_unassigned'],text(r['district_key']),-r['request_count'],text(r['agency_code']),text(r['complaint_type']),text(r['primary_descriptor']),r['descriptor_level'],text(r['descriptor'])))
    cats=[dict(agency_code=a,complaint_type=c,request_count=n,share_pct=100*n/within) for (a,c),n in q6.items()]
    cats.sort(key=lambda r:(-r['request_count'],text(r['agency_code']),text(r['complaint_type'])))
    rows6=[dict(centre=params['centre'],centre_request_id=params['centre_request_id'],radius_m=params['radius_m'],earth_radius_m=params['earth_radius_m'],
                period_start='2025-01-01',period_end_exclusive='2026-01-01',total_2025_adverse=total,located_2025_adverse=located,
                without_usable_point=total-located,unassigned_2025_adverse=unassigned,requests_within_radius=within,categories=cats)]
    save(OUT/'source_validation.json',{'total_2025_adverse':total,'located':located,'within_radius':within,'closest_boundary_margin_m':closest_boundary,
          'method':'Flat JSONL streaming Counters; Decimal duration sums; independent haversine distances; all 58 source hashes checked'})
    return [q1,rows2,rows3,rows4,rows5,rows6]


def compare(actual, expected, path='root'):
    if isinstance(expected,float):
        assert isinstance(actual,(int,float)) and math.isclose(actual,expected,rel_tol=1e-12,abs_tol=1e-9), path
    elif isinstance(expected,dict):
        assert isinstance(actual,dict) and set(actual)==set(expected),path+':fields'
        for key in expected:compare(actual[key],expected[key],path+'.'+key)
    elif isinstance(expected,list):
        assert isinstance(actual,list) and len(actual)==len(expected),path+':rows'
        for i,(a,e) in enumerate(zip(actual,expected)):compare(a,e,path+f'[{i}]')
    else:assert actual==expected,path+':value'


def capture():
    js = '''const fs=require('fs'),vm=require('vm'),calls=[];
const collection={aggregate:(pipeline,options)=>{calls.push({pipeline,options});return {};}};
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),{db:{getSiblingDB:(name)=>{
if(name!=='nyc_waste_management')throw Error('Wrong database');return {service_requests:collection};}}});
console.log(JSON.stringify(calls));'''
    result=subprocess.run(['node','-e',js,str(ROOT/'mongodb/queries.js')],capture_output=True,text=True,check=True)
    calls=json.loads(result.stdout);assert len(calls)==6
    save(OUT/'captured_pipelines.json',calls)
    return calls


def guard(client):
    options=client.admin.command('getCmdLineOpts')['parsed']
    assert options['net']['port']==55433
    assert Path(options['storage']['dbPath']).resolve()==ROOT/'.cache/mongodb/test-db'


def test():
    from pymongo import MongoClient
    spec=importlib.util.spec_from_file_location('approved_loader',ROOT/'mongodb/load.py')
    loader=importlib.util.module_from_spec(spec);spec.loader.exec_module(loader)
    client=MongoClient('mongodb://127.0.0.1:55433',serverSelectionTimeoutMS=5000)
    guard(client)
    collection=loader.checked_collection(client,'nyc_waste_management','service_requests')
    assert list(collection.index_information())==['_id_']
    # Verify the cached isolated copy is the complete approved current snapshot.
    parts=json.loads((ROOT/'data/clean/manifest.json').read_text())['311']['partitions']
    verified=loader.process_database(collection,parts,OUT,1000)
    assert verified==1051360
    print('Full isolated copy verified against source',flush=True)
    params=json.loads((OUT/'parameters.json').read_text())
    expected=source_expected(params)
    calls=capture(); actual=[]; timings=[]
    for i,call in enumerate(calls,1):
        started=time.perf_counter()
        rows=list(collection.aggregate(call['pipeline'],**call['options']))
        seconds=time.perf_counter()-started
        save(OUT/f'q{i}_isolated.json',rows)
        compare(rows,expected[i-1],f'Q{i}')
        actual.append(rows);timings.append(seconds)
        print(f'Q{i}: {len(rows)} rows matched independent source results ({seconds:.3f} s)',flush=True)
    # Conservation checks include null district, and are performed per district.
    annual={r['district_key']:r['complaints_2025'] for r in actual[2]}
    monthly=Counter(); details=Counter(); durations=Counter()
    for r in actual[3]:
        if r['month'].startswith('2025-') and r['request_kind']=='adverse_complaint':monthly[r['district_key']]+=r['request_count']
    for r in actual[4]:details[r['district_key']]+=r['request_count']
    for r in actual[1]:durations[r['district_key']]+=r['total_adverse_requests']
    assert annual==monthly==details==durations
    assert sum(annual.values())==actual[5][0]['total_2025_adverse']
    assert sum(r['request_count'] for r in actual[5][0]['categories'])==actual[5][0]['requests_within_radius']
    fixture_checks(client,loader,calls,params)
    assert list(collection.index_information())==['_id_']
    summary={'recorded_utc':datetime.now(UTC).isoformat(),'server_address':list(client.address),'server_version':client.server_info()['version'],
      'full_snapshot_documents_verified':verified,'row_counts':[len(r) for r in actual],'query_seconds':timings,
      'all_six_match_independent_source':True,'per_district_q2_q3_q4_q5_2025_counts_match':True,'total_2025_adverse':sum(annual.values()),
      'q1_cases':len(actual[0]),'q6':actual[5][0],'indexes':['_id_'],'additional_indexes_created':False,
      'fixture_checks_passed':True,'actual_server_accessed':False,
      'query_sha256':hashlib.sha256((ROOT/'mongodb/queries.js').read_bytes()).hexdigest()}
    save(OUT/'summary.json',summary)
    client.close()
    print(json.dumps(summary,indent=2))


def fixture_checks(client,loader,calls,params):
    """Small synthetic cohort tests zero/short durations, nulls, hierarchy and years."""
    db=client.phase3_analytical_fixtures
    assert 'requests' not in db.list_collection_names(), 'Preserve pre-existing fixtures'
    db.create_collection('requests',validator={'$jsonSchema':loader.SCHEMA},validationLevel='strict',validationAction='error')
    collection=db.requests
    base=dict(unique_key='fixture',created_date='2025-01-01T00:00:00.000',closed_date='2025-01-02T00:00:00.000',
      agency='DSNY',complaint_type='SYNTHETIC',descriptor='Primary',descriptor_2='Secondary',status='Closed',district_key='BRONX-02',
      request_kind='adverse_complaint',closure_duration_hours=24.0,input_invalid=False,closed_before_created=False,
      resolution_before_created=False,status_date_conflict=False,zip_format_invalid=False,location={'type':'Point','coordinates':params['centre']})
    changes=[{},dict(closure_duration_hours=192.0,descriptor_2=None),dict(district_key=None,descriptor=None,descriptor_2=None,status='Open',closed_date=None,closure_duration_hours=None,location=None),
      dict(closed_before_created=True,closure_duration_hours=None),dict(created_date='2024-01-01T00:00:00.000',district_key='QUEENS-01'),
      dict(request_kind='service_demand'),dict(request_kind='mixed_or_unspecified'),
      dict(closure_duration_hours=0.0,location={'type':'Point','coordinates':[params['centre'][0]+0.1,params['centre'][1]]}),
      dict(status_date_conflict=True,closure_duration_hours=192.0),dict(closed_before_created=True,closure_duration_hours=-2.0),
      dict(descriptor=None,descriptor_2=None)]
    docs=[]
    for i,change in enumerate(changes):
        record={**base,**change,'unique_key':f'SYNTHETIC-{i}'}
        if i==10:record.pop('descriptor');record.pop('descriptor_2')
        docs.append(loader.transform_record(record,'synthetic-fixture',i+1)[0])
    collection.insert_many(docs)
    results=[list(collection.aggregate(c['pipeline'],**c['options'])) for c in calls]
    assert len(results[0])==1 and results[0][0]['request_id']=='SYNTHETIC-1'
    assigned=next(r for r in results[1] if r['district_key']=='BRONX-02')
    assert assigned['eligible_closed_requests']==4 and assigned['mean_closure_hours']==60.0
    unknown=next(r for r in results[1] if r['district_key'] is None)
    assert unknown['mean_closure_hours'] is None and unknown['eligible_closed_requests']==0
    assert next(r for r in results[2] if r['district_key']=='BRONX-02')['change_pct'] is None
    assert sum(r['request_count'] for r in results[4])==8
    assert any(r['descriptor_level']==0 and r['descriptor'] is None for r in results[4])
    assert any(r['descriptor_level']==1 for r in results[4]) and any(r['descriptor_level']==2 for r in results[4])
    assert results[5][0]['total_2025_adverse']==8 and results[5][0]['without_usable_point']==1
    # An empty cohort still returns Q6 coverage metadata with an empty category list.
    collection.delete_many({})
    empty=list(collection.aggregate(calls[5]['pipeline'],**calls[5]['options']))
    assert empty[0]['requests_within_radius']==0 and empty[0]['categories']==[] and empty[0]['total_2025_adverse']==0
    save(OUT/'fixture_checks.json',{'passed':True,'checks':['Q1 excludes <=168 and ineligible','Q2 includes zero and short durations',
      'zero eligible mean null','zero previous-year denominator null','Q5 null/absent levels preserved once','all request kinds separate',
      'Q6 missing geography and empty cohort'],'synthetic_records':len(docs)})
    client.drop_database('phase3_analytical_fixtures')


def start():
    with socket.socket() as probe:probe.bind(('127.0.0.1',55433))
    command=['C:/Program Files/MongoDB/Server/9.0/bin/mongod.exe','--dbpath',str(ROOT/'.cache/mongodb/test-db'),
      '--port','55433','--bind_ip','127.0.0.1','--logpath',str(OUT/'server.log'),'--logappend','--wiredTigerCacheSizeGB','0.25']
    with (OUT/'startup.log').open('a') as handle:
        process=subprocess.Popen(command,cwd=ROOT,stdout=handle,stderr=handle,creationflags=subprocess.CREATE_NO_WINDOW)
    save(STATE,{'pid':process.pid,'command':command})
    for _ in range(40):
        if process.poll() is not None:raise RuntimeError('Isolated server exited; see startup.log')
        try:
            with socket.create_connection(('127.0.0.1',55433),timeout=0.5):break
        except OSError:time.sleep(0.5)
    else:raise RuntimeError('Isolated startup timed out')
    print('Started isolated test server on 55433')


def stop():
    from pymongo import MongoClient
    from pymongo.errors import AutoReconnect
    client=MongoClient('mongodb://127.0.0.1:55433',serverSelectionTimeoutMS=5000)
    guard(client)
    try:client.admin.command('shutdown')
    except AutoReconnect:pass
    finally:client.close()
    for _ in range(30):
        try:
            with socket.create_connection(('127.0.0.1',55433),timeout=0.5):time.sleep(0.5)
        except OSError:break
    else:raise RuntimeError('Isolated port still open')
    save(OUT/'shutdown.json',{'port':55433,'closed':True,'utc':datetime.now(UTC).isoformat()})
    print('Isolated server stopped')


def protect(after=False):
    baseline=json.loads((ROOT/'mongodb/outputs/protected_after.json').read_text())['sha256']
    paths=list(baseline)+['mongodb/schema.js','mongodb/load.py']
    hashes={}
    for name in paths:
        digest=hashlib.sha256()
        with (ROOT/name).open('rb') as handle:
            for chunk in iter(lambda:handle.read(1024*1024),b''):digest.update(chunk)
        hashes[name]=digest.hexdigest()
    for name,digest in baseline.items():assert hashes[name]==digest,'Protected file changed: '+name
    if after:assert hashes==json.loads((OUT/'protected_before.json').read_text())
    save(OUT/('protected_after.json' if after else 'protected_before.json'),hashes)
    print('Protected hashes match:',len(hashes),'files')


if __name__=='__main__':
    mode=sys.argv[1]
    with (OUT/'commands.jsonl').open('a',encoding='utf-8') as handle:
        handle.write(json.dumps({'utc':datetime.now(UTC).isoformat(),'command':['python','-B','mongodb/outputs/test_analytical_queries.py',mode]})+'\n')
    {'prepare':prepare,'start':start,'test':test,'stop':stop,'protect-before':protect,'protect-after':lambda:protect(True)}[mode]()
