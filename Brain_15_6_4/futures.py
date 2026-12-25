"""Conditional fall model. P(down)=P(no rise)*P(down|no rise)."""
import json, math, sqlite3, contextlib
import numpy as np

def setup(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS down10(s TEXT,m INTEGER,w BLOB,PRIMARY KEY(s,m));
    CREATE TABLE IF NOT EXISTS decisions10(s TEXT,m INTEGER,target INTEGER,down REAL,side TEXT,x BLOB,
        PRIMARY KEY(s,m,target));
    CREATE INDEX IF NOT EXISTS waiting10 ON decisions10(m,target) WHERE x IS NOT NULL;
    CREATE TABLE IF NOT EXISTS scores10(m INTEGER,side TEXT,n INTEGER,h INTEGER,PRIMARY KEY(m,side));
    """)

def read(c,s,m):
    r=c.execute('SELECT w FROM down10 WHERE s=? AND m=?',(s,m)).fetchone()
    return np.frombuffer(r[0],'<f8').copy() if r else np.zeros(21)

def save(c,s,m,w):
    c.execute('INSERT OR REPLACE INTO down10 VALUES(?,?,?)',(s,m,w.astype('<f8').tobytes()))

def sigmoid(v):
    return 1/(1+np.exp(-np.clip(v,-12,12)))

def seed(c,s,m,x,moves):
    if c.execute('SELECT 1 FROM down10 WHERE s=? AND m=?',(s,m)).fetchone():return
    mask=moves<=0
    y=(moves[mask]<0).astype(float)
    z=np.column_stack([np.tanh(x[mask]),np.ones(len(y)),np.zeros((len(y),3))])
    w=np.zeros(21)
    w[17]=math.log((1+y.sum())/(1+len(y)-y.sum()))
    for _ in range(3):
        w+=.1*((y-sigmoid(z@w))@z)/max(1,len(y))
    save(c,s,m,w)

def record(c,s,m,t,z,p,context):
    extra=context[0].get(('derivative',s),(0.,0.,0.)) if context else (0.,0.,0.)
    x=np.r_[z,extra]
    down=float((1-p)*sigmoid(read(c,s,m)@x))
    side='LONG' if p>=.52 else 'SHORT' if down>=.52 else 'WAIT'
    c.execute('INSERT INTO decisions10 VALUES(?,?,?,?,?,?)',(s,m,t,down,side,x.astype('<f8').tobytes()))

def learn(c,m,stamp):
    rows=c.execute("""SELECT d.s,d.target,d.x,d.side,a.move FROM decisions10 d JOIN calls3 a USING(s,m,target)
        WHERE d.m=? AND d.x IS NOT NULL AND d.target<=? AND a.move IS NOT NULL ORDER BY d.target LIMIT 1000""",
        (m,stamp-60000*m)).fetchall()
    for s,t,raw,side,move in rows:
        if move<=0:
            x=np.frombuffer(raw,'<f8')
            w=read(c,s,m)
            save(c,s,m,np.clip(w+.04*((move<0)-float(sigmoid(w@x)))*x,-9,9))
        hit=int((side=='LONG' and move>0) or (side=='SHORT' and move<0))
        c.execute("""INSERT INTO scores10 VALUES(?,?,1,?) ON CONFLICT(m,side)
            DO UPDATE SET n=n+1,h=h+excluded.h""",(m,side,hit))
        c.execute('UPDATE decisions10 SET x=NULL WHERE s=? AND m=? AND target=?',(s,m,t))

def migrate(store):
    path=store.path.with_name('brain.sqlite')
    if not path.is_file():return
    with store.db() as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute("SELECT 1 FROM config WHERE k='import10'").fetchone():return
        with contextlib.closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as old:
            for table in ('sessions9','chat9','notes9','votes9','chat','questions'):
                cols=[r[1] for r in c.execute(f'PRAGMA table_info({table})')]
                if not cols or cols!=[r[1] for r in old.execute(f'PRAGMA table_info({table})')]:continue
                names=','.join(cols)
                c.executemany(f"INSERT OR REPLACE INTO {table}({names}) VALUES({','.join('?'*len(cols))})",
                              old.execute(f'SELECT {names} FROM {table}'))
            if not c.execute('SELECT 1 FROM chat9').fetchone():
                for raw, in c.execute('SELECT payload FROM chat ORDER BY id'):
                    msg=json.loads(raw)
                    c.execute("INSERT INTO chat9(sid,role,body,created,sources,refs) VALUES(1,?,?,0,?,'[]')",
                        (msg['role'],msg['text'],json.dumps(msg.get('sources',[]))))
            for k,v in old.execute("SELECT k,v FROM config WHERE k IN ('internet','automatic','pairs3','symbol')"):
                c.execute('UPDATE config SET v=? WHERE k=?',(v,k))
        c.execute("INSERT INTO config VALUES('import10','true')")
