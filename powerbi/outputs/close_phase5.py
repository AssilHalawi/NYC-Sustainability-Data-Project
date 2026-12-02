"""Offline closure audit. Never opens Desktop or connects to a database.
Run from project root with PYTHONPATH=.local_packages and PYTHONIOENCODING=utf-8.
"""
from pathlib import Path
import collections
import csv
from decimal import Decimal
import hashlib
import json
import re
import statistics
import zipfile
import xml.etree.ElementTree as ET
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'powerbi/outputs'
ATTACHMENT = Path(r'C:\Users\Administrator\Downloads\Dashboard_Implementation_Checklist.docx')
PROMPT = Path(r'C:\Users\Administrator\.codex\attachments\ac0e638b-6bd0-449a-8128-583588a1a146\Pasted text.txt')
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def paragraphs(p):
    with zipfile.ZipFile(p) as z:
        root = ET.fromstring(z.read('word/document.xml'))
    ns = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    return [''.join(t.text or '' for t in q.iter(ns+'t')) for q in root.iter(ns+'p')]

def main():
    targets = ['powerbi/measures.dax', 'powerbi/README.md', 'README.md', 'PROJECT_LOG.md', 'REQUIREMENTS_TRACKER.md', 'AGENTS.md']
    archive = OUT / 'before_phase5_closure.zip'
    if not archive.exists():
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
            for name in targets: z.write(ROOT/name, name)
            z.write(ATTACHMENT, 'references/Dashboard_Implementation_Checklist.docx')
            z.write(PROMPT, 'references/main_prompt.txt')
    with zipfile.ZipFile(archive) as z:
        original = z.read('powerbi/measures.dax')
    ps = paragraphs(ATTACHMENT)
    names = ['Selected reporting months', 'Total service demand', 'Eligible closed complaints', 'Unassigned adverse complaints', 'Unassigned complaint note']
    formulas = [next(p for p in ps if p.startswith(n+' =')) for n in names]
    revised = PROMPT.read_text(encoding='utf-8').split('```dax')[1].split('```')[0].strip()
    dax = original.decode('utf-8').rstrip() + '\n\n// Pages 1–2: exact checklist proposals; PBIX bindings confirm use where present,\n// but expressions have NOT been extracted from the model. Confirm exact Desktop DAX.\n'
    dax += '\n\n'.join(formulas) + '\n\n// Page 3: exact revised formulas supplied by user as manually implemented.\n// These supersede checklist Page 3 formulas; no aliases or older variants added.\n' + revised + '\n'
    dax += '\n// Formula unavailable: Total refuse collected; Total paper collected;\n// Total MGP collected; Adverse complaints display. Visual bindings confirm names only.\n'
    (ROOT/'powerbi/measures.dax').write_text(dax, encoding='utf-8')
    assert dax.startswith(original.decode('utf-8').rstrip())
    definitions = re.findall(r'^([^/\n][^=\n]*?)\s*=\s*$', dax, re.M)
    # Checklist formulas keep their exact single-line source representation.
    definitions = [n for n in definitions if not n.startswith('VAR ')] + names
    assert len(definitions) == len(set(definitions)) == 24
    pointer = json.loads((ROOT/'integration/outputs/latest.json').read_text())
    run = ROOT/'integration/outputs'/pointer['run']
    for name, digest in pointer['output_sha256'].items(): assert sha(run/name) == digest
    rows = list(csv.DictReader((run/'district_monthly.csv').open(encoding='utf-8', newline='')))
    year = [r for r in rows if r['month'].startswith('2025-')]
    grouped = collections.defaultdict(lambda: {'core':Decimal(0),'recycled':Decimal(0),'adverse':0})
    for r in year:
        g=grouped[r['district_key']]
        g['core']+=Decimal(r['core_collected_tons']);g['recycled']+=Decimal(r['paper_mgp_tons']);g['adverse']+=int(r['adverse_requests'])
    share=sum(g['recycled'] for g in grouped.values())/sum(g['core'] for g in grouped.values())
    median=statistics.median(g['adverse'] for g in grouped.values())
    priority=sorted([k for k,g in grouped.items() if g['recycled']/g['core']<share and g['adverse']>median], key=lambda k:(-grouped[k]['adverse'],k))
    inv=list(csv.DictReader((run/'inventory_snapshot.csv').open(encoding='utf-8',newline='')))
    bins=sum(int(r[c]) for r in inv for c in ['reported_paper_bins','reported_mgp_bins'] if r[c])
    assert round(share*100,2)==Decimal('16.90') and median==3145 and len(priority)==14 and bins==749
    assert priority[:3]==['BROOKLYN-01','BROOKLYN-03','BROOKLYN-05']
    pbix=ROOT/'powerbi/NYC_Waste_Management.pbix'; pdf=ROOT/'powerbi/NYC_Waste_Management.pdf'
    pages=[];bound=set()
    def collect(o):
        if isinstance(o,dict):
            if 'Measure' in o: bound.add(o['Measure']['Property'])
            for v in o.values(): collect(v)
        elif isinstance(o,list):
            for v in o: collect(v)
    with zipfile.ZipFile(pbix) as z:
        for name in z.namelist():
            if name.endswith('/page.json'):
                page=json.loads(z.read(name));prefix=name[:-9]
                visuals=[json.loads(z.read(n)) for n in z.namelist() if n.startswith(prefix) and n.endswith('/visual.json')]
                for v in visuals: collect(v)
                pages.append({'name':page['displayName'],'width':page['width'],'height':page['height'], 'visual_types':dict(collections.Counter(v.get('visual',{}).get('visualType','empty') for v in visuals)), 'explicit_interactions':page.get('visualInteractions',[]), 'slicer_sync_groups':[v['visual']['syncGroup'] for v in visuals if 'syncGroup' in v.get('visual',{})]})
    reader=PdfReader(pdf)
    assert len(reader.pages)==len(pages)==3
    import pypdfium2 as pdfium
    rendered=pdfium.PdfDocument(str(pdf))
    for i in range(len(rendered)):
        rendered[i].render(scale=1.5).to_pil().save(OUT/f'phase5_page_{i+1}.png')
    result={'audit_date':'2026-11-30','method':'Offline ZIP/report-definition inspection, PDF text/page count, Decimal calculations on hash-verified validated integration outputs. No DAX runtime or DataModel expression extraction.', 'artifacts':{p.name:{'sha256':sha(p),'bytes':p.stat().st_size} for p in [pbix,pdf,ATTACHMENT,PROMPT]},'literal_Dashboard_pdf_exists':(ROOT/'powerbi/Dashboard.pdf').exists(),'pdf_pages':3,'pages':pages,'bound_measure_names':sorted(bound),'measures':{'original_12_preserved':True,'user_confirmed_revised_page3':7,'checklist_proposals_exact_implementation_unconfirmed':names,'missing_expressions':['Total refuse collected','Total paper collected','Total MGP collected','Adverse complaints display'],'documented_definitions':24},'baseline_2025':{'share_percentage':str(share*100),'median_district_adverse':median,'priority_count':len(priority),'priority_order':priority,'reported_bins_snapshot':bins},'source_hashes':pointer['output_sha256'],'manual_evidence':'User confirms Desktop connections/model/12 original measures/eight validation queries, three completed pages/interactions/manual audit/export; revised seven Page 3 formulas supplied explicitly. Checklist instructions are reference proposals, not execution evidence.', 'prior_inspection_error':'Initial DOCX console extraction failed on cp1252 Unicode output; repeated successfully with PYTHONIOENCODING=utf-8. No input changed.'}
    (OUT/'phase5_closure_audit.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({'pages':3,'definitions':24,'baseline':result['baseline_2025'],'missing':result['measures']['missing_expressions']},indent=2))
if __name__=='__main__': main()
