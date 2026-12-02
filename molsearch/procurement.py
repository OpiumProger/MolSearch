"""Bounded, daily refresh of monitored EIS contract specifications."""
import copy
import hashlib
import json
import re
import threading
from datetime import datetime, timezone
from decimal import Decimal
from html.parser import HTMLParser
from urllib.request import Request, urlopen
from .core import ROOT


def now():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    tmp.replace(path)


class Rows(HTMLParser):
    def __init__(self):
        super().__init__(); self.rows=[]; self.cells=None; self.cell=None
    def handle_starttag(self, tag, attrs):
        if tag=='tr': self.cells=[]
        if tag in ('td','th') and self.cells is not None: self.cell=[]
    def handle_data(self, data):
        if self.cell is not None: self.cell.append(data)
    def handle_endtag(self, tag):
        if tag in ('td','th') and self.cell is not None:
            self.cells.append(' '.join(' '.join(self.cell).split())); self.cell=None
        if tag=='tr' and self.cells is not None:
            self.rows.append(self.cells); self.cells=None


def number(text):
    return Decimal(text.replace(' ','').replace('\xa0','').replace(',','.'))


def parse_specification(raw, seed):
    parser=Rows(); parser.feed(raw.decode('utf-8-sig'))
    if not any(any(seed['brand'].casefold()==cell.casefold() for cell in row) for row in parser.rows):
        raise ValueError('Торговое наименование изменилось или не подтверждено')
    detail_strengths=[]
    for row in parser.rows:
        text=' '.join(row)
        if seed['inn'].casefold() in text.casefold():
            detail_strengths.extend(re.findall(r'Дозировка:\s*(\d+(?:[,.]\d+)?)\s*мг\b',text,re.I))
    matches=[]
    for cells in parser.rows:
        if len(cells)!=7 or seed['inn'].casefold() not in cells[1].casefold(): continue
        strength=re.search(r'(?<![\d.,])'+str(seed['strength_mg'])+r'\s*мг\b',cells[1],re.I)
        if not strength and not (len(detail_strengths)==1 and number(detail_strengths[0])==seed['strength_mg']): continue
        quantity=re.fullmatch(r'([\d\s,.]+)\s+ШТ\s*\('+seed['form']+r'\)',cells[4],re.I)
        price=re.fullmatch(r'[\d\s]+,\d{2}',cells[5])
        total=re.fullmatch(r'([\d\s]+,\d{2})\s+Ставка НДС:\s*(\d+(?:[,.]\d+)?)%',cells[6])
        if not (quantity and price and total): continue
        q,p,t=number(quantity[1]),number(price[0]),number(total[1])
        if min(q,p,t)<=0 or abs(q*p-t)>Decimal('.01'): continue
        matches.append(dict(quantity_units=float(q),unit_price_rub=float(p),contract_total_rub=float(t),vat_rate=float(number(total[2])/100)))
    if len(matches)!=1: raise ValueError('Спецификация неоднозначна или изменилась: нужна проверка МНН, дозировки, единицы и суммы')
    return matches[0]


def fetch(url):
    req=Request(url,headers={'User-Agent':'MolSearch procurement monitor/2.6'})
    with urlopen(req,timeout=12) as response:
        raw=response.read(3_000_001)
    if len(raw)>3_000_000: raise ValueError('Слишком большая спецификация')
    return raw


def dataset(state=None):
    path=state/'procurement-live.json' if state is not None else None
    return json.loads((path if path is not None and path.exists() else ROOT/'data'/'procurement-prices.json').read_text('utf-8'))


class Monitor:
    def __init__(self,state,fetcher=fetch):
        self.state=state; self.fetcher=fetcher; self.lock=threading.Lock(); self.stop=threading.Event()
    def status(self):
        path=self.state/'procurement-status.json'
        return json.loads(path.read_text('utf-8')) if path.exists() else {'status':'bundled','message':'Используются сохранённые проверенные спецификации ЕИС'}
    def refresh(self):
        if not self.lock.acquire(False): return self.status()
        try:
            prior=self.status(); started=now()
            atomic_json(self.state/'procurement-status.json',{**prior,'status':'running','last_attempt':started})
            data=copy.deepcopy(dataset(self.state)); results=[]
            for row in data['records']:
                if self.stop.is_set(): break
                try:
                    raw=self.fetcher(row['source_url']); values=parse_specification(raw,row)
                    sha=hashlib.sha256(raw).hexdigest(); target=self.state/'procurement-evidence'/(sha+'.html')
                    target.parent.mkdir(parents=True,exist_ok=True); target.write_bytes(raw)
                    row.update(values,sha256=sha,raw_file=str(target),last_verified_at=now())
                    results.append({'contract_id':row['contract_id'],'ok':True,'verified_at':row['last_verified_at']})
                except Exception as exc:
                    results.append({'contract_id':row['contract_id'],'ok':False,'error':str(exc)[:250]})
            successes=sum(x['ok'] for x in results)
            if successes: atomic_json(self.state/'procurement-live.json',data)
            status={'status':'ok' if successes==len(data['records']) else 'partial' if successes else 'error',
                    'last_attempt':started,'finished_at':now(),'last_success':now() if successes else prior.get('last_success'),
                    'results':results,'interval_hours':24,'coverage':'Перепроверка отслеживаемых контрактов; не поиск всех новых закупок РФ.'}
            atomic_json(self.state/'procurement-status.json',status)
            return status
        finally: self.lock.release()
    def trigger(self):
        threading.Thread(target=self.refresh,daemon=True).start()
    def start(self):
        def loop():
            while not self.stop.is_set():
                stamp=self.status().get('last_attempt')
                if not stamp or (datetime.now(timezone.utc)-datetime.fromisoformat(stamp)).total_seconds()>=86400:
                    self.refresh()
                self.stop.wait(60)
        threading.Thread(target=loop,daemon=True).start()
