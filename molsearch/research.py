"""Automatic, auditable research shortlist and custom-molecule evidence collection."""
import copy
import json
import queue
import re
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html import escape
from .core import ROOT, now, write_json
from .universe import registry_universe, add_dossier, key
from .portfolio import portfolio_report, compute, defaults
from .economics import procurement_prices

BACKGROUND={key(n) for n in ['enzalutamide','apalutamide','darolutamide','abiraterone','abiraterone acetate',
 'docetaxel','cabazitaxel','prednisone','prednisolone','dexamethasone','bicalutamide','leuprolide','leuprorelin',
 'goserelin','degarelix','relugolix','carboplatin','cisplatin','testosterone','finasteride','dutasteride']}
EFFICACY=re.compile(r'\b(?:OS|PFS|rPFS|MFS|ORR|PSA\d*)\b|survival|progression|response|remission|tumou?r|metastasis.free',re.I)
LIMITATION='Результаты относятся к режиму и когорте конкретного исследования. В комбинации вклад одной молекулы не установлен автоматически. Межисследовательский рейтинг по HR/медианам не строится.'


def intervention_match(interventions,terms):
    names=[key(n) for x in interventions if not re.match(r'^placebo\b',x.get('name',''),re.I)
           for n in [x.get('name','')]+x.get('otherNames',[])]
    return any(re.search(r'(?<!\w)'+re.escape(key(term))+r'(?!\w)',name) for term in terms if term for name in names)


def primary_hr_signal(trials, phases=('PHASE3',)):
    for trial in trials:
        if trial['allocation']!='RANDOMIZED' or not set(phases)&set(trial['phases']):continue
        signals=[]
        for outcome in trial['outcomes']:
            if outcome['type']!='PRIMARY' or outcome['domain']!='efficacy':continue
            for a in outcome['analyses']:
                if 'hazard' not in str(a.get('paramType','')).lower():continue
                if a.get('nonInferiorityType')=='NON_INFERIORITY' or re.search('non.?inferior',str(a.get('nonInferiorityComment','')),re.I):continue
                try:low,high=float(a['ciLowerLimit']),float(a['ciUpperLimit'])
                except (KeyError,ValueError,TypeError):continue
                if low<=1<=high:signals.append('not_demonstrated')
                else:signals.append('direction_review')
        if signals:
            return {'status':'not_demonstrated' if all(s=='not_demonstrated' for s in signals) else 'direction_review',
                    'trial_id':trial['nct_id'],'note':'В извлечённых первичных HR-анализах ДИ включает 1; преимущество по ним не доказано.' if all(s=='not_demonstrated' for s in signals) else 'Есть HR-анализ с ДИ вне 1; направление, контроль и клиническую значимость нужно подтвердить.'}
    return {'status':'unknown','note':'Автоматический вывод о преимуществе не сделан.'}


def shortlist(universe, maximum=6):
    scored=[];seen=set()
    for row in universe['rows']:
        normalized=re.sub(r'\s+(acetate|hydrochloride|s-malate)$','',key(row['name']))
        if row['combination'] or key(row['name']) in BACKGROUND or normalized in BACKGROUND:continue
        if 'EXPERIMENTAL' not in row['roles']:continue
        if not set(row['phases'])&{'PHASE2','PHASE3'}:continue
        if not set(row['statuses'])&{'RECRUITING','ACTIVE_NOT_RECRUITING','NOT_YET_RECRUITING','COMPLETED','ENROLLING_BY_INVITATION'}:continue
        identity=tuple(row['candidate_ids']) if row['candidate_ids'] else (key(row['name']),)
        if identity in seen:continue
        seen.add(identity)
        phase3='PHASE3' in row['phases']
        score=(40 if phase3 else 20)+20+min(row['trial_count'],10)
        scored.append({**row,'selection_score':score,
             'selection_reasons':['Есть экспериментальная группа','Есть исследование III фазы' if phase3 else 'Есть исследование II фазы',
                                  'Сигналов в выборке: '+str(row['trial_count'])],
             'selection_note':'Баллы определяют очередь сбора доказательств, не вероятность успеха или клиническое превосходство.'})
    scored.sort(key=lambda r:(-r['selection_score'],r['name'].casefold()))
    return scored[:maximum]


def extract_trial(study,evidence):
    p=study.get('protocolSection',{});ident=p.get('identificationModule',{});design=p.get('designModule',{})
    results=study.get('resultsSection',{});outcomes=[]
    for i,o in enumerate(results.get('outcomeMeasuresModule',{}).get('outcomeMeasures',[])):
        if o.get('reportingStatus') not in (None,'POSTED'):continue
        groups={g['id']:g.get('title',g['id']) for g in o.get('groups',[])}
        denominators={}
        for d in o.get('denoms',[]):
            for c in d.get('counts',[]):denominators.setdefault(c.get('groupId'),[]).append({'value':c.get('value'),'units':d.get('units')})
        values=[]
        for cls in o.get('classes',[]):
            for category in cls.get('categories',[]):
                for m in category.get('measurements',[]):
                    values.append({'group':groups.get(m.get('groupId'),m.get('groupId')),'value':m.get('value'),
                        'spread':m.get('spread'),'lower':m.get('lowerLimit'),'upper':m.get('upperLimit'),
                        'category':category.get('title'),'class':cls.get('title'),'comment':m.get('comment'),
                        'denominators':denominators.get(m.get('groupId'),[])})
        if not values:continue
        analyses=[{k:a.get(k) for k in ['groupIds','paramType','paramValue','ciPctValue','ciLowerLimit','ciUpperLimit','pValue','statisticalMethod','nonInferiorityType','nonInferiorityComment','otherAnalysisDescription'] if a.get(k) is not None} for a in o.get('analyses',[])][:8]
        outcomes.append({'title':o.get('title','Без названия'),'type':o.get('type'),'timeframe':o.get('timeFrame'),
            'population':o.get('populationDescription'),'units':o.get('unitOfMeasure'),'parameter':o.get('paramType'),
            'dispersion':o.get('dispersionType'),'values':values[:50],'values_in_source':len(values),'analyses':analyses,
            'domain':'efficacy' if EFFICACY.search(o.get('title','')) else 'other',
            'pointer':evidence.get('study_pointer','')+f'/resultsSection/outcomeMeasuresModule/outcomeMeasures/{i}'})
    outcomes.sort(key=lambda o:(o['domain']!='efficacy',o['type']!='PRIMARY'))
    ae=results.get('adverseEventsModule',{})
    safety=[{k:g.get(k) for k in ['id','title','deathsNumAffected','deathsNumAtRisk','seriousNumAffected','seriousNumAtRisk','otherNumAffected','otherNumAtRisk']} for g in ae.get('eventGroups',[])]
    return {'nct_id':ident.get('nctId'),'title':ident.get('briefTitle'),
        'url':'https://clinicaltrials.gov/study/'+ident.get('nctId',''),'conditions':p.get('conditionsModule',{}).get('conditions',[]),
        'phases':design.get('phases',[]),'allocation':design.get('designInfo',{}).get('allocation'),
        'status':p.get('statusModule',{}).get('overallStatus'),'enrollment':design.get('enrollmentInfo'),
        'interventions':p.get('armsInterventionsModule',{}).get('interventions',[]),
        'eligibility':p.get('eligibilityModule',{}).get('eligibilityCriteria',''),
        'arms':p.get('armsInterventionsModule',{}).get('armGroups',[]),
        'has_results':bool(results),'efficacy_count':sum(o['domain']=='efficacy' and (any(re.search(r'\d',str(v.get('value',''))) for v in o['values']) or any(re.search(r'\d',str(a.get('paramValue',''))) for a in o['analyses'])) for o in outcomes),
        'outcomes':outcomes[:20],'outcomes_in_source':len(outcomes),'safety':safety[:20],'safety_timeframe':ae.get('timeFrame'),
        'safety_note':'Серьёзные НЯ — не НЯ ≥3 степени. Все смерти — не лекарственно обусловленная летальность. Числитель и знаменатель сохраняются отдельно.',
        'updated_at':p.get('statusModule',{}).get('lastUpdatePostDateStruct',{}).get('date'),
        'results_posted_at':p.get('statusModule',{}).get('resultsFirstPostDateStruct',{}).get('date'),
        'evidence':evidence,'limitation':LIMITATION}


def validate_request(mode, molecule, condition, maximum):
    if mode not in {'radar','custom','all'}:raise ValueError('mode must be radar, all or custom')
    if type(maximum) is not int or not 1<=maximum<=12:raise ValueError('Число кандидатов должно быть 1–12')
    if not isinstance(condition,str) or len(condition)>200:raise ValueError('Заболевание: строка до 200 символов')
    if mode=='custom' and (not isinstance(molecule,str) or not 2<=len(molecule.strip())<=200):
        raise ValueError('Введите название молекулы или код разработки: 2–200 символов')


class Research:
    def __init__(self,radar,transport=None):
        self.radar=radar;self.state=radar.engine.state;self.transport=transport or radar.engine.transport
        self.jobs=queue.Queue(maxsize=10);self.stop=threading.Event();self.worker_started=False
        self.publication_source_retry_at=0
    def read(self,job_id=None):
        if job_id is None:
            path=self.state/'research-latest.json'
            if not path.exists():return {'status':'not_started','rows':[]}
            job_id=json.loads(path.read_text('utf-8'))['job_id']
        if not isinstance(job_id,str) or not re.fullmatch(r'[a-f0-9]{32}',job_id):raise ValueError('Unknown research job')
        path=self.state/'research'/(job_id+'.json')
        if not path.exists():raise ValueError('Research job not found')
        return json.loads(path.read_text('utf-8'))
    def persist(self,report):write_json(self.state/'research'/(report['job_id']+'.json'),report)
    def history(self):
        paths=sorted((p for p in (self.state/'research').glob('*.json') if re.fullmatch(r'[a-f0-9]{32}',p.stem)),key=lambda p:p.stat().st_mtime,reverse=True)[:20]
        return [{k:v for k,v in json.loads(p.read_text('utf-8')).items() if k in {'job_id','mode','molecule','status','created_at','finished_at','pdf_url'}} for p in paths]
    def trigger(self,mode='radar',molecule='',condition='prostate cancer',maximum=6,refresh=False):
        validate_request(mode,molecule,condition,maximum)
        if type(refresh) is not bool:raise ValueError('refresh must be boolean')
        baseline=next((j['job_id'] for j in self.history() if j['mode']=='all' and j['status']=='completed'),None)
        report={'job_id':uuid.uuid4().hex,'status':'queued','mode':mode,'molecule':molecule.strip() if isinstance(molecule,str) else '',
                'condition':condition.strip(),'maximum':maximum,'created_at':now(),'rows':[],'progress':'Ожидает запуска',
                'refresh':refresh,'baseline_job_id':baseline}
        if self.jobs.full():raise ValueError('Очередь заполнена; дождитесь завершения текущих отчётов')
        self.persist(report);self.jobs.put(report)
        write_json(self.state/'research-latest.json',{'job_id':report['job_id']})
        self.start_worker()
        return report
    def start_worker(self):
        if self.worker_started:return
        self.worker_started=True
        def work():
            while not self.stop.is_set():
                try:report=self.jobs.get(timeout=1)
                except queue.Empty:continue
                try:self.run(report)
                finally:self.jobs.task_done()
        threading.Thread(target=work,daemon=True).start()
    def start(self):
        self.start_worker()
        for old in sorted(self.history(),key=lambda r:r.get('mode')!='custom'):
            if old['status'] in {'queued','running'} and not self.jobs.full():self.jobs.put(self.read(old['job_id']))
        def loop():
            while not self.stop.wait(10):
                path=self.state/'discovery-status.json'
                d=json.loads(path.read_text('utf-8')) if path.exists() else {}
                if d.get('status')!='ok' or not self.jobs.empty():continue
                stamp_path=self.state/'research-auto.json'
                previous=json.loads(stamp_path.read_text('utf-8')) if stamp_path.exists() else {}
                stamp=previous.get('started_at')
                if not stamp or (datetime.now(timezone.utc)-datetime.fromisoformat(stamp)).total_seconds()>=86400:
                    self.trigger(mode='all',maximum=10);write_json(stamp_path,{'started_at':now()})
        threading.Thread(target=loop,daemon=True).start()
    def collect(self,name,condition,aliases=()):
        trials={};errors=[];receipts=[];totals={}
        for search_kind in ('phase3_results','any_results','recent'):
            posted=search_kind!='recent'
            params={'query.intr':name,'pageSize':3,'countTotal':'true','format':'json','sort':'LastUpdatePostDate:desc'}
            if condition:params['query.cond']=condition
            if posted:params['filter.advanced']='AREA[HasResults]true'
            if search_kind=='phase3_results':params['query.term']='AREA[Phase]PHASE3'
            try:
                data,ev=self.transport.get('https://clinicaltrials.gov/api/v2/studies',params);receipts.append(ev)
                totals[{'phase3_results':'phase3_with_results','any_results':'with_results','recent':'all'}[search_kind]]=data.get('totalCount')
                for study_index,study in enumerate(data.get('studies',[])):
                    p=study.get('protocolSection',{});interventions=p.get('armsInterventionsModule',{}).get('interventions',[])
                    if not intervention_match(interventions,[name,*aliases]):continue
                    extracted=extract_trial(study,{**ev,'study_pointer':'/studies/'+str(study_index)})
                    if extracted['nct_id'] not in trials or extracted['has_results']:trials[extracted['nct_id']]=extracted
            except Exception as exc:errors.append(str(exc)[:300])
        ranked=sorted(trials.values(),key=lambda t:(not t['has_results'],not bool(t['efficacy_count']),'PHASE3' not in t['phases'],t['allocation']!='RANDOMIZED',
            sum(x.get('type') in {'DRUG','BIOLOGICAL','RADIATION'} for x in t['interventions']),-t['efficacy_count']))
        publications=[]
        try:
            if time.monotonic()<self.publication_source_retry_at:
                raise RuntimeError('Europe PMC временно пропущен после ошибки; используется PubMed')
            # Full abstracts are used only to locate a short contextual result excerpt;
            # no long copyrighted abstract is reproduced in the generated report.
            literal=name.replace('"',' ').replace('\\',' ')
            query=f'"{literal}"'+(' AND '+condition if condition else '')
            data,ev=self.transport.get('https://www.ebi.ac.uk/europepmc/webservices/rest/search',
                {'query':query,'format':'json','resultType':'core','pageSize':3,'sort':'RELEVANCE'})
            receipts.append(ev)
            for paper in data.get('resultList',{}).get('result',[]):
                abstract=re.sub('<[^>]+>',' ',paper.get('abstractText',''));words=abstract.split();excerpt=''
                for i,w in enumerate(words):
                    if re.search(r'HR|survival|PSA50|response',w,re.I) and any(re.search(r'\d',v) for v in words[max(0,i-4):i+14]):
                        excerpt=' '.join(words[max(0,i-3):max(0,i-3)+22]);break
                doi=paper.get('doi');pmid=paper.get('pmid')
                title=' '.join((paper.get('title') or '').split()[:25]);budget=max(0,25-len(title.split()))
                excerpt=' '.join(excerpt.split()[:budget])
                publications.append({'title':title,'year':paper.get('pubYear'),'doi':doi,'pmid':pmid,
                    'url':'https://doi.org/'+doi if doi else 'https://europepmc.org/article/'+paper.get('source','MED')+'/'+paper.get('id',''),
                    'excerpt':excerpt,'note':'Короткий фрагмент аннотации найден автоматически; направление сравнения, когорта и определение исхода требуют проверки полного текста.',
                    'evidence':ev})
        except Exception as exc:
            if time.monotonic()>=self.publication_source_retry_at:self.publication_source_retry_at=time.monotonic()+600
            errors.append('Публикации: '+str(exc)[:220])
        if not publications:
            try:
                literal=name.replace('"',' ').replace('\\',' ')
                term=f'"{literal}"[Title/Abstract]'+(' AND ('+condition+')' if condition else '')+' AND (Clinical Trial[Publication Type] OR Randomized Controlled Trial[Publication Type])'
                search,ev=self.transport.get('https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi',{'db':'pubmed','term':term,'retmode':'json','retmax':3,'sort':'relevance'})
                receipts.append(ev);ids=search.get('esearchresult',{}).get('idlist',[])
                if ids:
                    raw,ev=self.transport.get('https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi',{'db':'pubmed','id':','.join(ids),'retmode':'xml'},False)
                    receipts.append(ev)
                    if not isinstance(raw,(bytes,str)):raw=(self.state/ev['raw_file']).read_bytes()
                    root=ET.fromstring(raw)
                    for article in root.findall('.//PubmedArticle'):
                        title=' '.join(''.join(article.find('.//ArticleTitle').itertext()).split()[:25]) if article.find('.//ArticleTitle') is not None else 'Публикация PubMed'
                        pmid=article.findtext('.//MedlineCitation/PMID');doi=next((x.text for x in article.findall('.//ArticleId') if x.get('IdType')=='doi'),None)
                        abstract=' '.join(''.join(x.itertext()) for x in article.findall('.//AbstractText'));words=abstract.split();excerpt=''
                        for i,w in enumerate(words):
                            if re.search(r'HR|survival|PSA50|response',w,re.I) and any(re.search(r'\d',v) for v in words[max(0,i-4):i+12]):
                                excerpt=' '.join(words[max(0,i-3):max(0,i-3)+max(0,25-len(title.split()))]);break
                        publications.append({'title':title,'pmid':pmid,'doi':doi,'year':article.findtext('.//PubDate/Year'),
                            'url':'https://doi.org/'+doi if doi else 'https://pubmed.ncbi.nlm.nih.gov/'+str(pmid)+'/',
                            'excerpt':excerpt,'note':'Фрагмент аннотации PubMed; требуется проверка полного текста, когорты и направления сравнения.','evidence':ev})
            except Exception as exc:errors.append('Резерв PubMed: '+str(exc)[:220])
        return {'trials':ranked,'publications':publications,'errors':errors,'search_totals':totals,'receipts':receipts}
    def run(self,report):
        report.update(status='running',started_at=now(),progress='Отбираю кандидатов',rows=[]);self.persist(report)
        try:
            if report['mode']=='all':
                from .all_radar import run_all
                original=self.transport
                try:
                    if report.get('refresh'):
                        from .core import Transport
                        from .universe import Discovery
                        report['progress']='Обновляю реестровую выборку по сети';self.persist(report)
                        Discovery(self.radar).refresh(pages=3,force=True)
                        discovery=json.loads((self.state/'discovery-status.json').read_text('utf-8'))
                        report['discovery_refresh']=discovery
                        from .procurement import Monitor
                        report['progress']='Перепроверяю отслеживаемые закупочные контракты';self.persist(report)
                        report['procurement_refresh']=Monitor(self.state).refresh()
                        self.transport=Transport(self.state,timeout=25,retries=1,ttl=0)
                    run_all(self,report)
                finally:self.transport=original
                return
            universe=registry_universe(self.radar);configs=self.radar.candidate_configs()
            if report['mode']=='custom':
                name=report['molecule'];config=next((c for c in configs if key(name) in {key(a) for a in c['aliases']}),None)
                selected=[{'name':config['name'] if config else name,'id':None,'candidate_ids':[config['id']] if config else [],
                           'selection_score':None,'selection_reasons':['Пользовательский запрос'],'selection_note':'Не является результатом ранжирования радара'}]
            else:
                selected=shortlist(universe,report['maximum'])
            if not selected:raise ValueError('Нет кандидатов для отбора: сначала обновите реестровую выборку')
            curated=json.loads((ROOT/'data'/'clinical-results.json').read_text('utf-8'))['studies']
            for i,item in enumerate(selected):
                if self.stop.is_set():raise RuntimeError('Работа прервана при остановке сервера')
                report['progress']=f'Кандидат {i+1}/{len(selected)}: {item["name"]} · собираю результаты и безопасность';self.persist(report)
                cid=item['candidate_ids'][0] if item['candidate_ids'] else None
                if report['mode']=='radar' and not cid:
                    try:cid=add_dossier(self.radar,item['id'])['candidate_id']
                    except ValueError:pass
                config=next((c for c in self.radar.candidate_configs() if c['id']==cid),None)
                collected=self.collect(item['name'],report['condition'],config['aliases'] if config else ())
                studies=[s for s in curated if s['candidate_id']==cid]
                clinical=any(t['efficacy_count'] for t in collected['trials']) or bool(studies)
                safety=any(any(g.get('seriousNumAtRisk') is not None and g.get('seriousNumAffected') is not None for g in t['safety']) for t in collected['trials']) or bool(studies)
                randomized=any(t['allocation']=='RANDOMIZED' and t['efficacy_count'] for t in collected['trials']) or any('III' in str(s.get('phase','')) for s in studies)
                evidence_score=(35 if clinical else 0)+(20 if safety else 0)+(20 if randomized else 0)+(10 if collected['publications'] else 0)
                signal=primary_hr_signal(collected['trials'])
                controlled={key(item['name']),*(key(a) for a in (config['aliases'] if config else []))}
                protocol=' '.join(str(x) for t in collected['trials'] for x in t['interventions'] if intervention_match([x],controlled))
                oral=bool(re.search(r'\boral\b|\btablet\b|\bcapsule\b|\bPO\b',protocol,re.I))
                radiopharma=bool(re.search(r'177|225|223|lutetium|actinium|radium',item['name'],re.I)) or cid=='pluvicto'
                modality='Радиофармпроект: отдельные требования к изотопам и центрам' if radiopharma else 'В протоколе есть пероральная форма; проверить принадлежность именно кандидату' if oral else 'Форма и производственная технология требуют проверки'
                action='Приоритет клинической и лицензионной проверки' if clinical and safety and randomized else 'Изучить ранний клинический сигнал' if clinical else 'Проверить публикации / дождаться результатов'
                if signal['status']=='not_demonstrated':action='Понизить приоритет: проверить отсутствие преимущества по первичному исходу'
                portfolio=portfolio_report(self.state);economy=next((x for x in portfolio['rows'] if x['id']==cid),None)
                if economy is None:
                    p=defaults('rezvilutamide');p['units_per_course']=1
                    economy={'unit':'условная коммерческая единица','course':'Не медицинская схема: длительность и доза не установлены моделью',
                      'basis':'Общие сценарные допущения; цены и затраты молекулы не подтверждены.','model_status':'template',
                      'result':compute('rezvilutamide',p),'scenarios':[],
                      'thresholds':[{'courses':q,'price_unit_floor':compute('rezvilutamide',{**p,'annual_courses':q})['price_unit_floor']} for q in [100,300,1000]]}
                row={'name':item['name'],'candidate_id':cid,'selection_score':item.get('selection_score'),
                     'selection_reasons':item['selection_reasons'],'selection_note':item['selection_note'],
                     'evidence_score':evidence_score,'evidence_score_note':'Полнота и дизайн доказательств, не вероятность эффективности.',
                     'action':action,'industrial_fit':modality,'clinical_available':clinical,'safety_available':safety,
                     'fit_score':10 if oral else 5 if radiopharma else 0,
                     'effect_signal':signal,
                     'curated_studies':studies,'economy':economy,**collected,
                     'risks':['Не подтверждены территориальные права и патентная свобода','Регистрация РФ и доступ к закупкам требуют проверки',
                              'Когорта и режим могут отличаться от конкурентов','Цена, затраты, объём продаж и сроки запуска — допущения'],
                     'limitation':LIMITATION}
                report['rows'].append(row);self.persist(report)
            report['rows'].sort(key=lambda r:(r['effect_signal']['status']=='not_demonstrated',-r['evidence_score'],-r['fit_score'],-(r['selection_score'] or 0),r['name'].casefold()))
            for rank,row in enumerate(report['rows'],1):row['rank']=rank
            report.update(status='completed',finished_at=now(),progress='Отчёт готов',universe_counts=universe['counts'],
                methodology='Отбор: II/III фаза, экспериментальная группа, текущий статус, число источников. Референсная/фоновая терапия и комбинации исключаются из поиска новых кандидатов. Очередность уточняется по наличию результатов, безопасности и рандомизации. Экспертные гейты не меняются.',
                scope_note='Отбор ограничен сохранённой реестровой выборкой. По каждой молекуле: до 3 исследований III фазы с результатами, до 3 других записей с результатами и до 3 последних записей; до 3 публикаций Europe PMC или PubMed. Поиск по названию не гарантирует охват всех синонимов. В выписке сохраняются до 20 исходов, 50 значений на исход и 20 групп безопасности; полный ответ хранится с SHA-256.',
                conclusion='Первой проверить '+report['rows'][0]['name']+': '+report['rows'][0]['action']+'. Это приоритет проверки доказательств и осуществимости для Изварино, не вывод о клиническом превосходстве или одобрение инвестиций.')
            report['procurement']=procurement_prices(self.state)
            strategy=json.loads((ROOT/'data'/'strategy-analysis.json').read_text('utf-8'))
            report['company_sources']=[s for s in strategy['sources'].values() if 'izvarino' in s.get('url','').lower()]
            from .research_pdf import make_pdf
            pdf=make_pdf(report,self.state/'research'/(report['job_id']+'.pdf'))
            report['pdf_url']='/api/research/pdf?job_id='+report['job_id'];report['pdf_bytes']=pdf.stat().st_size
            self.persist(report)
            index_path=self.state/'research-results-index.json'
            index=json.loads(index_path.read_text('utf-8')) if index_path.exists() else {}
            for row in report['rows']:
                if row['candidate_id']:
                    index[row['candidate_id']]={'job_id':report['job_id'],'finished_at':report['finished_at'],'action':row['action'],
                        'effect_signal':row['effect_signal'],'trials':[t for t in row['trials'] if t['has_results']][:1],
                        'pdf_url':report['pdf_url'],'html_url':'/api/research/html?job_id='+report['job_id']}
            write_json(index_path,index)
            with self.radar.db() as db:self.radar.audit(db,'automatic_research_completed',{'job_id':report['job_id'],'mode':report['mode'],'names':[r['name'] for r in report['rows']]})
        except Exception as exc:
            report.update(status='error',finished_at=now(),error=str(exc)[:600],progress='Сбор или выпуск PDF не завершён; собранные данные сохранены')
            self.persist(report)


def report_html(report):
    esc=lambda v:escape('' if v is None else str(v),quote=True)
    out='<h1>Автоматический разбор молекул для Изварино Фарма</h1><p>'+esc(report.get('conclusion'))+'</p><p>'+esc(report.get('scope_note'))+'</p>'
    for row in report.get('rows',[]):
        out+='<section><h2>'+esc(row.get('rank'))+'. '+esc(row['name'])+'</h2><p>'+esc(row['action'])+'</p><p>'+esc(row['industrial_fit'])+'</p><p>'+esc(row['limitation'])+'</p>'
        for trial in row['trials'][:3]:
            out+='<h3><a href="'+esc(trial['url'])+'">'+esc(trial['nct_id'])+'</a> · '+esc(trial['title'])+'</h3><p>'+esc('; '.join(trial['conditions']))+'</p>'
            for outcome in trial['outcomes'][:4]:
                out+='<p><b>'+esc(outcome['title'])+'</b> · '+esc(outcome['parameter'])+' · '+esc(outcome['units'])+' · '+esc(outcome['timeframe'])+'</p><ul>'
                for v in outcome['values'][:12]:out+='<li>'+esc(v['group'])+': '+esc(v['value'])+'; ДИ '+esc(v['lower'])+' — '+esc(v['upper'])+'</li>'
                out+='</ul>'
            out+='<p>Безопасность: '+esc(trial['safety_note'])+'</p><ul>'
            for g in trial['safety']:out+='<li>'+esc(g['title'])+': серьёзные НЯ '+esc(g['seriousNumAffected'])+'/'+esc(g['seriousNumAtRisk'])+'; все смерти '+esc(g['deathsNumAffected'])+'/'+esc(g['deathsNumAtRisk'])+'</li>'
            out+='</ul>'
        out+='<p>Экономика: '+esc(row['economy']['basis'])+'</p><ul>'+''.join('<li>'+str(t['courses'])+' курсов/год: порог цены единицы '+f'{t["price_unit_floor"]:,.0f}'+' ₽</li>' for t in row['economy']['thresholds'] if t['price_unit_floor'] is not None)+'</ul>'
        for paper in row['publications']:out+='<p><a href="'+esc(paper['url'])+'">'+esc(paper['title'])+'</a> · '+esc(paper['year'])+'</p>'
        out+='</section>'
    return '<!doctype html><html lang="ru"><meta charset="utf-8"><title>Автоматический отчёт</title><style>body{font:16px/1.6 Arial;color:#20364a;max-width:1100px;margin:35px auto}section{border-top:1px solid #ccc;padding:25px 0}a{color:#17686a}</style><body>'+out+'</body></html>'
