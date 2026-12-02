"""Explicit, sourced business hypotheses, separate from expert investment gates."""
import copy
import json
from html import escape
from .core import ROOT


def strategy_analysis(rows):
    analysis = json.loads((ROOT / 'data' / 'strategy-analysis.json').read_text('utf-8'))
    for row in rows:
        business = copy.deepcopy(analysis['candidates'].get(row['id'], {
            'priority': None, 'action': 'Провести первичную оценку', 'role': 'Новый кандидат',
            'summary': 'Стратегическая оценка ещё не подготовлена.', 'why': [], 'clinical_risk': '',
            'economic_risks': [], 'next_step': 'Подготовить клинический и коммерческий разбор.',
            'decision_gate': 'Решение о запуске не принято.', 'sources': []}))
        business['investment_status'] = 'Экспертное действие в досье: '+row['action']+'. Аналитический приоритет не меняет эту оценку и обязательные гейты.'
        business['evidence_condition'] = 'Вывод относится к сохранённой выписке и публичному профилю компании на 26.11.2026.'
        if row.get('negative_signals'):
            business['evidence_condition'] += ' В текущем досье есть сигнал остановки/приостановки: сначала проверить его причину.'
        if not row.get('studies'):
            business.update(priority=None, action='Проверить доказательства', summary='Клиническая выписка отсутствует; продуктовый приоритет не подтверждён.')
            if row.get('automatic_research',{}).get('trials'):
                business.update(action=row['automatic_research']['action'],role='Автоматическая выписка реестра',
                    summary='Есть автоматически извлечённые результаты; интерпретация когорты, клиническая значимость и осуществимость требуют проверки.',
                    next_step='Проверить автоматический отчёт, права и параметры экономического сценария.')
        row['business'] = business
        row['competitors'] = [copy.deepcopy(c) for c in analysis['competitors'] if row['id'] in c['applies_to']]
    analysis.pop('candidates')
    return analysis


def strategy_html(report, details=True):
    esc = lambda x: escape(str(x or ''), quote=True)
    a = report['strategy']
    refs = a['sources']

    def links(ids):
        return ' · '.join('<a href="'+esc(refs[i]['url'])+'">'+esc(refs[i]['title'])+'</a>' for i in dict.fromkeys(ids))

    rows = sorted(report['rows'], key=lambda r: r['business']['priority'] or 999)
    out = '<section class="strategy-lead"><p class="meta">ВЫВОД ДЛЯ ИЗВАРИНО ФАРМА · '+esc(a['reviewed_at'])+'</p><h2>Приоритеты продуктовой проработки</h2><p>'+esc(a['objective'])+'</p>'
    if {r['id'] for r in rows} >= {'pluvicto','rezvilutamide','pasritamig'}:
        out += '<p><strong>'+esc(a['conclusion'])+'</strong></p>'
    out += '<p>'+esc(a['basis'])+'</p>'
    for fact in a['company_facts']:
        out += '<p>'+esc(fact['text'])+' '+links([fact['source']])+'</p>'
    out += '<p>Альтернативная стратегическая цель: '+esc(a['alternative'])+'</p><ul>'+''.join('<li>'+esc(t)+'</li>' for t in a['assumptions'])+'</ul></section>'
    if not details:
        for row in rows:
            b = row['business']
            out += '<section><h2>'+esc(row['name'])+' · '+esc(b['action'])+'</h2><p>'+esc(b['summary'])+'</p><p><b>Главный риск:</b> '+esc(b.get('main_risk',b['clinical_risk']))+'</p><p><b>Следующий шаг:</b> '+esc(b['next_step'])+'</p></section>'
        return out
    out = '<h2>Подробный продуктовый разбор: риски, конкуренты и экономика</h2>'
    for row in rows:
        b = row['business']
        out += '<section><h2>'+esc(row['name'])+' · '+esc(b['action'])+'</h2><p>Приоритет проверки: '+esc(b['priority'] or 'не определён')+' · '+esc(b['role'])+'</p><p>'+esc(b['summary'])+'</p><ul>'+''.join('<li>'+esc(t)+'</li>' for t in b['why'])+'</ul><p><b>Клинический риск:</b> '+esc(b.get('main_risk',b['clinical_risk']))+'</p><p><b>Следующий шаг:</b> '+esc(b['next_step'])+'</p><p><b>Условие продолжения:</b> '+esc(b['decision_gate'])+'</p><p>'+esc(b['evidence_condition'])+'</p><p>'+esc(b['investment_status'])+'</p><p>'+links(b['sources'])+'</p>'
        out += '<h3>Экономические риски и условия остановки</h3>'
        for risk in b['economic_risks']:
            out += '<h4>'+esc(risk['risk'])+'</h4><p>'+esc(risk['impact'])+'. '+esc(risk['mechanism'])+'</p><p>Проверить: '+esc(risk['check'])+'</p><p>Стоп: '+esc(risk['stop'])+'</p>'
        out += '<h3>Конкуренты по клинической нише</h3>'
        for c in row['competitors']:
            out += '<h4>'+esc(c['names'])+'</h4><p>'+esc(c['position'])+'</p><p>'+esc(c['evidence'])+'</p><p><b>Влияние на бизнес:</b> '+esc(c['threat'])+'</p><p>Проверка РФ: '+esc(c['rf_status'])+'</p><p>'+links(c['sources'])+'</p>'
        out += '</section>'
    e = a['economics']
    out += '<section><h2>Как проверить экономику</h2><p>'+esc(a['economic_scope'])+'</p><p>'+esc(e['basis'])+'</p><ul>'+''.join('<li>'+esc(t)+'</li>' for t in e['formulas'])+'</ul><h3>Стресс-сценарии</h3><ul>'+''.join('<li>'+esc(t)+'</li>' for t in e['stress_tests'])+'</ul><p>'+esc(e['stress_note'])+'</p><h3>Данные, без которых нет инвестиционного решения</h3><ul>'+''.join('<li>'+esc(t)+'</li>' for t in e['missing_inputs'])+'</ul><p>'+esc(e['decision'])+'</p></section>'
    return out
