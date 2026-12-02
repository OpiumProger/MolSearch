"""Deterministic, auditable comparison across company pipeline sources."""
import hashlib,json,re,threading,uuid
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor,as_completed
from .core import ROOT,Transport,now,write_json
from .corporate_sources import CATALOG,fetch_company
from .research import Research,extract_trial,intervention_match
from .all_radar import evaluate,category,clean_name,prostate_scope,publications_for_all,fetch_all_trials
from .economics import procurement_prices
from .oncology import in_oncology,oncology_trial,assess,add_economics,supportive,search_condition,CONDITION

# NCI targeted therapy drug list; original brand names remain searchable aliases.
BRANDS={'lynparza':'Olaparib','truqap':'Capivasertib','tagrisso':'Osimertinib','imfinzi':'Durvalumab',
 'enhertu':'Trastuzumab deruxtecan','datroway':'Datopotamab deruxtecan','calquence':'Acalabrutinib',
 'scemblix':'Asciminib','rydapt':'Midostaurin','lutathera':'Lutetium Lu 177 dotatate'}
REMOVED={'removed','discontinued','withdrawn','terminated'}
PROSTATE=re.compile(r'prostat|предстательн|(?<![A-Za-z0-9])(?:mCRPC|nmCRPC|mHSPC|mCSPC|mPC|mAPMR|mAPMN/S)(?![A-Za-z0-9])',re.I)

def norm(s):return re.sub(r'[^a-zа-я0-9]','',str(s).lower())
def identity(program,configs):
 name=program['molecule'];base=re.sub(r'\s*\(([^)]*)\)',lambda m:' ('+m[1]+')' if re.fullmatch(r'225Ac|177Lu|223Ra',m[1]) else '',name).split(' + ')[0].strip()
 if base.startswith('EnhertuDESTINY'):base='Enhertu'
 if base.startswith('ELREXFIO'):base='Elranatamab'
 original=base;base=BRANDS.get(base.casefold(),base)
 aliases={base,original};aliases.update(re.findall(r'\b(?:PF|HRS|SHR|AZD|BAY|AAA)[- ]?\d{3,9}\b',name.split(' + ')[0],re.I))
 if program.get('compound_code'):aliases.add(program['compound_code'])
 for alias in list(aliases):
  code=re.fullmatch(r'([A-Za-z]{2,4})[- ]?(\d{3,9})',alias)
  if code:aliases.update(code[1]+sep+code[2] for sep in ('','-',' '))
 cid=None
 for c in configs:
  if c['id']=='pluvicto' and re.search('225|actinium',name,re.I):continue
  if any(norm(a)==norm(b) for a in aliases for b in [c['name'],*c.get('aliases',[])]):
   base=c['name'];cid=c['id'];aliases.update(c.get('aliases',[]));break
 alias_clean={a.strip() for a in aliases if a and a.strip() and len(a)<160}
 return cid or norm(base),base,cid,alias_clean

def build_groups(artifacts,configs,scope='prostate'):
 groups={};audit=[]
 for artifact in artifacts:
  for p in artifact['rows']:
   included=in_oncology(p) if scope=='oncology' else bool(PROSTATE.search(str(p.get('indication'))+' '+str(p.get('program_title',''))))
   reason='Удалена/прекращена программа источника' if p.get('development_status') in REMOVED else ('Вне онкологии / область не установлена' if scope=='oncology' else 'Вне текущего фокуса РПЖ') if not included else None
   ident,name,cid,aliases=identity(p,configs)
   audit.append({'company':p['company'],'program_id':p.get('program_id'),'molecule':p['molecule'],'indication':p.get('indication'),'stage':p['stage'],'included':not bool(reason),'reason':reason,'canonical_id':ident,'source_url':p['source_url'],'source_page':p.get('source_page'),'source_channel':artifact['source_channel']})
   if reason:continue
   g=groups.setdefault(ident,{'id':ident,'name':name,'candidate_ids':{cid} if cid else set(),'aliases':set(),'programs':[],
      'types':{'DRUG'},'roles':{'EXPERIMENTAL'},'phases':set(),'trials':set(),'category':category(name)})
   g['aliases'].update(aliases);g['programs'].append(p)
   match=re.search(r'(?:Phase\s*|фаза\s*)([123])',p['stage'],re.I)
   if match:g['phases'].add('PHASE'+match[1])
 return list(groups.values()),audit


class Corporate:
 def __init__(self,radar):
  self.radar=radar;self.state=radar.engine.state;self.lock=threading.Lock();self.stop=threading.Event()
  self.path=self.state/'corporate/latest.json'
 def read(self):return json.loads(self.path.read_text('utf-8')) if self.path.exists() else {'status':'not_started','rows':[]}
 def persist(self,r):
  write_json(self.state/'corporate'/(r['job_id']+'.json'),r);write_json(self.path,r)
 def trigger(self):
  if not self.lock.acquire(False):return self.read()
  r={'job_id':uuid.uuid4().hex,'created_at':now(),'status':'running','scope':'oncology','scope_label':'Вся онкология: солидные опухоли и онкогематология','rows':[],'progress':'Получаю пайплайны пяти компаний','source_status':[]}
  self.persist(r)
  def work():
   try:self.run(r)
   except Exception as exc:r.update(status='error',progress='Сравнение не завершено',error=str(exc)[:600],finished_at=now());self.persist(r)
   finally:self.lock.release()
  threading.Thread(target=work,daemon=True).start();return r
 def run(self,r):
  artifacts=[]
  for company in CATALOG:
   r['progress']='Получаю официальный пайплайн: '+company;self.persist(r)
   try:
    artifact=fetch_company(company,self.state);artifacts.append(artifact)
    r['source_status'].append({'company':company,'ok':True,'artifact_id':artifact['id'],'rows':len(artifact['rows']),
      'source_url':artifact['source_url'],'source_date':artifact['source_date'],'channel':artifact['source_channel'],
      'source_snapshot_retrieved_at':artifact.get('source_snapshot_retrieved_at'),'error':artifact.get('source_error')})
   except Exception as exc:r['source_status'].append({'company':company,'ok':False,'error':str(exc)[:400]})
   self.persist(r)
  if len(artifacts)!=len(CATALOG):raise ValueError('Не все компании загружены; см. source_status. Общий отчёт не выдаётся за полный.')
  configs=self.radar.candidate_configs();groups,audit=build_groups(artifacts,configs,scope='oncology')
  for g in groups:g['publication_condition']=search_condition(g['programs'])
  r.update(progress=f'Проверяю клинические данные {len(groups)} молекул из {len(audit)} программных строк',programs_audited=len(audit),molecules_in_scope=len(groups));self.persist(r)
  worker=Research(self.radar,Transport(self.state,timeout=20,retries=1,ttl=86400))
  # Reuse shared clinical extraction functions without writing into the legacy job folder.
  class Bridge:
   state=self.state
   transport=worker.transport
   def persist(inner,progress):r['progress']=progress.get('progress',r['progress']);self.persist(r)
  bridge=Bridge();trials={};clinical_errors=[]
  def collect(g):
   found={};errors=[];terms=sorted([a for a in g['aliases'] if a.isascii()],key=lambda a:(a.casefold()!=g['name'].casefold(),len(a),a.casefold(),a))[:4]
   if not terms:return g,found,['Нет однозначного латинского поискового имени']
   intr=' OR '.join('"'+a.replace('"','')+'"' for a in terms)
   for kind in ('phase3_results','any_results','recent'):
    params={'query.intr':intr,'query.cond':g['publication_condition'],'pageSize':5,'countTotal':'true','format':'json','sort':'LastUpdatePostDate:desc'}
    if kind!='recent':params['filter.advanced']='AREA[HasResults]true'
    if kind=='phase3_results':params['query.term']='AREA[Phase]PHASE3'
    try:
     data,ev=worker.transport.get('https://clinicaltrials.gov/api/v2/studies',params)
     for i,s in enumerate(data.get('studies',[])):
      if not intervention_match(s.get('protocolSection',{}).get('armsInterventionsModule',{}).get('interventions',[]),g['aliases']):continue
      t=extract_trial(s,{**ev,'study_pointer':'/studies/'+str(i)});found[t['nct_id']]=t
    except Exception as exc:errors.append(str(exc)[:250])
   return g,found,errors
  with ThreadPoolExecutor(max_workers=2) as pool:
   futures=[pool.submit(collect,g) for g in groups if g['category']=='candidate'];done=0
   for future in as_completed(futures):
    g,found,errors=future.result();trials.update(found);g['trials'].update(found);done+=1
    clinical_errors.extend({'molecule':g['name'],'error':e} for e in errors);r['progress']=f'Клинические записи: {done}/{len(futures)} молекул';self.persist(r)
  papers,paper_errors=publications_for_all(bridge,groups,trials,r,scope='oncology')
  curated=json.loads((ROOT/'data/clinical-results.json').read_text('utf-8'))['studies'];reviewed=json.loads((ROOT/'data/reviewed-radar-context.json').read_text('utf-8'))['records']
  ids={n.upper() for ps in papers.values() for p in ps for n in p.get('nct_ids',[])}
  ids.update(s['trial_id'] for s in curated if s['candidate_id'] in {c for g in groups for c in g['candidate_ids']} and re.fullmatch('NCT\\d{8}',s.get('trial_id','')))
  ids.update(n for g in groups for p in g['programs'] for n in p.get('source_nct_ids',[]))
  extra,errors=fetch_all_trials(bridge,ids-set(trials),r);clinical_errors.extend(errors)
  trials.update({n:extract_trial(s,ev) for n,(s,ev) in extra.items()})
  for g in groups:
   for n,t in trials.items():
    if oncology_trial(t) and intervention_match(t['interventions'],g['aliases']):g['trials'].add(n);g['phases'].update(t['phases'])
   for n in g['trials']:
    for intervention in trials[n]['interventions']:
     if intervention_match([intervention],g['aliases']):
      g['types'].add(intervention.get('type','DRUG'))
      if re.search(r'225.?Ac|177.?Lu|actinium|lutetium',intervention.get('name',''),re.I):g['types'].add('RADIATION')
  evaluated=[]
  for g in groups:
   result=assess(g,trials,curated,papers.get(g['id'],[]),configs,reviewed)
   result['companies']=sorted({p['company'] for p in g['programs']});result['programs']=g['programs'];result['program_count']=len(g['programs'])
   result['cohort_warning']='Клинические результаты ниже могут относиться к ранее изученной когорте. Они не доказывают эффект в каждом новом показании из корпоративного пайплайна.'
   result['pipeline_maturity']=max((4 if re.search('NDA|BLA|Submission|Registration',p['stage'],re.I) else int(re.search(r'Phase\s*([123])',p['stage'],re.I)[1]) if re.search(r'Phase\s*([123])',p['stage'],re.I) else 0 for p in g['programs']),default=0)
   if not result['eligible'] and result['category']=='candidate':result['decision']='Ранняя клиническая разведка';result['next_step']='Проверить результаты эскалации дозы и приемлемость безопасности; к лицензионной оценке перейти после подтверждения клинического сигнала.'
   if result['category']=='reference':result['decision']='Конкурентный ориентир';result['next_step']='Использовать как референс цены и стандарта лечения; новые показания оценивать отдельно.'
   elif not result['clinical_available']:
    result['decision']='Ранняя клиническая разведка' if result['pipeline_maturity']<=1 else 'Сначала клиническая проверка'
    result['next_step']='Запросить полные сравнительные результаты и безопасность по нужной когорте; затем оценить права, трансфер и финансовый порог.'
   result['action']=result['decision'];evaluated.append(result)
   if supportive(g['programs']):result.update(category='supportive',decision='Сопроводительная терапия: отдельная оценка',action='Сопроводительная терапия: отдельная оценка',next_step='Оценить пользу по симптомам и поддержке; не сравнивать с противоопухолевыми молекулами по OS/PFS.')
  add_economics(evaluated)
  order={'В приоритетную проработку':0,'Проработка при условиях':1,'Резерв: комбинационный проект':2,'Резерв с клиническим сигналом':3,'Сначала клиническая проверка':4,'Ранняя клиническая разведка':5,'Не брать сейчас':6,'Конкурентный ориентир':7}
  evaluated.sort(key=lambda x:(order.get(x['decision'],4),-x['pipeline_maturity'] if not x['clinical_available'] else 0,-x['total_score'],x['name'].casefold()))
  top=[x for x in evaluated if x['category']=='candidate'][:10]
  for i,x in enumerate(top,1):x['rank']=i
  previous=[]
  for file in (self.state/'corporate').glob('*.json'):
   if file.name=='latest.json':continue
   try:old=json.loads(file.read_text('utf-8'))
   except (OSError,ValueError):continue
   if old.get('status')=='completed' and old.get('scope')=='prostate':previous.append(old)
  if previous:
   old=max(previous,key=lambda x:x.get('finished_at',''));before={x['canonical_id'] for x in old['top10']};after={x['canonical_id'] for x in top}
   r['scope_change']={'previous_job_id':old['job_id'],'previous_molecule_count':old['coverage']['unique_molecules'],
    'new_top10_names':[x['name'] for x in top if x['canonical_id'] not in before],
    'left_top10_names':[x['name'] for x in old['top10'] if x['canonical_id'] not in after],
    'note':'Изменилась область отбора: РПЖ → вся онкология. Изменения мест не означают сами по себе новых клинических результатов или ухудшения выбывших кандидатов.'}
  r.update(status='completed',finished_at=now(),progress='Общий отбор и PDF готовы',rows=evaluated,top10=top,
   coverage={'program_rows':len(audit),'in_scope_programs':sum(x['included'] for x in audit),'unique_molecules':len(groups),
    'clinical_trials':len({t['nct_id'] for x in evaluated for t in x['trials']}),'registry_records_collected':len(trials),'numeric_groups':sum(x['clinical_available'] for x in evaluated),'clinical_errors':clinical_errors,'publication_errors':paper_errors},
   audit=audit,procurement=procurement_prices(self.state),
   conclusion='В приоритетную проработку: '+(', '.join(x['name'] for x in top if x['decision']=='В приоритетную проработку') or 'пока нет кандидатов с достаточными основаниями')+'. Остальные решения и условия приведены в карточках.',
   methodology='Все строки пяти компаний → онкология, включая онкогематологию → статус программы → явные синонимы → ClinicalTrials.gov/PubMed → результаты только экспериментальных групп, безопасность и осуществимость. По группе: до трёх запросов реестра по пять записей, до трёх публикаций PubMed, затем связанные NCT; это ограниченный поиск, не систематический обзор. Фаза и таблицы не доказывают преимущество. Поздняя стадия повышает очередь проверки при отсутствии результатов. HR разных опухолей и исследований не ранжируются по величине. Цена, права, регистрация РФ и реальные затраты неизвестны.')
  from .product_strategy import apply_product_strategy
  apply_product_strategy(r)
  from .corporate_pdf import make_corporate_pdf
  make_corporate_pdf(r,self.state/'corporate'/(r['job_id']+'.pdf'));r['pdf_url']='/api/corporate/pdf';self.persist(r)
 def start(self):
  from datetime import datetime,timezone
  def loop():
   while not self.stop.wait(60):
    prior=self.read();stamp=prior.get('created_at')
    if not stamp or (datetime.now(timezone.utc)-datetime.fromisoformat(stamp)).total_seconds()>86400:self.trigger()
  threading.Thread(target=loop,daemon=True).start()
