"""Approved one-time geographic acquisition/validation, not a scheduled update.
Original response bytes are never overwritten. Derivative preserves coordinates.
"""
from pathlib import Path
import copy,csv,hashlib,json,os,sys
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'.local_packages'))
import requests
from shapely.geometry import shape
from shapely.validation import explain_validity
OUT=ROOT/'powerbi/outputs'; GEO=ROOT/'powerbi/geography'; RAW=GEO/'raw'
RAW.mkdir(parents=True,exist_ok=True)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v):p.write_text(json.dumps(v,indent=2,allow_nan=False)+'\n',encoding='utf-8')
session=requests.Session();session.trust_env=False
history=[]
def acquire(name,url,params=None):
 p=RAW/name
 if p.exists():
  record=json.loads((RAW/(name+'.receipt.json')).read_text())
  assert sha(p)==record['sha256']
  return json.loads(p.read_bytes())
 r=session.get(url,params=params,timeout=180)
 info=dict(url=r.url,retrieved_utc=datetime.now(timezone.utc).isoformat(),status=r.status_code,
           content_type=r.headers.get('Content-Type'),etag=r.headers.get('ETag'),last_modified=r.headers.get('Last-Modified'))
 history.append(info);save(OUT/'boundary_requests.json',history)
 r.raise_for_status()
 value=r.json()
 with p.open('xb') as f:f.write(r.content)
 info.update(bytes=p.stat().st_size,sha256=sha(p));save(RAW/(name+'.receipt.json'),info)
 return value
metadata=acquire('metadata.json','https://data.cityofnewyork.us/api/views/5crt-au7u.json')
counts=acquire('count.json','https://data.cityofnewyork.us/resource/5crt-au7u.json',{'$select':'count(*)'})
data=acquire('community_districts.geojson','https://data.cityofnewyork.us/resource/5crt-au7u.geojson',{'$limit':5000})
assert data['type']=='FeatureCollection' and len(data['features'])==int(counts[0]['count'])
base=ROOT/'integration/outputs';pointer=json.loads((base/'latest.json').read_text())
with (base/pointer['run']/'inventory_snapshot.csv').open(newline='') as f:
 expected={r['district_key'] for r in csv.DictReader(f) if r['district_key']}
names={1:'MANHATTAN',2:'BRONX',3:'BROOKLYN',4:'QUEENS',5:'STATEN ISLAND'}
kept=[];excluded=[];checks=[]
for feature in data['features']:
 props=feature['properties'];field=next(k for k in props if k.lower().replace('_','')=='borocd')
 code=int(props[field]);key=names[code//100]+'-'+str(code%100).zfill(2)
 geom=shape(feature['geometry'])
 assert geom.geom_type in ('Polygon','MultiPolygon') and not geom.is_empty
 assert geom.is_valid, (code,explain_validity(geom))
 assert geom.area>0 and all(__import__('math').isfinite(v) for v in geom.bounds)
 x1,y1,x2,y2=geom.bounds
 assert -75<x1<=x2<-73 and 40<y1<=y2<42, (code,geom.bounds)
 checks.append(dict(boro_cd=code,type=geom.geom_type,valid=True,bounds=list(geom.bounds)))
 if key not in expected:
  excluded.append(dict(boro_cd=code,mapped_key=key,reason='Not in approved 59-district dimension (special/JIA area)'))
  continue
 new=copy.deepcopy(feature);new['properties']['district_key']=key
 assert new['geometry']==feature['geometry']
 kept.append(new)
keys=[f['properties']['district_key'] for f in kept]
assert len(keys)==len(set(keys))==59 and set(keys)==expected
derived=GEO/'community_districts.geojson'
assert not derived.exists(), 'Preserve existing derivative; review before replacing.'
save(derived,dict(type='FeatureCollection',features=sorted(kept,key=lambda f:f['properties']['district_key'])))
result=dict(status='pass',dataset='5crt-au7u',source_features=len(data['features']),map_features=len(kept),
 unique_keys=59,exact_key_match=True,excluded=excluded,geometry_checks=checks,
 coordinates_unchanged=True,conversion=False,simplification=False,
 transformation='Filter to approved keys, add district_key, sort features; preserve geometry and original properties.',
 source_sha256=sha(RAW/'community_districts.geojson'),map_sha256=sha(derived))
save(OUT/'boundary_validation.json',result)
print(json.dumps({k:v for k,v in result.items() if k not in ('geometry_checks','excluded')},indent=2))
