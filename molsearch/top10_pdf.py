"""Four-page executive brief after whole-universe screening."""
from pathlib import Path
from html import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet,ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,PageBreak,KeepTogether
from .economics import calculate, RANGES


def make_top10_pdf(report,path):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    if 'MolSearch' not in pdfmetrics.getRegisteredFontNames():
        base=Path('C:/Windows/Fonts')
        normal=base/'arial.ttf';bold=base/'arialbd.ttf'
        if not normal.exists():normal=Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf');bold=normal.with_name('DejaVuSans-Bold.ttf')
        pdfmetrics.registerFont(TTFont('MolSearch',str(normal)));pdfmetrics.registerFont(TTFont('MolSearchBold',str(bold)))
        pdfmetrics.registerFontFamily('MolSearch',normal='MolSearch',bold='MolSearchBold')
    styles=getSampleStyleSheet()
    for s in styles.byName.values():s.fontName='MolSearch';s.fontSize=9;s.leading=12
    for name,size in [('Title',23),('Heading1',17),('Heading2',11)]:
        styles[name].fontName='MolSearchBold';styles[name].fontSize=size;styles[name].leading=size+4;styles[name].spaceAfter=8
    styles.add(ParagraphStyle('MSsmall',fontName='MolSearch',fontSize=7.7,leading=10,textColor=colors.HexColor('#4e6374'),spaceAfter=4))
    styles.add(ParagraphStyle('MScard',fontName='MolSearch',fontSize=8.1,leading=10,spaceAfter=2))
    styles.add(ParagraphStyle('MScardTitle',fontName='MolSearchBold',fontSize=10.5,leading=13,spaceAfter=5))
    styles.add(ParagraphStyle('MScardSource',fontName='MolSearch',fontSize=7.2,leading=9,spaceAfter=3))
    esc=lambda v:escape(str(v),quote=True)
    def p(v,style='BodyText'):return Paragraph(esc(v),styles[style])
    def rich(label,value):return Paragraph('<b>'+esc(label)+'</b> '+esc(value),styles['MScard'])
    def table(headers,rows,widths):
        data=[[p(x,'MSsmall') for x in headers]]+[[p(x,'MSsmall') for x in row] for row in rows]
        t=Table(data,colWidths=widths,repeatRows=1,hAlign='LEFT')
        t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e8f0f5')),('VALIGN',(0,0),(-1,-1),'TOP'),
            ('LINEBELOW',(0,0),(-1,-1),.3,colors.HexColor('#d2dde5')),('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5)]))
        return t
    coverage=report['coverage'];rows=report['rows']
    story=[p('ИЗВАРИНО ФАРМА · ПРОДУКТОВЫЙ РАДАР','MSsmall'),p('Топ-10 для проработки','Title'),
        p('По всему найденному списку · '+report['finished_at'][:10],'MSsmall'),
        p(report['conclusion']),Spacer(1,9),
        p('Охват и качество отбора','Heading2'),
        p(f"Проверены {coverage['audited_names']} из {coverage['input_names']} исходных названий. После объединения подтверждённых синонимов и дозовых вариантов: {coverage.get('canonical_from_input',coverage['canonical_groups'])} групп из исходного списка. Дополнительный контекст: "+(', '.join(coverage['extra_dossier_context']) or 'нет')+f". Полные записи исследований: {coverage['retrieved_trials']}/{coverage['requested_trials']}. Групп с численными результатами: {coverage['groups_with_numeric_results']}. Допущено к сравнению новых направлений: {coverage['eligible_groups']}.", 'MSsmall'),
        p('Здесь ранжируется очередность продуктовой проверки. Эффективность из разных когорт и исследований не сравнивается напрямую. Права и регистрация РФ не подтверждены автоматически.','MSsmall'),
        table(['№ / молекула','Решение','Следующий шаг'],[[str(r['rank'])+'. '+r['name'],r['decision'],r['next_step']] for r in rows],[125,135,255]),
        Spacer(1,8),p('Как читать решения','Heading2'),
        p('Приоритетная проработка — собрать бизнес-кейс и проверить права. Условная проработка — сначала снять клинический или технологический барьер. Резерв — удерживать контакт с разработчиком, не закладывая неподтверждённый эффект в инвестиционный расчёт.','MSsmall')]
    changes=report.get('changes',{})
    if changes:
        story.extend([Spacer(1,5),p('Что изменилось с прошлого анализа','Heading2'),
            p('База: '+str(changes.get('baseline_finished_at','не выбрана'))[:10]+'. '+changes.get('summary',''),'MSsmall')])
    for start in (0,5):
        story.extend([PageBreak(),p('Кандидаты '+str(start+1)+'–'+str(min(start+5,len(rows))),'Heading1')])
        for r in rows[start:start+5]:
            sources=[]
            sources.extend((s['label'],s['url']) for s in r.get('reviewed_sources',[])[:1])
            if r['curated_studies']:
                s=next((s for s in r['curated_studies'] if s['phase']=='III'),r['curated_studies'][0]);sources.extend((v['label'],v['url']) for v in s['sources'][:2])
            trials=[t for t in r['trials'] if t['has_results'] and t['efficacy_count']]
            if not trials:trials=r['trials'][:1]
            sources.extend((t['nct_id'],t['url']) for t in trials[:1])
            if not sources and r['publications']:sources.append(('PubMed '+str(r['publications'][0]['pmid']),r['publications'][0]['url']))
            unique_sources=[];seen=set()
            for label,url in sources:
                if url not in seen:unique_sources.append((label,url));seen.add(url)
            links=' · '.join('<link href="'+esc(url)+'" color="#17686a">'+esc(label)+'</link>' for label,url in unique_sources[:2])
            card=[p(str(r['rank'])+'. '+r['name']+' · '+r['decision'],'MScardTitle'),
                  rich('Эффективность.',r['efficacy_summary']),rich('Безопасность.',r['safety_summary']),
                  rich('Экономические риски.',r['economic_risk']),rich('Вывод.',r['next_step']),
                  Paragraph(links or 'В выборке нет пригодного первоисточника результата.',styles['MScardSource']),Spacer(1,4)]
            story.append(KeepTogether(card))
    story.extend([PageBreak(),p('Экономика, ограничения и след проверки','Heading1'),
        p('Подтверждённые ориентиры закупок РФ','Heading2'),p(report['procurement']['scope'],'MSsmall'),
        table(['МНН','30 дней лечения','Контракт / дата'],[[r['inn'],f"{r['cost_30_days']:,.0f}".replace(',',' ')+' ₽',r['contract_id']+' / '+r['signed_at']] for r in report['procurement']['records']],[130,110,275]),
        p('Эти препараты относятся к разным нишам. Контрактная цена не равна доходу производителя, не доказывает взаимозаменяемость и не является ценой нового кандидата.','MSsmall'),
        p('Общий финансовый порог для перорального сценария','Heading2')])
    result=calculate();proj=result['project']
    story.append(p('Иллюстрация, не себестоимость Изварино: 15 тыс. ₽ за 30 дней переменных затрат, 40 млн ₽ постоянных в год, 150 млн ₽ стартовых вложений; канал 15%, роялти 10%, НДС 10%, налог на положительный результат 25%, дисконт 20%, горизонт 5 лет, без задержки. Объём 1 000 оплаченных эквивалентов по 180 дней в год. Для NPV ≥0 цена 30 дней должна быть не ниже '+f"{proj['npv_min_month_price_gross']:,.0f}".replace(',',' ')+' ₽. Радиофарм- и биопроекты требуют отдельных затрат и единиц расчёта.','MSsmall'))
    bounds=[]
    for scenario in RANGES:
        inputs={k:v for k,v in scenario.items() if k not in {'id','label'}}
        floor=calculate(inputs)['project']['npv_min_month_price_gross']
        bounds.append([scenario['label'],f"{scenario['variable_cost_month']:,.0f}".replace(',',' '),
            f"{scenario['fixed_cost_year']/1000000:g}",f"{scenario['initial_investment']/1000000:g}",
            f"{scenario['channel_discount']*100:g}% / {scenario['royalty_rate']*100:g}%",f"{floor:,.0f}".replace(',',' ')+' ₽'])
    story.append(table(['Затраты','Переменные / 30 д., ₽','Постоянные / год, млн ₽','Вложения, млн ₽','Канал / роялти','Порог цены / 30 дней'],bounds,[85,80,70,65,90,125]))
    story.append(p('Остальные условия совпадают с базой выше. Это общий финансовый барьер, а не оценка фактической прибыльности каждой молекулы.','MSsmall'))
    story.extend([p('Что проверить перед сделкой','Heading2'),p('1. Территориальные права и патенты РФ. 2. Показание, биомаркер, линия, компаратор и зрелость OS/PFS. 3. Безопасность с сопоставимым окном и знаменателями. 4. Трансфер, API/изотопы, контроль качества и клиническая инфраструктура. 5. Доступный рынок, тендерная цена, лицензия, роялти, расходы и задержка запуска.','MSsmall'),
        p('Границы анализа','Heading2'),p(report['scope_note'],'MSsmall'),
        p('В полном реестре сохранено решение по каждой исходной строке, причины исключения, синонимы, исходы, источники и ошибки. Короткие карточки дополнены проверенным контекстом первичных публикаций и инструкций (26.11.2026), со ссылками. Поздняя фаза сама по себе не подтверждает эффект. Серьёзные НЯ не равны НЯ ≥3 степени; все смерти не равны лекарственно обусловленной летальности.','MSsmall'),
        p('Неуспешно загруженных исследований: '+str(len(coverage['missing_trials']))+'; ошибок поиска публикаций/выгрузок: '+str(len(coverage['publication_errors']))+'. Записи по другим опухолям, исключённые из оценки РПЖ: '+str(len(coverage.get('other_indication_trials_not_used',[])))+'; многоопухолевые протоколы с ограниченной интерпретацией: '+str(len(coverage.get('mixed_cancer_trials',[])))+'.','MSsmall')])
    for r in report['procurement']['records']:
        story.append(Paragraph('<link href="'+esc(r['source_url'])+'" color="#17686a">ЕИС: '+esc(r['inn'])+' · '+esc(r['contract_id'])+'</link>',styles['MSsmall']))
    def footer(canvas,doc):
        canvas.saveState();canvas.setFont('MolSearch',7.5);canvas.setFillColor(colors.HexColor('#617687'))
        canvas.drawString(36,23,'MolSearch · весь найденный список · предварительная продуктовая оценка');canvas.drawRightString(A4[0]-36,23,str(doc.page));canvas.restoreState()
    temp=path.with_suffix('.tmp.pdf')
    SimpleDocTemplate(str(temp),pagesize=A4,leftMargin=40,rightMargin=40,topMargin=33,bottomMargin=38,
        title='Топ-10 молекул для Изварино Фарма',author='MolSearch').build(story,onFirstPage=footer,onLaterPages=footer)
    temp.replace(path);return path
