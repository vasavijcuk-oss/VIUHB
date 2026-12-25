"""Forward-scored models. No online model receives labels from the historical test."""
import json, math, time, urllib.error
from datetime import datetime,timedelta
from collections import defaultdict
import numpy as np
from brain import now_ms
from stage2 import BINANCE

NAMES=['Базова мережа','Поправка V6','Швидка регресія','Режим ринку','Довга пам’ять']
# Fixed projection, learned output layer. The seed is part of the persisted format.
PROJ=np.random.default_rng(701).normal(0,.45,(24,48))
def setup(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS pending7(s TEXT,m INTEGER,target INTEGER,x BLOB,probs BLOB,reg INTEGER,chosen INTEGER,PRIMARY KEY(s,m,target));
    CREATE INDEX IF NOT EXISTS queue7 ON pending7(m,target);
    CREATE TABLE IF NOT EXISTS model7(m INTEGER PRIMARY KEY,state TEXT);
    CREATE TABLE IF NOT EXISTS replay7(m INTEGER,slot INTEGER,x BLOB,y INTEGER,hard INTEGER,PRIMARY KEY(m,slot));
    CREATE TABLE IF NOT EXISTS scores7(day TEXT,m INTEGER,k INTEGER,n INTEGER,h INTEGER,b REAL,PRIMARY KEY(day,m,k));
    CREATE TABLE IF NOT EXISTS pairs7(s TEXT,m INTEGER,n INTEGER,h INTEGER,PRIMARY KEY(s,m));
    CREATE TABLE IF NOT EXISTS switches7(t INTEGER,m INTEGER,old INTEGER,new INTEGER);
    CREATE TABLE IF NOT EXISTS counts7(s TEXT,m INTEGER,n INTEGER,h INTEGER,total INTEGER,PRIMARY KEY(s,m));
    BEGIN IMMEDIATE;
    INSERT OR IGNORE INTO counts7 SELECT s,m,count(hit),coalesce(sum(hit),0),count(*) FROM calls3
      WHERE NOT EXISTS(SELECT 1 FROM sqlite_master WHERE name='track7') GROUP BY s,m;
    CREATE TRIGGER IF NOT EXISTS track7 AFTER INSERT ON calls3 BEGIN
      INSERT INTO counts7 VALUES(new.s,new.m,new.hit IS NOT NULL,coalesce(new.hit,0),1)
      ON CONFLICT(s,m) DO UPDATE SET n=n+excluded.n,h=h+excluded.h,total=total+1;
    END;
    CREATE TRIGGER IF NOT EXISTS settle7 AFTER UPDATE OF hit ON calls3 WHEN old.hit IS NULL AND new.hit IS NOT NULL BEGIN
      UPDATE counts7 SET n=n+1,h=h+new.hit WHERE s=new.s AND m=new.m;
    END;
    COMMIT;
    """)

class Context:
    def __init__(self):
        self.snap=[]
        self.oi={}
        self.cursor=0
        self.error=''
    def loop(self,lab):
        while not lab.stop.is_set():
            wait=20
            try:
                lab.check()
                rows=lab.fetch('/ticker/bookTicker')
                book={}
                for r in rows:
                    b,a,u,v=map(float,(r['bidPrice'],r['askPrice'],r['bidQty'],r['askQty']))
                    if 0<b<=a and u+v>0 and min(u,v)>=0 and math.isfinite(a+u+v):
                        book[r['symbol']]=((u-v)/(u+v),min(1.,(a/b-1)*1000),1.)
                try:
                    premiums=lab.fetch('/premiumIndex')
                    with lab.s.db() as c:
                        pairs=[r[0] for r in c.execute('SELECT s FROM active8 ORDER BY s')]
                    for _ in range(min(3,len(pairs))):
                        symbol=pairs[self.cursor%len(pairs)]
                        self.cursor+=1
                        oi=float(lab.fetch('/openInterest?symbol='+symbol)['openInterest'])
                        prev=self.oi.get(symbol,(0,oi,0))
                        if oi>0 and math.isfinite(oi):
                            self.oi[symbol]=(now_ms(),oi,math.tanh(20*(oi/prev[1]-1)) if now_ms()-prev[0]<1800000 else 0)
                    for r in premiums:
                        s=r['symbol']
                        index=float(r['indexPrice'])
                        if index<=0:continue
                        stamp,_,delta=self.oi.get(s,(0,0,0))
                        values=(math.tanh(500*(float(r['markPrice'])/index-1)),math.tanh(1000*float(r['lastFundingRate'])),delta if now_ms()-stamp<900000 else 0.)
                        if all(map(math.isfinite,values)):book['derivative',s]=values
                except (KeyError,ValueError,TypeError,ZeroDivisionError):pass
                self.snap=(self.snap+[(now_ms(),book)])[-6:]
                self.error=''
            except InterruptedError:pass
            except Exception as e:
                self.error='Немає свіжого стакана'
                if isinstance(e,urllib.error.HTTPError) and e.code in (418,429):wait=300
            lab.stop.wait(wait)
    def before(self,store,end):
        book=next((d for t,d in reversed(self.snap) if 0<end-t<=90000),{})
        return book,(0.,0.,0.)  # Preserve the input width of existing models.

def load(c,m):
    r=c.execute('SELECT state FROM model7 WHERE m=?',(m,)).fetchone()
    return json.loads(r[0]) if r else dict(w=[np.zeros(n).tolist() for n in (24,72,48)],chosen=1,
        score=[.25]*5,rounds=0,n=0,repeat=0,hard=0,book=0,last=0,seen=0)

def vectors(x,reg):
    return x,np.outer(np.eye(3)[reg],x).ravel(),np.tanh(x@PROJ)

def sigmoid(z):return 1/(1+np.exp(-np.clip(z,-12,12)))

def forecast(c,s,m,target,z,base,corrected,context):
    book,reserved=context
    x=np.r_[z,book.get(s,(0.,0.,0.)),reserved]
    reg=0 if z[4]<-.15 else 2 if z[4]>.15 else 1
    state=load(c,m)
    probs=np.array([base,corrected]+[float(sigmoid(a@w)) for a,w in zip(vectors(x,reg),state['w'])])
    k=state['chosen']
    return float(probs[k]),(s,m,target,x.astype('<f4').tobytes(),probs.astype('<f8').tobytes(),reg,k)

def choose(state):
    old=state['chosen']
    if state['rounds']<60 or state['n']<300:return old
    best=int(np.argmin(state['score']))
    return best if state['score'][old]-state['score'][best]>.00025 else old

def update(c,m,stamp):
    rows=c.execute("""SELECT f.s,f.target,f.x,f.probs,f.reg,f.chosen,a.move,a.hit,a.p
        FROM pending7 f JOIN calls3 a USING(s,m,target)
        WHERE f.m=? AND f.target<=? AND a.hit IS NOT NULL ORDER BY f.target,f.s LIMIT 1000""",
        (m,stamp-m*60000)).fetchall()
    if not rows:return
    st=load(c,m)
    rng=np.random.default_rng(st['n']+m)
    w=[np.array(a) for a in st['w']]
    groups=defaultdict(list)
    for r in rows:groups[r[1]].append(r)
    for t,batch in groups.items():
        X=np.array([np.frombuffer(r[2],'<f4') for r in batch])
        P=np.array([np.frombuffer(r[3],'<f8') for r in batch])
        y=np.array([int(r[6]>0) for r in batch])
        reg=np.array([r[4] for r in batch])
        chosen=np.array([r[5] for r in batch])
        live=np.array([r[8] for r in batch])
        scores=np.column_stack([P,live])
        loss=(scores-y[:,None])**2
        hits=(scores>.5)==y[:,None]
        day=datetime.fromtimestamp(t/1000).date().isoformat()
        c.executemany("""INSERT INTO scores7 VALUES(?,?,?,?,?,?) ON CONFLICT(day,m,k)
            DO UPDATE SET n=n+excluded.n,h=h+excluded.h,b=b+excluded.b""",
            [(day,m,k,len(P),int(hits[:,k].sum()),float(loss[:,k].sum())) for k in range(6)])
        c.executemany("""INSERT INTO pairs7 VALUES(?,?,1,?) ON CONFLICT(s,m)
            DO UPDATE SET n=n+1,h=h+excluded.h""",[(r[0],m,r[7]) for r in batch])
        st['score']=(.98*np.array(st['score'])+.02*loss[:,:5].mean(0)).tolist()
        st['n']+=len(P);st['rounds']+=1
        st['book']+=int(X[:,20].sum())
        # Fresh data plus a bounded random sample of previous outcomes.
        A=X.astype(float)
        R=(np.eye(3)[reg,:,None]*A[:,None,:]).reshape(len(P),-1)
        H=np.tanh(A@PROJ)
        labels=y.astype(float)
        importance=np.ones(len(y))
        size=min(4096,st['seen'])
        if size:
            ids=rng.choice(size,min(32,size),replace=False)
            replay=c.execute('SELECT x,y,hard FROM replay7 WHERE m=? AND slot IN ('+','.join('?'*len(ids))+') ORDER BY slot',(m,*map(int,ids))).fetchall()
            if replay:
                H=np.vstack([H,np.tanh(np.array([np.frombuffer(r[0],'<f4') for r in replay])@PROJ)])
                labels=np.r_[labels,[r[1] for r in replay]]
                importance=np.r_[importance,[1+r[2] for r in replay]]
                st['repeat']+=len(replay);st['hard']+=sum(r[2] for r in replay)
        for k,(features,rate) in enumerate(((A,.07),(R,.04),(H,.025))):
            err=sigmoid(features@w[k])-(labels if k==2 else y)
            if k==2:err*=importance
            w[k]=.9995*w[k]-rate*(err@features)/len(features)
            w[k]/=max(1.,np.linalg.norm(w[k])/2)
        for r,label,pr in zip(batch,y,live):
            st['seen']+=1
            slot=st['seen']-1 if st['seen']<=4096 else int(rng.integers(st['seen']))
            if slot<4096:
                c.execute('INSERT OR REPLACE INTO replay7 VALUES(?,?,?,?,?)',(m,slot,r[2],int(label),int(abs(pr-label)>.55)))
        new=choose(st)
        if new!=st['chosen']:
            c.execute('INSERT INTO switches7 VALUES(?,?,?,?)',(stamp,m,st['chosen'],new))
            st['chosen']=new
    st['w']=[a.tolist() for a in w];st['last']=stamp
    c.execute('INSERT OR REPLACE INTO model7 VALUES(?,?)',(m,json.dumps(st)))
    c.executemany('DELETE FROM pending7 WHERE s=? AND m=? AND target=?',[(r[0],m,r[1]) for r in rows])

def leaders(c):
    """Same ranking, including tie breakers, for Development and Top Signals."""
    return c.execute("""SELECT s,m,n,h FROM pairs7 WHERE n>=100 AND m IN (1,3,5)
        ORDER BY 1.0*h/n DESC,n DESC,s,m LIMIT 10""").fetchall()

def report(store):
    today=datetime.now().date()
    with store.db() as c:
        c.execute('BEGIN')
        states=[dict(m=m,**{k:v for k,v in load(c,m).items() if k!='w'}) for m in (1,3,5)]
        ranges=[]
        for title,days in [('Сьогодні',1),('Вчора',2),('7 днів',7),('30 днів',30),('90 днів',90)]:
            start=(today-timedelta(days=days-1)).isoformat()
            end=start if days==2 else today.isoformat()
            ranges.append([title,*c.execute('SELECT coalesce(sum(n),0),sum(h),sum(b) FROM scores7 WHERE k=5 AND day BETWEEN ? AND ?',(start,end)).fetchone()])
        return dict(scores=c.execute("SELECT * FROM scores10").fetchall(),names=NAMES+['Фактичний прогноз'],states=states,ranges=ranges,
            results=c.execute('SELECT m,k,sum(n),sum(h),sum(b) FROM scores7 GROUP BY m,k ORDER BY m,k').fetchall(),
            pairs=leaders(c),
            switches=c.execute('SELECT * FROM switches7 ORDER BY rowid DESC LIMIT 12').fetchall())
