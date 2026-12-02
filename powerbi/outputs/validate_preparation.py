"""Independent Decimal benchmarks from verified actual CSVs; no DB connection.
Run: python -B powerbi/outputs/validate_preparation.py
These are expected values, not execution of Power Query or DAX.
"""
from pathlib import Path
from decimal import Decimal
import csv,json,hashlib
ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'powerbi/outputs'
base=ROOT/'integration/outputs'
pointer=json.loads((base/'latest.json').read_text()); folder=base/pointer['run']
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(name):
 assert sha(folder/name)==pointer['output_sha256'][name]
 with (folder/name).open(newline='',encoding='utf-8') as f:return list(csv.DictReader(f))
w=read('district_monthly.csv'); u=read('unassigned_monthly.csv'); inventory=read('inventory_snapshot.csv')
def metrics(start,end,district=None):
 waste=[r for r in w if start<=r['month']<end and (district is None or r['district_key']==district)]
 requests=[r for r in w+u if start<=r['month']<end and (district is None or r['district_key']==district)]
 def total(rows,col):return sum((Decimal(r[col]) for r in rows),Decimal(0))
 core=total(waste,'core_collected_tons'); recycling=total(waste,'paper_mgp_tons')
 adverse=total(requests,'adverse_requests'); eligible=total(requests,'eligible_closed_requests')
 return dict(core_tons=core,recyclables_tons=recycling,share_ratio=recycling/core if core else None,
   adverse=adverse,eligible=eligible,mean_hours=total(requests,'closure_hours_sum')/eligible if eligible else None,
   eligible_ratio=eligible/adverse if adverse else None)
scenarios={}
for year in (2024,2025,2026):
 end=f'{year}-11-01' if year==2026 else f'{year+1}-01-01'
 current=metrics(f'{year}-01-01',end)
 prior=metrics(f'{year-1}-01-01',f'{year-1}-11-01' if year==2026 else f'{year}-01-01')
 current['core_yoy_ratio']=(current['core_tons']-prior['core_tons'])/prior['core_tons']
 current['adverse_yoy_ratio']=(current['adverse']-prior['adverse'])/prior['adverse']
 scenarios[str(year) if year!=2026 else '2026_Jan_Oct']=current
scenarios['BRONX-02_2025']=metrics('2025-01-01','2026-01-01','BRONX-02')
result=dict(reference_run=pointer['run'],source_hashes=pointer['output_sha256'],
 expected_model_rows=dict(DimDistrict=60,FactWaste=len(w),FactRequests=len(w)+len(u),FactInventory=len(inventory)),
 scenarios=scenarios,assigned_requests=sum(int(r['total_requests']) for r in w),
 unassigned_requests=sum(int(r['total_requests']) for r in u),
 inventory=dict(records=sum(int(r['listed_records']) for r in inventory),paper_bins=sum(int(r['reported_paper_bins'] or 0) for r in inventory),mgp_bins=sum(int(r['reported_mgp_bins'] or 0) for r in inventory)))
(OUT/'expected_results.json').write_text(json.dumps(result,indent=2,default=str)+'\n')
print(json.dumps(result,indent=2,default=str))
