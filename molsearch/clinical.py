"""Versioned primary-source extractions; no network or scoring on startup."""
import hashlib
from html import escape
import json
from pathlib import Path
from .core import ROOT, now


def import_clinical(radar):
    path = ROOT / 'data' / 'clinical-results.json'
    payload = path.read_bytes()
    sha = hashlib.sha256(payload).hexdigest()
    relative = 'clinical/' + sha + '.json'
    target = radar.engine.state / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_bytes(payload)
    bundle = json.loads(payload)
    results = []
    for study in bundle['studies']:
        results.append({'source_id': study['sources'][0]['catalog_id'], 'status': 'curated_extraction',
                        'records': [{'raw': {'_clinical_schema': 'clinical-v1', 'title': study['product'] + ' · ' + study['name'],
                                 'evidence_url': study['sources'][0]['url'], 'study': study}}],
                        'evidence': [{'raw_file': relative, 'sha256': sha, 'url': study['sources'][0]['url'],
                                      'retrieved_at': bundle['reviewed_at'], 'verification': 'primary_source_structured_extraction',
                                      'note': 'SHA-256 относится к структурированной выписке, не к HTTP-ответу издателя.'}]})
    return radar.ingest({'run_id': 'clinical-' + sha[:16], 'mode': 'curated_clinical',
                         'finished_at': bundle['reviewed_at'], 'label': 'Клинические результаты · проверенные первоисточники',
                         'query': 'Pluvicto rezvilutamide pasritamig', 'results': results})


def select_study(row, study):
    """Apply one coherent trial population to the comparison row."""
    row.update(selected_study=study['id'], patient=study['population'], cohort_group=study['group'])
    row['cohort'] = {**row['cohort'], 'line': study['line'], 'comparator': study['control'], 'biomarker': study['biomarker']}
    row['clinical'] = {**row.get('clinical', {}), 'headline': study['headline'], 'detail': study['efficacy_summary'], 'value': study['numeric_value'],
                       'note': study['limitations'], 'cutoff': study['effects'][0].get('cutoff') if study['id']=='pasritamig-phase1' else None}
    row['safety'] = study['safety']
    row['date_note'] = study['dates']
    row['study_name'] = study['name']
    return row


def effect_text(effect):
    f = lambda v: str(v).replace('.', ',')
    parts = [effect['endpoint']]
    if effect.get('estimate'):
        parts.append(effect['estimate'])
    elif 'median_months' in effect:
        medians = effect['median_months']
        if 'без контроля' in effect.get('analysis', '').lower():
            medians = medians[:1]
        parts.append('медиана ' + ' vs '.join('не достигнута' if v is None else f(v) for v in medians) + ' мес')
    if effect.get('hr') is not None:
        parts.append('HR ' + f(effect['hr']))
    if effect.get('ci'):
        parts.append(f(effect.get('ci_level', 95)) + '% ДИ ' + '–'.join('не оценён' if v is None else f(v) for v in effect['ci']))
    if effect.get('p'):
        parts.append('p: ' + effect['p'])
    if effect.get('cutoff'):
        parts.append('срез ' + effect['cutoff'])
    if effect.get('analysis'):
        parts.append(effect['analysis'])
    return '; '.join(parts)


def study_html(study):
    esc = lambda v: escape(str(v), quote=True)
    sources = {s['id']: s for s in study['sources']}
    items = ''
    for effect in study['effects']:
        source = sources[effect['source']]
        items += '<li>' + esc(effect_text(effect)) + ' <a href="' + esc(source['url']) + '">Источник</a></li>'
    refs = ''.join('<li><a href="' + esc(s['url']) + '">' + esc(s['label']) + '</a> · ' + esc(s['locator']) + '</li>' for s in study['sources'])
    n = ' / '.join(map(str, study['n_randomized'])) if study['n_randomized'] else 'не рандомизировано'
    return ('<section><h2>' + esc(study['product'] + ' · ' + study['name']) + '</h2><p>' + esc(study['population'] + '; ' + study['line']) +
            '</p><p>Лечение: ' + esc(study['treatment']) + '. Контроль: ' + esc(study['control']) + '. N: ' + n +
            '.</p><p>' + esc(study['dates']) + '</p><h3>Эффективность</h3><ul>' + items + '</ul><h3>Безопасность</h3><p><b>' +
            esc(study['safety']['headline']) + '</b></p><p>' + esc(study['safety']['detail']) + '</p><p>' + esc(study['safety']['definition']) +
            '</p><p>Ограничения: ' + esc(study['limitations']) + '</p><ul>' + refs + '</ul></section>')
