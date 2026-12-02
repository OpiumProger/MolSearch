"""Company-specific parsers for official development pipelines; no script execution."""
import hashlib,io,json,re,uuid
from pathlib import Path
from urllib.parse import urljoin,urlsplit
from bs4 import BeautifulSoup
import json5
from pypdf import PdfReader
from .core import ROOT,now,write_json
from .assistant import read_public_url,extract_text
from .pipeline_pdf import extract_pdf_pipeline

CATALOG={
 'Pfizer':{'url':'https://cdn.pfizer.com/pfizercom/product-pipeline/Q3%202026%20Pipeline%20Update_vfinal.pdf','date':'2026-11-03'},
 'Hengrui':{'url':'https://www.hengrui.com/en/pipeline.html','date':'2026-11'},
 'AstraZeneca':{'url':'https://www.astrazeneca.com/our-therapy-areas/pipeline.html','date':'2026-10-30'},
 'Bayer':{'url':'https://bag-p-001.sitecorecontenthub.cloud/api/public/content/bayer-ph-pipeline-2026-10-26-final-9d7c7619c9664e35b58ff0dcc2535d7e?v=cc82dafa','date':'2026-10-26'},
 'Novartis':{'url':'https://www.novartis.com/research-development/novartis-pipeline','date':None}}


def row(company,name,stage,indication,mechanism,url,quote,**extra):
 return {'company':company,'molecule':name,'stage':stage,'indication':indication,'mechanism':mechanism,'source_url':url,
  'evidence_quote':quote,'status':'extracted_unverified','development_status':'listed',
  'stage_note':'Стадия программы компании, не доказательство клинического эффекта или регистрации в РФ.',**extra}


def parse_hengrui(raw,url):
 soup=BeautifulSoup(raw,'html.parser');script='\n'.join(s.get_text() for s in soup.find_all('script') if not s.get('src'))
 rows=[];areas={'tumor':'Oncology','cardio':'Cardiovascular & Metabolism','immune':'Immunological & Respiratory','neuro':'Neuro & Others'}
 for variable,stage in [('dataIII','Phase 3'),('dataNDA','NDA/BLA'),('dataII','Phase 2'),('dataI','Phase 1')]:
  match=re.search(r'\bconst\s+'+variable+r'\s*=\s*(\[.*?\]);',script,re.S)
  if not match:raise ValueError('Hengrui: отсутствует массив '+variable)
  values=json5.loads(match[1])
  for ci,column in enumerate(values):
   for ai,item in enumerate(column):
    for ii,indication in enumerate(item.get('indications',[])):
     rows.append(row('Hengrui',item['name'],stage,indication,item.get('target'),url,
       json.dumps(item,ensure_ascii=False),source_area=areas.get(item.get('type'),item.get('type')),
       source_pointer=f'script/{variable}/{ci}/{ai}/indications/{ii}',method='official_embedded_data'))
 return rows


def parse_novartis(raw,url):
 soup=BeautifulSoup(raw,'html.parser');rows=[];expected=None
 for script in soup.select('script[type="application/ld+json"]'):
  try:data=json.loads(script.get_text())
  except ValueError:continue
  for node in data.get('@graph',[]):
   listing=node.get('mainEntity',{})
   if listing.get('@type')!='ItemList':continue
   expected=listing.get('numberOfItems')
   for entry in listing.get('itemListElement',[]):
    item=entry.get('item',{});props={p['name']:p.get('value') for p in item.get('additionalProperty',[])}
    name=item.get('name','').replace('®','');code=props.get('Compound code');label=name.split(' – ',1)[-1]
    rows.append(row('Novartis',label,props.get('Development phase') or 'Фаза не указана',props.get('Indication'),props.get('Mechanism of action'),item.get('url',url),
        json.dumps(item,ensure_ascii=False),source_area=props.get('Therapeutic area'),compound_code=code,
        source_pointer=f'JSON-LD/mainEntity/itemListElement/{entry.get("position")}',method='official_json_ld',
        submission_type=props.get('Indication Role')))
 pages=sorted({urljoin(url,a['href']) for a in soup.select('a[href]') if re.fullmatch(r'\?page=\d+',a['href'])})
 return rows,expected,pages


def parse_az_text(text,url):
 rows=[];area='';stage=None;status='listed'
 for line in text.splitlines():
  if line.startswith('## '):
   if 'Removed since last quarter' in line:status='removed';stage='Фаза до удаления не указана';area='Removed'
   else:
    match=re.match(r'## (Oncology|Cardiovascular.*|Respiratory.*|Rare Disease.*|Infectious Disease.*)',line)
    if match:area=re.sub(r'\s*\(as of.*','',match[1]);stage=None;status='listed'
  if line.startswith('### Phase '):stage={'I':'Phase 1','II':'Phase 2','III':'Phase 3'}.get(line[10:].strip(),line[4:])
  if line.startswith('### LCM Projects'):stage='LCM — фаза не указана'
  match=re.match(r'\s*\* 【108†(.+)】',line)
  if not match or not stage or not area:continue
  title=match[1];label=title.split()[0]
  if title.startswith('EnhertuDESTINY'):label='Enhertu'
  words=title.split()
  if len(words)>1 and words[1].lower() in {'guraxetan','samrotecan','vedotin','deruxtecan','mopaxetan','parvec'}:label=' '.join(words[:2])
  if title.startswith('(225Ac) '):label=' '.join(title.split()[:3])
  elif title.startswith('balcinrenone/dapagliflozin'):label='balcinrenone/dapagliflozin'
  elif title.startswith('saruparib +'):label='saruparib';
  rows.append(row('AstraZeneca',label,stage,title[len(label):].strip() or title,None,url,title,
       source_area=area,method='official_pipeline_reader',development_status=status,program_title=title,
       removal_note='Удалено из пайплайна: причина может быть одобрением, пересмотром или прекращением; не считать автоматически неуспехом.' if status=='removed' else None))
 return rows


def parse_az_html(raw,url):
 soup=BeautifulSoup(raw,'html.parser');lines=[]
 for tag in soup.find_all(['h2','h3','li']):
  text=tag.get_text(' ',strip=True)
  if tag.name=='h2':lines.append('## '+text)
  elif tag.name=='h3':lines.append('### '+text)
  elif tag.find('a') and tag.find('a').get('href')=='#':lines.append('* 【108†'+text+'】')
 return parse_az_text('\n'.join(lines),url)


def parse_bayer(raw,url):
 reader=PdfReader(io.BytesIO(raw));page=reader.pages[1];text=page.extract_text(extraction_mode='layout');lines=text.splitlines()
 header=next(i for i,l in enumerate(lines) if all(x in l for x in ('Phase I','Phase II','Phase III')))
 h=lines[header];starts=[h.index('Phase I'),h.index('Phase II'),h.index('Phase III')];rows=[]
 asset=re.compile(r'^(?:.*(?:Inhibitor|Activator|Antagonist|Parvec|Mopaxetan|Trac[e]?r|procel|Aflibercept|Gadoquatrane|Finerenone|Asundexian|Darolutamide|Sevabertinib|Inclocibart|Nurandociguat|Edonentan|BAY\s+\d|AAV Gene Therapy).*)$',re.I)
 for ci,start in enumerate(starts):
  end=starts[ci+1] if ci<2 else max(map(len,lines));stage='Phase '+str(ci+1);current=None
  def finish():
   if not current:return
   label=' '.join(current['name']);label=re.sub(r'\s+',' ',label).strip();label=re.sub(r'\s*-\s*','-',label)
   code=re.search(r'\bBAY\s*\d{7}\b',label)
   rows.append(row('Bayer',label,stage,' '.join(current['indication']) or None,None,url,'\n'.join(current['quote']),
      source_page=2,compound_code=code[0] if code else None,source_area='Oncology' if re.search('Darolutamide|Sevabertinib|VVD|PSMA|Mopaxetan|GPC3|KRAS|SOS1|PRMT5',label,re.I) else 'Other',
      method='official_pdf_overview_columns',submission_type=current.get('type'),field_review=None))
  for original in lines[header+1:]:
   segment=original[start:end];value=re.sub(r'\s{2,}',' ',segment).strip()
   if not value:continue
   if 'Small Molecule' in value or 'New Molecular Entity' in value and 'Indication Expansion' in value:break
   if value=='Submissions':finish();current=None;stage='Submission';continue
   kind=re.search(r'\s+(NME|IE)$',value)
   clean=re.sub(r'\s+(NME|IE)$','',value).strip()
   is_start=bool(asset.match(clean)) and not clean.startswith('(') and not re.match('Congestive|Primary Photoreceptor|Diagnosis|Adjuvant|Metastatic|Prostate Cancer|Non-proliferative|Atrial|Chronic|Multiple System',clean,re.I)
   if current and ' '.join(current['name']).count('(')>' '.join(current['name']).count(')'):
    current['name'].append(clean);current['quote'].append(value);continue
   if is_start:
    finish();current={'name':[clean],'indication':[],'quote':[value],'type':kind[1] if kind else None}
   elif current:
    current['quote'].append(value)
    if clean.startswith('('):current['name'].append(clean)
    elif clean and clean not in {'NME','IE'}:current['indication'].append(clean)
    if kind:current['type']=kind[1]
  finish()
 # Exact NCT references remain attached to the source package for clinical follow-up.
 refs=sorted(set(re.findall(r'NCT\d{8}','\n'.join(p.extract_text() or '' for p in reader.pages))))
 for r in rows:
  r['document_nct_ids']=refs
  code=r.get('compound_code')
  if code:
   for pi,p in enumerate(reader.pages[2:],3):
    detail=p.extract_text(extraction_mode='layout') or '';dl=detail.splitlines()
    anchor=next((i for i,l in enumerate(dl) if re.sub(r'\s+','',code) in re.sub(r'\s+','',l)),None)
    if anchor is None:continue
    candidates=[(abs(i-anchor),i,l) for i,l in enumerate(dl) if re.search(r'NCT\d{8}',l) and abs(i-anchor)<=2]
    if not candidates:continue
    _,i,l=min(candidates);nct=re.search(r'NCT\d{8}',l)[0];r['source_nct_ids']=[nct]
    if not r['indication']:
     header=next((h for h in dl if 'Candidate medication' in h and 'Indication' in h),None)
     if header:r['indication']=re.sub(r'\s+',' ',l[header.index('Indication'):l.index(nct)]).strip()
     r['detail_source_page']=pi;r['evidence_quote']+='\n'+l.strip()
    break
 return rows


def fetch_company(company,state,force=True):
 spec=CATALOG[company];url=spec['url'];source_error=None;channel='direct_https';receipts=[]
 try:raw,kind,final=read_public_url(url)
 except Exception as exc:
  if company!='AstraZeneca':raise
  raw=(ROOT/'data/corporate-snapshots/astrazeneca-2026-10-30.txt').read_bytes();kind='text/plain';final=url
  source_error=str(exc);channel='saved_official_reader';
 stamp=now();sha=hashlib.sha256(raw).hexdigest();folder=state/'corporate/raw';folder.mkdir(parents=True,exist_ok=True);(folder/(sha+'.bin')).write_bytes(raw)
 receipts.append({'url':final,'sha256':sha,'retrieved_at':stamp,'channel':channel})
 if company=='Pfizer':rows=extract_pdf_pipeline(raw,final,company)
 elif company=='Hengrui':rows=parse_hengrui(raw,final)
 elif company=='AstraZeneca':rows=parse_az_text(raw.decode('utf-8'),final) if channel=='saved_official_reader' else parse_az_html(raw,final)
 elif company=='Bayer':rows=parse_bayer(raw,final)
 else:
  rows,expected,pages=parse_novartis(raw,final);visited={final}
  for page_url in pages:
   if page_url in visited:continue
   visited.add(page_url);page_raw,page_kind,page_final=read_public_url(page_url)
   part,total,more=parse_novartis(page_raw,page_final);rows.extend(part)
   psha=hashlib.sha256(page_raw).hexdigest();(folder/(psha+'.bin')).write_bytes(page_raw)
   receipts.append({'url':page_final,'sha256':psha,'retrieved_at':now(),'channel':'direct_https'})
  rows=list({(r['compound_code'],r['indication'],r['stage']):r for r in rows}.values())
  if expected and len(rows)!=expected:raise ValueError(f'Novartis: загружено {len(rows)} из {expected} строк; частичную выборку не выдаём за полную')
 if not rows:raise ValueError(company+': источник получен, но программы не распознаны')
 for index,r in enumerate(rows):r['program_id']=hashlib.sha256((company+'|'+r['molecule']+'|'+str(r['indication'])+'|'+r['stage']).encode()).hexdigest()[:20];r['source_sha256']=sha
 artifact={'id':uuid.uuid4().hex,'created_at':stamp,'company':company,'source_url':url,'source_date':spec['date'],'source_sha256':sha,
   'rows':rows,'method':'official_company_adapter','source_channel':channel,'source_error':source_error,'receipts':receipts,
   'limitations':'Извлечение программ из официального источника. Стадия не подтверждает результат исследования, лицензию или регистрацию РФ. При ограничении сети канал и возраст сохранённого источника показываются отдельно.'}
 if channel=='saved_official_reader':artifact['source_snapshot_retrieved_at']='2026-11-29';artifact['source_refresh_blocked']=True
 write_json(state/'pipelines'/(artifact['id']+'.json'),artifact)
 return artifact
