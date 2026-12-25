"""Incremental net return model. Independent of direction labels and the order transport."""
import json,math
import numpy as np

MODES=('Paper','Testnet','Mainnet')
WARM=30
LOCAL=5
DIM=12

def setup(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS lessons15(
      mode TEXT, ref TEXT, s TEXT, m INTEGER, side TEXT, leverage INTEGER, confidence REAL,
      target INTEGER,bought INTEGER,sold INTEGER,entry REAL,exit REAL,margin REAL,
      gross REAL,fees REAL,funding REAL,net REAL,roi REAL,reason TEXT,
      estimate REAL,eligible INTEGER,gap REAL,PRIMARY KEY(mode,ref));
    CREATE INDEX IF NOT EXISTS ledger15 ON lessons15(mode,sold);
    CREATE INDEX IF NOT EXISTS segment15 ON lessons15(mode,s,m,side,sold);
    CREATE TABLE IF NOT EXISTS models15(mode TEXT PRIMARY KEY,n INTEGER,weights TEXT,info TEXT);
    CREATE TABLE IF NOT EXISTS forecast15(ref INTEGER PRIMARY KEY,payload TEXT);
    CREATE TABLE IF NOT EXISTS pending15(mode TEXT,ref TEXT,payload TEXT,after INTEGER,tries INTEGER,
       status TEXT,PRIMARY KEY(mode,ref));
    CREATE TABLE IF NOT EXISTS skips15(mode TEXT,s TEXT,m INTEGER,target INTEGER,side TEXT,
       estimate REAL,stamp INTEGER,PRIMARY KEY(mode,s,m,target));
    CREATE TABLE IF NOT EXISTS filters15(wid INTEGER PRIMARY KEY,enabled INTEGER);
    """)

def ready(c):
    return c.execute("SELECT 1 FROM sqlite_master WHERE name='calls3'").fetchone() is not None

def features(s,m,side,lev,p,target,at,ref,price,sl):
    # Snapshot before sending. Slippage paid relative to the reference, not the closing price.
    sign=1 if side=='LONG' else -1
    gap=sign*(price/ref-1)
    delay=(at-target)/(60000*m)
    risk=abs(ref-sl)/ref
    values=[1,sign,int(m==1),int(m==5),lev/10,(p-.5)*2,
            delay,gap*100,risk*100,lev*gap*100,lev*risk*10,lev*(p-.5)/5]
    if not all(map(math.isfinite,values)):raise ValueError('Некоректні дані входу')
    return dict(s=s,m=m,side=side,leverage=lev,confidence=p,target=target,
                x=[min(max(v,-3.),3.) for v in values],gap=gap)

def model(c,mode):
    row=c.execute('SELECT n,weights,info FROM models15 WHERE mode=?',(mode,)).fetchone()
    if not row:return 0,np.zeros(DIM),np.eye(DIM)/8
    return row[0],np.array(json.loads(row[1])),np.array(json.loads(row[2]))

def predict(c,mode,f):
    n,w,_=model(c,mode)
    k,local=c.execute("""SELECT count(*),avg(max(-.25,min(.25,roi))) FROM
        (SELECT roi FROM lessons15 WHERE mode=? AND s=? AND m=? AND side=? ORDER BY sold DESC LIMIT 50)""",
        (mode,f['s'],f['m'],f['side'])).fetchone()
    expected=float(w@f['x'])
    estimate=(expected*15+(local or 0)*k)/(15+k)
    return dict(f,estimate=estimate if n else None,eligible=n>=WARM and k>=LOCAL,
                seen=n,similar=k)

def veto(c,mode,f,enabled,now):
    if not enabled:return False
    if c.execute('SELECT 1 FROM skips15 WHERE mode=? AND s=? AND m=? AND target=?',
                 (mode,f['s'],f['m'],f['target'])).fetchone():return True
    if not f['eligible'] or f['estimate']>0:return False
    c.execute('INSERT OR IGNORE INTO skips15 VALUES(?,?,?,?,?,?,?)',
              (mode,f['s'],f['m'],f['target'],f['side'],f['estimate'],now))
    return True

def record(c,mode,key,f,bought,sold,entry,exit,margin,gross,fees,funding,net,reason):
    """Call inside the same write transaction as settlement. Exactly one update per id."""
    if mode not in MODES or sold<bought or min(margin,entry,exit)<=0 or not all(
        math.isfinite(a) for a in [margin,entry,exit,gross,fees,funding,net,net/margin]):
        raise ValueError('Неповна угода')
    roi=net/margin
    if not c.execute("""INSERT OR IGNORE INTO lessons15 VALUES(
             ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (mode,str(key),f['s'],f['m'],f['side'],f['leverage'],f['confidence'],f['target'],
         bought,sold,entry,exit,margin,gross,fees,funding,net,roi,reason,
         f.get('estimate'),int(f.get('eligible',False)),f['gap'])).rowcount:return False
    # Recursive least squares with L2 prior. Only the training target is winsorized.
    n,w,P=model(c,mode)
    x=np.array(f['x'])
    px=P@x
    gain=px/(1+float(x@px))
    w+=gain*(min(.25,max(-.25,roi))-float(x@w))
    P-=np.outer(gain,px)
    c.execute('INSERT OR REPLACE INTO models15 VALUES(?,?,?,?)',
              (mode,n+1,json.dumps(w.tolist(),allow_nan=False),json.dumps(P.tolist(),allow_nan=False)))
    return True

def collect_paper(c,fee,closed=None):
    if not ready(c):return
    if closed==[]:return
    where=' AND t.id IN ('+','.join('?' for i in closed)+')' if closed else ''
    rows=c.execute("""SELECT t.id,t.s,t.m,t.side,w.leverage,t.p,t.target,t.bought,t.sold,
        a.price,t.entry,t.exit,t.sl,t.qty,t.cost,t.net,coalesce(t.funding,0),t.reason,p.payload
        FROM trades6 t JOIN wallets6 w ON w.id=t.wid
        LEFT JOIN forecast15 p ON t.id=p.ref
        LEFT JOIN calls3 a ON t.s=a.s AND t.m=a.m AND t.target=a.target
        WHERE t.sold IS NOT NULL AND t.side IN ('LONG','SHORT') AND t.m IN (1,3,5)
          AND t.entry>0 AND t.exit>0 AND t.cost>0 AND t.qty>0 AND t.net IS NOT NULL
          AND t.bought<=t.sold AND t.sl>0 AND t.p BETWEEN 0 AND 1
          AND NOT EXISTS (SELECT 1 FROM lessons15 l WHERE l.mode='Paper' AND l.ref=cast(t.id AS TEXT))
        """+where+" ORDER BY t.sold,t.id",closed or ()).fetchall()
    for i,s,m,side,lev,p,t,bought,sold,ref,entry,exit,sl,qty,cost,value,fund,why,payload in rows:
        # Legacy examples can train but never count as forward predictions.
        f=json.loads(payload) if payload else features(s,m,side,lev,p,t,bought,ref or entry,entry,sl)
        gross=(1 if side=='LONG' else -1)*qty*(exit-entry)
        record(c,'Paper',i,f,bought,sold,entry,exit,cost,gross,qty*(entry+exit)*fee,
               fund,value-cost,why or '—')
        c.execute('DELETE FROM forecast15 WHERE ref=?',(i,))

def report(store,mode):
    if mode not in MODES:raise ValueError('Режим')
    with store.db() as c:
        c.execute('BEGIN')
        n,win,net,fees,fund,avg,eaten,checked,avoided,saved=c.execute("""SELECT count(*),
            coalesce(sum(net>0),0),coalesce(sum(net),0),coalesce(sum(fees),0),
            coalesce(sum(funding),0),avg(roi),coalesce(sum(gross>0 AND net<=0 AND reason!='Ліквідація'),0),
            coalesce(sum(eligible),0),coalesce(sum(eligible AND estimate<=0),0),
            coalesce(sum(CASE WHEN eligible AND estimate<=0 THEN -net ELSE 0 END),0)
            FROM lessons15 WHERE mode=?""",(mode,)).fetchone()
        def group(field):
            return c.execute(f"""SELECT {field},count(*),sum(net>0),sum(net),avg(roi),sum(fees)
              FROM lessons15 WHERE mode=? GROUP BY 1 ORDER BY sum(net),1 LIMIT 100""",(mode,)).fetchall()
        pairs=group('s')
        leverage=group('leverage')
        times=group("m||' хв · '||side")
        exits=group('reason')
        duration=group("""CASE WHEN sold<target+m*30000 THEN 'До середини свічки'
                          WHEN sold<target+m*60000 THEN 'Друга половина'
                          ELSE 'На закритті або пізніше' END""")
        delay=group("""CASE WHEN bought-target<m*15000 THEN 'Перша чверть свічки'
                     WHEN bought-target<m*30000 THEN 'Друга чверть свічки' ELSE 'Друга половина' END""")
        recent=c.execute("""SELECT s,m,side,leverage,bought,sold,gross,fees,funding,net,roi,
                       reason,estimate,gap,entry,exit,confidence FROM lessons15
                       WHERE mode=? ORDER BY sold DESC,ref DESC LIMIT 60""",(mode,)).fetchall()
        pending=c.execute("""SELECT status,count(*) FROM pending15 WHERE mode=? GROUP BY status""",(mode,)).fetchall()
        skips=c.execute('SELECT count(*) FROM skips15 WHERE mode=?',(mode,)).fetchone()[0]
        last=c.execute('SELECT s,m,side,estimate,stamp FROM skips15 WHERE mode=? ORDER BY stamp DESC LIMIT 1',(mode,)).fetchone()
    return dict(mode=mode,n=n,win=win,net=net,fees=fees,funding=fund,avg=avg,eaten=eaten,
                checked=checked,avoided=avoided,saved=saved,pairs=pairs,leverage=leverage,times=times,
                exits=exits,duration=duration,delay=delay,recent=recent,pending=pending,skips=skips,last=last,warm=WARM,local=LOCAL)
