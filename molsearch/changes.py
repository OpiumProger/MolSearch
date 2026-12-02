"""Evidence-aware comparison of completed whole-universe screenings."""
import hashlib
import json
from .core import write_json


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def trial_payload(t):
    value={k:t.get(k) for k in ('status','phases','enrollment','has_results','outcomes','safety','safety_timeframe','results_posted_at')}
    value['outcomes']=[{k:v for k,v in o.items() if k!='pointer'} for o in (value.get('outcomes') or [])]
    return value


def compare_reports(before,after,old_coverage=None,new_coverage=None):
    identity=lambda r:r.get('canonical_id') or r.get('candidate_id') or r['name'].casefold()
    old={identity(r):r for r in before.get('rows',[])};new={identity(r):r for r in after.get('rows',[])}
    added=[r['name'] for k,r in new.items() if k not in old]
    removed=[r['name'] for k,r in old.items() if k not in new]
    priorities=[];clinical=[];source_updates=[]
    for k,r in new.items():
        if k not in old:continue
        prev=old[k]
        if any(prev.get(f)!=r.get(f) for f in ('rank','decision','total_score')):
            priorities.append({'name':r['name'],'before_rank':prev.get('rank'),'after_rank':r.get('rank'),
                'before_decision':prev.get('decision'),'after_decision':r.get('decision'),
                'before_score':prev.get('total_score'),'after_score':r.get('total_score')})
        ot={t['nct_id']:t for t in prev.get('trials',[])};nt={t['nct_id']:t for t in r.get('trials',[])}
        changed=[n for n in ot.keys()&nt.keys() if fingerprint(trial_payload(ot[n]))!=fingerprint(trial_payload(nt[n]))]
        for n in ot.keys()&nt.keys():
            if ot[n].get('updated_at')!=nt[n].get('updated_at'):source_updates.append({'name':r['name'],'trial_id':n,'before':ot[n].get('updated_at'),'after':nt[n].get('updated_at')})
        fields=[f for f in ('efficacy_summary','safety_summary','economic_risk') if prev.get(f)!=r.get(f)]
        op={str(p.get('pmid')) for p in prev.get('publications',[])};np={str(p.get('pmid')) for p in r.get('publications',[])}
        if changed or fields or nt.keys()!=ot.keys() or np!=op:
            clinical.append({'name':r['name'],'changed_trial_payloads':changed,'added_trials':sorted(nt.keys()-ot.keys()),
                'removed_trials':sorted(ot.keys()-nt.keys()),'changed_summary_fields':fields,'added_pmids':sorted(np-op),'removed_pmids':sorted(op-np)})
    oc=old_coverage or {};nc=new_coverage or {}
    oldrows={r['input_id']:r for r in oc.get('rows',[])};newrows={r['input_id']:r for r in nc.get('rows',[])}
    screening=[]
    for k,r in newrows.items():
        if k not in oldrows:continue
        fields=[f for f in ('decision','clinical_available','safety_available','effect_signal','total_score') if oldrows[k].get(f)!=r.get(f)]
        fields.extend(f for f in ('trial_ids','publication_pmids') if set(oldrows[k].get(f,[]))!=set(r.get(f,[])))
        if fields:screening.append({'name':r['input_name'],'changed_fields':fields,
            'before':{f:oldrows[k].get(f) for f in fields},'after':{f:r.get(f) for f in fields}})
    affected=bool(added or removed or any(p['before_rank']!=p['after_rank'] or p['before_decision']!=p['after_decision'] for p in priorities))
    summary=('Приоритеты топ-10 изменились: '+str(len(priorities))+' изменённых позиций, '+str(len(added))+' новых, '+str(len(removed))+' выбывших.') if affected else 'Состав, порядок и решения топ-10 не изменились.'
    summary+=' Изменения клинических данных/подборки источников среди общих кандидатов топ-10: '+str(len(clinical))+'.'
    if screening:summary+=' Изменённых строк полного скрининга: '+str(len(screening))+' ('+', '.join(r['name'] for r in screening[:3])+').' 
    old_prices={r['inn']:r.get('cost_30_days') for r in before.get('procurement',{}).get('records',[])}
    new_prices={r['inn']:r.get('cost_30_days') for r in after.get('procurement',{}).get('records',[])}
    price_changes=[{'inn':k,'before':old_prices.get(k),'after':v} for k,v in new_prices.items() if old_prices.get(k)!=v]
    return {'baseline_job_id':before.get('job_id'),'baseline_finished_at':before.get('finished_at'),'current_job_id':after.get('job_id'),
        'priorities_changed':affected,'summary':summary,'added_top10':added,'removed_top10':removed,'priority_changes':priorities,
        'clinical_changes':clinical,'registry_date_updates':source_updates,'screening_changes':screening,
        'procurement_price_changes':price_changes,
        'added_input_names':[r['input_name'] for k,r in newrows.items() if k not in oldrows],
        'removed_input_names':[r['input_name'] for k,r in oldrows.items() if k not in newrows],
        'coverage_before':before.get('coverage',{}),'coverage_after':after.get('coverage',{}),
        'limitations':'Изменение выдачи PubMed или состава сохранённой выборки не доказывает появление нового результата. Отсутствие изменений в доступных источниках не подтверждает отсутствие новых данных во всём мире. Проверенный вручную контекст не считается заново верифицированным при сетевом обновлении.'}


def compare_previous(state,report):
    baseline=report.get('baseline_job_id')
    if not baseline:return {'summary':'Предыдущий завершённый анализ не выбран.','priorities_changed':None}
    before=json.loads((state/'research'/(baseline+'.json')).read_text('utf-8'))
    def coverage(jid):
        p=state/'research'/(jid+'-coverage.json')
        return json.loads(p.read_text('utf-8')) if p.exists() else {}
    result=compare_reports(before,report,coverage(baseline),coverage(report['job_id']))
    write_json(state/'research'/(report['job_id']+'-changes.json'),result)
    report['changes_url']='/api/research/changes?job_id='+report['job_id']
    return result
