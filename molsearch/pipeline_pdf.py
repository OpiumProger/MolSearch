"""Extract explicit columns from text PDFs without confusing targets with assets."""
import io,re
from pypdf import PdfReader

STAGE=re.compile(r'\b(?:Phase\s+[1-4](?:/[1-4])?[ab]?|Registration|Preclinical|Discovery)\b',re.I)

def normalize_label(text):
    label=re.sub(r'^[\s►•]+','',text)
    label=re.sub(r'([A-Z]{1,8}-)\s+(\d)',r'\1\2',label)
    label=re.sub(r'[®™]','',label).strip()
    generic=re.match(r'^[A-Z][A-Z0-9]*(?:TM)?\s*\(([a-z][a-z -]+)\)(.*)$',label)
    if generic:label=generic[1]+generic[2]
    return label


def extract_pdf_pipeline(raw,url,company):
    reader=PdfReader(io.BytesIO(raw))
    if len(reader.pages)>100:raise ValueError('PDF: максимум 100 страниц')
    rows=[]
    for page_number,page in enumerate(reader.pages,1):
        lines=(page.extract_text(extraction_mode='layout') or '').splitlines()
        header=next((i for i,line in enumerate(lines) if all(s in line for s in ('Compound Name','Mechanism of Action','Indication','Phase of'))),None)
        if header is None:continue
        h=lines[header];moa=max(0,h.index('Mechanism of Action')-2);indic=max(moa+1,h.index('Indication')-2)
        discontinued=any('discontinued' in line.lower() for line in lines[:header])
        phase=h.index('Phase of');submission=h.index('Submission Type') if 'Submission Type' in h else phase+22
        stop=next((i for i in range(header+1,len(lines)) if 'Indicates that the project' in lines[i] or 'Regulatory Designations' in lines[i]),len(lines))
        current=None;blocks=[]
        for line in lines[header+1:stop]:
            stage=STAGE.search(line,max(indic,phase-14))
            name=line[:moa].strip()
            if stage and name:
                if current:blocks.append(current)
                parts=list(re.finditer(r'\S.*?(?=\s{3,}|$)',line[:stage.start()].rstrip()))
                if len(parts)>=3:
                    name=parts[0][0];mechanism=parts[1][0];indication=' '.join(p[0] for p in parts[2:]);moa_start=parts[1].start();indic_start=parts[2].start()
                else:mechanism=line[moa:indic].strip();indication=line[indic:stage.start()].strip();moa_start=moa;indic_start=indic
                current={'name':[name],'mechanism':[mechanism],
                    'indication':[indication],'stage':stage[0],'moa_start':moa_start,'indic_start':indic_start,
                    'submission_type':line[stage.end():].strip(),'lines':[line.strip()]}
            elif current and line.strip():
                for part in re.finditer(r'\S.*?(?=\s{3,}|$)',line):
                    field='name' if part.start()<current['moa_start']-4 else 'mechanism' if part.start()<current['indic_start']-4 else 'indication'
                    current[field].append(part[0])
                current['lines'].append(line.strip())
        if current:blocks.append(current)
        notes='\n'.join(line.strip() for line in lines[stop:] if line.strip())[:6000]
        area=next((line.strip() for line in lines[:header] if re.search(r'Oncology|Immunology|Internal Medicine|Vaccines|Anti.Infectives|Rare Disease',line,re.I)),'')
        area=re.sub(r'\s{2,}.*$','',area)
        for b in blocks:
            name=normalize_label(' '.join(filter(None,b['name'])))
            if not name:continue
            mechanism=' '.join(filter(None,b['mechanism']));indication=' '.join(filter(None,b['indication']))
            quote='\n'.join(b['lines'])
            review=None
            if re.search(r'\b(?:Advanced|Non-musc)\s*(?:conjugate)?$',mechanism) or re.match(r'^le Invasive\b',indication):
                review='Граница между механизмом и показанием неоднозначна в текстовом слое PDF. Поля не заполнены; сверьте точную цитату и страницу.'
                mechanism=None;indication=None
            rows.append({'molecule':name,'stage':b['stage'],'mechanism':mechanism,'indication':indication,'submission_type':b['submission_type'],
                'company':company,'source_url':url,'source_page':page_number,'source_area':area,'evidence_quote':quote,
                'page_notes':notes,'stage_note':'Стадия программы по таблице компании; сноски могут уточнять фактическую фазу отдельных исследований.',
                'development_status':'discontinued' if discontinued else 'listed',
                'field_review':review,
                'status':'extracted_unverified','method':'pdf_columns'})
    return rows
