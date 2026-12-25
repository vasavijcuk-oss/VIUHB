"""Public market feed and persistent prospective prediction / feedback ledger."""
import json, math, time, urllib.parse
from brain import HOUR, SYMBOLS, now_ms, predict_latest, stable_id

BINANCE='https://fapi.binance.com/fapi/v1'
QUOTE_SECONDS=20
STALE_MS=90_000

def market_url(endpoint, **params):
    return BINANCE+endpoint+'?'+urllib.parse.urlencode(params)

def ticker(raw,symbol,received=None):
    received=now_ms() if received is None else received
    if not isinstance(raw,dict) or raw.get('symbol')!=symbol: raise ValueError('Binance: невірна пара')
    price,vol,quote_vol,change=[float(raw[k]) for k in ('lastPrice','volume','quoteVolume','priceChangePercent')]
    ts=int(raw['closeTime'])
    if not all(math.isfinite(x) for x in (price,vol,quote_vol,change)) or price<=0 or min(vol,quote_vol)<0 or not 0<ts<=received+STALE_MS:
        raise ValueError('Binance: некоректна котировка')
    return dict(symbol=symbol,price=price,volume=vol,quote_volume=quote_vol,change=change,exchange_time=ts,received=received)

def quote_fresh(q, at=None):
    at=now_ms() if at is None else at
    return bool(q and 0<=at-q['received']<=STALE_MS and -STALE_MS<=at-q['exchange_time']<=STALE_MS)

def closed_candles(raw,symbol,at=None):
    at=now_ms() if at is None else at
    if not isinstance(raw,list) or not raw: raise ValueError('Binance не повернув свічки')
    rows=[]; current=None
    for x in raw:
        if not isinstance(x,list) or len(x)<7: raise ValueError('Некоректна відповідь свічок')
        t=int(x[0]); end=int(x[6])
        if t%HOUR or end!=t+HOUR-1: raise ValueError('Некоректний час свічки')
        o,h,l,c,v=map(float,x[1:6])
        if not all(math.isfinite(z) for z in (o,h,l,c,v)) or min(o,h,l,c)<=0 or v<0 or l>min(o,c) or h<max(o,c): raise ValueError('Некоректна свічка')
        row=dict(source='binance',symbol=symbol,t=t,o=o,h=h,l=l,c=c,v=v)
        if end<at: rows.append(row)
        elif t<=at<=end: current=row
    return rows,current

def init_memory(c):
    c.executescript('''
    CREATE TABLE IF NOT EXISTS runtime(k TEXT PRIMARY KEY, payload TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS quotes(symbol TEXT PRIMARY KEY,payload TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS questions(id TEXT PRIMARY KEY,created INTEGER NOT NULL, payload TEXT NOT NULL);
    ''')

def encode(x): return json.dumps(x,ensure_ascii=False,allow_nan=False)

class Memory:
    def __init__(self,store): self.s=store
    def get(self,k,default=None):
        with self.s.db() as c: row=c.execute('SELECT payload FROM runtime WHERE k=?',(k,)).fetchone()
        return json.loads(row[0]) if row else default
    def put(self,k,value):
        with self.s.db() as c: c.execute('INSERT OR REPLACE INTO runtime VALUES(?,?)',(k,encode(value)))
    def quote(self,symbol):
        with self.s.db() as c: row=c.execute('SELECT payload FROM quotes WHERE symbol=?',(symbol,)).fetchone()
        return json.loads(row[0]) if row else None
    def save_quote(self,q):
        with self.s.db() as c: c.execute('INSERT OR REPLACE INTO quotes VALUES(?,?)',(q['symbol'],encode(q)))
    def question(self,id,kind,text):
        p=dict(id=id,kind=kind,text=text,answer=None,created=now_ms())
        with self.s.db() as c: c.execute('INSERT OR IGNORE INTO questions VALUES(?,?,?)',(id,p['created'],encode(p)))
    def questions(self):
        with self.s.db() as c: rows=[json.loads(r[0]) for r in c.execute('SELECT payload FROM questions ORDER BY created DESC')]
        return dict(pending=[p for p in rows if p['answer'] is None][:10],answered=[p for p in rows if p['answer'] is not None][:20],total=len(rows),answered_count=sum(p['answer'] is not None for p in rows))
    def reply(self,id,answer):
        if not isinstance(id,str) or not isinstance(answer,str) or not answer.strip() or len(answer)>1500: raise ValueError('Введи відповідь до 1500 символів.')
        with self.s.db() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT payload FROM questions WHERE id=?',(id,)).fetchone()
            if not row: raise ValueError('Запитання не знайдено.')
            p=json.loads(row[0])
            if p['answer'] is not None: raise ValueError('Відповідь уже збережена.')
            p.update(answer=answer.strip(),answered=now_ms())
            c.execute('UPDATE questions SET payload=? WHERE id=?',(encode(p),id))
        self.s.log('Відповідь користувача збережено в локальній пам’яті.')
        return p
