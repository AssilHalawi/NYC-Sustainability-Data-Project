"""Retrieve official theme schema, validate JSON and verify protected sources.
No Power BI, database or PBIX writes. All dependencies/caches stay project-local.
"""
from pathlib import Path
import hashlib,json,sys
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'.local_packages'))
import requests
OUT=ROOT/'powerbi/outputs'
URL='https://raw.githubusercontent.com/microsoft/powerbi-desktop-samples/main/Report%20Theme%20JSON%20Schema/reportThemeSchema-2.159.json'
SCHEMA=OUT/'reportThemeSchema-2.159.json'
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1048576),b''):h.update(b)
 return h.hexdigest()
def save(p,v):p.write_text(json.dumps(v,indent=2)+'\n',encoding='utf-8')
if sys.argv[1]=='prepare':
 assert not SCHEMA.exists()
 protected=[p for p in (ROOT/'powerbi').rglob('*') if p.is_file() and p.suffix.lower() in ('.pbix','.m','.dax')]
 protected += [ROOT/'integration/integration.py']
 save(OUT/'theme_protected_before.json',{p.relative_to(ROOT).as_posix():sha(p) for p in protected})
 session=requests.Session();session.trust_env=False
 r=session.get(URL,timeout=120);r.raise_for_status();r.json()
 with SCHEMA.open('xb') as f:f.write(r.content)
 save(OUT/'theme_schema_receipt.json',dict(url=URL,retrieved_utc=datetime.now(timezone.utc).isoformat(),
   status=r.status_code,bytes=len(r.content),sha256=sha(SCHEMA)))
 print('Official Microsoft schema saved:',SCHEMA.name)
else:
 import jsonschema
 theme=ROOT/'powerbi/theme.json'; value=json.loads(theme.read_text(encoding='utf-8'));schema=json.loads(SCHEMA.read_text(encoding='utf-8'))
 cls=jsonschema.validators.validator_for(schema);cls.check_schema(schema)
 errors=sorted(cls(schema).iter_errors(value),key=lambda e:str(list(e.absolute_path)))
 for e in errors:print(list(e.absolute_path),e.message)
 assert not errors, 'Theme schema validation failed'
 hashes=json.loads((OUT/'theme_protected_before.json').read_text())
 assert all(sha(ROOT/n)==h for n,h in hashes.items())
 def luminance(color):
  rgb=[int(color[i:i+2],16)/255 for i in (1,3,5)]
  linear=[v/12.92 if v<=0.04045 else ((v+0.055)/1.055)**2.4 for v in rgb]
  return sum(a*b for a,b in zip(linear,(.2126,.7152,.0722)))
 def contrast(a,b):
  lo,hi=sorted((luminance(a),luminance(b)))
  return (hi+.05)/(lo+.05)
 contrasts={label:contrast(a,b) for label,a,b in (
   ('forest_on_white','#12352D','#FFFFFF'),('forest_on_canvas','#12352D','#F1F5F3'),
   ('white_on_forest','#FFFFFF','#12352D'),('forest_on_amber','#12352D','#DC9950'))}
 assert all(v>=4.5 for v in contrasts.values())
 save(OUT/'theme_validation.json',dict(status='pass',schema=SCHEMA.name,schema_sha256=sha(SCHEMA),
   theme_sha256=sha(theme),validator=cls.__name__,errors=[],
   protected_pbix_m_dax_and_integration_unchanged=True,protected_files=len(hashes),
   text_contrast_ratios=contrasts,desktop_import_tested=False))
 print('Theme schema valid; PBIX/M/DAX/integration hashes unchanged.')
