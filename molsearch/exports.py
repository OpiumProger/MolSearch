"""Explicit export allowlist: reports and datasets, never the server state tree."""
import csv,hashlib,io,json,re,zipfile
from pathlib import Path

def json_bytes(value):return json.dumps(value,ensure_ascii=False,indent=2).encode('utf-8')
def csv_bytes(rows,fields):
 out=io.StringIO();writer=csv.DictWriter(out,fieldnames=fields,delimiter=';');writer.writeheader()
 for row in rows:
  values={key:row.get(key,'') for key in fields}
  writer.writerow({k:("'"+str(v) if str(v).lstrip().startswith(('=','+','-','@')) else v) for k,v in values.items()})
 return ('\ufeff'+out.getvalue()).encode('utf-8')

def build_exports(state):
 state=Path(state);files={};items=[]
 def add(key,title,name,data,description,date=None,count=None,group='Текущий продуктовый отчёт',reason=None):
  ext=name.rsplit('.',1)[-1].lower();mime={'pdf':'application/pdf','json':'application/json; charset=utf-8','csv':'text/csv; charset=utf-8','txt':'text/plain; charset=utf-8'}[ext]
  item={'id':key,'title':title,'filename':name,'format':ext.upper(),'description':description,'date':date,'count':count,'group':group,'available':data is not None,'reason':reason,'size_bytes':len(data) if data is not None else None,'url':'/api/exports/file?id='+key if data is not None else None}
  items.append(item)
  if data is not None:files[key]=(name,mime,data)
 path=state/'corporate/latest.json';r=json.loads(path.read_text('utf-8')) if path.exists() else {};refresh_status=r.get('status','not_started')
 if r.get('status')!='completed':
  for previous in sorted((state/'corporate').glob('*.json'),key=lambda p:p.stat().st_mtime,reverse=True):
   if not re.fullmatch('[a-f0-9]{32}',previous.stem):continue
   try:candidate=json.loads(previous.read_text('utf-8'))
   except (ValueError,OSError):continue
   if candidate.get('status')=='completed':r=candidate;break
 ready=r.get('status')=='completed';stamp=r.get('finished_at');job=r.get('job_id','')
 if ready:
  pdf=state/'corporate'/(job+'.pdf');rows=r['rows'];by_id={x['canonical_id']:x for x in rows}
  add('report-pdf','Общий PDF топ-10','01-product-top10.pdf',pdf.read_bytes() if pdf.exists() else None,'Приоритеты, клинические данные, экономика и производственные варианты.',stamp,10,reason='PDF ещё не создан' if not pdf.exists() else None)
  add('report-json','Полный анализ и источники','02-full-analysis.json',json_bytes(r),'Все молекулы, исследования, допущения, источники и решения.',stamp,len(rows))
  audit=[]
  for a in r['audit']:
   x=by_id.get(a['canonical_id'],{}) if a['included'] else {};p=x.get('product_project',{})
   audit.append({**a,'clinical_decision':x.get('decision',''),'product_decision':p.get('decision',''),'platform':p.get('platform',''),'readiness':p.get('readiness_score','')})
  add('audit-csv','Все строки пайплайнов и причины отбора','03-screening-audit.csv',csv_bytes(audit,['company','molecule','indication','stage','included','reason','clinical_decision','product_decision','platform','readiness','source_url','source_page','source_channel']),'Включённые и исключённые программы; CSV с разделителем «;» для Excel.',stamp,len(audit))
  molecules=[{'name':x['name'],'companies':'; '.join(x.get('companies',[])),'indications':'; '.join(x.get('indications',[])),'clinical_decision':x['decision'],'product_decision':x.get('product_project',{}).get('decision'),'efficacy':x['efficacy_summary'],'safety':x['safety_summary'],'economic_risk':x['economic_risk'],'platform':x.get('product_project',{}).get('platform'),'readiness':x.get('product_project',{}).get('readiness_score'),'next_step':x.get('product_project',{}).get('next_step')} for x in rows]
  add('molecules-csv','Сравнение всех молекул','04-molecules.csv',csv_bytes(molecules,list(molecules[0]) if molecules else ['name']),'Плоская таблица эффективности, безопасности, экономики и продуктовых шагов.',stamp,len(rows))
  stages=[{'molecule':x['name'],'platform':x.get('product_project',{}).get('platform'),**s} for x in rows for s in x.get('product_project',{}).get('manufacturing_pipeline',[])]
  add('production-csv','Производственные этапы всех молекул','05-manufacturing-stages.csv',csv_bytes(stages,['molecule','platform','stage','deliverable','status']),'План проверки производства и трансфера. Это не утверждённый технологический регламент.',stamp,len(stages))
  clinical={t['nct_id']:t for x in rows for t in x.get('trials',[])}
  add('clinical-json','Клинические исследования без дублей','06-clinical-studies.json',json_bytes(list(clinical.values())),'Исходы, знаменатели безопасности, когорты и ссылки на NCT.',stamp,len(clinical))
  economics=[{'molecule':x['name'],'economic_assessment':x.get('economic_assessment'),'product_economics':x.get('product_project',{}).get('economics'),'manufacturing_options':x.get('product_project',{}).get('manufacturing_options'),'profitability_verified':x.get('product_project',{}).get('profitability_verified')} for x in rows]
  add('economics-json','Экономические допущения и варианты выпуска','07-economics.json',json_bytes(economics),'Сценарии и недостающие данные; прибыльность не объявляется установленной.',stamp,len(rows))
  for source in r.get('source_status',[]):
   aid=source.get('artifact_id','')
   if not re.fullmatch('[a-f0-9]{32}',aid):continue
   p=state/'pipelines'/(aid+'.json')
   if not p.exists():continue
   a=json.loads(p.read_text('utf-8'));key=source['company'].lower();name=re.sub('[^a-z0-9-]','',key)
   add('pipeline-'+name,source['company']+' — полный пайплайн',f'pipelines/{name}.json',json_bytes(a),'Строки программ, цитаты и происхождение. Канал: '+str(a.get('source_channel')),a.get('created_at'),len(a.get('rows',[])),'Пайплайны компаний')
   fields=['company','molecule','stage','indication','mechanism','development_status','source_url','source_page','evidence_quote']
   add('pipeline-'+name+'-csv',source['company']+' — таблица программ',f'pipelines/{name}.csv',csv_bytes(a.get('rows',[]),fields),'Таблица всей сохранённой выгрузки компании.',a.get('created_at'),len(a.get('rows',[])),'Пайплайны компаний')
 else:add('report-pdf','Общий PDF топ-10','01-product-top10.pdf',None,'Сначала завершите сбор в разделе «Молекула → продукт».',reason=r.get('progress') or 'Анализ ещё не запускался')
 # Historical completed reports and model drafts are separate, labelled exports.
 for folder,group in [('corporate','Предыдущие общие отчёты'),('research','Предыдущие и пользовательские анализы'),('summaries','Черновики моделей')]:
  directory=state/folder
  candidates=[]
  for p in directory.glob('*.json'):
   if not re.fullmatch('[a-f0-9]{32}',p.stem):continue
   try:a=json.loads(p.read_text('utf-8'))
   except (ValueError,OSError):continue
   if folder in {'research','corporate'} and (a.get('status')!='completed' or p.stem==job):continue
   candidates.append((a.get('created_at',''),p,a))
  seen=set()
  for stamp2,p,a in sorted(candidates,key=lambda x:x[0],reverse=True)[:20]:
   if folder=='corporate':
    identity=(a.get('scope'),a.get('analysis_mode','clinical'))
    if identity in seen:continue
    seen.add(identity)
   key=folder+'-'+p.stem;title=(a.get('molecule') or a.get('model') or a.get('analysis_mode') or a.get('scope') or a.get('mode') or 'Анализ')+' · '+str(stamp2)[:10]
   add(key,title,f'{folder}/{p.stem}.json',json_bytes(a),'Сохранённый анализ.' if folder!='summaries' else 'Непроверенный черновик языковой модели; не заменяет исходные данные.',stamp2,group=group)
   if folder!='summaries' and p.with_suffix('.pdf').exists():add(key+'-pdf',title+' — PDF',f'{folder}/{p.stem}.pdf',p.with_suffix('.pdf').read_bytes(),'PDF сохранённого анализа.',stamp2,group=group)
   if folder=='summaries' and a.get('text'):add(key+'-txt',title+' — текст',f'{folder}/{p.stem}.txt',('НЕПРОВЕРЕННЫЙ ЧЕРНОВИК МОДЕЛИ\n\n'+a['text']).encode('utf-8'),'Текст черновика модели.',stamp2,group=group)
 return {'report_id':job,'data_date':stamp,'status':r.get('status','not_started'),'items':items,'note':'Файлы отражают сохранённый сбор. Скачивание не обновляет клинические данные. Общий ZIP содержит текущий отчёт и пять пайплайнов; исторические анализы и черновики скачиваются отдельно.'},files

def bundle(manifest,files):
 out=io.BytesIO()
 included=[x for x in manifest['items'] if x['available'] and x['group'] in {'Текущий продуктовый отчёт','Пайплайны компаний'}]
 with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as archive:
  for item in included:
   name,mime,data=files[item['id']];archive.writestr(name,data)
  archive.writestr('manifest.json',json_bytes({**manifest,'items':included}))
  archive.writestr('README.txt',('MolSearch — текущий продуктовый отчёт\nДата данных: '+str(manifest['data_date'])+'\n'+manifest['note']+'\nCSV: UTF-8 с BOM, разделитель ;.\nПроизводственные маршруты — план проверки. Экономика содержит допущения; готовность запуска и прибыльность не подтверждены.\nСлужебные базы, ключи API и серверные настройки в архив не включаются.').encode('utf-8'))
 return out.getvalue()
