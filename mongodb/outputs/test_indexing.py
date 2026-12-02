"""Prepare/test the exact Q1 benchmark. Only isolated port 55433 is permitted."""
from pathlib import Path
import json,sys,hashlib,subprocess,statistics,time,importlib.util
ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'mongodb/outputs/index_tests'
OUT.mkdir(exist_ok=True)
NAME='idx_district_kind_created_local'
KEY={'district_key':1,'request_kind':1,'dates.created_local':1}

def save(name,value):
    (OUT/name).write_text(json.dumps(value,indent=2)+'\n',encoding='utf-8')

def capture_q1():
    js="""const fs=require('fs'),vm=require('vm'),calls=[];
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),{db:{getSiblingDB:()=>({service_requests:{aggregate:(p,o)=>calls.push({pipeline:p,options:o})}})}});
console.log(JSON.stringify(calls[0]));"""
    q=json.loads(subprocess.check_output(['node','-e',js,str(ROOT/'mongodb/queries.js')],text=True))
    assert q==json.loads((ROOT/'mongodb/outputs/analytical_tests/captured_pipelines.json').read_text())[0]
    return q

def prepare():
    q=capture_q1()
    # Reuse formatting of Q1's literal, but never edit queries.js.
    source=(ROOT/'mongodb/queries.js').read_text()
    literal=source.split('  const pipeline = ',1)[1].split(';\n  db.getSiblingDB',1)[0]
    text='''// Execute sections 1-5 IN ORDER in the SAME Compass embedded-shell session.
// Each block declares its own variables/pipeline; no shared helper is needed.
// Sections 2/4 save session-only evidence used by section 5 (do not reconnect).
// Run baseline BEFORE creating the index. No dropIndex, hint, $out or $merge.
// Do not change data or run other workloads between measurements.

// 1. Verify existing indexes. Expected first benchmark: only _id_.
{
  db.getSiblingDB("nyc_waste_management").service_requests.getIndexes();
}
'''
    for phase in ('Before','After'):
        if phase=='After':
            text+='''
// 3. Create ONLY the approved index; do this after saving section 2 output.
{
  const c = db.getSiblingDB("nyc_waste_management").service_requests;
  const name = c.createIndex(
    {district_key: 1, request_kind: 1, "dates.created_local": 1},
    {name: "idx_district_kind_created_local", collation: {locale: "simple"}}
  );
  if (name !== "idx_district_kind_created_local") throw new Error("Unexpected index name");
  c.getIndexes();
}
'''
        number=2 if phase=='Before' else 4
        text+=f'\n// {number}. {phase} indexing: exact approved Q1; one warm-up, then five measured explains.\n{{\n'
        text+='  const c = db.getSiblingDB("nyc_waste_management").service_requests;\n'
        if phase=='Before':
            text+='  if (c.getIndexes().some(i => i.name !== "_id_")) throw new Error("Baseline requires only _id_; preserve existing indexes and review rather than deleting them");\n'
        else:
            text+='  if (!c.getIndexes().some(i => i.name === "idx_district_kind_created_local")) throw new Error("Create the approved index first");\n'
        text+='  const pipeline = '+literal+';\n'
        text+='''  const options = {allowDiskUse: true, collation: {locale: "simple"}};
  c.explain("executionStats").aggregate(pipeline, options); // warm-up, excluded
  const explains = [];
  for (let trial = 1; trial <= 5; trial++) {
    explains.push(c.explain("executionStats").aggregate(pipeline, options));
  }
  // Keep full explain trees: $cursor.nReturned can differ from final pipeline rows.
  const results = c.aggregate(pipeline, options).toArray();
'''
        text+=f'  globalThis.nycWasteQ1{phase} = {{explains, results}};\n'
        text+=f'  globalThis.nycWasteQ1{phase};\n}}\n'
    text+='''
// 5. Verify indexes and exact Q1 result equality (values, fields and row order).
// Requires section 2 and section 4 evidence from this session; no database writes.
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
'''
    assert not (ROOT/'mongodb/indexes.js').exists()
    (ROOT/'mongodb/indexes.js').write_text(text,encoding='utf-8')
    save('approved_q1.json',q)

def hashes():
    paths=[ROOT/'mongodb'/n for n in ('queries.js','schema.js','load.py')]
    paths+=list((ROOT/'mongodb/query results').glob('*'))
    return {p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in paths if p.is_file()}

def stats(e):
    cursor=e.get('executionStats')
    planner=e.get('queryPlanner')
    if cursor is None:
        stage=next(s for s in e['stages'] if '$cursor' in s)['$cursor']
        cursor=stage['executionStats'];planner=stage['queryPlanner']
    stages=[]
    def visit(v):
        if isinstance(v,dict):
            if 'stage' in v:stages.append(v['stage'])
            for a in v.values():visit(a)
        elif isinstance(v,list):
            for a in v:visit(a)
    visit(planner['winningPlan'])
    final=e['stages'][-1].get('nReturned',cursor['nReturned']) if 'stages' in e else cursor['nReturned']
    return dict(stages=stages,documents=cursor['totalDocsExamined'],keys=cursor['totalKeysExamined'],
                milliseconds=cursor['executionTimeMillis'],returned=final,cursor_returned=cursor['nReturned'])

def test():
    from pymongo import MongoClient
    before_hash=hashes();save('protected_before.json',before_hash)
    client=MongoClient('mongodb://127.0.0.1:55433',serverSelectionTimeoutMS=5000)
    config=client.admin.command('getCmdLineOpts')['parsed']
    assert config['net']['port']==55433 and Path(config['storage']['dbPath']).resolve()==ROOT/'.cache/mongodb/test-db'
    c=client.nyc_waste_management.service_requests
    assert c.count_documents({})==1051360 and list(c.index_information())==['_id_']
    spec=importlib.util.spec_from_file_location('query_tests',ROOT/'mongodb/outputs/test_analytical_queries.py')
    suite=importlib.util.module_from_spec(spec);spec.loader.exec_module(suite)
    spec2=importlib.util.spec_from_file_location('loader',ROOT/'mongodb/load.py')
    loader=importlib.util.module_from_spec(spec2);spec2.loader.exec_module(loader)
    parts=json.loads((ROOT/'data/clean/manifest.json').read_text())['311']['partitions']
    assert loader.process_database(loader.checked_collection(client,'nyc_waste_management','service_requests'),parts,OUT,1000)==1051360
    q=capture_q1(); expected=json.loads((ROOT/'mongodb/outputs/analytical_tests/q1_isolated.json').read_text())
    all_explains={};results={};measurements={}
    save('indexes_before.json',list(c.list_indexes()))
    for phase in ('before','after'):
        if phase=='after':
            assert c.create_index(list(KEY.items()),name=NAME,collation={'locale':'simple'})==NAME
        command={'aggregate':'service_requests','pipeline':q['pipeline'],'cursor':{},**q['options']}
        warm=c.database.command({'explain':command,'verbosity':'executionStats'})
        save(phase+'_warmup.json',warm)
        explains=[c.database.command({'explain':command,'verbosity':'executionStats'}) for _ in range(5)]
        save(phase+'_explains.json',explains)
        rows=list(c.aggregate(q['pipeline'],**q['options']))
        assert rows==expected
        save(phase+'_results.json',rows)
        all_explains[phase]=[warm]+explains;results[phase]=rows
        measurements[phase]=[stats(e) for e in explains]
        print(phase,json.dumps(measurements[phase]),flush=True)
    assert results['before']==results['after']
    assert list(c.index_information())==['_id_',NAME]
    save('indexes_after.json',list(c.list_indexes()))
    # Execute the COMPLETE indexes.js in a helper-free VM using the real server
    # responses recorded above. Captures every pipeline and index request.
    payload={'explains':all_explains,'results':results,'indexes_before':json.loads((OUT/'indexes_before.json').read_text()),
             'indexes_after':json.loads((OUT/'indexes_after.json').read_text())}
    save('shell_responses.json',payload)
    js='''const fs=require('fs'),vm=require('vm'),p=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
let phase='before',i=0;const calls=[];
const c={getIndexes:()=>p['indexes_'+phase],createIndex:(key,options)=>{calls.push({key,options});phase='after';i=0;return options.name;},
explain:(v)=>({aggregate:(pipeline,options)=>{calls.push({pipeline,options,verbosity:v});return p.explains[phase][i++];}}),
aggregate:(pipeline,options)=>{calls.push({pipeline,options});return {toArray:()=>p.results[phase]};}};
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),{db:{getSiblingDB:(n)=>{if(n!=='nyc_waste_management')throw Error('db');return {service_requests:c};}}});
console.log(JSON.stringify(calls));'''
    calls=json.loads(subprocess.check_output(['node','-e',js,str(ROOT/'mongodb/indexes.js'),str(OUT/'shell_responses.json')],text=True))
    for call in calls:
        if 'pipeline' in call:assert call['pipeline']==q['pipeline'] and call['options']==q['options']
        else:assert call=={'key':KEY,'options':{'name':NAME,'collation':{'locale':'simple'}}}
    assert len(calls)==15
    b=measurements['before'];a=measurements['after']
    reduction=100*(b[0]['documents']-a[0]['documents'])/b[0]['documents']
    save('summary.json',{'server':'127.0.0.1:55433','version':client.server_info()['version'],'records':1051360,
      'before':b,'after':a,'median_before_ms':statistics.median(r['milliseconds'] for r in b),
      'median_after_ms':statistics.median(r['milliseconds'] for r in a),'documents_reduction_pct':reduction,
      'identical_results':True,'result_count':len(expected),'exact_q1_and_options_verified':True,
      'full_js_procedure_vm_passed':True,'index':KEY,'actual_server_accessed':False})
    assert hashes()==before_hash
    save('protected_after.json',hashes());client.close()
    print('Benchmark, exact results, JS procedure and protected hashes passed')

def verify_procedure():
    js='''const fs=require('fs'),vm=require('vm'),p=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
let phase='before',i=0;const calls=[];
const c={getIndexes:()=>p['indexes_'+phase],createIndex:(key,options)=>{calls.push({key,options});phase='after';i=0;return options.name;},
explain:(v)=>({aggregate:(pipeline,options)=>{calls.push({pipeline,options,verbosity:v});return p.explains[phase][i++];}}),
aggregate:(pipeline,options)=>{calls.push({pipeline,options});return {toArray:()=>p.results[phase]};}};
const comparison=vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),{db:{getSiblingDB:(n)=>{if(n!=='nyc_waste_management')throw Error('db');return {service_requests:c};}}});
console.log(JSON.stringify({calls,comparison}));'''
    result=json.loads(subprocess.check_output(['node','-e',js,str(ROOT/'mongodb/indexes.js'),str(OUT/'shell_responses.json')],text=True))
    q=capture_q1();s=json.loads((OUT/'summary.json').read_text());comparison=result['comparison']
    assert comparison['identicalResults'] and comparison['beforeRows']==comparison['afterRows']==s['result_count']
    assert comparison['documentsReductionPct']==s['documents_reduction_pct']
    for phase in ('before','after'):
        assert comparison[phase]['medianMs']==s['median_'+phase+'_ms']
        for actual,expected in zip(comparison[phase]['trials'],s[phase]):
            assert actual=={k:v for k,v in expected.items() if k!='cursor_returned'}
    for call in result['calls']:
        if 'pipeline' in call:assert call['pipeline']==q['pipeline'] and call['options']==q['options']
        else:assert call=={'key':KEY,'options':{'name':NAME,'collation':{'locale':'simple'}}}
    assert len(result['calls'])==15
    save('procedure_verification.json',{'all_15_requests_checked':True,'no_assert_or_other_shell_helpers':True,
      'comparison_matches_server_evidence':True,'comparison':comparison,
      'indexes_js_sha256':hashlib.sha256((ROOT/'mongodb/indexes.js').read_bytes()).hexdigest()})
    print('Complete JS comparison output matches actual isolated evidence')

def stop():
    from pymongo import MongoClient
    from pymongo.errors import AutoReconnect
    import socket
    try:
        with socket.create_connection(('127.0.0.1',55433),timeout=0.5):pass
    except OSError:
        save('shutdown.json',{'closed':True,'port':55433,'method':'Observed test port already closed after prior execution session ended',
          'utc':__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()})
        print('Isolated test port already closed; no shutdown command needed')
        return
    c=MongoClient('mongodb://127.0.0.1:55433',serverSelectionTimeoutMS=5000)
    config=c.admin.command('getCmdLineOpts')['parsed']
    assert config['net']['port']==55433 and Path(config['storage']['dbPath']).resolve()==ROOT/'.cache/mongodb/test-db'
    try:c.admin.command('shutdown')
    except AutoReconnect:pass
    finally:c.close()
    for _ in range(30):
        try:
            with socket.create_connection(('127.0.0.1',55433),timeout=0.5):time.sleep(0.5)
        except OSError:break
    else:raise RuntimeError('Test port still open')
    save('shutdown.json',{'closed':True,'port':55433,'utc':__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()})
    print('Isolated benchmark server stopped')

if __name__=='__main__':
    with (OUT/'commands.jsonl').open('a') as f:f.write(json.dumps({'utc':__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(),'mode':sys.argv[1]})+'\n')
    {'prepare':prepare,'test':test,'verify-procedure':verify_procedure,'stop':stop}[sys.argv[1]]()
