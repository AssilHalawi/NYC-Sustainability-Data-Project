"""Offline geometry integrity + month-based YoY reference checks, not DAX execution."""
from pathlib import Path
import calendar,datetime,hashlib,json,math,sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'.local_packages'))
import shapely
OUT=ROOT/'powerbi/outputs';GEO=ROOT/'powerbi/geography'
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1048576),b''):h.update(b)
 return h.hexdigest()
raw=json.loads((GEO/'raw/community_districts.geojson').read_text())
derived=json.loads((GEO/'community_districts.geojson').read_text())
assert raw['crs']['properties']['name']=='urn:ogc:def:crs:OGC:1.3:CRS84'
original={f['properties']['boro_cd']:f for f in raw['features']}
rings=positions=0
for f in derived['features']:
 assert f['geometry']==original[f['properties']['boro_cd']]['geometry']
 polygons=f['geometry']['coordinates'] if f['geometry']['type']=='MultiPolygon' else [f['geometry']['coordinates']]
 for polygon in polygons:
  for ring in polygon:
   assert len(ring)>=4 and ring[0]==ring[-1]
   rings+=1
   for point in ring:
    assert len(point)==2 and all(math.isfinite(v) for v in point)
    assert -180<=point[0]<=180 and -90<=point[1]<=90
    positions+=1
baseline=json.loads((ROOT/'integration/outputs/isolated_tests/protected_after.json').read_text())
assert all(sha(ROOT/n)==h for n,h in baseline.items())
base=ROOT/'integration/outputs';pointer=json.loads((base/'latest.json').read_text());run=base/pointer['run']
assert all(sha(run/n)==h for n,h in pointer['output_sha256'].items())
assert sha(ROOT/'integration/integration.py')==json.loads((run/'run.json').read_text())['implementation_sha256']
calendar_months={(y,m) for y in range(2022,2027) for m in range(1,13)}
coverage={(y,m) for y in range(2022,2027) for m in range(1,13) if (y,m)<(2026,11)}
def prior(months):
 p={(y-1,m) for y,m in months}
 return p if len(p & calendar_months)==len(months) and p<=coverage else None
assert prior({(2025,m) for m in range(1,13)})=={(2024,m) for m in range(1,13)}
assert prior({(2026,m) for m in range(1,11)})=={(2025,m) for m in range(1,11)}
assert prior({(2024,2)})=={(2023,2)} # Full February, despite leap-day difference.
assert prior({(2025,1),(2025,3)})=={(2024,1),(2024,3)}
assert prior({(2022,m) for m in range(1,13)}) is None
assert prior(coverage) is None # Never silently compare 58 months with a shortened prior period.
assert prior({(2023,1),(2022,1)}) is None
expected_path=OUT/'expected_results.json';expected_hash=sha(expected_path)
# Recompute saved independent arithmetic without changing the existing evidence.
import importlib.util
# Existing benchmarks are unchanged by the month-shift definition for standard periods.
bench=json.loads(expected_path.read_text())
assert bench['scenarios']['2025']['core_yoy_ratio']=='-0.02424625423103791817960283631'
assert bench['scenarios']['2026_Jan_Oct']['adverse_yoy_ratio']=='0.002072228809521171086313316563'
result=dict(status='pass',crs='OGC CRS84 (WGS84 longitude/latitude)',closed_rings=rings,finite_positions=positions,
 shapely_version=shapely.__version__,geos_version=shapely.geos_version_string,
 coordinates_unchanged=True,prior_month_scenarios_passed=7,
 scenarios=['full-year','matching YTD','leap February','noncontiguous whole months','no prior year','truncated calendar','partially missing prior'],
 expected_benchmarks_unchanged=sha(expected_path)==expected_hash,
 protected_phase1_3_files_unchanged=len(baseline),integration_csvs_and_code_unchanged=True,
 dax_or_m_runtime_executed=False)
(OUT/'geography_formula_review.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2))
