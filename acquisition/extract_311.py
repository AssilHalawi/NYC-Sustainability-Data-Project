"""Initial 311 extraction: run --sample, then run without arguments to resume.
Existing raw snapshots are verified, never overwritten or silently refreshed.
"""
from pathlib import Path
from datetime import date,datetime,timezone
import argparse,hashlib,json,os,time
import requests

ROOT=Path(__file__).resolve().parents[1]
OUTPUT=ROOT/'acquisition/outputs'
RAW=ROOT/'data/raw/service_requests'
URL='https://data.cityofnewyork.us/resource/erm2-nwe9.json'
SCOPE=json.loads((ROOT/'acquisition/scope.json').read_text())

def save(path,value):
    temporary=path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(json.dumps(value,indent=2),encoding='utf-8');temporary.replace(path)

def scope_hash():return hashlib.sha256(json.dumps(SCOPE,sort_keys=True).encode()).hexdigest()

def predicate():
    def quote(value):return "'"+value.replace("'","''")+"'"
    clauses=[]
    for rule in SCOPE['included']:
        clause='agency='+quote(rule['agency'])+' AND complaint_type='+quote(rule['category'])
        if rule['descriptors'] is not None:
            values=[quote(v) for v in rule['descriptors'] if v!='']
            terms=['descriptor in ('+','.join(values)+')'] if values else []
            if '' in rule['descriptors']:terms.append('descriptor is null')
            clause+=' AND ('+' OR '.join(terms)+')'
        clauses.append('('+clause+')')
    return '('+' OR '.join(clauses)+')'

def month_ranges():
    start=date.fromisoformat(SCOPE['start']);stop=date.fromisoformat(SCOPE['end_exclusive'])
    if start.day!=1 or stop.day!=1:raise ValueError('Monthly scope boundaries must be month starts')
    while start<stop:
        end=date(start.year+1,1,1) if start.month==12 else date(start.year,start.month+1,1)
        yield start.strftime('%Y-%m'),start.isoformat(),end.isoformat()
        start=end

def request(params):
    for attempt in range(4):
        response=None
        event={'utc':datetime.now(timezone.utc).isoformat(),'url':URL,'params':params,'attempt':attempt+1}
        try:
            response=requests.get(URL,params=params,timeout=(20,180));event['status']=response.status_code
            response.raise_for_status();rows=response.json()
            if not isinstance(rows,list):raise ValueError('Expected a JSON array')
            event['rows']=len(rows)
            return rows
        except (requests.RequestException,ValueError) as error:
            event['error']=str(error)
            if attempt==3 or (response is not None and 400<=response.status_code<500 and response.status_code!=429):raise
            retry=response.headers.get('Retry-After','') if response is not None else ''
            time.sleep(min(30,int(retry)) if retry.isdigit() else 2**(attempt+1))
        finally:
            with (OUTPUT/'query_history.jsonl').open('a',encoding='utf-8') as stream:stream.write(json.dumps(event)+'\n')

def acquire_month(label,start,end,page_size):
    where=f"{predicate()} AND created_date >= '{start}T00:00:00' AND created_date < '{end}T00:00:00'"
    target=RAW/f'{label}.jsonl';receipt=RAW/f'{label}.manifest.json'
    if receipt.exists():
        info=json.loads(receipt.read_text())
        with target.open('rb') as stream:assert hashlib.file_digest(stream,'sha256').hexdigest()==info['sha256']
        return info
    count=lambda:int(request({'$select':'count(*) as n','$where':where})[0]['n'])
    before=count();partial=RAW/f'{label}.partial';checkpoint=RAW/f'{label}.checkpoint.json'
    state=json.loads(checkpoint.read_text()) if checkpoint.exists() else {'scope':scope_hash(),'rows':0,'bytes':0,'last_key':None}
    if state['scope']!=scope_hash():raise ValueError('Checkpoint belongs to a different scope')
    if target.exists():raise ValueError('Existing raw file has no receipt; review it instead of overwriting')
    if state['rows'] and not partial.exists():raise ValueError('Checkpoint data is missing')
    if partial.exists():
        if partial.stat().st_size<state['bytes']:raise ValueError('Partial file is shorter than its checkpoint')
        with partial.open('r+b') as stream:stream.truncate(state['bytes'])
    while True:
        cursor='' if state['last_key'] is None else " AND unique_key > '"+state['last_key'].replace("'","''")+"'"
        rows=request({'$select':'*','$where':where+cursor,'$order':'unique_key ASC','$limit':page_size})
        if not rows:break
        last=state['last_key']
        for row in rows:
            if last is not None and row['unique_key']<=last:raise ValueError('Unordered or duplicate request key')
            if not start<=row['created_date'][:10]<end:raise ValueError('Wrong creation month')
            last=row['unique_key']
        with partial.open('ab') as stream:
            for row in rows:stream.write((json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n').encode())
            stream.flush();os.fsync(stream.fileno());state['bytes']=stream.tell()
        state.update(rows=state['rows']+len(rows),last_key=last);save(checkpoint,state)
        if len(rows)<page_size:break
    after=count()
    if before!=after or after!=state['rows']:raise ValueError('Source/download count mismatch; partial retained for review')
    if not partial.exists():partial.touch()
    with partial.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
    result={'month':label,'rows':after,'bytes':state['bytes'],'sha256':digest,'source_count_before':before,'source_count_after':after}
    partial.replace(target);save(receipt,result)
    print(label,after,'validated',flush=True)
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--sample',action='store_true');parser.add_argument('--page-size',type=int,default=50000)
    args=parser.parse_args()
    if args.page_size<1:parser.error('--page-size must be positive')
    OUTPUT.mkdir(exist_ok=True);RAW.mkdir(parents=True,exist_ok=True)
    if args.sample:
        where=f"{predicate()} AND created_date >= '{SCOPE['start']}T00:00:00' AND created_date < '{SCOPE['end_exclusive']}T00:00:00'"
        rows=request({'$select':'*','$where':where,'$order':'unique_key ASC','$limit':100})
        assert len({r['unique_key'] for r in rows})==len(rows);print(len(rows),'sample records validated');return
    receipt=OUTPUT/'acquisition_receipt.json'
    if receipt.exists() and json.loads(receipt.read_text())['scope_hash']!=scope_hash():raise ValueError('Approved scope changed; preserve existing snapshot and obtain review before a new extraction')
    save(receipt,{'scope_hash':scope_hash(),'purpose':'Approved initial scope; not an incremental-update watermark'})
    completed=RAW/'manifest.json'
    if completed.exists():
        report=json.loads(completed.read_text())
        for part in report['partitions']:
            with (RAW/(part['month']+'.jsonl')).open('rb') as stream:
                assert hashlib.file_digest(stream,'sha256').hexdigest()==part['sha256']
        print('Existing snapshot hashes verified:',report['rows'],'records; not a fresh source count');return
    parts=[acquire_month(*item,args.page_size) for item in month_ranges()]
    keys=set()
    for part in parts:
        with (RAW/(part['month']+'.jsonl')).open(encoding='utf-8') as stream:
            for line in stream:
                key=json.loads(line)['unique_key']
                if key in keys:raise ValueError('Cross-month duplicate key')
                keys.add(key)
    where=f"{predicate()} AND created_date >= '{SCOPE['start']}T00:00:00' AND created_date < '{SCOPE['end_exclusive']}T00:00:00'"
    control=int(request({'$select':'count(*) as n','$where':where})[0]['n'])
    if control!=len(keys):raise ValueError('Global count mismatch')
    save(completed,{'partitions':parts,'rows':len(keys),'bytes':sum(p['bytes'] for p in parts),'distinct_keys':len(keys),'independent_total':control,'complete':True})
if __name__=='__main__':main()
