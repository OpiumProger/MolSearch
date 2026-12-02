"""Whole-universe coverage, shared trial extraction and a concise business shortlist."""
import hashlib
import json
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from urllib.parse import urlsplit, parse_qs
from .core import ROOT, now, write_json
from .universe import registry_universe, key, add_dossier
from .research import BACKGROUND, EFFICACY, extract_trial, intervention_match, primary_hr_signal, LIMITATION
from .portfolio import portfolio_report, compute, defaults
from .economics import procurement_prices


def combination(name):
    return bool(re.search(r'\+|\s(?:and|with|plus|versus|vs\.?|followed by|in combination)\s|\s&\s|association of',name,re.I))


def clean_name(name):
    name=re.sub(r'^Arm\s+[A-Z]:\s*|^Phase\s+[IVX]+:\s*|^Oral\s+','',name,flags=re.I)
    name=re.sub(r'^(?:Single dose\s+)?[\d.]+\s*(?:mg|kBq|MBq|GBq)(?:/kg)?\s*(?:or equivalent fixed dose activity\s*)?','',name,flags=re.I)
    name=re.sub(r'\s+(?:Formulation\s+\d+|Dose\s+\d+.*|Dose Escalation|Dose Expansion|Doses\s+.*|DL\d+.*|RP2D.*|QD|Open Label|Neoadjuvant treatment|Adjuvant treatment)$','',name,flags=re.I)
    name=re.sub(r'\s+\d+(?:\.\d+)?\s*(?:mg|MG/ML)\b.*$','',name,flags=re.I)
    name=re.sub(r'\s*\((?:standard dosing|reduced dosing)\)','',name,flags=re.I)
    name=re.sub(r'\s+(?:capsules?|tablets?|injection|for injection)$','',name,flags=re.I)
    return ' '.join(name.strip(' ,.-').split())


def category(name):
    if combination(name) or '/' in name and not re.search(r'BAY\d+\s*/|mg/kg|kBq/kg',name,re.I):return 'combination'
    n=clean_name(name);base=re.sub(r'\s+(acetate|s-malate|hydrochloride|cypionate|undecanoate)$','',key(n))
    if key(n) in BACKGROUND or base in BACKGROUND or re.search(r'^(?:predni\w*|hydrocort\w*|fludrocort\w*|methylpred\w*|goserelin|leuprol\w*|luprol\w*|lupron|eligard|zoladex|histrelin|triptorelin|flutamide|nilutamide|testosterone|pegfilgrastim)\b',n,re.I):return 'reference'
    if re.search(r'PET|111.?In|In.?111|AAA517|DGPR1008|ZOPOCIANINE|before surgery|prior to surgery',name,re.I):return 'diagnostic_review'
    if re.search(r'cryoablation|anesthesia|cancer therapeutic procedure',name,re.I):return 'procedure'
    if re.search(r'^ADT$|ARPI|^ARDT$|^ARSI$|hormone.*analog|^LHRH|androgen.*therapy|hormone therapy|rescue medication|supportive care|standard medical|choice of|combination drug therapy|cytotoxic chemotherapy|androgen suppression|AR Blockade',name,re.I):return 'unspecified'
    return 'candidate'


def canonical_groups(universe,studies,configs):
    parent={key(r['name']):key(r['name']) for r in universe['rows']}
    def find(x):
        parent.setdefault(x,x)
        while parent[x]!=x:parent[x]=parent[parent[x]];x=parent[x]
        return x
    def union(a,b):
        a,b=find(a),find(b)
        if a!=b:parent[max(a,b)]=min(a,b)
    for row in universe['rows']:
        if category(row['name'])!='combination':union(key(row['name']),key(clean_name(row['name'])))
    for study,_ in studies.values():
        for x in study.get('protocolSection',{}).get('armsInterventionsModule',{}).get('interventions',[]):
            name=x.get('name','')
            if not name or combination(name):continue
            aliases=[name,*x.get('otherNames',[])]
            # Parenthetical brands/codes are explicit annotations, not guessed synonyms.
            match=re.fullmatch(r'([^()]+)\(([^()]+)\)',name)
            if match:
                aliases.append(match[1].strip())
                aliases.extend(a.strip() for a in match[2].split(',') if not re.search(r'\bmg\b|dose|dosing',a,re.I))
            aliases=[clean_name(a) for a in aliases if a and 2<len(a)<200 and not combination(a)
                and not (re.search(r'monoclonal antibody|anti.?pd.?1|anti.?pd.?l.?1|^ARPI$|^ADT$|^PARP inhibitor$',a,re.I)
                         and not re.search(r'\b[A-Z]{2,8}-?\d{2,}\b',a))]
            if aliases:
                for alias in aliases:union(key(name),key(alias))
    for config in configs:
        aliases=[a for a in config['aliases'] if a and not combination(a)]
        for a in aliases[1:]:union(key(aliases[0]),key(a))
    grouped={}
    for row in universe['rows']:
        root=find(key(row['name']));g=grouped.setdefault(root,{'input_rows':[],'aliases':set(),'candidate_ids':set(),'trials':set(),'phases':set(),'roles':set(),'types':set()})
        g['input_rows'].append(row);g['aliases'].update([row['name'],clean_name(row['name'])]);g['candidate_ids'].update(row['candidate_ids'])
        g['trials'].update(t['nct_id'] for t in row['trials']);g['phases'].update(row['phases']);g['roles'].update(row['roles']);g['types'].add(row['type'])
    for alias in list(parent):
        root=find(alias)
        if root in grouped:grouped[root]['aliases'].add(alias)
    for config in configs:
        roots={find(key(a)) for a in config['aliases'] if key(a) in parent}
        for root in roots:
            if root in grouped:grouped[root]['candidate_ids'].add(config['id']);grouped[root]['aliases'].update(config['aliases'])
    for root,g in grouped.items():
        config=next((c for c in configs if c['id'] in g['candidate_ids']),None)
        names=[clean_name(r['name']) for r in g['input_rows']]
        # Prefer a readable INN to a dose, manufacturer code or isotope synonym.
        names.sort(key=lambda n:(bool(re.search(r'\d',n)),len(n)))
        g['name']=config['name'] if config else names[0]
        g['id']=hashlib.sha256(root.encode()).hexdigest()[:16]
        categories={category(r['name']) for r in g['input_rows']}
        named_category=category(g['name'])
        g['category']=named_category if named_category!='candidate' else 'candidate' if 'candidate' in categories else sorted(categories)[0]
    return list(grouped.values())


def load_cached_studies(state,ids):
    found={};needed=set(ids)
    files=sorted((state/'cache').glob('*.json'),key=lambda p:p.stat().st_mtime,reverse=True)
    for path in files:
        try:
            ev=json.loads(path.read_text('utf-8'));url=ev.get('url','')
            if not url.startswith('https://clinicaltrials.gov/api/v2/studies'):continue
            fields=parse_qs(urlsplit(url).query).get('fields',[])
            if fields and not any('resultsSection' in field for field in fields):continue
            stamp=datetime.fromisoformat(ev['retrieved_at'])
            if (datetime.now(timezone.utc)-stamp).total_seconds()>86400:continue
            raw=(state/ev['raw_file']).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=ev['sha256']:continue
            data=json.loads(raw);items=data.get('studies',[data] if 'protocolSection' in data else [])
            for i,study in enumerate(items):
                nct=study.get('protocolSection',{}).get('identificationModule',{}).get('nctId')
                if nct in needed and nct not in found:found[nct]=(study,{**ev,'study_pointer':'/studies/'+str(i) if 'studies' in data else ''})
        except (OSError,ValueError,KeyError,TypeError):continue
    return found


def fetch_all_trials(service,ids,report):
    found={} if report.get('refresh') else load_cached_studies(service.state,ids)
    missing=sorted(set(ids)-set(found));errors=[]
    chunks=[missing[i:i+10] for i in range(0,len(missing),10)]
    def fetch(chunk):
        data,ev=service.transport.get('https://clinicaltrials.gov/api/v2/studies',{'filter.ids':','.join(chunk),'pageSize':100,'format':'json','countTotal':'true'})
        return [(s,{**ev,'study_pointer':'/studies/'+str(i)}) for i,s in enumerate(data.get('studies',[]))]
    report['progress']=f'Полные результаты исследований: {len(found)}/{len(ids)} · проверенный кэш';service.persist(report)
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs={pool.submit(fetch,c):c for c in chunks}
        for future in as_completed(jobs):
            chunk=jobs[future]
            try:
                for study,ev in future.result():
                    nct=study.get('protocolSection',{}).get('identificationModule',{}).get('nctId')
                    if nct in ids:found[nct]=(study,ev)
            except Exception as exc:errors.append({'nct_ids':chunk,'error':str(exc)[:250]})
            report['progress']=f'Полные результаты исследований: {len(found)}/{len(ids)}';service.persist(report)
    return found,errors


def publications_for_all(service,groups,trials,report,scope='prostate'):
    eligible=[g for g in groups if g['category']=='candidate' and 'EXPERIMENTAL' in g['roles']]
    searches={};errors=[]
    def search(g):
        names=sorted(g['aliases'],key=lambda a:(a.casefold()!=g['name'].casefold(),len(a),a.casefold(),a))
        names=[a for a in names if a.isascii() and 2<=len(a)<=120 and not combination(a)][:4]
        if not names:return g['id'],[],None
        terms=' OR '.join('"'+a.replace('"',' ').replace('\\',' ')+'"[Title/Abstract]' for a in names)
        condition='prostate cancer' if scope=='prostate' else g.get('publication_condition') or 'cancer OR neoplasm OR tumor OR tumour OR lymphoma OR leukemia OR myeloma'
        term='('+terms+') AND ('+condition+') AND (Clinical Trial[Publication Type] OR Randomized Controlled Trial[Publication Type])'
        try:
            data,ev=service.transport.get('https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi',{'db':'pubmed','term':term,'retmode':'json','retmax':3,'sort':'relevance'})
            return g['id'],data.get('esearchresult',{}).get('idlist',[]),ev
        except Exception as exc:return g['id'],[],{'error':str(exc)[:250]}
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs={pool.submit(search,g):g for g in eligible};done=0
        for future in as_completed(jobs):
            gid,ids,ev=future.result();searches[gid]=ids;done+=1
            if ev and ev.get('error'):errors.append({'group_id':gid,**ev})
            if done%10==0 or done==len(eligible):report['progress']=f'Публикации для всех экспериментальных молекул: {done}/{len(eligible)}';service.persist(report)
    # An anonymous PubMed quota can transiently reject a few requests. Retry the
    # failed searches once, sequentially, rather than treating failure as no data.
    by_id={g['id']:g for g in eligible}
    for error in list(errors):
        if error.get('group_id') not in by_id:continue
        time.sleep(.7)
        gid,ids,ev=search(by_id[error['group_id']])
        if ev is None or not ev.get('error'):
            searches[gid]=ids;errors.remove(error)
    pmids=sorted({p for ids in searches.values() for p in ids});papers={}
    for start in range(0,len(pmids),40):
        subset=pmids[start:start+40]
        report['progress']=f'Получаю аннотации публикаций: {start}/{len(pmids)}';service.persist(report)
        try:
            _,ev=service.transport.get('https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi',{'db':'pubmed','id':','.join(subset),'retmode':'xml'},False)
            root=ET.fromstring((service.state/ev['raw_file']).read_bytes())
            for article in root.findall('.//PubmedArticle'):
                pmid=article.findtext('.//MedlineCitation/PMID');title=article.find('.//ArticleTitle')
                full_title=''.join(title.itertext()) if title is not None else 'PubMed'
                doi=next((a.text for a in article.findall('.//ArticleId') if a.get('IdType')=='doi'),None)
                papers[pmid]={'pmid':pmid,'doi':doi,'title':' '.join(full_title.split()[:25]),'year':article.findtext('.//PubDate/Year'),
                    'url':'https://doi.org/'+doi if doi else 'https://pubmed.ncbi.nlm.nih.gov/'+str(pmid)+'/',
                    'excerpt':'','note':'Найденная клиническая публикация; результаты не подменяются названием статьи.',
                    'evidence':ev,'abstract':' '.join(''.join(x.itertext()) for x in article.findall('.//AbstractText')),
                    'nct_ids':sorted(set(re.findall(r'NCT\d{8}',ET.tostring(article,encoding='unicode'),re.I)))}
        except Exception as exc:errors.append({'pmids':subset,'error':str(exc)[:250]})
    return {g['id']:[papers[p] for p in searches.get(g['id'],[]) if p in papers] for g in groups},errors


def best_outcome(trials):
    for t in trials:
        candidates=[o for o in t['outcomes'] if o['domain']=='efficacy' and (any(re.search(r'\d',str(v.get('value',''))) for v in o['values']) or any(re.search(r'\d',str(a.get('paramValue',''))) for a in o['analyses']))]
        candidates.sort(key=lambda o:(o['type']!='PRIMARY',not bool(re.search(r'\bOS\b|overall survival',o['title'],re.I)),o['parameter']!='MEDIAN',not bool(o['analyses'])))
        if candidates:return t,candidates[0]
    return None,None


def summarize_efficacy(trials,curated,scope='prostate'):
    if curated:
        s=next((s for s in curated if s['phase']=='III'),curated[0])
        return s['headline']+'; '+s['population']+'. '+s['name']
    t,o=best_outcome([t for t in trials if scope=='oncology' or prostate_scope(t)=='prostate'])
    if not o:return 'Численные исходы не опубликованы в полученных таблицах; фазу исследования не считаем доказательством эффекта.'
    title=o['title'];endpoint='OS' if re.search(r'\bOS\b|overall survival',title,re.I) else 'rPFS/PFS' if re.search(r'PFS|progression.free',title,re.I) else 'PSA/ответ' if re.search(r'PSA|response',title,re.I) else title[:65]
    if scope=='oncology':
        if endpoint=='PSA/ответ':endpoint=title[:160]
        elif re.search(r'BRCA|HRR|PD.L1|CPS|PTEN|HER2|EGFR|mutation|negative|positive|subgroup|population',title,re.I):endpoint+=' ['+title[:200]+']'
    hr=next((a for a in o['analyses'] if 'hazard' in str(a.get('paramType','')).lower()),None)
    estimate=('HR '+str(hr.get('paramValue'))+'; '+str(hr.get('ciPctValue','95'))+'% ДИ '+str(hr.get('ciLowerLimit'))+'–'+str(hr.get('ciUpperLimit'))) if hr else '; '.join(str(v['group'])[:45]+': '+str(v['value'])+' '+str(o['units'] or '')+(' (N='+str(v['denominators'][0]['value'])+')' if v.get('denominators') else '') for v in o['values'][:2])
    if scope=='oncology' and not hr:
        pvalues=list(dict.fromkeys(str(a['pValue']) for a in o['analyses'] if a.get('pValue') is not None))
        if pvalues:estimate+='; p: '+', '.join(pvalues[:2])
    phase='/'.join(str(x).replace('PHASE','') for x in t['phases'])
    return phase+' фаза; '+endpoint+': '+estimate+'. '+t['nct_id']+'. '+('; '.join(t['conditions'])[:160]+'. ' if scope=='oncology' else '')+'Результат режима, не изолированный эффект молекулы.'


def summarize_safety(trials,curated,scope='prostate'):
    if curated:
        s=next((s for s in curated if s['phase']=='III'),curated[0]);return s['safety']['headline']+'. '+s['safety']['definition'] if 'definition' in s['safety'] else s['safety']['headline']
    first,_=best_outcome([t for t in trials if scope=='oncology' or prostate_scope(t)=='prostate'])
    t=first if first and any(g.get('seriousNumAtRisk') for g in first['safety']) else None
    if not t:return 'Сопоставимые численные данные безопасности не извлечены; риск остаётся открытым.'
    valid=[g for g in t['safety'] if g.get('seriousNumAtRisk') and g.get('seriousNumAffected') is not None]
    valid.sort(key=lambda g:-g['seriousNumAtRisk'])
    # Prefer an explicitly named control to two dose cohorts of the same treatment.
    control=next((g for g in valid if re.search('placebo|control|standard of care|best supportive',g['title'],re.I)),None)
    treatment=next((g for g in valid if g is not control and not re.search('placebo|control|standard of care|best supportive',g['title'],re.I)),None)
    selected=[g for g in [treatment,control] if g] or valid[:2]
    return 'Серьёзные НЯ: '+'; '.join(str(g['title'])[:45]+' '+str(g['seriousNumAffected'])+'/'+str(g['seriousNumAtRisk']) for g in selected)+'. '+t['nct_id']+'. Не НЯ ≥3 ст.; популяции могут отличаться от анализа эффективности.'


def result_role(trial,aliases):
    arms={a['label']:a.get('type') for a in trial['arms'] if a.get('label')}
    labels={label for x in trial['interventions'] if intervention_match([x],aliases) for label in x.get('armGroupLabels',[])}
    if not labels or not arms:return 'unknown',False
    experiment={a for a,t in arms.items() if t=='EXPERIMENTAL'}
    control={a for a,t in arms.items() if t in {'ACTIVE_COMPARATOR','PLACEBO_COMPARATOR','SHAM_COMPARATOR','NO_INTERVENTION'}}
    if control and (set(arms)<=labels or labels&control and labels&experiment):return 'background',False
    if not labels&experiment:return 'comparator',False
    partners={key(clean_name(x.get('name',''))) for x in trial['interventions']
        if x.get('type') in {'DRUG','BIOLOGICAL','RADIATION'} and set(x.get('armGroupLabels',[]))&labels&experiment
        and category(x.get('name',''))=='candidate' and not re.match(r'^placebo\b',x.get('name',''),re.I)
        and not (control and control<=set(x.get('armGroupLabels',[])))
        and not intervention_match([x],aliases)}
    return 'experimental',bool(partners)


def prostate_scope(trial):
    conditions=' '.join(trial['conditions'])
    if not re.search(r'prostat|простат|\b(?:mCRPC|nmCRPC|mHSPC|mCSPC|CRPC|PCa)\b',conditions,re.I):return 'other_indication'
    if re.search(r'solid.tumou?r|breast|renal|kidney|lung|ovarian|pancrea|colorect|melanoma|urothel',conditions,re.I):return 'mixed_cancer'
    return 'prostate'


def evaluate(g,extracted,curated,papers,configs,reviewed=None,scope='prostate'):
    context=next((r for r in (reviewed or []) if {key(a) for a in r['aliases']}&{key(a) for a in g['aliases']|{g['name']}}),{})
    matched=[extracted[nct] for nct in g['trials'] if nct in extracted and (scope=='oncology' or prostate_scope(extracted[nct])!='other_indication')]
    matched.sort(key=lambda t:(result_role(t,g['aliases'])[0]!='experimental',not bool(t['efficacy_count']),not t['has_results'],'PHASE3' not in t['phases'],t['allocation']!='RANDOMIZED',
        sum(x.get('type') in {'DRUG','BIOLOGICAL','RADIATION'} for x in t['interventions']),t['nct_id']))
    cid=next(iter(sorted(g['candidate_ids'])),None);studies=[s for s in curated if s['candidate_id']==cid]
    clinical=any(t['efficacy_count'] and (scope=='oncology' or prostate_scope(t)=='prostate') for t in matched) or bool(studies)
    safety=any(any(a.get('seriousNumAtRisk') for a in t['safety']) for t in matched) or bool(studies)
    if context.get('randomized_early') or context.get('published_early'):clinical=True;safety=True
    experimental=[t for t in matched if result_role(t,g['aliases'])[0]=='experimental' and (scope=='oncology' or prostate_scope(t)=='prostate')]
    if scope=='oncology':
        # Comparator/background results must not become evidence for the asset.
        matched=experimental
        clinical=any(t['efficacy_count'] for t in matched) or bool(studies) or bool(context.get('published_early') or context.get('randomized_early'))
        safety=any(any(a.get('seriousNumAtRisk') for a in t['safety']) for t in matched) or bool(studies) or bool(context.get('published_early') or context.get('randomized_early'))
    rct=any(t['efficacy_count'] and 'PHASE3' in t['phases'] and t['allocation']=='RANDOMIZED' for t in experimental) or any(s['phase']=='III' for s in studies)
    signals=[primary_hr_signal([t],phases=('PHASE2','PHASE3')) for t in experimental]
    usable=[s for s in signals if s['status']!='unknown']
    if any(s['status']=='direction_review' for s in usable) and any(s['status']=='not_demonstrated' for s in usable):
        signal={'status':'mixed','note':'Есть различающиеся первичные HR-анализы. Проверять результат по конкретной когорте и режиму; не переносить один успех или неудачу на всю молекулу.'}
    else:signal=next((s for s in usable if s['status']=='direction_review'),usable[0] if usable else {'status':'unknown','note':'Автоматический вывод о преимуществе не сделан.'})
    if signal['status']=='unknown':
        for t in experimental:
            if t['allocation']!='RANDOMIZED':continue
            for o in t['outcomes']:
                if o['type']!='PRIMARY' or o['parameter']!='MEDIAN' or not re.search(r'\bOS\b|survival|progression.free',o['title'],re.I):continue
                a=[v for v in o['values'] if intervention_match([{'name':str(v['group'])}],g['aliases'])]
                b=[v for v in o['values'] if not intervention_match([{'name':str(v['group'])}],g['aliases'])]
                if len(a)==len(b)==1:
                    try:unfavorable=float(a[0]['value'])<=float(b[0]['value'])
                    except (ValueError,TypeError):continue
                    if unfavorable:signal={'status':'unfavorable_point_estimate','trial_id':t['nct_id'],
                        'note':'По медианам первичного PFS/OS численного выигрыша нет; статистический анализ преимущества не извлечён. Это не доказательство неэффективности.'}
    dependency=any(result_role(t,g['aliases'])[1] for t in experimental[:1])
    oral=any(re.search(r'\boral(?:ly)?\b|\btablet\b|\bcapsule\b|\bPO\b',str(i.get('name',''))+' '+str(i.get('description','')),re.I)
        for t in matched for i in t['interventions'] if intervention_match([i],g['aliases']))
    oral=oral or context.get('route')=='oral'
    radio=cid=='pluvicto' or 'RADIATION' in g['types'] or bool(re.search(r'177|225|223|lutetium|actinium|radium',g['name'],re.I))
    biological='BIOLOGICAL' in g['types'] or bool(re.search(r'mab\b|tamig\b|deruxtecan|vaccine|besadenovec',g['name'],re.I))
    if radio or biological:oral=False
    fit='radio' if radio else 'biological' if biological else 'oral' if oral else 'unknown'
    phase2_random=any(t['efficacy_count'] and 'PHASE2' in t['phases'] and t['allocation']=='RANDOMIZED' for t in experimental)
    phase2=any(t['efficacy_count'] and 'PHASE2' in t['phases'] for t in experimental)
    effect_weight=35 if rct else 28 if phase2_random else 20 if phase2 else 10 if clinical else 0
    if context.get('randomized_early'):effect_weight=max(effect_weight,18)
    quality=effect_weight+(15 if safety else 0)+(20 if rct else 8 if phase2_random or context.get('randomized_early') else 0)+(10 if papers else 5 if context.get('sources') else 0)
    score=quality+(12 if oral else 3 if radio else -8 if biological else 0)
    if signal['status'] in {'not_demonstrated','unfavorable_point_estimate'}:score-=55
    if not clinical:score-=20
    if dependency:score-=12
    active=any(t['status'] in {'RECRUITING','ACTIVE_NOT_RECRUITING','NOT_YET_RECRUITING','ENROLLING_BY_INVITATION'} for t in matched)
    if active and 'PHASE3' in g['phases']:score+=5
    if matched and not active and not rct:score-=10
    category_value=g['category'];reasons=[]
    if category_value!='candidate':reasons.append({'reference':'Референс / сопутствующая или давно известная терапия','combination':'Комбинация, не отдельная молекула',
        'diagnostic_review':'Диагностическое / навигационное вмешательство требует отдельной оценки','procedure':'Процедура, не лекарственная молекула','unspecified':'Не указана отдельная молекула'}[category_value])
    if 'EXPERIMENTAL' not in g['roles']:reasons.append('В выборке нет экспериментальной группы')
    if not g['phases']&{'PHASE2','PHASE3'} and not studies:reasons.append('Не подтверждена II/III фаза в данной выборке')
    eligible=not reasons
    if signal['status'] in {'not_demonstrated','unfavorable_point_estimate'}:decision='Не брать сейчас';next_step='Проверить первичный анализ и причину отсутствия преимущества; не расходовать лицензионный бюджет до прояснения.'
    elif rct and clinical and safety and oral and not dependency:decision='В приоритетную проработку';next_step='Запросить права/условия лицензии, проверить патенты РФ, целевую когорту и цену для тендерного доступа.'
    elif rct and clinical and safety:decision='Проработка при условиях';next_step='Проверить клиническую значимость и партнёра по технологии; считать отдельный бюджет доступа и производства.'
    elif clinical:decision='Резерв с клиническим сигналом';next_step='Проверить полную публикацию, зрелость исходов, токсичность и подтверждение в сравнительном исследовании.'
    else:decision='Резерв: данных недостаточно';next_step='Дождаться/найти результаты; до этого допустимы только разведка прав и контакты с разработчиком.'
    economics={'oral':'Конкуренция и ценовое давление; патенты и лицензионные платежи неизвестны. Проверить долю доступных пациентов и тендерную цену.',
        'radio':'Дорогие изотопы, потери при распаде, центры введения и логистика; радиофармпроект требует отдельного партнёрского бюджета.',
        'biological':'Высокие затраты трансфера/контроля качества, холодовая цепь и клиническое сопровождение. Собственное производство требует отдельного обоснования.',
        'unknown':'Форма, себестоимость, права и достижимая цена не подтверждены; выручку и окупаемость по молекуле прогнозировать нельзя.'}[fit]
    if cid=='rezvilutamide':economics='Сильная конкуренция современных ARPI; контроль CHART — бикалутамид. Нужны доступная лицензия и ценовой выигрыш в РФ.'
    if dependency:economics+=' Эффект комбинации: вклад компонента и условия партнёрства нужно проверить отдельно.'
    decision=context.get('decision',decision);next_step=context.get('next_step',next_step);economics=context.get('economic_risk',economics)
    return {'name':g['name'],'canonical_id':g['id'],'candidate_id':cid,'aliases':sorted(g['aliases']),
        'category':category_value,'eligible':eligible,'screening_reasons':reasons,'trial_count':len(g['trials']),
        'trials':matched,'curated_studies':studies,'publications':[{k:v for k,v in p.items() if k!='abstract'} for p in papers],
        'evidence_score':quality,'fit_score':12 if oral else 3 if radio else -8 if biological else 0,'total_score':score,
        'effect_signal':signal,'clinical_available':bool(clinical),'safety_available':bool(safety),'randomized_results':bool(rct),'combination_dependency':dependency,
        'selection_score':score,'selection_reasons':['Скрининг всей выборки', 'Рандомизированные результаты III фазы' if rct else 'Зрелость доказательств ограничена'],
        'selection_note':'Баллы отражают доказательность и осуществимость продуктовой проверки, не клиническое превосходство.',
        'action':decision,'decision':decision,'next_step':next_step,'industrial_fit':{'oral':'Пероральная форма: первичная проверка возможности трансфера',
            'radio':'Радиофармпроект / партнёрская модель','biological':'Биопрепарат: сложный технологический трансфер','unknown':'Технология и форма требуют проверки'}[fit],
        'economic_risk':economics,'efficacy_summary':context.get('efficacy_summary') or summarize_efficacy(matched,studies,scope),
        'safety_summary':context.get('safety_summary') or summarize_safety(matched,studies,scope),
        'reviewed_sources':context.get('sources',[]),'reviewed_context':bool(context),
        'risks':['Права и патенты РФ не проверены','Регистрация и возмещение РФ требуют проверки','Цена, затраты и объём не подтверждены',economics],
        'limitation':LIMITATION,'errors':[],'evidence_score_note':'Полнота/дизайн доказательств, не вероятность эффективности.'}


def run_all(service,report):
    universe=registry_universe(service.radar);configs=service.radar.candidate_configs()
    curated=json.loads((ROOT/'data'/'clinical-results.json').read_text('utf-8'))['studies']
    context_file=ROOT/'data'/'reviewed-radar-context.json'
    reviewed=json.loads(context_file.read_text('utf-8'))['records'] if context_file.exists() else []
    ids={t['nct_id'] for row in universe['rows'] for t in row['trials'] if re.fullmatch(r'NCT\d{8}',t['nct_id'])}
    for s in curated:
        if re.fullmatch(r'NCT\d{8}',s.get('trial_id','')):ids.add(s['trial_id'])
    for context in reviewed:
        if re.fullmatch(r'NCT\d{8}',context.get('trial_id','')):ids.add(context['trial_id'])
    raw,trial_errors=fetch_all_trials(service,ids,report)
    extracted={nct:extract_trial(s,ev) for nct,(s,ev) in raw.items()}
    groups=canonical_groups(universe,raw,configs)
    # Preserve existing clinical dossiers as explicitly identified comparison context.
    present={cid for g in groups for cid in g['candidate_ids']}
    extra=[]
    for config in configs:
        if config['id'] in present or not any(s['candidate_id']==config['id'] for s in curated):continue
        refs={s['trial_id'] for s in curated if s['candidate_id']==config['id'] and re.fullmatch(r'NCT\d{8}',s.get('trial_id',''))}
        groups.append({'name':config['name'],'id':'dossier-'+config['id'],'input_rows':[],'aliases':set(config['aliases']),
             'candidate_ids':{config['id']},'trials':refs,'phases':{'PHASE3'},'roles':{'EXPERIMENTAL'},'types':{'DRUG'},'category':'candidate'})
        extra.append(config['name'])
    report['progress']=f'Весь список: {len(universe["rows"])} названий → {len(groups)} групп. Ищу публикации';service.persist(report)
    papers,paper_errors=publications_for_all(service,groups,extracted,report)
    # Use explicit NCT links in PubMed to bring pivotal/earlier studies into the
    # analysis even when they are outside the latest registry discovery pages.
    publication_ids={nct.upper() for ps in papers.values() for p in ps for nct in p.get('nct_ids',[])}
    if publication_ids-set(raw):
        report['progress']='Подтягиваю связанные с публикациями опорные исследования';service.persist(report)
        additional,additional_errors=fetch_all_trials(service,publication_ids-set(raw),report)
        raw.update(additional);trial_errors.extend(additional_errors);ids.update(publication_ids)
        extracted.update({nct:extract_trial(s,ev) for nct,(s,ev) in additional.items()})
    for g in groups:
        for paper in papers.get(g['id'],[]):
            for nct in paper.get('nct_ids',[]):
                nct=nct.upper()
                if nct in extracted and prostate_scope(extracted[nct])!='other_indication' and intervention_match(extracted[nct]['interventions'],g['aliases']):
                    g['trials'].add(nct);g['phases'].update(extracted[nct]['phases'])
        for context in reviewed:
            if {key(a) for a in context['aliases']}&{key(a) for a in g['aliases']}:
                nct=context.get('trial_id')
                if nct in extracted and prostate_scope(extracted[nct])!='other_indication':g['trials'].add(nct)
    evaluated=[evaluate(g,extracted,curated,papers.get(g['id'],[]),configs,reviewed) for g in groups]
    eligible=[r for r in evaluated if r['eligible'] and r['effect_signal']['status'] not in {'not_demonstrated','unfavorable_point_estimate'}]
    eligible.sort(key=lambda r:(-r['total_score'],-r['trial_count'],r['name'].casefold()))
    top=eligible[:10]
    if len(top)<10:
        rest=[r for r in evaluated if r['eligible'] and r not in top];rest.sort(key=lambda r:-r['total_score']);top.extend(rest[:10-len(top)])
    portfolio={r['id']:r for r in portfolio_report(service.state)['rows']}
    by_group={g['id']:g for g in groups}
    for i,row in enumerate(top,1):
        row['rank']=i;g=by_group[row['canonical_id']]
        if not row['candidate_id']:
            candidate_row=next((x for x in g['input_rows'] if not x['combination']),None)
            if candidate_row:
                try:row['candidate_id']=add_dossier(service.radar,candidate_row['id'])['candidate_id']
                except ValueError as exc:row['errors'].append(str(exc))
        economy=portfolio.get(row['candidate_id'])
        if not economy:
            p=defaults('rezvilutamide');p['units_per_course']=1
            economy={'unit':'условная коммерческая единица','course':'Не медицинская длительность курса',
                'basis':'Общие допущения: экономика молекулы не подтверждена','model_status':'template','result':compute('rezvilutamide',p),'scenarios':[],
                'thresholds':[{'courses':q,'price_unit_floor':compute('rezvilutamide',{**p,'annual_courses':q})['price_unit_floor']} for q in [100,300,1000]]}
        row['economy']=economy
    audit=[];by_input={x['id']:r for g,r in zip(groups,evaluated) for x in g['input_rows']}
    for original in universe['rows']:
        r=by_input[original['id']]
        audit.append({'input_id':original['id'],'input_name':original['name'],'canonical_id':r['canonical_id'],'canonical_name':r['name'],
            'category':r['category'],'eligible':r['eligible'],'screening_reasons':r['screening_reasons'],
            'clinical_available':r['clinical_available'],'safety_available':r['safety_available'],'evidence_score':r['evidence_score'],
            'total_score':r['total_score'],'effect_signal':r['effect_signal'],'decision':r['decision'],
            'trial_ids':[t['nct_id'] for t in r['trials']],'publication_pmids':[p['pmid'] for p in r['publications']],
            'top10_rank':next((t['rank'] for t in top if t['canonical_id']==r['canonical_id']),None)})
    coverage={'input_names':len(universe['rows']),'audited_names':len(audit),'canonical_groups':len(groups),
        'canonical_from_input':sum(bool(g['input_rows']) for g in groups),'extra_dossier_context':extra,
        'requested_trials':len(ids),'retrieved_trials':len(raw),'missing_trials':sorted(ids-set(raw)),
        'groups_with_numeric_results':sum(r['clinical_available'] for r in evaluated),'eligible_groups':sum(r['eligible'] for r in evaluated),
        'primary_hr_no_advantage_groups':sum(r['effect_signal']['status']=='not_demonstrated' for r in evaluated),
        'other_indication_trials_not_used':[n for n,t in extracted.items() if prostate_scope(t)=='other_indication'],
        'mixed_cancer_trials':[n for n,t in extracted.items() if prostate_scope(t)=='mixed_cancer'],
        'reviewed_context_sha256':hashlib.sha256(context_file.read_bytes()).hexdigest() if context_file.exists() else None,
        'trial_errors':trial_errors,'publication_errors':paper_errors,'rows':audit,
        'canonical_rows':[{k:v for k,v in r.items() if k not in {'trials','curated_studies','publications','economy'}} for r in evaluated],
        'note':'Проверены все исходные названия. Клинические данные ограничены связанными сохранёнными исследованиями и до 3 PubMed-публикаций на экспериментальную группу названий. Это не полный мировой поиск; все неудачные загрузки перечислены.'}
    write_json(service.state/'research'/(report['job_id']+'-coverage.json'),coverage)
    report.update(rows=top,coverage={k:v for k,v in coverage.items() if k not in {'rows','canonical_rows'}},
        status='completed',finished_at=now(),progress='Весь список проверен; короткий топ-10 готов',
        methodology='Весь входной список → проверка идентичности и роли → полные связанные исследования → результаты/безопасность → PubMed → продуктовая осуществимость. Никакого предварительного лимита в шесть кандидатов.',
        scope_note=coverage['note'],procurement=procurement_prices(service.state),
        conclusion='В приоритетную проработку: '+', '.join(r['name'] for r in top if r['decision']=='В приоритетную проработку')+'. Остальные позиции топ-10 — условная проработка или резерв, как указано в карточках.')
    if not any(r['decision']=='В приоритетную проработку' for r in top):report['conclusion']='Безусловный запуск не обоснован. Сначала проверить доказательства и условия сделок по первым позициям; условные кандидаты и резерв обозначены отдельно.'
    from .top10_pdf import make_top10_pdf
    from .changes import compare_previous
    report['changes']=compare_previous(service.state,report)
    pdf=make_top10_pdf(report,service.state/'research'/(report['job_id']+'.pdf'))
    report['pdf_url']='/api/research/pdf?job_id='+report['job_id'];report['pdf_bytes']=pdf.stat().st_size
    report['coverage_url']='/api/research/coverage?job_id='+report['job_id'];service.persist(report)
    index_path=service.state/'research-results-index.json';index=json.loads(index_path.read_text('utf-8')) if index_path.exists() else {}
    for row in top:
        if row['candidate_id']:index[row['candidate_id']]={'job_id':report['job_id'],'finished_at':report['finished_at'],'action':row['action'],
            'effect_signal':row['effect_signal'],'trials':[t for t in row['trials'] if t['has_results']][:1],'pdf_url':report['pdf_url'],'html_url':'/api/research/html?job_id='+report['job_id']}
    write_json(index_path,index)
    with service.radar.db() as db:service.radar.audit(db,'whole_universe_research_completed',{'job_id':report['job_id'],'audited_names':len(audit),'top10':[r['name'] for r in top]})
