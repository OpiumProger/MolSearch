"""Scope and conservative cross-indication investment screening helpers."""
import re
from .all_radar import evaluate,summarize_efficacy,summarize_safety,best_outcome
from .economics import calculate,RANGES

ONCOLOGY=re.compile(r'oncolog|cancer|carcinoma|neoplasm|tumou?r|lymphoma|leuk[ae]mia|myeloma|sarcoma|glioma|glioblastoma|mesothelioma|melanoma|myelodysplas|myelofibrosis|myeloprolifer|polycythemia.vera|essential.thrombocythemia|mastocytosis|histiocytosis|neuroblastoma|retinoblastoma|\b(?:NSCLC|SCLC|BC|CRC|RCC|HCC|AML|(?-i:ALL)|CLL|CML|MDS|DLBCL|GIST|GEPNET|GEP-NET|mCRPC|mHSPC|mPC|mAPMR|mAPMN/S)\b|онколог|рак|лимфом|лейкоз',re.I)
CONDITION='cancer OR neoplasm OR tumor OR lymphoma OR leukemia OR myeloma OR myelodysplastic syndrome OR myelofibrosis'

def in_oncology(program):
 if re.search(r'immune.thrombocytopenia|aplastic.anemia|chronic.liver.disease|lymphatic.malformation|\bPNH\b|paroxysmal.nocturnal|hemolytic.uremic|haemolytic.uraemic|\baHUS\b',str(program.get('indication','')),re.I):return False
 return bool(ONCOLOGY.search(str(program.get('source_area',''))+' '+str(program.get('indication',''))+' '+str(program.get('program_title',''))))

def supportive(programs):
 return any(re.search(r'cachexia|chemotherapy.induced.thrombocytopenia|nausea.and.vomiting|emetogenic',str(p.get('indication','')),re.I) for p in programs)

def oncology_trial(trial):
 return bool(ONCOLOGY.search(' '.join(trial.get('conditions',[]))))

TUMORS={
 'Молочная железа':r'breast|\bBC\b', 'Лёгкое':r'lung|NSCLC|SCLC',
 'Колоректальный рак':r'colorect|\bCRC\b', 'Простата':r'prostat|mCRPC|mHSPC|mPC|mAPMR|mAPMN/S',
 'Почка':r'renal.cell|kidney|\bRCC\b', 'Мочевой пузырь':r'urothel|bladder',
 'Яичники':r'ovarian|ovary', 'Желудок':r'gastric|gastroesophag',
 'Печень':r'hepatocellular|\bHCC\b', 'Поджелудочная железа':r'pancrea',
 'Лимфомы':r'lymphoma|DLBCL', 'Лейкозы':r'leuk[ae]mia|\bAML\b|\bCLL\b|\bCML\b|(?-i:\bALL\b)',
 'Миелома':r'myeloma', 'Меланома':r'melanoma', 'Голова и шея':r'head.and.neck',
 'Гинекология: эндометрий/шейка':r'endometri|cervical', 'Головной мозг':r'glioma|glioblastoma',
 'Другие онкогематологические':r'myelofibrosis|myelodysplas|myeloprolifer',
 'Нейроэндокринные опухоли':r'neuroendocrine|GEPNET|GEP-NET'}

SEARCH_CONDITIONS={'Молочная железа':'breast cancer','Лёгкое':'lung cancer','Колоректальный рак':'colorectal cancer','Простата':'prostate cancer',
 'Почка':'renal cell carcinoma','Мочевой пузырь':'urothelial cancer OR bladder cancer','Яичники':'ovarian cancer','Желудок':'gastric cancer',
 'Печень':'hepatocellular carcinoma','Поджелудочная железа':'pancreatic cancer','Лимфомы':'lymphoma','Лейкозы':'leukemia',
 'Миелома':'myeloma','Меланома':'melanoma','Голова и шея':'head and neck cancer','Гинекология: эндометрий/шейка':'endometrial cancer OR cervical cancer',
 'Головной мозг':'glioma OR glioblastoma','Другие онкогематологические':'myelofibrosis OR myelodysplastic syndrome','Нейроэндокринные опухоли':'neuroendocrine tumor'}

def search_condition(programs):
 text=' '.join(str(p.get('indication','')) for p in programs)
 if re.search(r'solid.tumou?r|advanced.cancer',text,re.I):return CONDITION
 families=[name for name,pattern in TUMORS.items() if re.search(pattern,text,re.I)]
 return ' OR '.join('('+SEARCH_CONDITIONS[name]+')' for name in families) if families else CONDITION

def add_economics(rows):
 floors=[{'scenario':s['label'],'npv_min_month_price_gross':calculate({k:v for k,v in s.items() if k not in {'id','label'}})['project']['npv_min_month_price_gross']} for s in RANGES]
 for x in rows:
  text=' '.join(x['indications'])
  x['tumor_families']=[name for name,pattern in TUMORS.items() if re.search(pattern,text,re.I)] or ['Другие / смешанные опухоли']
 for x in rows:
  peers=[p for p in rows if p is not x and set(x['tumor_families'])&set(p['tumor_families'])-{'Другие / смешанные опухоли'}]
  peers.sort(key=lambda p:(not p['randomized_results'],-p['total_score'],p['name'].casefold()))
  x['competitor_screening']=[p['name'] for p in peers[:4]]
  oral=x['industrial_fit'].startswith('Пероральная')
  x['economic_assessment']={'basis':'Диапазоны допущений, не фактические затраты и не прогноз прибыли','model':'oral_180d' if oral else 'requires_separate_model',
   'volume_annual_180day_equivalents':1000 if oral else None,'price_floors_30_days':floors if oral else [],
   'competitor_note':'Совпадение широкой локализации — повод для проверки; это не прямое сравнение, не одинаковые линия/биомаркер и не исчерпывающий рынок.',
   'rights_status':'Не проверены','profitability':'Не установлена'}
  if peers:x['economic_risk']+=' В этих локализациях в найденном каталоге также есть: '+', '.join(x['competitor_screening'])+'. Проверить линию лечения, биомаркер и цену; прямую взаимозаменяемость не предполагаем.'
  if oral:x['economic_risk']+=' Сценарный порог NPV≥0: '+(' / '.join(f"{p['npv_min_month_price_gross']:,.0f}".replace(',',' ') for p in floors))+' ₽ за 30 дней (низкие/базовые/высокие затраты; 1 000 эквивалентов по 180 дней в год).'

def assess(g,trials,curated,papers,configs,reviewed):
 families={name for name,pattern in TUMORS.items() if any(re.search(pattern,str(p.get('indication','')),re.I) for p in g['programs'])}
 generic=any(re.search(r'solid.tumou?r|advanced.cancer|malignant.neoplasm',str(p.get('indication','')),re.I) for p in g['programs'])
 def relevant(t):
  actual={name for name,pattern in TUMORS.items() if re.search(pattern,' '.join(t['conditions']),re.I)}
  return oncology_trial(t) and (generic or not families or bool(families&actual))
 filtered={n:t for n,t in trials.items() if relevant(t)}
 # This repository's reviewed dossiers are specifically prostate cohorts.
 # A molecule listed for ovarian/breast cancer must not inherit their priority.
 if 'Простата' not in families:curated=[];reviewed=[]
 result=evaluate(g,filtered,curated,papers,configs,reviewed,scope='oncology')
 def primary_signal(t):
  if t['allocation']!='RANDOMIZED' or 'PHASE3' not in t['phases']:return False
  for outcome in t['outcomes']:
   if outcome['type']!='PRIMARY' or outcome['domain']!='efficacy' or not outcome['analyses']:continue
   analysis=outcome['analyses'][0]
   if analysis.get('nonInferiorityType')=='NON_INFERIORITY':continue
   if 'hazard' in str(analysis.get('paramType','')).lower():
    try:
     if float(analysis['ciUpperLimit'])<1:return True
    except (ValueError,TypeError,KeyError):pass
   value=str(analysis.get('pValue','')).strip()
   if value.startswith('>'):continue
   try:
    if float(value.lstrip('<='))<.05:return True
   except ValueError:pass
  return False
 anchors=[t for t in result['trials'] if primary_signal(t)]
 anchors.sort(key=lambda t:-(t.get('enrollment') or {}).get('count',0))
 if result['effect_signal']['status']=='unknown' and result['randomized_results']:
  for trial in result['trials']:
   if trial['allocation']!='RANDOMIZED' or 'PHASE3' not in trial['phases']:continue
   for outcome in trial['outcomes']:
    if outcome['type']!='PRIMARY' or outcome['domain']!='efficacy':continue
    for analysis in outcome['analyses']:
     value=str(analysis.get('pValue','')).strip()
     if value.startswith('>') or analysis.get('nonInferiorityType')=='NON_INFERIORITY':continue
     try:significant=float(value.lstrip('<='))<.05
     except ValueError:continue
     if significant:
      result['effect_signal']={'status':'direction_review','trial_id':trial['nct_id'],'note':'Есть p<0,05 в первичном анализе. Проверить направление, контроль, поправку на множественность и клиническую значимость; это не автоматически доказанное преимущество.'}
 # Phase III and posted numbers do not by themselves establish superiority.
 if not result['reviewed_context'] and result['randomized_results']:
  if not anchors:
   result['decision']='Сначала клиническая проверка'
   result['next_step']='Проверить первичный анализ по конкретному показанию: контроль, направление эффекта, доверительный интервал, зрелость OS и клиническую значимость; до этого лицензионный бюджет не обосновывать.'
  else:
   result['decision']='Проработка при условиях'
   result['next_step']='Проверить направление и клиническую значимость первичного анализа в выбранной когорте, затем права РФ, технологический трансфер и цену. Межисследовательского превосходства не установлено.'
 if not result['reviewed_context'] and result['clinical_available']:
  anchor=anchors[0] if anchors else next((t for t in result['trials'] if t['nct_id']==result['effect_signal'].get('trial_id')),None)
  if anchor:
   result['efficacy_summary']=summarize_efficacy([anchor],[],scope='oncology')
   primary=[o for o in anchor['outcomes'] if o['type']=='PRIMARY' and o['domain']=='efficacy' and best_outcome([{**anchor,'outcomes':[o]}])[1]]
   _,selected=best_outcome([anchor])
   others=[o for o in primary if o is not selected]
   if others:result['efficacy_summary']+=' Другой первичный исход: '+summarize_efficacy([{**anchor,'outcomes':[others[0]]}],[],scope='oncology').split('. '+anchor['nct_id'])[0]+'.'
   if primary and not any(re.search(r'overall.survival|\bOS\b',o['title'],re.I) for o in primary):result['efficacy_summary']+=' Первичный исход этого анализа не доказывает выигрыша общей выживаемости.'
   result['safety_summary']=summarize_safety([anchor],[],scope='oncology')
   result['trials']=[anchor]+[t for t in result['trials'] if t is not anchor]
 result['evidence_cohorts']=[{'nct_id':t['nct_id'],'conditions':t['conditions'],'phase':t['phases'],'has_results':t['has_results']} for t in result['trials']]
 result['indications']=sorted({p['indication'] for p in g['programs'] if p.get('indication')})
 return result
