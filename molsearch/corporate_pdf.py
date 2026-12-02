"""Executive PDF for a combined company pipeline screening."""
from pathlib import Path
from html import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet,ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,PageBreak,KeepTogether
from .economics import calculate,RANGES


def make_corporate_pdf(report,path):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 if 'MolSearch' not in pdfmetrics.getRegisteredFontNames():
  fonts=Path('C:/Windows/Fonts');pdfmetrics.registerFont(TTFont('MolSearch',str(fonts/'arial.ttf')));pdfmetrics.registerFont(TTFont('MolSearchBold',str(fonts/'arialbd.ttf')))
  pdfmetrics.registerFontFamily('MolSearch',normal='MolSearch',bold='MolSearchBold')
 styles=getSampleStyleSheet()
 for s in styles.byName.values():s.fontName='MolSearch';s.fontSize=9;s.leading=12;s.spaceAfter=5
 for name,size in [('Title',22),('Heading1',16),('Heading2',11)]:styles[name].fontName='MolSearchBold';styles[name].fontSize=size;styles[name].leading=size+3;styles[name].spaceAfter=7
 styles.add(ParagraphStyle('Small',fontName='MolSearch',fontSize=7.5,leading=9.5,spaceAfter=4,textColor=colors.HexColor('#4c6072')))
 styles.add(ParagraphStyle('Card',fontName='MolSearch',fontSize=8,leading=10,spaceAfter=3))
 esc=lambda s:escape(str(s),quote=True)
 def p(s,style='BodyText'):return Paragraph(esc(s),styles[style])
 def rich(label,s):return Paragraph('<b>'+esc(label)+'</b> '+esc(s),styles['Card'])
 def table(headers,rows,widths):
  t=Table([[p(x,'Small') for x in headers]]+[[p(x,'Small') for x in row] for row in rows],colWidths=widths,repeatRows=1,hAlign='LEFT')
  t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e7eff4')),('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBELOW',(0,0),(-1,-1),.3,colors.HexColor('#cbd8e2')),('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5)]));return t
 def source(label,url):return Paragraph('<link href="'+esc(url)+'" color="#17696b">'+esc(label)+'</link>',styles['Small'])
 top=report['top10'];coverage=report['coverage'];rows=report['rows'];oncology=report.get('scope')=='oncology'
 decision_for=lambda x:(x.get('product_project') or {}).get('decision',x['decision'])
 story=[p('ИЗВАРИНО ФАРМА · ОБЪЕДИНЁННЫЙ КОРПОРАТИВНЫЙ РАДАР','Small'),p('Молекула → продукт: экономика и производство' if report.get('product_focus') else 'Пять компаний: приоритеты и риски','Title'),p(('Фокус: вся онкология, включая онкогематологию' if oncology else 'Фокус: рак предстательной железы')+' · '+report['finished_at'][:10],'Small'),p(report['conclusion']),Spacer(1,8),p('Что проверено','Heading2'),
 p(f"Просмотрены все {coverage['program_rows']} программные строки выбранных источников. В текущий фокус вошло {coverage['in_scope_programs']} строк; после объединения явных синонимов — {coverage['unique_molecules']} молекул/режимов. После проверки показания и роли препарата использовано {coverage['clinical_trials']} исследований; численные результаты доступны для {coverage['numeric_groups']} групп. Остальные строки сохранены в реестре с причиной исключения."),
 table(['Компания','Источник датирован','Строк','Канал получения'],[[s['company'],s.get('source_date') or 'Дата не указана',str(s['rows']),'Прямая HTTPS-загрузка' if s['channel']=='direct_https' else 'Официальный reader-срез 29.11.2026; прямой запрос 403'] for s in report['source_status']],[95,85,42,293]),Spacer(1,8),
 p('Как использовать рейтинг','Heading2'),p('Это очередь получения биологических, производственных и коммерческих данных для продуктового решения. Она не доказывает превосходство разных препаратов и не заменяет решение о лицензировании. У фазы программы компании и результата рандомизированного исследования разные значения.'),
 p('Пайплайны отражают разработки и расширения показаний. Отсутствие уже известного продукта в активном R&D-списке не означает, что он потерял эффективность или коммерческую значимость. Удаление из пайплайна не равно неудаче: причиной может быть одобрение.'),
 p('Канал и полнота','Heading2'),p('Для AstraZeneca прямой доступ ограничен HTTP 403. Использован сохранённый официальный текстовый срез страницы с датой пайплайна 30.10.2026. Последующие обновления повторяют прямой запрос и сохраняют пометку канала; старый срез не выдаётся за новую сетевую загрузку.','Small')]
 if report.get('product_focus'):
  story.extend([PageBreak(),p('От молекулы к продуктовой гипотезе','Heading1'),p(report['product_focus']['objective']),p(report['product_focus']['note'],'Small'),p('Молекула → биологическая ценность → права → технологическая цепочка → себестоимость → цена и объём → решение','Heading2'),p('Две производственные ветки для всех технологий','Heading2'),table(['Вариант','Что требуется для оценки'],[['Собственное производство','CMC и права на технологию; аудит линии, выход годных серий, CAPEX, QC, мощности, сроки запуска и загрузка.'],['CDMO / партнёрский выпуск','Предложение контрагента, минимальная партия, цена выпуска, аванс и роялти, контроль качества, логистика и зависимость от поставщика.']],[135,380]),p('Сопоставлять денежные потоки на одной единице продукта, когорте и горизонте. Права и условия лицензии проверяются для обеих веток. Более дешёвый или выгодный вариант пока не установлен.','Small'),p('Объяснимость оценки','Heading2'),table(['Основание','Максимум','Что означает'],[['Экономика','40','Рыночная цена, спрос, коммерческие предложения и модель денежных потоков.'],['Производство','35','Платформа, права на CMC, выходы, контроль качества, масштабирование и мощности.'],['Биологическая / клиническая основа','25','Механизм, результаты, дизайн доказательств и безопасность.']],[140,55,320]),p('Баллы — полнота досье, не прибыльность и не вероятность успеха. У всех текущих кандидатов права, производственный процесс и фактическая экономика требуют проверки; запуск не обоснован.','Small')])
  for source_item in report['product_focus']['sources']:story.append(source(source_item['label'],source_item['url']))
 story.extend([PageBreak(),p('Короткий список для проработки','Heading1'),table(['№ / молекула','Компании','Решение','Доказательства'],[[str(x['rank'])+'. '+x['name'],', '.join(x['companies']),(x.get('product_project') or {}).get('decision',x['decision']),'Рандомизированные результаты III фазы / контекст' if x['randomized_results'] else 'Численный сигнал; зрелость ограничена' if x['clinical_available'] else 'Результаты требуют получения'] for x in top],[125,100,145,145]),Spacer(1,10),
 p(report.get('strategy_change',report.get('scope_change',{})).get('note',''),'Small'),p(('Новые в топ-10 относительно прежнего отбора РПЖ: '+', '.join(report['scope_change']['new_top10_names'])) if report.get('scope_change') and not report.get('product_focus') else '','Small'),p('Смысл приоритетов','Heading2'),p('Приоритет — проверить лицензию, патенты и бизнес-кейс по конкретному показанию. Условная проработка — сначала закрыть технологический или клинический барьер. «Сначала клиническая проверка» — запросить полный результат и безопасность до оценки сделки.'),
 p('Что может менять место в списке','Heading2'),p('Новые сопоставимые результаты, численные данные безопасности, уточнённая роль молекулы в комбинации, прекращение программы, доступность прав и условия трансфера. Наличие NDA/BLA в иностранном источнике не подтверждает одобрение или доступность продукта в России.')])
 for start,end in [(i,min(i+2,len(top))) for i in range(0,len(top),2)]:
  story.extend([PageBreak(),p(f'Кандидаты {start+1}–{min(end,len(top))}','Heading1')])
  for x in top[start:end]:
   examples=[]
   for prog in x['programs'][:2]:examples.append(prog['company']+' · '+prog['stage']+' · '+str(prog.get('indication') or 'Показание не выделено')[:200])
   block=[p(str(x['rank'])+'. '+x['name']+' · '+(x.get('product_project') or {}).get('decision',x['decision']),'Heading2'),p('Компании: '+', '.join(x['companies'])+'; программ в фокусе: '+str(x['program_count']),'Small'),rich('Текущие программы.','; '.join(examples)),rich('Эффективность.',x['efficacy_summary']),rich('Безопасность.',x['safety_summary']),rich('Экономические риски.',x['economic_risk']),rich('Следующий шаг.',(x.get('product_project') or {}).get('next_step',x['next_step'])),p(x['cohort_warning'],'Small')]
   if x.get('product_project'):
    project=x['product_project'];block.insert(3,rich('Производственная ветка.',project['platform']+'. '+project['route_hypothesis']));block.insert(4,rich('Драйверы себестоимости.',project['cost_drivers']));block.append(p('Полнота досье: '+str(project['readiness_score'])+'/100; экономика '+str(project['score_components'][0]['earned'])+'/40, производство '+str(project['score_components'][1]['earned'])+'/35, биооснова '+str(project['score_components'][2]['earned'])+'/25. Подтверждённой прибыльности и готовности запуска нет.','Small'))
   links=[(s['label'],s['url']) for s in x.get('reviewed_sources',[])[:1]]
   if x['trials']:links.append((x['trials'][0]['nct_id'],x['trials'][0]['url']))
   elif x['publications']:links.append(('PubMed '+str(x['publications'][0]['pmid']),x['publications'][0]['url']))
   if not links:links.append(('Корпоративный источник',x['programs'][0]['source_url']))
   for label,url in list(dict.fromkeys(links))[:2]:block.append(source(label,url))
   block.append(Spacer(1,7));story.append(KeepTogether(block))
 story.extend([PageBreak(),p('Экономика и конкурентные барьеры','Heading1'),p(('Закупочные точки ниже относятся только к РПЖ и не являются ценовыми референсами других опухолей. ' if oncology else '')+report['procurement']['scope'],'Small'),table(['Конкурент РФ','Ориентир за 30 дней','Контракт / дата'],[[x['inn'],f"{x['cost_30_days']:,.0f}".replace(',',' ')+' ₽',x['contract_id']+' · '+x['signed_at']] for x in report['procurement']['records']],[120,120,275]),p('Это отдельные проверенные закупочные точки, не средняя рыночная цена и не доход производителя. Когорты и режимы не взаимозаменяемы автоматически. Для комбинаций учитываются цены партнёрского препарата, тестирования биомаркера и поддержки.','Small'),p('Финансовый порог: пероральный сценарий','Heading2')])
 for record in report['procurement']['records']:
  story.append(source('ЕИС · '+record['inn']+' · '+record['contract_id'],record['source_url']))
 bounds=[]
 for scenario in RANGES:
  inputs={k:v for k,v in scenario.items() if k not in {'id','label'}};result=calculate(inputs)['project']
  bounds.append([scenario['label'],f"{scenario['variable_cost_month']:,.0f}".replace(',',' '),str(scenario['fixed_cost_year']/1000000),str(scenario['initial_investment']/1000000),f"{scenario['channel_discount']*100:g}% / {scenario['royalty_rate']*100:g}%",f"{result['npv_min_month_price_gross']:,.0f}".replace(',',' ')])
 story.extend([p('Общие допущения, не фактические затраты Изварино: 1 000 оплаченных эквивалентов по 180 дней в год; НДС 10%, налог на положительный результат 25%, дисконт 20%, горизонт 5 лет, без задержки запуска. Порог NPV ≥0 показан на 30 дней. Для радиофармпрепаратов и биопрепаратов нужны отдельные модели.','Small'),table(['Сценарий','C / 30 д., ₽','F / год, млн ₽','Вложения, млн ₽','Канал / роялти','Порог, ₽ / 30 д.'],bounds,[75,82,80,80,100,98]),p('Риски сделки','Heading2'),p('Права на территорию РФ и свобода использования; стоимость аванса, роялти и трансфера; сроки и требования регистрации; доступный рынок конкретной когорты и конкурентная цена; биомаркерная диагностика; цепочка API/изотопов; контроль качества, центры введения и логистика. Без этих данных прибыльность отдельных молекул не объявляется установленной.','Small')])
 story.extend([PageBreak(),p('Реестр решений по всем группам в фокусе','Heading1'),table(['Решение по всей выборке','Молекул'],[[decision,str(sum(decision_for(x)==decision for x in rows))] for decision in dict.fromkeys(decision_for(x) for x in rows)],[420,95]) if len(rows)>30 else table(['Молекула / режим','Компании','Решение','Числа / НЯ'],[[x['name'],', '.join(x['companies']),x['decision'],('да' if x['clinical_available'] else 'нет')+' / '+('да' if x['safety_available'] else 'нет')] for x in rows],[140,110,195,70]),Spacer(1,8),p('Полный реестр всех молекул и исходных программ доступен на локальном сайте в JSON и CSV. Здесь приведён топ-10; отсутствие в нём не означает исключение из полного анализа.','Small'),p('След проверки и ограничения','Heading2'),p(report['methodology'],'Small'),p('Ошибки клинических запросов: '+str(len(coverage['clinical_errors']))+'; ошибки поиска публикаций: '+str(len(coverage['publication_errors']))+'. Все ошибки и исходные строки доступны в JSON. Незаполненные результаты не считаются нулевым эффектом. Серьёзные НЯ не равны НЯ ≥3 степени. Автоматическое сравнение не устанавливает причинную безопасность, права или регистрацию.','Small')])
 for s in report['source_status']:story.append(source(s['company']+' · корпоративный первоисточник',s['source_url']))
 def footer(c,d):
  c.saveState();c.setFont('MolSearch',7);c.setFillColor(colors.HexColor('#63778a'));c.drawString(36,22,'MolSearch · пять компаний · предварительная продуктовая проработка');c.drawRightString(A4[0]-36,22,str(d.page));c.restoreState()
 temporary=path.with_suffix('.tmp.pdf');SimpleDocTemplate(str(temporary),pagesize=A4,leftMargin=40,rightMargin=40,topMargin=32,bottomMargin=38,title='Общий радар: пять компаний для Изварино Фарма',author='MolSearch').build(story,onFirstPage=footer,onLaterPages=footer);temporary.replace(path);return path
