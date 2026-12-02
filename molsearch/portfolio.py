"""Independent, unit-aware business scenarios for the three candidate molecules."""
import json
import sqlite3
from contextlib import closing
from html import escape
from .economics import DEFAULTS, calculate, load_economics, validate_inputs
from .core import ROOT
from .procurement import atomic_json

PROFILES={
 'rezvilutamide':{'name':'Резвилутамид','unit':'30 дней лечения','course':'Расчётные 180 дней, не фиксированная медицинская длительность',
   'basis':'Есть четыре контрактных ориентира других препаратов РФ. Цена резвилутамида и затраты — допущения.',
   'risk':'Лицензия и территория, регистрация РФ, конкуренция дешёвых ARPI, доступ к закупкам и подтверждение спроса.',
   'defaults':{}},
 'pluvicto':{'name':'Pluvicto','unit':'одно введение','course':'До 6 введений с интервалом 6 недель; число оплаченных введений может быть меньше',
   'basis':'Подтверждённая закупочная цена РФ в этой базе отсутствует. Все денежные значения — гипотезы для PSMA-проекта/партнёрства, не экономика продажи оригинального Pluvicto.',
   'source':'https://www.accessdata.fda.gov/drugsatfda_docs/label/2026/215833s037lbl.pdf',
   'risk':'Права Novartis и патенты; доступ к Lu-177, распад и потери партий, радиационные разрешения, центры введения и PSMA-PET. Нельзя считать проект обычным таблетированным дженериком.',
   'defaults':{'price_unit_gross':1000000,'units_per_course':6,'variable_cost_unit':400000,'logistics_cost_unit':100000,'annual_courses':300,'fixed_cost_year':100000000,'initial_investment':500000000,'launch_delay_years':1,'horizon_years':7}},
 'pasritamig':{'name':'Pasritamig','unit':'условная оплаченная единица поставки','course':'12 условных единиц в коммерческом сценарии; это не клиническая схема и не доза',
   'basis':'Подтверждённой коммерческой цены в этой базе нет. Цена, число единиц, объём и затраты — только сценарные допущения. Модель применима лишь при успешной разработке и наличии прав.',
   'risk':'Клиническая неудача и поздняя регистрация; права разработчика, биотехнологический трансфер, холодовая цепь и наблюдение за токсичностью. NPV условен на успешный выход на рынок; вероятность успеха не оценена.',
   'defaults':{'price_unit_gross':150000,'units_per_course':12,'variable_cost_unit':30000,'logistics_cost_unit':5000,'annual_courses':500,'fixed_cost_year':80000000,'initial_investment':600000000,'launch_delay_years':2,'horizon_years':8}}
}
FIELDS={'price_unit_gross','units_per_course','variable_cost_unit','logistics_cost_unit','annual_courses','fixed_cost_year','initial_investment','channel_discount','royalty_rate','vat_rate','discount_rate','profit_tax_rate','horizon_years','launch_delay_years'}
LABELS={'price_unit_gross':'Цена единицы с НДС, ₽','units_per_course':'Единиц в расчётном курсе','variable_cost_unit':'Производство / закупка единицы, ₽','logistics_cost_unit':'Логистика и введение за счёт компании / единицу, ₽','annual_courses':'Курсов за год продаж','fixed_cost_year':'Постоянные расходы / год, ₽','initial_investment':'Стартовые вложения, ₽','channel_discount':'Доля канала','royalty_rate':'Роялти','vat_rate':'НДС','discount_rate':'Дисконтирование','profit_tax_rate':'Налог на положительный результат','horizon_years':'Горизонт, лет','launch_delay_years':'Задержка продаж, лет'}


def profiles_for(state):
    profiles=dict(PROFILES)
    path=state/'radar.sqlite3'
    if path.exists():
        with closing(sqlite3.connect(path)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='candidates'").fetchone():
                for (body,) in db.execute('SELECT body FROM candidates'):
                    candidate=json.loads(body)
                    profiles[candidate['id']]={'name':candidate['name'],'unit':'условная коммерческая единица',
                       'course':'Число единиц задаётся для коммерческого сценария, не клинической схемы',
                       'basis':'Универсальный стартовый шаблон. Цена, объём и все затраты — допущения, не данные молекулы. Сначала уточните единицу поставки и экономические параметры.',
                       'risk':'Когорта, результаты и безопасность, права, технология, регистрация РФ, цена и спрос требуют отдельной проверки.',
                       'defaults':{'units_per_course':1}}
    return profiles


def defaults(candidate_id,profile=None):
    if profile is None:profile=PROFILES.get(candidate_id)
    if profile is None: raise ValueError('Unknown molecule')
    p={k:v for k,v in DEFAULTS.items() if k in FIELDS}
    p.update(price_unit_gross=50000,units_per_course=6,variable_cost_unit=15000,logistics_cost_unit=0)
    p.update(profile['defaults'])
    return p


def compute(candidate_id, inputs=None, profile=None):
    if inputs is not None and not isinstance(inputs,dict): raise ValueError('inputs must be an object')
    p={**defaults(candidate_id,profile),**(inputs or {})}
    if not isinstance(inputs or {},dict) or set(p)-FIELDS: raise ValueError('Unknown portfolio input')
    # Reuse the validated cash-flow engine. Its "month" is an accounting unit here;
    # expose only unit-neutral amounts, never its artificial day equivalents.
    for key in ('variable_cost_unit','logistics_cost_unit'):
        validate_inputs({'variable_cost_month':p[key]})
    translated={k:v for k,v in p.items() if k in DEFAULTS}
    translated.update(monthly_price_gross=p['price_unit_gross'],course_months=p['units_per_course'],
                      variable_cost_month=p['variable_cost_unit']+p['logistics_cost_unit'])
    result=calculate(translated)
    return {'inputs':p,'price_course':result['unit']['course_price_gross'],
            'contribution_course':result['unit']['contribution_course'],
            'operating_result':result['annual']['operating_result'],
            'price_unit_floor':result['project']['npv_min_month_price_gross'],
            'project':result['project']}


def load_inputs(state,candidate_id):
    if candidate_id=='rezvilutamide':
        p=load_economics(state)['result']['inputs']
        return {**{k:v for k,v in p.items() if k in FIELDS},'price_unit_gross':p['monthly_price_gross'],
                'units_per_course':p['course_months'],'variable_cost_unit':p['variable_cost_month'],'logistics_cost_unit':0}
    path=state/('economics-'+candidate_id+'.json')
    return json.loads(path.read_text('utf-8')) if path.exists() else defaults(candidate_id,profiles_for(state).get(candidate_id))


def save_inputs(state,candidate_id,inputs):
    if not isinstance(inputs,dict):raise ValueError('inputs must be an object')
    profile=profiles_for(state).get(candidate_id)
    if profile is None:raise ValueError('Unknown molecule')
    result=compute(candidate_id,inputs,profile);p=result['inputs']
    if candidate_id=='rezvilutamide':
        target={k:v for k,v in p.items() if k in DEFAULTS}
        target.update(monthly_price_gross=p['price_unit_gross'],course_months=p['units_per_course'],
                      variable_cost_month=p['variable_cost_unit']+p['logistics_cost_unit'])
        atomic_json(state/'rez-economics.json',target)
    else:atomic_json(state/('economics-'+candidate_id+'.json'),p)


def portfolio_report(state):
    rows=[]
    for candidate_id,profile in profiles_for(state).items():
        result=compute(candidate_id,load_inputs(state,candidate_id),profile);p=result['inputs']
        sensitivity=[]
        for label,cost_factor,investment_factor in [('Ниже затраты',.7,.5),('База',1,1),('Выше затраты',1.5,2)]:
            changed={**p,'variable_cost_unit':p['variable_cost_unit']*cost_factor,
                     'logistics_cost_unit':p['logistics_cost_unit']*cost_factor,
                     'fixed_cost_year':p['fixed_cost_year']*cost_factor,
                     'initial_investment':p['initial_investment']*investment_factor}
            sensitivity.append({'label':label,**compute(candidate_id,changed,profile)})
        volumes=sorted(set([100,300,500,1000,p['annual_courses']]))
        thresholds=[{'courses':q,'price_unit_floor':compute(candidate_id,{**p,'annual_courses':q},profile)['price_unit_floor']} for q in volumes]
        rows.append({'id':candidate_id,**{k:v for k,v in profile.items() if k!='defaults'},
                     'model_status':'template' if candidate_id not in PROFILES and not (state/('economics-'+candidate_id+'.json')).exists() else 'scenario',
                     'result':result,'scenarios':sensitivity,'thresholds':thresholds})
    return {'rows':rows,'note':'Все денежные параметры и объёмы — допущения, а не прогноз. NPV разных проектов зависит от разных горизонтов и задержек. Ранжировать молекулы только по этим NPV нельзя; клинические риски и права не монетизированы. Затраты введения/логистики включаются только если их несёт Изварино; тариф клиники и цена препарата не должны смешиваться.'}


def portfolio_html(report):
    esc=lambda v:escape(str(v),quote=True)
    money=lambda v:'не достигается' if v is None else f'{v:,.0f}'.replace(',',' ')+' ₽'
    out='<section><h2>Экономика всех молекул</h2><p>'+esc(report['note'])+'</p>'
    for row in report['rows']:
        r=row['result'];p=r['inputs'];proj=r['project']
        out+='<h3>'+esc(row['name'])+'</h3><p>'+esc(row['unit']+' · '+row['course'])+'</p><p>'+esc(row['basis'])+'</p><p>Цена курса: '+money(r['price_course'])+'; вклад на курс: '+money(r['contribution_course'])+'; NPV: '+money(proj['npv'])+'; минимум курсов/год: '+esc(proj['npv_break_even_courses'])+'; порог цены единицы: '+money(r['price_unit_floor'])+'.</p><p>Риски: '+esc(row['risk'])+'</p>'
        if row.get('model_status')=='template':out+='<p><b>Шаблон не настроен под молекулу: приведённые числа только иллюстрируют общие стартовые допущения и не являются оценкой проекта.</b></p>'
        if row.get('source'):out+='<p><a href="'+esc(row['source'])+'">Основание числа введений: FDA</a></p>'
        rates={'channel_discount','royalty_rate','vat_rate','discount_rate','profit_tax_rate'}
        out+='<h4>Исходные допущения</h4><ul>'+''.join('<li>'+esc(LABELS[k])+': '+esc(f'{v*100:g}%' if k in rates else f'{v:,g}'.replace(',',' '))+'</li>' for k,v in p.items())+'</ul>'
        out+='<table><tr><th>Сценарий</th><th>NPV</th><th>Курсов/год для NPV ≥0</th></tr>'+''.join('<tr><td>'+esc(s['label'])+'</td><td>'+money(s['project']['npv'])+'</td><td>'+esc(s['project']['npv_break_even_courses'])+'</td></tr>' for s in row['scenarios'])+'</table>'
        out+='<p>Ниже затраты: переменные и постоянные ×0,7, вложения ×0,5; выше: переменные и постоянные ×1,5, вложения ×2. Не доверительные интервалы.</p><table><tr><th>Курсов/год</th><th>Порог цены единицы для NPV ≥0</th></tr>'+''.join('<tr><td>'+esc(x['courses'])+'</td><td>'+money(x['price_unit_floor'])+'</td></tr>' for x in row['thresholds'])+'</table>'
    return out+'</section>'
