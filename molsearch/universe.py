"""Registry intervention discovery, separate from reviewed clinical dossiers."""
import json
import re
import threading
import uuid
from datetime import datetime, timezone
from .core import now, write_json
from .radar import digest


def key(name):
    return ' '.join(name.casefold().split())


def registry_universe(radar):
    latest={}
    for record in radar.records():
        if record['kind']=='trial' and record['raw'].get('protocolSection'):
            latest[record['identifiers'][0]]=record
    configs=radar.candidate_configs();aliases={}
    for c in configs:
        for alias in c['aliases']:aliases.setdefault(key(alias),set()).add(c['id'])
    grouped={};excluded=0
    for record in latest.values():
        p=record['raw']['protocolSection'];f=record['fields']
        if not any(re.search(r'prostat|простат',str(c),re.I) for c in f.get('conditions') or []):continue
        module=p.get('armsInterventionsModule',{});design=p.get('designModule',{})
        purpose=design.get('designInfo',{}).get('primaryPurpose')
        if design.get('studyType')!='INTERVENTIONAL' or purpose in {'DIAGNOSTIC','SCREENING','PREVENTION'}:continue
        arms={a['label']:a.get('type','UNKNOWN') for a in module.get('armGroups',[]) if a.get('label')}
        for intervention in module.get('interventions',[]):
            name=intervention.get('name','').strip();kind=intervention.get('type')
            radiodrug=kind=='RADIATION' and re.search(r'177|225|223|lutetium|actinium|radium|psma',name,re.I)
            bad=re.search(r'placebo|imaging|positron|pet scan|gallium|ga[ -]?68|68[ -]?ga|fluorine|f[ -]?18|18[ -]?f|99m[ -]?tc|tc[ -]?99m|standard.of.care|androgen.deprivation.therapy|^ADT$|^ARPI$|^GnRH',name,re.I)
            compound=bool(re.search(r'\+|\s(?:with|and|plus|versus|vs\.?|in combination)\s',name,re.I))
            if not name or len(name)>200 or not (kind in {'DRUG','BIOLOGICAL'} or radiodrug) or bad:
                excluded+=1;continue
            k=key(name);row=grouped.setdefault(k,{'id':'intervention-'+digest(k)[:12],'name':name,'type':kind,
                    'roles':set(),'phases':set(),'statuses':set(),'trials':{},'candidate_ids':set(),'combination':compound})
            row['roles'].update(arms.get(label,'UNKNOWN') for label in intervention.get('armGroupLabels',[]))
            row['phases'].update(f.get('phases') or []);row['statuses'].add(f.get('status') or 'UNKNOWN')
            row['trials'][record['record_id']]={'record_id':record['record_id'],'nct_id':record['identifiers'][0].split(':',1)[1],
                'title':record['title'],'url':record['source_url'],'updated_at':f.get('registry_updated_at'),
                'conditions':f.get('conditions'),'status':f.get('status'),'sponsor':f.get('sponsor')}
            for alias in [name]+intervention.get('otherNames',[]):
                if len(aliases.get(key(alias),set()))==1:row['candidate_ids'].update(aliases[key(alias)])
    rows=[]
    for row in grouped.values():
        for field in ('roles','phases','statuses','candidate_ids'):row[field]=sorted(row[field])
        row['trials']=list(row['trials'].values());row['trial_count']=len(row['trials'])
        row['review_status']='in_dossier' if row['candidate_ids'] else 'combination_review' if row['combination'] else 'registry_only'
        rows.append(row)
    rows.sort(key=lambda r:('EXPERIMENTAL' not in r['roles'],-r['trial_count'],r['name'].casefold()))
    path=radar.engine.state/'discovery-status.json'
    status=json.loads(path.read_text('utf-8')) if path.exists() else {'status':'not_started'}
    return {'rows':rows,'status':status,'counts':{'intervention_names':len(rows),'dossiers':len(configs),
            'reviewed_clinical':sum(c['id'] in {'rezvilutamide','pluvicto','pasritamig'} for c in configs),
            'registry_trials':len(latest),'excluded_interventions':excluded},
            'note':'Это названия лекарственных вмешательств из полученной выборки, включая препараты контроля и сопутствующую терапию. Не все они новые молекулы. Совпадение названия объединяется; химические/торговые синонимы могут остаться отдельными строками. Фаза исследования и его результаты не означают доказанную эффективность каждой составляющей комбинации.'}


def add_dossier(radar,intervention_id):
    row=next((x for x in registry_universe(radar)['rows'] if x['id']==intervention_id),None)
    if not row:raise ValueError('Unknown registry intervention')
    if row['candidate_ids']:return {'candidate_id':row['candidate_ids'][0],'already_exists':True}
    if row['combination']:raise ValueError('Комбинацию нужно разделить и проверить; она не является одной молекулой')
    result=radar.create_candidate(row['name'],'',row['trials'][0]['record_id'],
        'Структурированное название вмешательства ClinicalTrials.gov: '+row['name']+'. Предварительное досье; новизна, клинические результаты и коммерческие права не подтверждены.')
    with radar.db() as db:
        config=json.loads(db.execute('SELECT body FROM candidates WHERE id=?',(result['candidate_id'],)).fetchone()[0])
        config.update(identifiers=[],match_interventions_only=True,registry_provisional=True)
        config['cohort']['note']='Предварительное реестровое досье. Когорта и эффект отдельной молекулы требуют проверки.'
        config['recommendation']['reason']='Добавлено по структурированному названию реестра; инвестиционная оценка не выполнена.'
        db.execute('UPDATE candidates SET body=? WHERE id=?',(json.dumps(config,ensure_ascii=False),result['candidate_id']))
        radar.audit(db,'registry_dossier_created',{'candidate_id':result['candidate_id'],'intervention_id':intervention_id})
    return result


class Discovery:
    def __init__(self,radar):
        self.radar=radar;self.lock=threading.Lock();self.stop=threading.Event()
    def refresh(self,pages=3,force=False):
        if type(pages) is not int or not 1<=pages<=10:raise ValueError('pages must be 1..10')
        if not self.lock.acquire(False):return
        path=self.radar.engine.state/'discovery-status.json'
        status={'status':'running','started_at':now(),'source':'ClinicalTrials.gov','condition':'prostate cancer',
                'phase_filter':'II / III','page_size':100,'max_pages':pages,'loaded':0,'total':None}
        write_json(path,status)
        try:
            records=[];evidence=[];token=None;seen=set()
            for page in range(pages):
                if self.stop.is_set():break
                params={'query.cond':'prostate cancer','query.term':'AREA[StudyType]INTERVENTIONAL AND (AREA[Phase]PHASE2 OR AREA[Phase]PHASE3)',
                        'pageSize':100,'countTotal':'true','sort':'LastUpdatePostDate:desc','format':'json','fields':'protocolSection'}
                if token:params['pageToken']=token
                if force:
                    from .core import Transport
                    if page==0:fresh_transport=Transport(self.radar.engine.state,timeout=30,retries=1,ttl=0)
                    data,ev=fresh_transport.get('https://clinicaltrials.gov/api/v2/studies',params)
                else:data,ev=self.radar.engine.transport.get('https://clinicaltrials.gov/api/v2/studies',params)
                if not isinstance(data.get('studies'),list):raise ValueError('Изменился формат ответа реестра')
                evidence.append(ev)
                for study in data['studies']:
                    ident=study.get('protocolSection',{}).get('identificationModule',{})
                    if ident.get('nctId'):records.append({'id':ident['nctId'],'raw':study,'evidence':[ev]})
                status.update(loaded=len(records),pages_loaded=page+1,total=data.get('totalCount',status['total']))
                write_json(path,status)
                token=data.get('nextPageToken')
                if not token or token in seen:break
                seen.add(token)
            report={'run_id':'discovery-'+uuid.uuid4().hex,'mode':'search','query':'prostate cancer · интервенционные II/III · последние обновления',
                    'finished_at':now(),'results':[{'source_id':'ctgov-search','status':'ok','records':records,'evidence':evidence}]}
            self.radar.ingest(report)
            status.update(status='ok',finished_at=now(),has_more=bool(token),snapshot_id=report['run_id'])
            write_json(path,status)
        except Exception as exc:
            status.update(status='error',finished_at=now(),error=str(exc)[:400],message='Сохранённая выборка остаётся доступной')
            write_json(path,status)
        finally:self.lock.release()
    def trigger(self,pages=3):
        if type(pages) is not int or not 1<=pages<=10:raise ValueError('pages must be 1..10')
        threading.Thread(target=self.refresh,args=(pages,),daemon=True).start()
    def start(self):
        def loop():
            while not self.stop.is_set():
                path=self.radar.engine.state/'discovery-status.json'
                status=json.loads(path.read_text('utf-8')) if path.exists() else {}
                stamp=status.get('started_at')
                if not stamp or (datetime.now(timezone.utc)-datetime.fromisoformat(stamp)).total_seconds()>=86400:self.refresh()
                self.stop.wait(60)
        threading.Thread(target=loop,daemon=True).start()
