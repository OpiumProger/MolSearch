"""Contract-based comparators and explicitly hypothetical rezvilutamide economics."""
import copy
import json
import math
from html import escape
from .core import ROOT

DEFAULTS = {'monthly_price_gross':50000, 'annual_courses':1000, 'course_months':6,
            'variable_cost_month':15000, 'fixed_cost_year':40000000, 'initial_investment':150000000,
            'channel_discount':0.15, 'royalty_rate':0.10, 'vat_rate':0.10,
            'discount_rate':0.20, 'profit_tax_rate':0.25, 'horizon_years':5, 'launch_delay_years':0}
RANGES = [
    {'id':'low','label':'Низкие затраты', 'variable_cost_month':5000,'fixed_cost_year':15000000,'initial_investment':30000000,'channel_discount':0.10,'royalty_rate':0.05},
    {'id':'base','label':'Базовые затраты', 'variable_cost_month':15000,'fixed_cost_year':40000000,'initial_investment':150000000,'channel_discount':0.15,'royalty_rate':0.10},
    {'id':'high','label':'Высокие затраты', 'variable_cost_month':30000,'fixed_cost_year':80000000,'initial_investment':400000000,'channel_discount':0.20,'royalty_rate':0.15}
]


def validate_inputs(inputs=None):
    if inputs is not None and not isinstance(inputs,dict):
        raise ValueError('inputs must be an object')
    if set(inputs or {})-set(DEFAULTS):
        raise ValueError('Unknown economics input')
    p={**DEFAULTS,**(inputs or {})}
    for key,value in p.items():
        if type(value) not in (int,float) or not math.isfinite(value) or value<0:
            raise ValueError(key+': finite nonnegative number required')
    for key in ('channel_discount','royalty_rate','profit_tax_rate'):
        if p[key]>=1:raise ValueError(key+' must be below 1')
    for key in ('vat_rate','discount_rate'):
        if p[key]>1:raise ValueError(key+' must be at most 1')
    for key,maximum in [('course_months',36),('horizon_years',15),('launch_delay_years',14)]:
        if int(p[key])!=p[key] or p[key]>maximum or (key!='launch_delay_years' and p[key]<1):
            raise ValueError(key+': integer out of range')
        p[key]=int(p[key])
    if p['launch_delay_years']>=p['horizon_years']:raise ValueError('Launch delay must be below horizon')
    if p['annual_courses']>1000000:raise ValueError('annual_courses is too large')
    if any(p[k]>1e12 for k in ('monthly_price_gross','variable_cost_month','fixed_cost_year','initial_investment')):
        raise ValueError('Money input is too large')
    return p


def calculate(inputs=None):
    p=validate_inputs(inputs)
    m,q=p['course_months'],p['annual_courses']
    channel=(1-p['channel_discount']); royalty=(1-p['royalty_rate'])
    net=p['monthly_price_gross']/(1+p['vat_rate'])*channel
    margin=net*royalty-p['variable_cost_month']
    contribution=margin*m
    op=q*contribution-p['fixed_cost_year']
    fixed_pv=sum(1/(1+p['discount_rate'])**y for y in range(1,p['horizon_years']+1))
    sales_pv=sum(1/(1+p['discount_rate'])**y for y in range(1+p['launch_delay_years'],p['horizon_years']+1))
    hurdle_before_tax=p['initial_investment']+p['fixed_cost_year']*fixed_pv
    sales_after_tax_pv=sales_pv*(1-p['profit_tax_rate'])
    hurdle=p['initial_investment']+p['fixed_cost_year']*(fixed_pv-sales_pv+sales_after_tax_pv)
    npv_before_tax=q*contribution*sales_pv-hurdle_before_tax
    npv=-p['initial_investment']+(op-max(op,0)*p['profit_tax_rate'])*sales_pv-p['fixed_cost_year']*(fixed_pv-sales_pv)
    factor=(1+p['vat_rate'])/(channel*royalty)
    min_op=(p['variable_cost_month']+p['fixed_cost_year']/(q*m))*factor if q else None
    min_npv=(p['variable_cost_month']+hurdle/(q*m*sales_after_tax_pv))*factor if q else None
    max_cost=net*royalty-hurdle/(q*m*sales_after_tax_pv) if q else None
    max_initial=npv+p['initial_investment']
    cashflows=[{'year':0,'cashflow':-p['initial_investment'],'pv':-p['initial_investment']}]
    cumulative=-p['initial_investment'];payback=0 if not p['initial_investment'] else None
    for year in range(1,p['horizon_years']+1):
        cash=(q*contribution if year>p['launch_delay_years'] else 0)-p['fixed_cost_year']
        cash-=max(cash,0)*p['profit_tax_rate']
        if payback is None and cumulative<0 and cash>0 and cumulative+cash>=0:
            payback=year-1+(-cumulative)/cash
        cumulative+=cash
        cashflows.append({'year':year,'cashflow':cash,'pv':cash/(1+p['discount_rate'])**year})
    return {'inputs':p, 'unit':{'course_days':30*m,'course_price_gross':p['monthly_price_gross']*m,
        'manufacturer_net_month':net,'royalty_month':net*p['royalty_rate'], 'contribution_month':margin,
        'contribution_course':contribution},
        'annual':{'manufacturer_net_revenue':net*m*q, 'operating_result':op,
                  'patient_years_equivalent':q*m*30/365,'paid_treatment_days':q*m*30},
        'project':{'npv':npv,'npv_before_tax':npv_before_tax,'cashflows':cashflows,'simple_payback_years':payback,
            'operating_break_even_courses':math.ceil(p['fixed_cost_year']/contribution) if contribution>0 else None,
            'npv_break_even_courses':math.ceil(hurdle/(contribution*sales_after_tax_pv)) if contribution>0 else None,
            'npv_break_even_courses_before_tax':math.ceil(hurdle_before_tax/(contribution*sales_pv)) if contribution>0 else None,
            'operating_min_month_price_gross':min_op,'npv_min_month_price_gross':min_npv,
            'max_variable_cost_month':max_cost if max_cost is not None and max_cost>=0 else None,
            'max_initial_investment':max_initial if max_initial>=0 else None,
            'positive_contribution':contribution>0,'npv_nonnegative':npv>=0}}


def procurement_prices(state=None):
    from .procurement import dataset
    data=dataset(state)
    for row in data['records']:
        if abs(row['unit_price_rub']*row['quantity_units']-row['contract_total_rub'])>0.011:
            raise ValueError('Contract amount mismatch: '+row['contract_id'])
        units=row['daily_mg']/row['strength_mg']
        row.update(units_per_day=units, cost_30_days=round(row['unit_price_rub']*units*30,2),
                   cost_180_days=round(row['unit_price_rub']*units*180,2))
    return data


def economics_report(inputs=None, state=None):
    result=calculate(inputs)
    p=result['inputs']
    prices=procurement_prices(state)
    scenarios=[]
    for scenario in RANGES:
        changed={k:v for k,v in scenario.items() if k in DEFAULTS}
        scenarios.append({'id':scenario['id'],'label':scenario['label'],'result':calculate({**p,**changed})})
    stresses=[('price','Цена −20%',{'monthly_price_gross':p['monthly_price_gross']*.8}),
              ('volume','Оплаченный объём −30%',{'annual_courses':p['annual_courses']*.7}),
              ('cost','Переменные затраты +20%',{'variable_cost_month':p['variable_cost_month']*1.2})]
    if p['launch_delay_years']+1<p['horizon_years']:
        stresses.append(('delay','Продажи позже на год',{'launch_delay_years':p['launch_delay_years']+1}))
    joint={'monthly_price_gross':p['monthly_price_gross']*.8,'annual_courses':p['annual_courses']*.7,'variable_cost_month':p['variable_cost_month']*1.2}
    stresses.append(('joint','Цена −20%, объём −30%, затраты +20%',joint))
    stress_results=[{'id':i,'label':label,'result':calculate({**p,**changes})} for i,label,changes in stresses]
    grid_prices=sorted(set([30000,40000,50000,60000,prices['records'][1]['cost_30_days'],p['monthly_price_gross']]))
    grid_volumes=sorted(set([250,500,750,1000,1500,p['annual_courses']]))
    matrix=[{'price':price,'values':[{'courses':q,'npv':calculate({**p,'monthly_price_gross':price,'annual_courses':q})['project']['npv']} for q in grid_volumes]} for price in grid_prices]
    thresholds=[{'courses':q, 'price_month_gross':calculate({**p,'annual_courses':q})['project']['npv_min_month_price_gross']} for q in grid_volumes]
    automatic=[]
    for row in prices['records']:
        for discount in (0,.1,.2,.3):
            price=round(row['cost_30_days']*(1-discount),2)
            for scenario in RANGES:
                costs={k:v for k,v in scenario.items() if k in DEFAULTS}
                calc=calculate({**p,**costs,'monthly_price_gross':price})
                automatic.append({'competitor':row['inn'],'discount':discount,'cost_scenario':scenario['label'],
                    'price_month':price,'price_course':price*p['course_months'],
                    'npv_break_even_courses':calc['project']['npv_break_even_courses'],'npv':calc['project']['npv']})
    from .procurement import Monitor
    monitoring=Monitor(state).status() if state is not None else {'status':'bundled'}
    return {'result':result,'procurement':prices,'scenarios':scenarios,'stress_tests':stress_results,
            'automatic_scenarios':automatic,'monitoring':monitoring,
            'matrix':matrix,'matrix_volumes':grid_volumes,'thresholds':thresholds,
            'assumptions_label':'Все затраты, условия лицензии, объём, скидка каналу и ставка дисконтирования — допущения, не данные Изварино Фарма.',
            'interpretation':'Годовой операционный результат показан до налога на прибыль. В NPV и окупаемости налог упрощённо начисляется на положительный годовой операционный результат по заданной ставке; налоговая амортизация, вычеты и перенос убытков не учтены. Финансирование, оборотный капитал и ликвидационная стоимость не моделируются. Это сценарная модель, не налоговый расчёт компании.',
            'tax_source':'https://www.nalog.gov.ru/rn48/news/activities_fts/16594025/',
            'volume_note':'Объём — число оплаченных эквивалентных курсов за каждый год продаж. Это не число уникальных пациентов и не прогноз спроса. Продажи в базовом варианте сразу выходят на заданный уровень; в год задержки выручки нет, постоянные расходы сохраняются.',
            'license_note':'Ниже показан только экономический порог. Он не даёт права продавать препарат: регистрация, территориальные права, патенты и доступ к закупкам остаются отдельными условиями.'}


def load_economics(state):
    path=state/'rez-economics.json'
    return economics_report(json.loads(path.read_text('utf-8')) if path.exists() else None,state)


def economics_html(report):
    esc=lambda x:escape(str(x),quote=True)
    money=lambda x,d=0:'не достигается' if x is None else f'{x:,.{d}f}'.replace(',',' ').replace('.',',')+' ₽'
    r=report['result'];p=r['inputs'];proj=r['project']
    out='<section><h2>Закупочные цены РФ и экономика резвилутамида</h2><p>'+esc(report['procurement']['scope'])+'</p><table><thead><tr><th>МНН / препарат</th><th>Контракт / дата</th><th>Цена единицы с НДС</th><th>30 дней</th><th>180 дней</th></tr></thead><tbody>'
    for row in report['procurement']['records']:
        out+='<tr><td>'+esc(row['inn']+' · '+row['brand']+' '+str(row['strength_mg'])+' мг')+'</td><td><a href="'+esc(row['source_url'])+'">'+esc(row['contract_id'])+'</a><p>'+esc(row['signed_at']+' · '+row['region'])+'</p></td><td>'+money(row['unit_price_rub'],2)+'</td><td>'+money(row['cost_30_days'])+'</td><td>'+money(row['cost_180_days'])+'</td></tr>'
    out+='</tbody></table><p>'+esc(report['procurement']['normalization'])+'</p><p>'+esc(report['procurement']['clinical_caveat'])+'</p><p><b>'+esc(report['assumptions_label'])+'</b></p><h3>Выбранный сценарий</h3><p>Цена за 30 дней с НДС: '+money(p['monthly_price_gross'])+'; расчётный курс '+str(p['course_months']*30)+' дней: '+money(r['unit']['course_price_gross'])+'; объём '+str(p['annual_courses'])+' курсов/год.</p><p>Вклад на курс: '+money(r['unit']['contribution_course'])+'; годовой операционный результат: '+money(r['annual']['operating_result'])+'; NPV '+str(p['horizon_years'])+' лет: '+money(proj['npv'])+'.</p><p>Операционная безубыточность: '+str(proj['operating_break_even_courses'])+' курсов/год; NPV ≥0: '+str(proj['npv_break_even_courses'])+' курсов/год. Цена 30 дней для NPV ≥0 при выбранном объёме: '+money(proj['npv_min_month_price_gross'])+'.</p><p>'+esc(report['interpretation'])+'</p><p>'+esc(report['volume_note'])+'</p>'
    out+='<h3>Автоматические ценовые сценарии</h3><p>Статус перепроверки отслеживаемых контрактов: '+esc(report['monitoring']['status'])+'. Последняя попытка: '+esc(report['monitoring'].get('last_attempt','сохранённые спецификации'))+'. Не является поиском всех новых закупок РФ.</p><table><thead><tr><th>Конкурент</th><th>Скидка</th><th>Затраты</th><th>Цена 30 дней</th><th>Курсов/год для NPV ≥0</th></tr></thead><tbody>'
    for x in report['automatic_scenarios']:
        out+='<tr><td>'+esc(x['competitor'])+'</td><td>'+esc(round(x['discount']*100))+'%</td><td>'+esc(x['cost_scenario'])+'</td><td>'+money(x['price_month'])+'</td><td>'+esc(x['npv_break_even_courses'] if x['npv_break_even_courses'] is not None else 'не достигается')+'</td></tr>'
    out+='</tbody></table>'
    labels={'monthly_price_gross':'Цена 30 дней, с НДС','annual_courses':'Курсов в год','course_months':'Периодов по 30 дней в курсе','variable_cost_month':'Переменные затраты за 30 дней, без возмещаемого НДС','fixed_cost_year':'Постоянные расходы в год','initial_investment':'Лицензия, регистрация, трансфер и капитальные затраты в момент 0','channel_discount':'Доля канала в цене без НДС','royalty_rate':'Роялти от выручки производителя без НДС','vat_rate':'НДС','profit_tax_rate':'Упрощённый налог на положительный операционный результат','discount_rate':'Дисконтирование','horizon_years':'Горизонт, лет','launch_delay_years':'Задержка, лет'}
    rates={'channel_discount','royalty_rate','vat_rate','profit_tax_rate','discount_rate'}
    amounts={'monthly_price_gross','variable_cost_month','fixed_cost_year','initial_investment'}
    out+='<h3>Все исходные допущения</h3><ul>'+''.join('<li>'+esc(labels[k])+': '+(esc(f'{v*100:g}%') if k in rates else money(v) if k in amounts else esc(v))+'</li>' for k,v in p.items())+'</ul><h3>Диапазон затрат</h3><table><thead><tr><th>Сценарий</th><th>Переменные / 30 дней</th><th>Постоянные / год</th><th>Стартовые вложения</th><th>Порог NPV, курсы/год</th><th>NPV</th></tr></thead><tbody>'
    for s in report['scenarios']:
        v=s['result'];i=v['inputs'];out+='<tr><td>'+esc(s['label'])+'</td><td>'+money(i['variable_cost_month'])+'</td><td>'+money(i['fixed_cost_year'])+'</td><td>'+money(i['initial_investment'])+'</td><td>'+str(v['project']['npv_break_even_courses'])+'</td><td>'+money(v['project']['npv'])+'</td></tr>'
    out+='</tbody></table><h3>Порог цены при разном объёме</h3><table><thead><tr><th>Курсов в год</th><th>Цена 30 дней с НДС для NPV ≥0</th><th>Цена расчётного курса с НДС</th></tr></thead><tbody>'+''.join('<tr><td>'+str(x['courses'])+'</td><td>'+money(x['price_month_gross'])+'</td><td>'+money(x['price_month_gross']*p['course_months'] if x['price_month_gross'] is not None else None)+'</td></tr>' for x in report['thresholds'])+'</tbody></table><p>При выбранной цене и объёме предельные переменные затраты за 30 дней: '+money(proj['max_variable_cost_month'])+'; предельные суммарные стартовые вложения: '+money(proj['max_initial_investment'])+'. Эти пороги рассчитаны по отдельности при остальных неизменных параметрах, не одновременно.</p><h3>Чувствительность: NPV по цене и объёму</h3><table><thead><tr><th>Цена 30 дней</th>'+''.join('<th>'+str(q)+' курсов/год</th>' for q in report['matrix_volumes'])+'</tr></thead><tbody>'
    for row in report['matrix']:
        out+='<tr><td>'+money(row['price'])+'</td>'+''.join('<td>'+money(v['npv'])+'</td>' for v in row['values'])+'</tr>'
    out+='</tbody></table><h3>Стресс-сценарии</h3><ul>'+''.join('<li>'+esc(s['label'])+': NPV '+money(s['result']['project']['npv'])+'</li>' for s in report['stress_tests'])+'</ul><p>Стрессы — аналитически выбранные отклонения, не прогноз вероятности. Регуляторные и налоговые основания требуют проверки перед инвестиционным решением.</p><p>'+esc(report['license_note'])+'</p><h3>Источники доз и след проверки</h3>'
    for row in report['procurement']['records']:
        out+='<p>'+esc(row['inn'])+': <a href="'+esc(row['dose_source'])+'">режим для пересчёта цены</a>; '+esc(row['note'])+' SHA-256 спецификации: '+esc(row['sha256'])+'.</p>'
    out+='<h3>Денежные потоки после упрощённого налога</h3><table><thead><tr><th>Год</th><th>Денежный поток</th><th>Дисконтированный поток</th></tr></thead><tbody>'+''.join('<tr><td>'+str(x['year'])+'</td><td>'+money(x['cashflow'])+'</td><td>'+money(x['pv'])+'</td></tr>' for x in proj['cashflows'])+'</tbody></table>'
    return out+'<p><a href="'+esc(report['tax_source'])+'">ФНС: общая ставка налога на прибыль 25% в 2026 году</a>. Ставка компании и налоговая база могут отличаться.</p></section>'


def economics_document(report):
    return ('<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Экономика резвилутамида · Изварино Фарма</title><style>'
            'body{font:15px/1.6 system-ui,sans-serif;max-width:1350px;margin:35px auto;padding:0 25px;color:#273e50;background:#f5f8fa}h1{font-size:30px}h2{font-size:24px}h3{margin-top:30px}section{background:white;border:1px solid #d6e0e8;padding:28px;border-radius:8px}table{border-collapse:collapse;width:100%;font-size:12px}th,td{padding:13px 10px;text-align:left;border-bottom:1px solid #d6e0e8;vertical-align:top}th{background:#eaf1f6}a{color:#206750}button{font:inherit;padding:10px 16px;margin:12px 0 25px}li{margin:8px 0}.meta{color:#687f91;font-size:13px}@media print{@page{size:A4 landscape;margin:13mm}body{background:white;margin:0;padding:0;font-size:11px}button{display:none}section{border:0;padding:0}h2{font-size:21px}table{font-size:10px}tr{break-inside:avoid}}'
            '</style></head><body><p class="meta">ИЗВАРИНО ФАРМА · КОНТРАКТЫ ПРОВЕРЕНЫ 26.11.2026</p><h1>Экономика резвилутамида</h1><p>Фактические ориентиры ЕИС и расчёт по изменяемым допущениям. Цены контрактов не равны чистой выручке производителя.</p><button onclick="window.print()">Печать / сохранить PDF</button>'+economics_html(report)+'</body></html>')
