"""Explainable product screening; missing commercial/CMC evidence stays unknown."""
import re
from .core import now

SOURCES=[
 {'label':'Изварино: производственные площадки','url':'https://www.izvarino-pharma.ru/company/production-sites'},
 {'label':'Изварино: исследовательские проекты','url':'https://www.izvarino-pharma.ru/public/projects'},
 {'label':'ICH Q8: разработка лекарственного продукта','url':'https://www.ema.europa.eu/en/scientific-guidelines/ich-q8-r2-pharmaceutical-development'},
 {'label':'ICH Q11: разработка и производство субстанции','url':'https://www.fda.gov/regulatory-information/search-fda-guidance-documents/q11-development-and-manufacture-drug-substances'}]

def modality(row):
 name=row['name'];fit=row.get('industrial_fit','')
 if re.search(r'autoleucel|CAR.?T|cell therapy',name,re.I):return 'cell'
 if fit.startswith('Радиофарм') or re.search(r'177|225|223|lutetium|actinium|radium',name,re.I):return 'radio'
 if fit.startswith('Биопрепарат'):return 'biologic'
 if fit.startswith('Пероральная'):return 'oral'
 return 'unknown'

ROUTES={
 'oral':('Твёрдая форма / химическая субстанция','Сопоставить покупку квалифицированной АФС и готовую форму с трансфером собственного синтеза. Публичный профиль площадок допускает такую проверку; пригодность линии для этой молекулы не установлена.',
  'Получить CMC-пакет; проверить поставщика или маршрут АФС, выходы, примеси, полиморфизм и требования изоляции. Затем разработка состава и масштабирование готовой формы.',
  'Выход годной АФС, расход сырья и растворителей, отходы, стоимость очистки, загрузка изоляторов, растворение/стабильность, аналитический выпуск и упаковка.'),
 'biologic':('Биотехнологическая / стерильная платформа','Сопоставить трансфер на собственную линию с контрактной разработкой и производством. Доступные линии для этого продукта и партнёр не подтверждены.',
  'Запросить характеристику биологического продукта, upstream/downstream-процесс, очистку, аналитические методы, сопоставимость и стерильное наполнение; определить владельца технологии.',
  'Выход целевого продукта, длительность серии, очистка и расходные материалы, активность и неоднородность, потери при выпуске, холодовая цепь; для ADC — отдельные затраты конъюгации и контроля.'),
 'radio':('Радиофармацевтическая платформа','Сопоставить собственный радиофармацевтический контур с партнёрской цепочкой по изотопу, выпуску и введению. Заявленная PSMA-разработка компании не подтверждает готовность радиофармацевтического производства.',
  'Проверить права и источник изотопа/предшественника, трансфер радиофармацевтического процесса, выпуск серии, радиационную инфраструктуру и доставку к центрам.',
  'Изотоп и прекурсор, потери активности при распаде, выход годных серий, короткое окно поставки, аналитический выпуск, утилизация и загрузка центров.'),
 'cell':('Клеточная платформа','Компания публично описывает CAR-T как исследовательское направление. Коммерческая линия, производительность и выпуск конкретного продукта не подтверждены.',
  'Проверить права, клеточный/векторный процесс, идентичность пациента и партии, параметры активности и выпуска, воспроизводимость и сеть клинических центров.',
  'Стоимость индивидуального производства, вектор и расходные материалы, длительность цикла, неуспех серии, криологистика, выпуск и сопровождение пациента.'),
 'unknown':('Платформа не установлена','Сначала подтвердить лекарственную форму и технологическую платформу. Из наличия клинического протокола производимость не выводится.',
  'Запросить тип молекулы, форму поставки, CMC-досье, владельца технологии и варианты производства.',
  'До определения платформы нельзя выбрать единицу себестоимости, производительность, CAPEX и модель логистики.')}

def evaluate_project(row):
 kind=modality(row);label,route,process,drivers=ROUTES[kind]
 programs=row.get('programs',[])
 mechanisms=list(dict.fromkeys(str(p['mechanism']) for p in programs if p.get('mechanism') and str(p['mechanism']).strip().casefold() not in {'—','-','undisclosed','none','not disclosed'} and not re.search(r'undisclosed|not.disclosed|не.раскры',str(p['mechanism']),re.I)))
 biomarker_text=' '.join(str(p.get('indication',''))+' '+str(p.get('mechanism','')) for p in programs)
 biomarkers=sorted(set(re.findall(r'BRCA[12]?(?:/[12])?|HRR|PTEN|HER2|EGFR|PSMA|FLT3|BCR.?ABL|PD.L1',biomarker_text,re.I)))
 clinical=bool(row.get('clinical_available'));safety=bool(row.get('safety_available'));rct=bool(row.get('randomized_results'));yes=lambda value:'да' if value else 'нет'
 # Scores measure documented dossier readiness, not profit or clinical superiority.
 biological=(5 if mechanisms else 0)+(8 if clinical else 0)+(8 if rct else 0)+(4 if safety else 0)
 platform=10 if kind=='oral' else 5 if kind=='cell' else 0
 economy=5 if kind=='oral' and row.get('economic_assessment',{}).get('price_floors_30_days') else 0
 components=[{'axis':'Экономика','earned':economy,'maximum':40,'explanation':'5 баллов только за применимый сценарный расчёт; цена сделки, спрос, коммерческие предложения и фактическая себестоимость не подтверждены.'},
  {'axis':'Производство','earned':platform,'maximum':35,'explanation':'Публичный профиль площадок/исследований даёт основание проверить платформу; CMC, выходы, мощности, трансфер и выпуск этой молекулы не подтверждены.'},
  {'axis':'Биологическая и клиническая основа','earned':biological,'maximum':25,'explanation':f'Механизм в источнике: {yes(bool(mechanisms))}; численные результаты: {yes(clinical)}; рандомизированные данные III фазы: {yes(rct)}; безопасность: {yes(safety)}. Это полнота досье, а не величина пользы.'}]
 closed=['Права РФ и патентная свобода','Коммерческое предложение на АФС/продукт и трансфер','Фактический CMC-процесс, выходы и производительность','Цена реализации, доступная когорта и объём продаж','CAPEX, OPEX, сроки запуска и проверенный NPV']
 if row.get('category')!='candidate':queue=4;decision='Отдельная категория портфеля'
 elif not clinical or not rct or row.get('decision') in {'Сначала клиническая проверка','Ранняя клиническая разведка','Не брать сейчас'}:queue=3;decision='Сначала подтвердить биологическую ценность'
 elif kind=='unknown':queue=2;decision='Сначала определить технологию продукта'
 else:queue=0;decision='ТЭО: собственное производство / партнёрство'
 stages=[
  {'stage':'1. Ценность продукта','deliverable':'Целевая когорта, сравнение со стандартом, вклад компонента режима, клиническая значимость и безопасность. Механизм и маркер проверяются отдельно.','status':'Есть исходные данные; нужна экспертная проверка' if clinical else 'Данных для подтверждения пользы недостаточно'},
  {'stage':'2. Права и модель доступа','deliverable':'Территория, патенты, владелец CMC, лицензия/трансфер либо правомерная разработка; получить условия сделки.','status':'Не подтверждено'},
  {'stage':'3. Субстанция и технологическая цепочка','deliverable':process,'status':'Типовой маршрут проверки; CMC этой молекулы не получен'},
  {'stage':'4. Качество и масштабирование','deliverable':'Профиль качества продукта, критические показатели и процессы, аналитика, стабильность, опытные серии, выпуск и пригодность выбранной площадки.','status':'Не подтверждено'},
  {'stage':'5. Экономика и загрузка','deliverable':'Посчитать сырьё, процесс, QC, упаковку, потери, логистику, мощности, CAPEX/OPEX, цену, объём, роялти, задержку запуска и чувствительность NPV.','status':'Есть только условный пероральный сценарий' if economy else 'Нужна модель с подходящей единицей выпуска'},
  {'stage':'6. Решение о продукте','deliverable':'После проверки прав, CMC, регуляторного пути, биологической ценности и экономики выбрать запуск, партнёрство, возврат на проверку или отказ.','status':'Решение о запуске не обосновано'}]
 return {'version':'1.0','modality':kind,'platform':label,'route_hypothesis':route,'cost_drivers':drivers,
  'biology':{'mechanisms_from_source':mechanisms,'markers_from_source':biomarkers,'note':'Мишень и маркер из источника не доказывают селективность, преимущество, новизну или патентоспособность; прямые assay/ADME/CMC-данные в этом досье не собраны.'},
  'decision':decision,'queue':queue,'readiness_score':sum(c['earned'] for c in components),'readiness_maximum':100,'score_components':components,
  'score_meaning':'Полнота досье для продуктового решения; неизвестное не означает невыгодное. Это не оценка доходности и не вероятность успеха.',
  'launch_ready':False,'profitability_verified':False,'unknowns':closed,'manufacturing_pipeline':stages,
  'manufacturing_options':[
   {'option':'Собственное производство','status':'Гипотеза; нужен аудит площадки и технологический пакет','value':'Контроль технологии, поставок и загрузки; преимущества не посчитаны.','economics_needed':'CAPEX, трансфер, срок запуска, выход годных серий, мощности, персонал, QC, отходы, логистика и постоянные расходы.'},
   {'option':'Контрактное производство / CDMO / партнёрство','status':'Гипотеза; контрагент и предложение не получены','value':'Проверить возможность более раннего выпуска с меньшими стартовыми вложениями; это не установленное преимущество.','economics_needed':'Аванс, роялти, цена серии/единицы, минимальный заказ, контроль качества, поставки, валютный риск, зависимость от партнёра и права на технологию.'}],
  'economics':{'cost_formula':'Сырьё и субстанция + процесс + аналитический выпуск + упаковка + потери и отходы + логистика; затем постоянные расходы и вложения.',
   'capacity_formula':'Годные единицы в серии × число выпущенных серий; сравнить с оплачиваемым спросом конкретной когорты.',
   'comparison_rule':'Сопоставлять денежные потоки собственного и партнёрского вариантов на одной единице продукта, одинаковой когорте и горизонте. Права и условия лицензии проверять для обеих веток; неизвестные цены не заменять нулём.',
   'commercial_unit':'30 дней лечения в условном сценарии' if kind=='oral' else 'Нужно определить для формы поставки; не приравнивать к 30 дням таблеток',
   'assumed_oral_scenarios':row.get('economic_assessment',{}).get('price_floors_30_days',[]) if kind=='oral' else []},
  'next_step':'Закрыть первичный биологический/клинический барьер.' if queue==3 else 'Получить условия прав и CMC, коммерческие предложения и загрузочную модель выбранной производственной ветки.',
  'sources':SOURCES,'company_profile_status':'Публичные сведения; пригодность линии для конкретного продукта не проверена'}

def apply_product_strategy(report):
 old_top=report.get('clinical_top10') or report.get('top10',[])
 report['clinical_top10']=[{k:x.get(k) for k in ('rank','canonical_id','name','decision','total_score')} for x in old_top]
 for x in report['rows']:
  x['product_project']=evaluate_project(x)
  x['clinical_decision']=x['decision']
 candidates=[x for x in report['rows'] if x.get('category')=='candidate']
 candidates.sort(key=lambda x:(x['product_project']['queue'],-x['product_project']['readiness_score'],-x.get('total_score',0),x['name'].casefold()))
 for x in report['rows']:x.pop('rank',None)
 report['top10']=candidates[:10]
 for i,x in enumerate(report['top10'],1):x['rank']=i
 before={x['canonical_id'] for x in report['clinical_top10']};after={x['canonical_id'] for x in report['top10']}
 report['strategy_change']={'note':'Изменились критерии очереди: клиническая зрелость → продуктовый проект с экономикой и производством. Это не новые клинические результаты и не доказательство большей прибыльности.',
  'new_top10_names':[x['name'] for x in report['top10'] if x['canonical_id'] not in before],
  'left_top10_names':[x['name'] for x in report['clinical_top10'] if x['canonical_id'] not in after]}
 report['product_focus']={'objective':'Поиск молекул с биологической ценностью, объяснимой экономикой и проверяемым маршрутом производства/трансфера для Изварино Фарма.',
  'disease_scope':report.get('scope_label',report.get('scope')),'note':'Заболевание — фильтр текущей выборки. Основной объект — продуктовый проект: молекула → польза → права → технология → себестоимость → цена/объём → решение.',
  'sources':SOURCES,'public_profile_reviewed_on':'2026-11-29','manufacturing_preference':'Все платформы; собственное производство и партнёрство сравниваются, возможности конкретной линии неизвестны.'}
 report['conclusion']='Первичная продуктовая очередь: '+', '.join(x['name'] for x in report['top10'][:5])+'. Это очередь проверки CMC и коммерческих условий; подтверждённо прибыльных и готовых к запуску проектов в текущих данных нет.'
 report['product_strategy_updated_at']=now()
 return report
