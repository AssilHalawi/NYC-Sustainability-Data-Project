"""Offline contract/catalog tests; does not execute M or access any database."""
from pathlib import Path
import json,hashlib
ROOT=Path(__file__).resolve().parents[2]; OUT=ROOT/'powerbi/outputs'
source=(ROOT/'powerbi/connections.m').read_text(encoding='utf-8')
old=(OUT/'connections_before_folder_source.m').read_text(encoding='utf-8')
bundle=source.split('// QUERY: Bundle (disable load)',1)[1].split('// QUERY: PG',1)[0]
assert bundle.count('Folder.Files(')==1 and 'File.Contents(' not in bundle
assert bundle.rstrip().endswith('in\n    Result')
assert source.split('// QUERY: PG',1)[1]==old.split('// QUERY: PG',1)[1]
for check in ('Receipt[status] = "success"','Receipt[schema_version] = 1','Pointer[schema_version] = 1',
 'Receipt[completed_utc] = Pointer[completed_utc]','Receipt[output_sha256] = Pointer[output_sha256]',
 'Receipt[validation] = Validation','Text.Contains(Relative, "..")','Text.Contains(Relative, "\\")',
 'Text.Contains(Relative, ":")','List.Count(Text.Split(Relative,"/")) = 2'):
 assert check in bundle,check
for field in ('ReadCsv=ReadCsv','Start=Date.From','End=Date.From','Completed=Receipt','Run=Relative','Validation=Validation'):
 assert field in bundle
def safe(relative):
 return relative.startswith('runs/') and len(relative.split('/'))==2 and not any(c in relative for c in ('..','\\',':'))
for invalid in ('../runs/x','runs/../x','runs/a/b','runs/a\\b','runs/C:x','/runs/x'):
 assert not safe(invalid)
assert safe('runs/future-run-id')
base=ROOT/'integration/outputs';catalog=[p for p in base.rglob('*') if p.is_file()]
def lookup(relative,rows=catalog):
 matches=[p for p in rows if p.as_posix().lower()==(base/relative).as_posix().lower()]
 if len(matches)!=1:raise ValueError('Expected exactly one file')
 return matches[0].read_bytes()
def reject(fn):
 try:fn()
 except ValueError:return
 raise AssertionError('Expected failure')
reject(lambda:lookup('missing.json'))
reject(lambda:lookup('latest.json',catalog+[base/'latest.json']))
pointer=json.loads(lookup('latest.json'));assert safe(pointer['run'])
folder=pointer['run']+'/'
receipt=json.loads(lookup(folder+'run.json'));validation=json.loads(lookup(folder+'validation.json'))
assert receipt['status']=='success' and receipt['schema_version']==pointer['schema_version']==1
assert receipt['completed_utc']==pointer['completed_utc']
assert receipt['output_sha256']==pointer['output_sha256'] and receipt['validation']==validation
for name,h in pointer['output_sha256'].items():
 assert hashlib.sha256(lookup(folder+name)).hexdigest()==h
baseline=json.loads((ROOT/'integration/outputs/isolated_tests/protected_after.json').read_text())
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1048576),b''):h.update(b)
 return h.hexdigest()
assert all(sha(ROOT/n)==h for n,h in baseline.items())
assert sha(ROOT/'integration/integration.py')==receipt['implementation_sha256']
result=dict(status='pass',single_folder_source=True,no_dynamic_file_contents=True,
 explicit_final_result_step=True,downstream_queries_unchanged=True,output_contract_preserved=True,
 safety_and_receipt_checks_preserved=True,missing_and_duplicate_file_cases_pass=True,
 future_pointer_path_case_pass=True,current_pointer_resolved=pointer['run'],
 integration_output_hashes_match=True,protected_phase1_3_files_unchanged=len(baseline),
 integration_code_unchanged=True,m_engine_executed=False,privacy_resolution_in_desktop='pending user test')
(OUT/'folder_bundle_checks.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2))
