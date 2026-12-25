"""One online neural network and one discounted expert controller per pair/horizon."""
import math
import numpy as np

INPUTS, HIDDEN = 18, 12  # 17 candle features, then a bias
WARMUP = 20

def setup(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS local8(
       s TEXT,m INTEGER,weights BLOB,seeded INTEGER,seen INTEGER DEFAULT 0,
       credit REAL DEFAULT 0,gh INTEGER DEFAULT 0,lh INTEGER DEFAULT 0,hh INTEGER DEFAULT 0,
       gl REAL DEFAULT 0,ll REAL DEFAULT 0,hl REAL DEFAULT 0,last INTEGER DEFAULT 0,
       PRIMARY KEY(s,m));
    CREATE TABLE IF NOT EXISTS forecasts8(
       s TEXT,m INTEGER,t INTEGER,g REAL,l REAL,h REAL,share REAL,result INTEGER,
       PRIMARY KEY(s,m,t));
    CREATE INDEX IF NOT EXISTS waiting8 ON forecasts8(m,t) WHERE result IS NULL;
    CREATE TABLE IF NOT EXISTS active8(s TEXT PRIMARY KEY);
    BEGIN IMMEDIATE;
    INSERT OR IGNORE INTO config VALUES('pairs3','100');
    UPDATE config SET v='100' WHERE k='pairs3' AND NOT EXISTS
        (SELECT 1 FROM config WHERE k='hybrid8');
    INSERT OR IGNORE INTO config VALUES('hybrid8','true');
    COMMIT;
    """)

def initial():
    # Identical starting point, independent copies. Both layers are trainable.
    rng=np.random.default_rng(802)
    return [rng.normal(0,.27,(INPUTS,HIDDEN)),rng.normal(0,.08,HIDDEN+1)]

def encode(w):
    return np.concatenate([w[0].ravel(),w[1]]).astype('<f4').tobytes()

def decode(blob):
    a=np.frombuffer(blob,'<f4').astype(float)
    return [a[:INPUTS*HIDDEN].reshape(INPUTS,HIDDEN),a[INPUTS*HIDDEN:]]

def forward(w,x):
    a=np.tanh(x@w[0])
    logit=a@w[1][:-1]+w[1][-1]
    return a,1/(1+np.exp(-np.clip(logit,-12,12)))

def train(w,x,y,rate):
    a,p=forward(w,x)
    d=(p-y)/len(y)
    hidden=(d[:,None]*w[1][:-1])*(1-a*a)
    w[0]*=.99995
    w[0]-=rate*(x.T@hidden)
    w[1][:-1]*=.9995
    w[1][:-1]-=rate*(a.T@d)
    w[1][-1]-=rate*d.sum()
    for layer in w:np.clip(layer,-3,3,out=layer)

def seed(c,s,m,x,y):
    # Only this pair's already closed history. Never count it as a live test.
    r=c.execute('SELECT seeded,seen FROM local8 WHERE s=? AND m=?',(s,m)).fetchone()
    if r and (r[0] or r[1]):return
    w=initial()
    X=np.column_stack([np.tanh(x),np.ones(len(x))])
    for i in range(0,len(y),32):
        train(w,X[i:i+32],y[i:i+32],.045)
    c.execute("""INSERT INTO local8(s,m,weights,seeded) VALUES(?,?,?,?)
        ON CONFLICT(s,m) DO UPDATE SET weights=excluded.weights,seeded=excluded.seeded
        WHERE seen=0 AND seeded=0""",(s,m,encode(w),len(y)))

def share(n,credit):
    # Discounted exponential weighting by relative Brier loss, shrunk toward
    # the pooled model for small samples. Neither expert can be locked out.
    if n<WARMUP:return 0.
    return min(.9,1/(1+math.exp(-credit)))*min(1.,n/100)

def forecast(c,s,m,t,z,global_p):
    r=c.execute('SELECT weights,seen,credit FROM local8 WHERE s=? AND m=?',(s,m)).fetchone()
    if not r:
        r=(encode(initial()),0,0.)
        c.execute('INSERT INTO local8(s,m,weights,seeded) VALUES(?,?,?,0)',(s,m,r[0]))
    local_p=float(forward(decode(r[0]),z)[1])
    weight=share(r[1],r[2])
    combined=global_p+(local_p-global_p)*weight
    return combined,(s,m,t,global_p,local_p,combined,weight)

def learn(c,m,now):
    # The original features and all three probabilities were frozen at issue.
    # Update, scoring and the processed flag share the feedback transaction.
    rows=c.execute("""SELECT f.s,f.t,f.g,f.l,f.h,b.x,a.move
      FROM forecasts8 f JOIN samples6 b ON b.s=f.s AND b.m=f.m AND b.target=f.t
      JOIN calls3 a ON a.s=f.s AND a.m=f.m AND a.target=f.t
      WHERE f.m=? AND f.result IS NULL AND f.t<=? AND a.hit IS NOT NULL AND a.move IS NOT NULL
      ORDER BY f.t,f.s LIMIT 1000""",(m,now-m*60000)).fetchall()
    for s,t,g,l,h,raw,move in rows:
        blob,credit=c.execute('SELECT weights,credit FROM local8 WHERE s=? AND m=?',(s,m)).fetchone()
        w=decode(blob)
        y=int(move>0)
        x=np.frombuffer(raw,'<f4').astype(float).reshape(1,INPUTS)
        train(w,x,np.array([y]),.025)
        losses=[(p-y)**2 for p in (g,l,h)]
        hits=[int((p>.5)==y) for p in (g,l,h)]
        credit=max(-4.,min(4.,.99*credit+2*(losses[0]-losses[1])))
        c.execute("""UPDATE local8 SET weights=?,seen=seen+1,credit=?,
          gh=gh+?,lh=lh+?,hh=hh+?,gl=gl+?,ll=ll+?,hl=hl+?,last=max(last,?)
          WHERE s=? AND m=?""",(encode(w),credit,*hits,*losses,now,s,m))
        c.execute('UPDATE forecasts8 SET result=? WHERE s=? AND m=? AND t=?',(y,s,m,t))
        # Keep the latest 100 detailed comparisons, plus any open forecasts.
        # All original signals, features and aggregate results remain in the base.
        c.execute("""DELETE FROM forecasts8 WHERE s=? AND m=? AND result IS NOT NULL AND t<=(
           SELECT t FROM forecasts8 WHERE s=? AND m=? AND result IS NOT NULL
           ORDER BY t DESC LIMIT 1 OFFSET 100)""",(s,m,s,m))

def report(store,symbol=None,m=None):
    with store.db() as c:
        c.execute('BEGIN')
        if symbol:
            items=c.execute("""SELECT t,g,l,h,share,result FROM forecasts8
                WHERE s=? AND m=? ORDER BY t DESC LIMIT 100""",(symbol,m)).fetchall()
            directions=c.execute("""SELECT target,side,down FROM decisions10 WHERE s=? AND m=? ORDER BY target DESC LIMIT 100""",(symbol,m)).fetchall()
            return dict(symbol=symbol,m=m,items=items,directions=directions)
        active=[r[0] for r in c.execute('SELECT s FROM active8 ORDER BY s')]
        data=[]
        for s,period,n,credit,seeded,gh,lh,hh,gl,ll,hl,last in c.execute(
            'SELECT s,m,seen,credit,seeded,gh,lh,hh,gl,ll,hl,last FROM local8 ORDER BY s,m'):
            data.append(dict(s=s,m=period,n=n,share=share(n,credit),seeded=seeded,
                             hits=[gh,lh,hh],loss=[gl,ll,hl],last=last))
        return dict(active=active,models=data,warmup=WARMUP)
