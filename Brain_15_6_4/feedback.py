"""Small online logistic correction, isolated from the historical test."""
import json, math
import numpy as np
import futures, league, hybrid

def setup(c):
    futures.setup(c)
    hybrid.setup(c)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS samples6(s TEXT,m INTEGER,target INTEGER,x BLOB,base REAL,used INTEGER DEFAULT 0,PRIMARY KEY(s,m,target));
    CREATE INDEX IF NOT EXISTS fresh6 ON samples6(m,target) WHERE used=0;
    CREATE TABLE IF NOT EXISTS online6(m INTEGER PRIMARY KEY,w TEXT,n INTEGER,errors INTEGER,base_hits INTEGER,stamp INTEGER);
    """)

def weights(c,m):
    r=c.execute('SELECT w FROM online6 WHERE m=?',(m,)).fetchone()
    return np.array(json.loads(r[0])) if r else None

def features(x):
    return np.append(np.tanh(x),1.)

def record(c,s,m,target,stamp,base,price,x,w,context=None):
    z=features(x)
    shift=0 if w is None else float(np.clip(w@z,-.45,.45))
    p=base/(base+(1-base)*math.exp(-shift))
    if context is not None:
        p,pending=league.forecast(c,s,m,target,z,base,p,context)
        p,comparison=hybrid.forecast(c,s,m,target,z,p)
    if c.execute('INSERT OR IGNORE INTO calls3 VALUES(?,?,?,?,?,?,NULL,NULL)',
                 (s,m,target,stamp,p,price)).rowcount:
        futures.record(c,s,m,target,z,p,context)
        if context is not None:
            c.execute('INSERT INTO pending7 VALUES(?,?,?,?,?,?,?)',pending)
            c.execute('INSERT INTO forecasts8(s,m,t,g,l,h,share) VALUES(?,?,?,?,?,?,?)',comparison)
        c.execute('INSERT INTO samples6(s,m,target,x,base) VALUES(?,?,?,?,?)',
                  (s,m,target,z.astype('<f4').tobytes(),base))

def learn(c,m,stamp):
    c.execute('BEGIN IMMEDIATE')
    futures.learn(c,m,stamp)
    hybrid.learn(c,m,stamp)
    league.update(c,m,stamp)
    rows=c.execute("""SELECT f.s,f.target,f.x,f.base,a.p,a.hit,a.move FROM samples6 f
        JOIN calls3 a USING(s,m,target) WHERE f.used=0 AND f.m=? AND a.hit IS NOT NULL
        AND f.target+60000*f.m<=? ORDER BY f.target,f.s LIMIT 1000""",(m,stamp)).fetchall()
    if not rows:return
    w=weights(c,m)
    X=np.stack([np.frombuffer(r[2],dtype='<f4') for r in rows])
    if w is None:w=np.zeros(X.shape[1])
    base,p,hit,move=np.array([r[3:] for r in rows]).T
    y=move>0
    # Extra weight on mistakes, bounded batch step for correlated pairs.
    teacher=base/(base+(1-base)*np.exp(-np.clip(X@w,-.45,.45)))
    grad=((teacher-y)*(1+((teacher>.5)!=y)))@X/len(rows)
    w=.999*w-.025*grad
    w/=max(1.,np.linalg.norm(w)/.6)
    c.execute("""INSERT INTO online6 VALUES(?,?,?,?,?,?) ON CONFLICT(m) DO UPDATE SET
       w=excluded.w,n=n+excluded.n,errors=errors+excluded.errors,
       base_hits=base_hits+excluded.base_hits,stamp=excluded.stamp""",
       (m,json.dumps(w.tolist()),len(rows),int(sum(1-hit)),int(sum((base>.5)==y)),stamp))
    c.executemany('UPDATE samples6 SET used=1 WHERE s=? AND m=? AND target=?',
                  [(s,m,t) for s,t,*_ in rows])
