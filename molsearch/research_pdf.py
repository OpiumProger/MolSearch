"""Readable, paginated PDF export with embedded Cyrillic fonts."""
from html import escape
from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether


def make_pdf(report,path):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    font=Path('C:/Windows/Fonts/arial.ttf');bold=Path('C:/Windows/Fonts/arialbd.ttf')
    if not font.exists():
        font=Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf');bold=font.with_name('DejaVuSans-Bold.ttf')
    if 'MolSearch' not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont('MolSearch',str(font)));pdfmetrics.registerFont(TTFont('MolSearchBold',str(bold)))
        pdfmetrics.registerFontFamily('MolSearch',normal='MolSearch',bold='MolSearchBold')
    styles=getSampleStyleSheet()
    for style in styles.byName.values():style.fontName='MolSearch';style.leading=14
    styles['Title'].fontName='MolSearchBold';styles['Title'].fontSize=24;styles['Title'].leading=30
    for name,size in [('Heading1',18),('Heading2',13),('Heading3',10)]:
        styles[name].fontName='MolSearchBold';styles[name].fontSize=size;styles[name].leading=size+5;styles[name].spaceBefore=14;styles[name].spaceAfter=7
    styles.add(ParagraphStyle('Cell',fontName='MolSearch',fontSize=8,leading=11,spaceAfter=3))
    styles.add(ParagraphStyle('SmallMS',fontName='MolSearch',fontSize=8,leading=11,textColor=colors.HexColor('#56697a'),spaceAfter=7))
    def text(value):return 'не указано' if value is None else str(value)
    def para(value,style='BodyText'):return Paragraph(escape(text(value)).replace('\n','<br/>'),styles[style])
    def money(v):return 'не достигается' if v is None else f'{v:,.0f}'.replace(',',' ')+' ₽'
    def table(headers,rows,widths):
        data=[[para(x,'Cell') for x in headers]]+[[para(x,'Cell') for x in row] for row in rows]
        t=Table(data,colWidths=widths,repeatRows=1,hAlign='LEFT')
        t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e9eff4')),('VALIGN',(0,0),(-1,-1),'TOP'),
          ('LINEBELOW',(0,0),(-1,0),.7,colors.HexColor('#b8c7d3')),('LINEBELOW',(0,1),(-1,-1),.3,colors.HexColor('#dce3e8')),
          ('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7),('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7)]))
        return t
    def fraction(g,stem):
        a,n=g.get(stem+'NumAffected'),g.get(stem+'NumAtRisk')
        if a is None or n is None:return 'не указано'
        return f'{a}/{n}'+(f' ({100*a/n:.1f}%)' if n else '')
    story=[para('ИЗВАРИНО ФАРМА · АВТОМАТИЧЕСКИЙ РАДАР','SmallMS'),para('Клинические результаты и экономика молекул','Title'),
           para('Дата сбора: '+report.get('finished_at',report.get('created_at','')),'SmallMS'),
           para('Кастомная молекула: '+report.get('molecule','') if report['mode']=='custom' else 'Автоматический отбор из реестровой выборки','Heading2'),
           para('Заболевание / запрос: '+(report.get('condition') or 'все показания')),
           para(report.get('conclusion','')),
           para(report.get('methodology','')),
           para(report.get('scope_note',''),'SmallMS')]
    story.append(para('Сравнение для продуктовой проработки','Heading2'))
    story.append(table(['Молекула','Основание / действие','Эффективность и безопасность'],[
        [r['name'],r['action'],('Есть численные результаты' if r['clinical_available'] else 'Численные результаты не подтверждены')+'; '+('есть показатели безопасности' if r['safety_available'] else 'безопасность не извлечена')]
        for r in report.get('rows',[])],[105,200,210]))
    story.extend([Spacer(1,12),para('Приоритет означает очередность проверки, не клиническое превосходство, вероятность успеха или разрешение инвестировать. Когорты, режимы, контроль и определения исходов различаются. Неизвестная цена или затраты не превращаются в реальные данные компании.','SmallMS')])
    if report.get('procurement'):
        story.append(KeepTogether([para('Ориентиры закупочных цен конкурентов РФ','Heading2'),para(report['procurement']['scope'],'SmallMS'),
                      table(['Препарат','30 дней','180 дней','Контракт'],[[r['inn'],money(r['cost_30_days']),money(r['cost_180_days']),r['contract_id']] for r in report['procurement']['records']],[115,100,100,200]),
                      para(report['procurement']['clinical_caveat'],'SmallMS')]))
    for source in report.get('company_sources',[]):story.append(Paragraph('<link href="'+escape(source['url'],quote=True)+'" color="#17686a">Публичный профиль компании: '+escape(source.get('title','Изварино Фарма'))+'</link>',styles['SmallMS']))
    for row in report.get('rows',[]):
        story.extend([PageBreak(),para(str(row.get('rank',''))+'. '+row['name'],'Heading1'),para(row['action'],'Heading2'),para(row['industrial_fit']),
                      para('Основания отбора: '+'; '.join(row['selection_reasons'])),para(row['selection_note'],'SmallMS'),
                      para('Баллы полноты доказательств: '+str(row['evidence_score'])+'/85. '+row['evidence_score_note'],'SmallMS')])
        if row.get('effect_signal'):story.append(para(row['effect_signal']['note'],'SmallMS'))
        for curated in row.get('curated_studies',[])[:2]:
            story.extend([para('Ранее проверенная клиническая выписка: '+curated['name'],'Heading2'),para(curated['headline']),
                          para(curated['efficacy_summary']),para(curated['safety']['headline']),para(curated['safety']['detail']),para(curated['limitations'],'SmallMS')])
            for s in curated['sources'][:2]:
                story.append(Paragraph('<link href="'+escape(s['url'],quote=True)+'" color="#17686a">'+escape(s['label'])+'</link>',styles['SmallMS']))
        trials=[t for t in row['trials'] if t['has_results']][:2]
        if not trials:story.append(para('В полученной выборке опубликованные таблицы результатов ClinicalTrials.gov не найдены. Это не означает отсутствие результатов в мировой литературе.'))
        for trial in trials:
            story.extend([para(trial['nct_id']+' · '+trial['title'],'Heading2'),para('Когорта: '+'; '.join(trial['conditions'])),
                          para('Фазы: '+', '.join(trial['phases'])+'; рандомизация: '+text(trial['allocation'])+'; статус: '+text(trial['status']),'SmallMS'),
                          para('Результаты опубликованы: '+text(trial['results_posted_at'])+'; запись обновлена: '+text(trial['updated_at']),'SmallMS'),
                          para(trial['limitation'],'SmallMS')])
            for outcome in trial['outcomes'][:3]:
                story.extend([para(outcome['title'],'Heading3'),para('Параметр: '+text(outcome['parameter'])+'; единицы: '+text(outcome['units'])+'; окно: '+text(outcome['timeframe']),'SmallMS')])
                values=[]
                for v in outcome['values'][:8]:
                    denominator='; '.join(text(d['value'])+' '+text(d['units']) for d in v['denominators'])
                    context=' / '.join(str(x) for x in [v.get('class'),v.get('category')] if x)
                    value=text(v['value'])+(' ['+text(v['lower'])+'; '+text(v['upper'])+']' if v['lower'] is not None or v['upper'] is not None else '')
                    values.append([v['group'],value,denominator or 'не указано',context or v.get('comment') or '—'])
                story.append(table(['Группа / режим','Значение [границы]','Знаменатель','Контекст'],values,[165,90,95,165]))
                for a in outcome['analyses'][:2]:
                    story.append(para(text(a.get('paramType'))+': '+text(a.get('paramValue'))+'; '+text(a.get('ciPctValue'))+'% ДИ '+text(a.get('ciLowerLimit'))+' — '+text(a.get('ciUpperLimit'))+'; p='+text(a.get('pValue')),'SmallMS'))
            story.extend([para('Безопасность','Heading3'),para('Окно наблюдения: '+text(trial['safety_timeframe']),'SmallMS'),para(trial['safety_note'],'SmallMS')])
            if trial['safety']:story.append(table(['Группа','Серьёзные НЯ','Все смерти'],[[g['title'],fraction(g,'serious'),fraction(g,'deaths')] for g in trial['safety'][:12]],[255,130,130]))
            else:story.append(para('Таблица нежелательных явлений в полученном ответе отсутствует.'))
            ev=trial['evidence'];story.append(Paragraph('<link href="'+escape(trial['url'],quote=True)+'" color="#17686a">Первоисточник '+trial['nct_id']+'</link>',styles['SmallMS']))
            story.append(para('SHA-256 ответа: '+text(ev.get('sha256'))+' · получен '+text(ev.get('retrieved_at')),'SmallMS'))
        if row['publications']:
            story.append(para('Найденные публикации','Heading2'))
            for paper in row['publications']:
                story.append(Paragraph('<link href="'+escape(paper['url'],quote=True)+'" color="#17686a">'+escape(text(paper['title']))+'</link> · '+escape(text(paper['year'])),styles['SmallMS']))
                if paper['excerpt']:story.extend([para('Фрагмент аннотации: «'+paper['excerpt']+'»','SmallMS'),para(paper['note'],'SmallMS')])
        economy=row['economy'];story.extend([para('Экономика и коммерческие риски','Heading2'),para(economy['basis']),para('Единица: '+economy['unit']+'. '+economy['course'],'SmallMS')])
        if economy.get('model_status')=='template':story.append(para('Модель не настроена под молекулу. Ниже — обратный расчёт порога цены при общих допущениях, а не закупочная цена или прогноз прибыли.','SmallMS'))
        p=economy['result']['inputs'];story.append(para('Допущения: затраты / единицу '+money(p['variable_cost_unit']+p['logistics_cost_unit'])+'; постоянные / год '+money(p['fixed_cost_year'])+'; вложения '+money(p['initial_investment'])+'; единиц / курс '+str(p['units_per_course'])+'; канал '+str(p['channel_discount']*100)+'%; роялти '+str(p['royalty_rate']*100)+'%; НДС '+str(p['vat_rate']*100)+'%; налог '+str(p['profit_tax_rate']*100)+'%; дисконт '+str(p['discount_rate']*100)+'%; горизонт '+str(p['horizon_years'])+' лет; задержка '+str(p['launch_delay_years'])+' лет.','SmallMS'))
        story.append(table(['Оплаченных курсов / год','Цена единицы для NPV ≥0'],[[str(t['courses']),money(t['price_unit_floor'])] for t in economy['thresholds']],[255,260]))
        if economy.get('scenarios'):story.append(table(['Сценарий затрат','NPV при цене-допущении','Порог курсов / год'],[[s['label'],money(s['project']['npv']),text(s['project']['npv_break_even_courses'])] for s in economy['scenarios']],[165,175,175]))
        story.append(para('Налог упрощённо начисляется на положительный годовой операционный результат. Не учтены оборотный капитал, финансирование, налоговые вычеты, вероятность клинической неудачи и юридическая доступность прав.','SmallMS'))
        for risk in row['risks']:story.append(para('• '+risk,'SmallMS'))
        for error in row.get('errors',[]):story.append(para('Ограничение сбора: '+error,'SmallMS'))
    def footer(canvas,doc):
        canvas.saveState();canvas.setFont('MolSearch',8);canvas.setFillColor(colors.HexColor('#667b8b'))
        canvas.drawString(40,25,'MolSearch · Изварино Фарма · сценарный аналитический отчёт');canvas.drawRightString(A4[0]-40,25,str(doc.page));canvas.restoreState()
    temp=path.with_suffix('.tmp.pdf')
    doc=SimpleDocTemplate(str(temp),pagesize=A4,rightMargin=40,leftMargin=40,topMargin=35,bottomMargin=45,title='Молекулы для Изварино Фарма',author='MolSearch')
    doc.build(story,onFirstPage=footer,onLaterPages=footer);temp.replace(path)
    return path
