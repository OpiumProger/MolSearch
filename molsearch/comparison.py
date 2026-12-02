"""Readable molecular comparison built only from the local evidence store."""
from datetime import datetime, timedelta, timezone
from html import escape
import json

from .core import now
from .clinical import select_study, effect_text, study_html
from .strategy import strategy_analysis, strategy_html
from .economics import load_economics, economics_html
from .portfolio import portfolio_report, portfolio_html


def display_date(value):
    if not value:
        return "Дата не указана"
    try:
        return datetime.fromisoformat(value[:10]).strftime("%d.%m.%Y")
    except ValueError:
        return str(value)


def _population(cohort):
    value = cohort.get("population") or ""
    if "mHSPC" in value or "mCSPC" in value:
        return "Метастатический гормоночувствительный РПЖ", "mHSPC"
    if "mCRPC" in value:
        return "Метастатический кастрационно-резистентный РПЖ", "mCRPC"
    return value or "Группа пациентов не описана", "other"


def build_comparison(radar, pluvicto_trial='psmafore'):
    if pluvicto_trial not in {'psmafore', 'vision', 'psmaddition'}:
        raise ValueError('Unknown Pluvicto trial')
    rows = []
    all_records = radar.records()
    auto_path=radar.engine.state/'research-results-index.json'
    automatic=json.loads(auto_path.read_text('utf-8')) if auto_path.exists() else {}
    for config in radar.candidate_configs():
        candidate = radar.candidate(config["id"],records=all_records,config=config)
        records = list({r["record_id"]: r for r in candidate["records"]}.values())
        records.sort(key=lambda r: r["observed_at"], reverse=True)
        population, group = _population(candidate["cohort"])
        facts, source_records = [], []

        def fact(text, record=None):
            facts.append({"text": text, "evidence_ids": [record["record_id"]] if record else []})
            if record:
                source_records.append(record)

        stages = []
        for record in records:
            for phase in record["fields"].get("phases") or []:
                stage = str(phase).upper().replace("PHASE", "").strip()
                if stage in {"1", "I", "2", "II", "3", "III", "4", "IV"}:
                    stages.append((stage, record))
        phase3 = next((r for stage, r in stages if stage in {"3", "III"}), None)
        row = {"id": candidate["id"], "name": candidate["name"], "aliases": candidate["aliases"],
               "patient": population, "cohort_group": group, "cohort": candidate["cohort"],
               "stage": "Досье требует проверки", "stage_kind": "review", "stage_note": "Стадия не подтверждена в досье",
               "clinical": {"headline": "Численный результат не собран", "detail": "Это пробел досье, а не оценка эффективности препарата.", "value": None},
               "rf_status": "Не проверен", "rights_status": "Не проверены", "market_status": "Спрос и цена не подтверждены",
               "action": candidate["score"]["action_label"], "reason": candidate["assessment"].get("reason") or candidate["recommendation"]["reason"],
               "risk": candidate["assessment"].get("risk") or candidate["recommendation"]["risk"],
               "next_step": candidate["assessment"].get("trigger") or candidate["recommendation"]["trigger"],
               "gaps": candidate["gaps"], "facts": facts, "registration": [], "date_note": "Источники имеют разные даты",
               "sources": [], "negative_signals": candidate["negative_signals"]}
        if phase3:
            row.update(stage="Исследования III фазы", stage_kind="development", stage_note="Наличие протокола не означает готовность результатов")
            fact("В реестре есть исследование III фазы.", phase3)
        elif stages:
            stage, record = stages[0]
            row.update(stage="Клинические исследования", stage_kind="development", stage_note="Стадия в источнике: " + stage)
            fact("Фаза в реестре: " + stage, record)

        if candidate["id"] == "pasritamig":
            clinical = next((r for r in records if r["source_id"] == "pmc" and r["raw"].get("observation", {}).get("psa50")), None)
            if clinical:
                obs = clinical["raw"]["observation"]
                events, n = obs["psa50"].get("events"), obs["psa50"].get("n")
                if type(events) is int and type(n) is int and 0 <= events <= n and n > 0:
                    percent = round(events / n * 100, 1)
                    row["clinical"] = {"headline": str(percent).replace(".", ",") + "%", "detail": f"PSA50: {events} из {n} пациентов · I фаза",
                                       "value": percent, "numerator": events, "denominator": n, "endpoint": "PSA50",
                                       "cutoff": obs.get("data_cutoff"), "note": "Снижение ПСА ≥50%; это не показатель общей выживаемости."}
                    fact(f"PSA50 наблюдали у {events}/{n}; срез {display_date(obs.get('data_cutoff'))}.", clinical)
                    confirmed = obs.get("confirmed_psa50", {})
                    fact(f"Подтверждённый PSA50: {confirmed.get('events')}/{confirmed.get('n')}. Всего получали лечение {obs.get('treated_total')}; группа безопасности RP2D — {obs.get('safety_rp2d_n')}.", clinical)
                    row["date_note"] = "Клинический срез: " + display_date(obs.get("data_cutoff"))
            row.update(short_risk="Нужны сравнительные результаты и проверка прав в РФ", next_step_short="Проверить сравнительные результаты III фазы")

        elif candidate["id"] == "pluvicto":
            fda = next((r for r in records if r["source_id"] == "fda-oncology" and r["fields"].get("event_date")), None)
            pmda = next((r for r in records if r["source_id"] == "pmda" and r["fields"].get("approval_date")), None)
            if fda:
                label = "США: расширение показания · " + display_date(fda["fields"]["event_date"])
                row["registration"].append(label)
                row.update(stage="Есть регуляторное одобрение", stage_kind="approved", stage_note="Показание США проверяется отдельно от РФ")
                fact(label + ". " + fda["fields"].get("cohort", ""), fda)
            if pmda:
                label = "Япония: одобрение · " + display_date(pmda["fields"]["approval_date"])
                row["registration"].append(label)
                fact(label, pmda)
            row["clinical"] = {"headline": "Численный эффект не извлечён", "detail": "В досье есть регистрационные документы. HR и интервалы эффекта ещё не собраны.", "value": None}
            row.update(short_risk="Не подтверждены доступ в РФ, права и производственная возможность", next_step_short="Проверить возможность входа на российский рынок",
                       date_note="Регуляторные события: " + "; ".join(row["registration"]))

        elif candidate["id"] == "rezvilutamide":
            nmpa = next((r for r in records if r["source_id"] == "nmpa" and r["fields"].get("product") == "резвилутамид"), None)
            if nmpa:
                publication = nmpa["fields"].get("published_at")
                row.update(stage="Исторический сигнал NMPA", stage_kind="historical", stage_note="Условное одобрение в архивном сообщении 2022 года",
                           date_note="Публикация NMPA: " + display_date(publication) + "; точная дата решения неизвестна")
                fact("Архивное сообщение NMPA: условное одобрение; опубликовано " + display_date(publication) + ".", nmpa)
            row["clinical"] = {"headline": "Клинические результаты не собраны", "detail": "Регистрационный сигнал требует актуализации и разбора результатов исследований.", "value": None}
            row.update(short_risk="Исторические сведения; актуальные доказательства и статус требуют проверки", next_step_short="Обновить клинические и регистрационные данные")

        studies = {}
        for record in records:
            study = record['fields'].get('clinical_study')
            if study:
                studies.setdefault(study['id'], study)
        row['studies'] = list(studies.values())
        for study in row['studies']:
            for effect in study['effects']:
                effect['text'] = effect_text(effect)
        row['safety'] = {'headline': 'Требуется выписка безопасности', 'detail': '', 'definition': ''}
        if studies:
            selected = pluvicto_trial if candidate['id'] == 'pluvicto' else next(iter(studies))
            select_study(row, studies[selected])
            for study in studies.values():
                record = next(r for r in records if r['fields'].get('clinical_study', {}).get('id') == study['id'])
                fact(study['name'] + ': ' + study['headline'] + '. ' + study['efficacy_summary'], record)
                for source in study['sources']:
                    row['sources'].append({'source_id': source['catalog_id'], 'label': source['label'], 'url': source['url'],
                                           'evidence_id': record['record_id'], 'origin': 'curated_clinical',
                                           'observed_at': record['observed_at'], 'type': source['type'], 'locator': source['locator']})
            if candidate['id'] == 'pasritamig':
                row.update(stage='Результаты I фазы', stage_kind='development', stage_note='Есть протоколы III фазы; сравнительных результатов в досье нет')
            elif candidate['id'] == 'rezvilutamide':
                row.update(stage='Результаты III фазы', stage_kind='approved', stage_note='CHART: статья 2022 + финальная OS в тезисах 2026',
                           next_step_short='Сопоставить с современными ARPI и проверить доступ в РФ',
                           short_risk='Бикалутамид в контроле; права и статус в РФ требуют проверки')
                row['gaps'] = [g for g in row['gaps'] if g != 'Полный протокол и клинические результаты']
            elif candidate['id'] == 'pluvicto':
                row['stage_note'] = 'Есть результаты PSMAfore, VISION и PSMAddition'
                row['registration'].append('США: PSMA+ гормоночувствительный РПЖ · 31.07.2026')
                row['gaps'] = [g for g in row['gaps'] if g != 'Сравнительные величины эффекта и безопасности с источниками']
        row.setdefault("short_risk", row["risk"])
        auto=automatic.get(candidate['id'])
        if auto:
            row['automatic_research']=auto
            if not row.get('studies') and auto.get('trials'):
                trial=auto['trials'][0]
                outcome=next((o for o in trial['outcomes'] if o['domain']=='efficacy'),None)
                if outcome:
                    values=outcome['values'][:2]
                    headline=outcome['title']+': '+'; '.join(str(v['group'])+' '+str(v['value']) for v in values)
                    numeric=None
                    try:numeric=float(values[0]['value'])
                    except (ValueError,TypeError,IndexError):pass
                    row['clinical']={'headline':headline,'detail':str(outcome['parameter'])+' · '+str(outcome['units'])+' · '+str(outcome['timeframe'])+'. Автоматическая выписка реестра; '+trial['limitation'],'value':numeric}
                    row['patient']='; '.join(trial['conditions']);row['study_name']=trial['nct_id']
                    row['date_note']='Результаты реестра: '+str(trial['results_posted_at'])+'; собрано '+auto['finished_at'][:10]
                if trial['safety']:
                    groups=trial['safety'][:2]
                    row['safety']={'headline':'Серьёзные НЯ: '+'; '.join(str(g['title'])+' '+str(g['seriousNumAffected'])+'/'+str(g['seriousNumAtRisk']) for g in groups),
                        'detail':'Окно: '+str(trial['safety_timeframe']),'definition':trial['safety_note']}
                row['sources'].append({'source_id':'ctgov-search','label':trial['nct_id']+' · автоматическая выписка результатов','url':trial['url'],
                    'evidence_id':'research:'+auto['job_id'],'origin':'automatic_registry_results','observed_at':auto['finished_at']})
        row.setdefault("next_step_short", row["next_step"])
        gates = candidate["score"]["gates"]
        row["rf_status"] = {"pass": "Проверен экспертом", "fail": "Есть подтверждённое препятствие", "unknown": "Не проверен"}[gates.get("russian_access", "unknown")]
        row["rights_status"] = {"pass": "Проверены экспертом", "fail": "Есть подтверждённое ограничение", "unknown": "Не проверены"}[gates.get("rights", "unknown")]
        seen = {(s['source_id'], s['url']) for s in row['sources']}
        for record in source_records:
            key = (record["source_id"], record["source_url"])
            if key in seen:
                continue
            seen.add(key)
            row["sources"].append({"source_id": record["source_id"], "label": radar.engine.sources[record["source_id"]]["source"],
                                   "url": record["source_url"], "evidence_id": record["record_id"], "origin": record["origin"],
                                   "observed_at": record["observed_at"]})
        rows.append(row)
    strategy = strategy_analysis(rows)
    return {"title": "Сравнение молекул", "generated_at": now(), "rows": rows, "strategy": strategy, 'economics':load_economics(radar.engine.state), 'portfolio_economics':portfolio_report(radar.engine.state),
            "comparison_note": "Числа в каждой строке относятся к выбранному исследованию; сначала препарат, затем контроль. Между исследованиями различаются пациенты, линии и контроль: сравнивать HR или медианы как рейтинг молекул нельзя.",
            "glossary": "OS — общая выживаемость; rPFS — время без прогрессирования по данным визуализации; HR — отношение рисков; ДИ — доверительный интервал; ADT — андрогендепривационная терапия; ARPI — ингибитор андрогенного сигнального пути. НЯ ≥3 степени — тяжесть, серьёзные НЯ — регуляторная категория: это разные показатели.",
            "missing_note": "«Не собрано» означает пробел в текущем досье. Это не нулевой эффект и не отсутствие данных в мировой литературе.",
            "economic_note": "Учебные цены и выручка не используются для сравнения молекул. Для оценки рынка нужны проверенные данные по каждой когорте."}


def comparison_html(report):
    """Standalone printable HTML with real facts and readable references."""
    esc = lambda x: escape(str(x or ""), quote=True)
    rows, notes = [], []
    for row in report["rows"]:
        refs = "; ".join(f'<a href="{esc(s["url"])}">{esc(s["label"])}</a>' for s in row["sources"] if s["url"] and s["url"].startswith("https://"))
        rows.append(f'''<tr><th><h2>{esc(row['name'])}</h2><p class="stage">{esc(row['stage'])}</p></th>
<td>{esc(row['patient'])}<p>{esc(row['cohort'].get('line') or 'Линия не уточнена в досье')}</p><p>Контроль: {esc(row['cohort'].get('comparator') or 'не уточнён')}</p></td>
<td><strong>{esc(row['clinical']['headline'])}</strong><p>{esc(row['clinical']['detail'])}</p></td>
<td><strong>{esc(row['safety']['headline'])}</strong><p>{esc(row['safety']['detail'])}</p></td>
<td><strong>{esc(row['business']['action'])}</strong><p>{esc(row['business']['role'])}</p></td></tr>''')
        facts = ''.join('<li>' + esc(f['text']) + '</li>' for f in row['facts'])
        notes.append(f'''<section><h2>{esc(row['name'])}: факты и ограничения</h2><p>{esc(row['date_note'])}</p><ul>{facts}</ul><p>Основной риск: {esc(row['risk'])}</p><p>Условие пересмотра: {esc(row['next_step'])}</p><p>Источники: {refs or 'Нужны источники'}</p></section>''')
        notes.extend(study_html(study) for study in row.get('studies', []))
    generated = datetime.fromisoformat(report['generated_at']).astimezone(timezone(timedelta(hours=3))).strftime('%d.%m.%Y %H:%M')
    return f'''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Сравнение молекул · MolSearch</title>
<style>body{{font:16px/1.5 system-ui,sans-serif;color:#203142;background:#f5f7f8;max-width:1320px;margin:40px auto;padding:0 24px}}h1{{font-size:32px;margin:8px 0}}h2{{font-size:20px;margin:0 0 8px}}.meta{{color:#607282;font-size:14px}}.intro{{padding:18px 0;border-bottom:1px solid #d4dde3}}.note{{background:#e9f0f4;padding:14px 18px;margin:24px 0}}table{{border-collapse:collapse;width:100%;background:white;font-size:14px}}th,td{{text-align:left;vertical-align:top;border-bottom:1px solid #d4dde3;padding:20px 16px}}thead th{{background:#203142;color:white;font-size:13px}}tbody th{{width:18%}}p{{margin:8px 0}}td strong{{font-size:18px}}.stage{{color:#426c65;font-size:13px}}section{{margin:28px 0;padding:24px;background:white;border:1px solid #d4dde3;break-inside:avoid}}a{{color:#1c7061}}.actions{{margin:18px 0}}button{{font:inherit;padding:10px 16px;cursor:pointer}}@media print{{@page{{size:A4 landscape;margin:12mm}}body{{margin:0;padding:0;background:white;font-size:12px}}.actions{{display:none}}h1{{font-size:24px}}table{{font-size:11px}}th,td{{padding:12px 8px}}td strong{{font-size:14px}}section{{padding:15px}}}}</style></head><body><div class="meta">ИЗВАРИНО ФАРМА · МОЛЕКУЛЯРНЫЙ РАДАР</div><h1>Сравнение молекул</h1><p class="meta">Собрано {generated} МСК. Даты клинических данных и регуляторных событий указаны отдельно.</p><div class="intro">Молекул в текущем досье: {len(report['rows'])}. Для каждой — группа пациентов, имеющиеся доказательства и следующий шаг.</div><p class="note">{esc(report['comparison_note'])}</p><div class="actions"><button onclick="window.print()">Печать / сохранить PDF</button></div>{strategy_html(report, details=False)}<h2>Клиническое сравнение</h2><table><thead><tr><th>Молекула и стадия</th><th>Пациенты</th><th>Что подтверждено</th><th>Безопасность</th><th>Решение и следующий шаг</th></tr></thead><tbody>{''.join(rows)}</tbody></table><p class="meta">{esc(report['glossary'])}</p><p class="meta">{esc(report['missing_note'])}</p>{portfolio_html({**report['portfolio_economics'],'rows':[x for x in report['portfolio_economics']['rows'] if x['id'] in {r['id'] for r in report['rows']}]})}{economics_html(report['economics']) if any(r['id']=='rezvilutamide' for r in report['rows']) else ''}{strategy_html(report)}{''.join(notes)}<p>{esc(report['economic_note'])}</p></body></html>'''
