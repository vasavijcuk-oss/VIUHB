"""One pooled, chronological classifier per horizon. No private API."""
import os
for key in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS'):
    os.environ[key]='1'
import numpy as np
import futures, feedback, league, hybrid
import json, math, re, threading, time, urllib.error
from stage2 import BINANCE
from brain import now_ms

from concurrent.futures import ThreadPoolExecutor, as_completed
WINDOW={1:1000,3:1000,5:1000}
def aggregate(rows,m,end):
    """Build only complete, aligned candles from closed one-minute bars."""
    start=end-m*60000
    if len(rows)!=m or end%(m*60000) or any(row[0]!=start+i*60000 for i,row in enumerate(rows)):
        return None
    rows=[r for r in rows if r[5]>0] or rows
    return (start,rows[0][1],max(r[2] for r in rows),min(r[3] for r in rows),rows[-1][4],math.fsum(r[5] for r in rows))

def examples(rows,step,returns=False):
    # All features end at i. Target closes at i+1. Discard gaps.
    a=np.asarray(rows,dtype=float)
    t,o,h,l,p,v=a.T
    i=np.arange(24,len(p))
    x=[100*np.log(p[i]/p[i-k]) for k in (1,2,3,6,12,24)]
    for k in (6,24):
        w=np.lib.stride_tricks.sliding_window_view(p,k)[25-k:]
        vol=np.lib.stride_tricks.sliding_window_view(v,k)[25-k:]
        x.extend([100*(p[i]/w.mean(1)-1),100*w.std(1)/w.mean(1),
                  np.log((1+v[i])/(1+vol.mean(1)))])
    x.extend([100*(h[i]-l[i])/p[i],100*(p[i]/o[i]-1),
              (p[i]-l[i])/np.maximum(h[i]-l[i],1e-14),
              np.sin(t[i]*2*np.pi/86400000),np.cos(t[i]*2*np.pi/86400000)])
    X=np.clip(np.column_stack(x),-6,6)
    valid=(t[i]-t[i-24]==24*step)
    keep=valid[:-1] & (np.diff(t[i])==step)
    return X[:-1][keep],(np.diff(p[i])[keep]/p[i[:-1]][keep] if returns else np.diff(p[i])[keep]>0),t[i[1:]][keep],X[-1] if valid[-1] else None

def predict(w,x):
    h=np.tanh(x@w[0]+w[1])
    return h,1/(1+np.exp(-np.clip(h@w[2]+w[3],-30,30)))

def loss(w,x,y):
    p=predict(w,x)[1]
    return float(-np.log(np.where(y,p,1-p)).mean())

def fit(x,y,t,end,span,old):
    # Shared date boundaries prevent future data on other symbols entering training.
    tr=t<=end-span*.35
    te=t>end-span*.20
    va=~(tr|te)
    if min(tr.sum(),va.sum(),te.sum())<32: raise ValueError('Недостатньо історії для трьох періодів')
    rng=np.random.default_rng(end)
    w=[a.copy() for a in old] if old else [rng.normal(0,.18,(x.shape[1],32)),np.zeros(32),rng.normal(0,.08,32),np.zeros(1)]
    xv,yv=x[va],y[va]
    previous=loss(old,xv,yv) if old else None
    best,score=old,previous
    ids=np.flatnonzero(tr)
    for epoch in range(2 if old else 5):
        rng.shuffle(ids)
        for k in range(0,min(len(ids),65536),256):
            j=ids[k:k+256]
            h,p=predict(w,x[j])
            d=(p-y[j])/len(j)
            dh=d[:,None]*w[2]*(1-h*h)
            for a,g in zip(w,(x[j].T@dh,dh.sum(0),h.T@d,d.sum())):
                a-=.035*g
        s=loss(w,xv,yv)
        if score is None or s<score:
            best,score=[a.copy() for a in w],s
    prob=predict(best,x[te])[1]
    return best,dict(train=int(tr.sum()),valid=int(va.sum()),test=int(te.sum()),
        previous=previous,loss=score,updated=best is not old,
        acc=float(((prob>.5)==y[te]).mean()),base=float((y[te]==(y[tr].mean()>.5)).mean()))

class Lab:
    def __init__(self,store,get,stop):
        self.s,self.get,self.stop=store,get,stop
        self.status='Очікування запуску'
        self.error=''
        self.progress=0
        self.total=0
        self.measuring=None
        self.last_cycle=self.s.config().get('cycle14')
        self.active_set=None
        self.context=league.Context()
        self.inputs=({},(0.,0.,0.))
        self.wake=threading.Event()
        self.gate=threading.Lock()
        self.cooldown=0
        self.pool=ThreadPoolExecutor(max_workers=6)
        with store.db() as c:
            feedback.setup(c)
            c.executescript("""
            CREATE TABLE IF NOT EXISTS bars3(s TEXT,m INTEGER,t INTEGER,o REAL,h REAL,l REAL,p REAL,v REAL,PRIMARY KEY(s,m,t));
            CREATE TABLE IF NOT EXISTS net3(m INTEGER PRIMARY KEY,stamp INTEGER,w TEXT);
            CREATE TABLE IF NOT EXISTS runs3(id INTEGER PRIMARY KEY,m INTEGER,info TEXT);
            CREATE TABLE IF NOT EXISTS calls3(s TEXT,m INTEGER,target INTEGER,created INTEGER,p REAL,price REAL,hit INTEGER,move REAL,PRIMARY KEY(s,m,target));
            CREATE INDEX IF NOT EXISTS pending5 ON calls3(s,m,target) WHERE hit IS NULL;
            CREATE INDEX IF NOT EXISTS recent3 ON calls3(created);

            """)
            league.setup(c)
            c.executescript("""
            CREATE TABLE IF NOT EXISTS direction71(m INTEGER PRIMARY KEY,n INTEGER,flat INTEGER,up INTEGER,buy INTEGER,win INTEGER);
            BEGIN IMMEDIATE;
            INSERT OR IGNORE INTO direction71 SELECT m,count(*),sum(move=0),sum(move>0),sum(p>.5),sum(p>.5 AND move>0)
              FROM calls3 WHERE hit IS NOT NULL AND m IN (1,3,5) AND NOT EXISTS(SELECT 1 FROM sqlite_master WHERE name='track71') GROUP BY m;
            CREATE TRIGGER IF NOT EXISTS track71 AFTER UPDATE OF hit ON calls3 WHEN old.hit IS NULL AND new.hit IS NOT NULL BEGIN
              INSERT INTO direction71 VALUES(new.m,1,new.move=0,new.move>0,new.p>.5,new.p>.5 AND new.move>0)
              ON CONFLICT(m) DO UPDATE SET n=n+1,flat=flat+excluded.flat,up=up+excluded.up,buy=buy+excluded.buy,win=win+excluded.win;
            END;
            COMMIT;
            """)
    def check(self):
        c=self.s.config()
        if self.stop.is_set() or not(c['automatic'] and c['internet'] and c['source']=='binance'):
            raise InterruptedError
    def fetch(self,path):
        self.check()
        with self.gate:
            if time.monotonic()<self.cooldown:
                raise ValueError('Пауза після обмеження Binance')
            time.sleep(.065)
        try:
            return json.loads(self.get(BINANCE+path,timeout=12))
        except urllib.error.HTTPError as e:
            if e.code in (418,429): self.cooldown=time.monotonic()+300
            raise
    def universe(self,n):
        info=self.fetch('/exchangeInfo')
        allowed={r['symbol'] for r in info['symbols'] if r['quoteAsset']=='USDT' and r['status']=='TRADING'
          and r.get('contractType')=='PERPETUAL' and re.fullmatch('[A-Z0-9]{2,20}USDT',r['symbol'])
          and r['baseAsset'] not in 'USDC FDUSD USDE TUSD USD1 USDP DAI EUR EURI USDS U FRAX PYUSD XUSD'.split()}
        tick=self.fetch('/ticker/24hr')
        symbols=[r['symbol'] for r in sorted(tick,key=lambda r:float(r['quoteVolume']),reverse=True)
                 if r['symbol'] in allowed and float(r['quoteVolume'])>0][:n]
        if not symbols: raise ValueError('Немає активних пар USDT')
        return symbols
    def sync(self,s,m,end):
        step=m*60000
        start=end-WINDOW[m]*step
        with self.s.db() as c:
            known={r[0] for r in c.execute('SELECT t FROM bars3 WHERE s=? AND m=? AND t>=? AND t<?',(s,m,start,end))}
            if m in (3,5) and end-step not in known:
                minutes=c.execute('SELECT t,o,h,l,p,v FROM bars3 WHERE s=? AND m=1 AND t>=? AND t<? ORDER BY t',(s,end-step,end)).fetchall()
                bar=aggregate(minutes,m,end)
                if bar:
                    c.execute('INSERT OR IGNORE INTO bars3 VALUES(?,?,?,?,?,?,?,?)',(s,m,*bar))
                    known.add(end-step)
        cursor=start
        while cursor<end:
            if cursor in known:
                cursor+=step
                continue
            upper=min(end,cursor+1000*step)
            interval=f'{m}m'
            rows=self.fetch(f'/klines?symbol={s}&interval={interval}&startTime={cursor}&endTime={upper-1}&limit={(upper-cursor)//step}')
            if not isinstance(rows,list): raise ValueError('Некоректна відповідь Binance')
            batch=[]
            for row in rows:
                t=int(row[0])
                o,h,l,p,v=map(float,row[1:6])
                if cursor<=t<upper and t%step==0 and int(row[6])==t+step-1 and all(map(math.isfinite,(o,h,l,p,v))) and 0<l<=min(o,p)<=max(o,p)<=h and v>=0:
                    batch.append((s,m,t,o,h,l,p,v))
            with self.s.db() as c:
                c.executemany('INSERT OR IGNORE INTO bars3 VALUES(?,?,?,?,?,?,?,?)',batch)
            cursor=upper
        with self.s.db() as c:
            c.execute('''UPDATE calls3 SET hit=((calls3.p>0.5)=(b.p>price)),move=b.p/price-1
              FROM bars3 b WHERE calls3.s=? AND calls3.m=? AND hit IS NULL AND b.s=calls3.s AND b.m=calls3.m AND b.t=target''',(s,m))
            return c.execute('SELECT t,o,h,l,p,v FROM bars3 WHERE s=? AND m=? AND t>=? AND t<? ORDER BY t',(s,m,start,end)).fetchall()
    def live_call(self,s,m,end,weights,x,price,inputs):
        # Use only features through the previous close. Timestamp after acquiring the write lock.
        prob=float(predict(weights,x)[1][0])
        with self.s.db() as c:
            c.execute('BEGIN IMMEDIATE')
            stamp=now_ms()
            if c.execute('SELECT 1 FROM calls3 WHERE s=? AND m=? AND target=?',(s,m,end)).fetchone():
                return True
            if not end<=stamp<end+{1:45000,3:60000,5:90000}[m]:
                return False
            feedback.record(c,s,m,end,stamp,prob,price,x,feedback.weights(c,m),inputs)
            return True

    def cycle(self,m,symbols,end):
        step=m*60000
        selection=frozenset(symbols)
        if selection!=self.active_set:
            with self.s.db() as c:
                c.execute('DELETE FROM active8')
                c.executemany('INSERT INTO active8 VALUES(?)',[(s,) for s in selection])
            self.active_set=selection
        with self.s.db() as c:
            ready={a[0] for a in c.execute('SELECT s FROM local8 WHERE m=? AND (seeded>0 OR seen>0)',(m,))}
            row=c.execute('SELECT stamp,w FROM net3 WHERE m=?',(m,)).fetchone()
        if row and row[0]>=end: return
        start=time.monotonic()
        self.measuring=(start,m)
        outcome='Перервано'
        try:
            self.train_cycle(m,symbols,end,step,ready,row)
            outcome='Завершено'
        except InterruptedError:
            outcome='Зупинено'
            raise
        finally:
            self.last_cycle=dict(m=m,seconds=time.monotonic()-start,outcome=outcome)
            self.measuring=None
            self.s.set({'cycle14':self.last_cycle})

    def timer(self):
        active=self.measuring
        return dict(running=bool(active),m=active[1] if active else None,
                    seconds=time.monotonic()-active[0] if active else 0,last=self.last_cycle)

    def train_cycle(self,m,symbols,end,step,ready,row):
        old=[np.array(a) for a in json.loads(row[1])] if row else None
        self.inputs=self.context.before(self.s,end)
        # Issue longer forecasts as each pair arrives, without waiting for any fit.
        early={}
        if m==1:
            with self.s.db() as c:
                for h,raw in c.execute('SELECT m,w FROM net3 WHERE m IN (3,5) AND stamp<?',(end,)):
                    if end%(h*60000)==0:
                        early[h]=[np.array(a) for a in json.loads(raw)]
        sets,latest=[],[]
        self.total=len(symbols)
        self.progress=0
        count=0
        late=0
        jobs={self.pool.submit(self.sync,s,m,end):s for s in symbols}
        for job in as_completed(jobs):
            s=jobs[job]
            self.check()
            self.status=f'{m} хв · {s} · завантаження'
            try: data=job.result()
            except InterruptedError: raise
            except Exception as e:
                if self.cooldown>time.monotonic(): raise
                self.s.log(f'{s} · {m} хв · {e}','warn')
                self.progress+=1
                continue
            self.progress+=1
            if len(data)<100 or data[-1][0]!=end-step: continue
            x,y,t,last=examples(data,step)
            if not len(y) or last is None: continue
            if s not in ready:
                with self.s.db() as c:
                    hybrid.seed(c,s,m,x,y)
                    futures.seed(c,s,m,x,examples(data,step,True)[1])
            if old is not None:
                late+=not self.live_call(s,m,end,old,last,data[-1][4],self.inputs)
            for h,model in early.items():
                sample=data[-25*h:]
                if len(sample)!=25*h or sample[0][0]!=end-25*h*60000:continue
                bars=[aggregate(sample[i:i+h],h,sample[i][0]+h*60000) for i in range(0,len(sample),h)]
                if None in bars:continue
                final=examples(bars,h*60000)[3]
                if final is not None:self.live_call(s,h,end,model,final,bars[-1][4],self.inputs)
            sets.append((x,y,t))
            latest.append((s,last,data[-1][4]))
            count+=len(data)
        with self.s.db() as c: feedback.learn(c,m,now_ms())
        if not sets: raise ValueError('Немає свіжих закритих свічок')
        self.status=f'{m} хв · навчання на {len(sets)} парах'
        w,info=fit(*(np.concatenate(z) for z in zip(*sets)),end,WINDOW[m]*step,old)
        self.check()
        if old is None:
            for s,x,price in latest:
                self.check()
                late+=not self.live_call(s,m,end,w,x,price,self.inputs)
        if late:
            self.s.log(f'{m} хв · пропущено через затримку {late} із {len(latest)}. Спробуй зменшити ліміт пар.','warn')
        stamp=now_ms()
        info.update(issued=len(latest)-late,late=late,m=m,time=stamp,end=end,pairs=len(sets),bars=count)
        with self.s.db() as c:
            c.execute('INSERT OR REPLACE INTO net3 VALUES(?,?,?)',(m,end,json.dumps([v.tolist() for v in w])))
            c.execute('INSERT INTO runs3(m,info) VALUES(?,?)',(m,json.dumps(info)))
    def loop(self):
        expiry=size=0
        symbols=[]
        while not self.stop.is_set():
            wait=10
            try:
                self.check()
                n=self.s.config()['pairs3']
                if now_ms()>=expiry or n!=size:
                    self.status='Відбір пар Binance'
                    symbols=self.universe(n)
                    size=n
                    expiry=now_ms()+86400000
                for m in WINDOW:
                    step=m*60000
                    end=(now_ms()-3000)//step*step
                    if m==1: minute=end
                    self.cycle(m,symbols,end)
                    if now_ms()>=minute+63000: break
                self.error=''
                self.status='Очікування закриття свічки'
                wait=min(30,max(0,(minute+63000-now_ms())/1000))
            except InterruptedError:
                self.status='Пауза · потрібні Binance, інтернет та автонавчання'
            except Exception as e:
                self.error=str(e)[:200]
                self.status='Повтор після паузи'
                self.s.log('Досвід AI · '+self.error,'warn')
                wait=300 if isinstance(e,urllib.error.HTTPError) and e.code in (418,429) else 60
            self.wake.wait(wait)
            self.wake.clear()
    def state(self):
        with self.s.db() as c:
            directions=c.execute("SELECT * FROM direction71").fetchall()
            learned=c.execute("SELECT m,n,errors,base_hits,stamp FROM online6").fetchall()
            runs=[json.loads(r[0]) for r in c.execute('SELECT info FROM runs3 WHERE m IN (1,3,5) ORDER BY id DESC LIMIT 60')]
            stats=c.execute('SELECT m,sum(n),sum(h),sum(total-n) FROM counts7 WHERE m IN (1,3,5) GROUP BY m').fetchall()
            scores=c.execute('SELECT * FROM scores10').fetchall()
            calls=c.execute('SELECT s,m,target,created,p,hit,move,side,down FROM (SELECT * FROM calls3 WHERE m IN (1,3,5) ORDER BY created DESC LIMIT 500) LEFT JOIN decisions10 USING(s,m,target) ORDER BY created DESC,s').fetchall()
            errors=c.execute('SELECT s,m,n,h FROM counts7 WHERE m IN (1,3,5) AND n>0 ORDER BY n-h DESC LIMIT 10').fetchall()
            hour,day=c.execute('SELECT count(CASE WHEN created>=? THEN 1 END),count(*) FROM calls3 WHERE m IN (1,3,5) AND created>=?',(now_ms()-3600000,now_ms()-86400000)).fetchone()
        return dict(scores=scores,directions=directions,learned=learned,hour=hour,day=day,status=self.status,error=self.error,done=self.progress,total=self.total,n=self.s.config()['pairs3'],runs=runs,stats=stats,calls=calls,errors=errors)
