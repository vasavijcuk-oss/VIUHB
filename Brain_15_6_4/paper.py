"""Local isolated futures simulation. Only public market reads, never sends orders."""
import profit15,money154,timing155
from decimal import Decimal as D
import json, math, threading, time, urllib.error
from brain import now_ms
from stage2 import BINANCE

FEE=.001
SLIP=.0005
class Wallet:
    def __init__(self,store,get,stop):
        self.s,self.get,self.stop=store,get,stop
        self.wake=threading.Event()
        self.status='Очікування'
        with store.db() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS timing156(wid INTEGER PRIMARY KEY,minutes INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS money154(wid INTEGER PRIMARY KEY,target REAL NOT NULL,loss REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS curve6(wid INTEGER,t INTEGER,e REAL,PRIMARY KEY(wid,t));
            CREATE TABLE IF NOT EXISTS wallets6(id INTEGER PRIMARY KEY,start INTEGER,initial REAL,cash REAL,mode TEXT,leverage INTEGER);
            CREATE TABLE IF NOT EXISTS trades6(id INTEGER PRIMARY KEY,wid INTEGER,s TEXT,m INTEGER,target INTEGER,p REAL,
              bought INTEGER,entry REAL,cost REAL,qty REAL,mark REAL,marked INTEGER,sold INTEGER,exit REAL,net REAL,
              side TEXT,tp REAL,sl REAL,reason TEXT,funding REAL DEFAULT 0,nextfund INTEGER,rate REAL,value REAL,
              UNIQUE(wid,s,m,target));
            CREATE INDEX IF NOT EXISTS pair71 ON trades6(s,sold);
            CREATE INDEX IF NOT EXISTS pnl7 ON trades6(m,sold);
            CREATE INDEX IF NOT EXISTS open6 ON trades6(wid,sold);
            """)
            profit15.setup(c)
            c.execute('BEGIN IMMEDIATE')
            profit15.collect_paper(c,FEE)
    def current(self,c):
        return c.execute('SELECT * FROM wallets6 ORDER BY id DESC LIMIT 1').fetchone()
    def action(self,b):
        action=b.get('action')
        with self.s.db() as c:
            c.execute('BEGIN IMMEDIATE')
            row=self.current(c)
            if action=='start':
                if row and row[4]!='done':raise ValueError('Спершу заверши поточний тест.')
                amount=round(float(b['amount']),2)
                if not 10<=amount<=1000000:raise ValueError('Вкажи від 10 до 1 000 000 USDT.')
                lev=b.get('leverage',1)
                if type(lev)!=int or not 1<=lev<=10:raise ValueError('Плече від 1× до 10×')
                filtering=b.get('profitFilter',False)
                if type(filtering)!=bool:raise ValueError('Перевір фільтр угод.')
                minutes=b.get('minutes',0)
                if type(minutes)!=int or minutes not in (0,1,3,5):raise ValueError('Некоректний інтервал.')
                target,loss=[float(money154.amount(b.get(k,0))) for k in ('targetNet','maxLossNet')]
                if loss>amount*.1:raise ValueError('Максимальний збиток на угоду не може перевищувати 10% стартової суми (маржу позиції).')
                c.execute("INSERT INTO wallets6(start,initial,cash,mode,leverage) VALUES(?,?,?,'run',?)",(now_ms(),amount,amount,lev))
                wid=c.execute('SELECT last_insert_rowid()').fetchone()[0]
                c.execute('INSERT INTO filters15 VALUES(?,?)',(wid,filtering))
                c.execute('INSERT INTO money154 VALUES(?,?,?)',(wid,target,loss))
                c.execute('INSERT INTO timing156 VALUES(?,?)',(wid,minutes))
            else:
                if not row or b.get('id')!=row[0] or row[4] not in ('run','pause') or action not in ('pause','run','finish'):
                    raise ValueError('Онови стан гаманця.')
                if action=='run':
                    equity=row[3]+c.execute('SELECT coalesce(sum(value),0) FROM trades6 WHERE wid=? AND sold IS NULL',(row[0],)).fetchone()[0]
                    if equity<=row[2]*.95:raise ValueError('Ліміт втрат 5%. Заверши тест, щоб почати новий.')
                if action=='finish':
                    action='closing' if self.opened(c,row[0]) else 'done'
                c.execute('UPDATE wallets6 SET mode=? WHERE id=?',(action,row[0]))
        self.wake.set()
    def minutes(self,c,wid):
        return (c.execute('SELECT minutes FROM timing156 WHERE wid=?',(wid,)).fetchone() or (0,))[0]
    def money(self,c,wid):
        return c.execute('SELECT target,loss FROM money154 WHERE wid=?',(wid,)).fetchone() or (0.,0.)
    def opened(self,c,wid):
        return c.execute('SELECT id,s,m,target,qty,side,entry,cost,tp,sl,funding,nextfund,rate FROM trades6 WHERE wid=? AND sold IS NULL',(wid,)).fetchall()
    def limits(self,c):
        limits={}
        for m in (1,3,5):
            n,avg=c.execute('''SELECT count(*),avg(net/cost-1) FROM
               (SELECT net,cost FROM trades6 WHERE m=? AND sold IS NOT NULL ORDER BY sold DESC LIMIT 50)''',(m,)).fetchone()
            limits[m]=(.56 if n>=20 and avg<0 else .52,n,avg)
        return limits
    def blocked(self,c,s,now):
        n,profit=c.execute("""SELECT count(*),sum(net-cost) FROM
            (SELECT cost,net FROM trades6 WHERE s=? AND sold>? ORDER BY sold DESC LIMIT 10)""",
            (s,now-6*3600000)).fetchone()
        return n>=5 and profit<0
    def tick(self):
        cfg=self.s.config()
        if not cfg['internet']:
            self.status='Офлайн · оцінка за останніми цінами'
            return
        with self.s.db() as c:
            c.execute('BEGIN IMMEDIATE')
            row=self.current(c)
            if not row or row[4]=='done':return
            wid,start,initial,cash,mode,lev=row
            positions=self.opened(c,wid)
            t=now_ms()
            limits=self.limits(c)
            selected=self.minutes(c,wid)
            candidates=[]
            value=c.execute('SELECT coalesce(sum(value),0) FROM trades6 WHERE wid=? AND sold IS NULL',(wid,)).fetchone()[0]
            if mode=='run' and cash+value<=initial*.95:
                mode='pause'
                c.execute("UPDATE wallets6 SET mode='pause' WHERE id=? AND mode='run'",(wid,))
                self.status='Ліміт втрат 5% · нові входи зупинені'
                row=self.current(c)
                if not positions:return
            if mode=='run' and cfg['automatic'] and len(positions)<3:
                candidates=c.execute("""SELECT s,m,target,max(p,down) AS confidence,side,price
                    FROM calls3 a JOIN decisions10 USING(s,m,target)
                    WHERE created BETWEEN ? AND ? AND hit IS NULL AND side!='WAIT'
                    AND (?=0 OR m=?) AND target+m*60000>? AND max(p,down)>=CASE m WHEN 1 THEN ? WHEN 3 THEN ? ELSE ? END
                    AND NOT EXISTS (SELECT 1 FROM trades6 b WHERE b.wid=? AND a.s=b.s AND a.m=b.m AND a.target=b.target)
                    ORDER BY confidence DESC,created DESC,s LIMIT 300""",(max(start,t-45000),t,selected,selected,t+10000,limits[1][0],limits[3][0],limits[5][0],wid)).fetchall()
            candidates=[a for a in candidates if not self.blocked(c,a[0],t)]
            candidates.sort(key=lambda a:-timing155.experience(c,a[0],a[1],a[4],a[3],'Paper')[0])
        wanted={r[1] for r in positions}|{r[0] for r in candidates}
        if not wanted:
            self.status='Очікування сигналу за поточним порогом' if cfg['automatic'] else 'Навчання призупинено'
            return
        # Fetch after selecting signals. Discard slow snapshots.
        before=time.monotonic()
        quotes={}
        marks={}
        stream=getattr(self,'market155',None)
        if stream:
            raw_quotes,raw_marks=stream.quotes()
            mark_rows=raw_marks.values()
            book_rows=raw_quotes.values()
        else:
            mark_rows=json.loads(self.get(BINANCE+'/premiumIndex',timeout=8))
            book_rows=json.loads(self.get(BINANCE+'/ticker/bookTicker',timeout=8))
        for r in mark_rows:
            if r['symbol'] not in wanted:continue
            mark,rate,due=float(r['markPrice']),float(r['lastFundingRate']),int(r['nextFundingTime'])
            if 0<mark<math.inf and math.isfinite(rate) and abs(int(r['time'])-now_ms())<60000:
                marks[r['symbol']]=(mark,rate,due)
        for r in book_rows:
            if r['symbol'] not in wanted:continue
            bid,ask=float(r['bidPrice']),float(r['askPrice'])
            if r["symbol"] in marks and 0<bid<=ask and math.isfinite(ask):quotes[r['symbol']]=(bid,ask)
        if not quotes:
            self.status='Очікування актуальних котирувань WebSocket' if stream else 'Немає актуальних котирувань'
            return
        cfg=self.s.config()
        if not cfg['internet'] or self.stop.is_set():return
        with self.s.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if self.current(c)!=row:return
            if time.monotonic()-before>8:raise ValueError('Повільне оновлення цін')
            now=now_ms()
            target_net,max_loss_net=self.money(c,wid)
            held=set()
            closed=[]
            for id,s,m,target,qty,side,entry,cost,tp,sl,fund,due,rate in positions:
                if s not in quotes:
                    held.add(s)
                    continue
                sign=1 if side=='LONG' else -1
                mark,newrate,newdue=marks[s]
                # Apply the last observed rate once at the scheduled timestamp.
                if due and now>=due:
                    fund-=sign*qty*mark*rate
                    due=0
                if newdue>now:due,rate=newdue,newrate
                exit=quotes[s][sign<0]*(1-sign*SLIP)
                remaining=cost+fund+sign*qty*(mark-entry)-qty*entry*FEE
                liquidated=remaining<=.005*mark*qty
                net=max(0.,cost+fund+sign*qty*(exit-entry)-qty*(entry+exit)*FEE)
                reason=('Ліквідація' if liquidated or not net else 'Збиток USDT' if max_loss_net and net-cost<=-max_loss_net
                        else 'SL' if sign*(mark-sl)<=0
                        else 'Ціль USDT' if target_net and net-cost>=target_net
                        else 'TP' if not target_net and sign*(mark-tp)>=0 else 'Вручну' if mode=='closing'
                        else 'Час' if now>=target+m*60000 else '')
                if liquidated:net=0.
                c.execute('UPDATE trades6 SET mark=?,marked=?,value=?,funding=?,nextfund=?,rate=? WHERE id=?',
                          (mark,now,net,fund,due,rate,id))
                if reason:
                    closed.append(id)
                    cash+=net
                    c.execute('UPDATE trades6 SET sold=?,exit=?,net=?,reason=? WHERE id=?',(now,exit,net,reason,id))
                else:held.add(s)
            if closed:profit15.collect_paper(c,FEE,closed)
            if mode=='closing' and not held:mode='done'
            equity=cash+c.execute('SELECT coalesce(sum(value),0) FROM trades6 WHERE wid=? AND sold IS NULL',(wid,)).fetchone()[0]
            if mode=='run' and equity<=initial*.95:mode='pause'
            if mode=='run' and cfg['automatic']:
                use_filter=c.execute('SELECT enabled FROM filters15 WHERE wid=?',(wid,)).fetchone()
                for s,m,target,p,side,ref in candidates:
                    if len(held)>=3:break
                    if s in held or s not in quotes or target+m*60000<=now+10000:continue
                    if quotes[s][1]/quotes[s][0]-1>.001 or self.blocked(c,s,now):continue
                    cost=min(initial*.1,cash)
                    if cost<.01:break
                    bid,ask=quotes[s]
                    sign=1 if side=='LONG' else -1
                    price=quotes[s][sign>0]*(1+sign*SLIP)
                    mark,rate,due=marks[s]
                    bars=c.execute('SELECT t,h,l,p FROM bars3 WHERE s=? AND m=? AND t<? ORDER BY t DESC LIMIT 15',(s,m,target)).fetchall()
                    if len(bars)!=15 or any(b[0]!=target-(i+1)*m*60000 for i,b in enumerate(bars)):continue
                    atr=sum(max(h-l,abs(h-prev[3]),abs(l-prev[3])) for (_,h,l,_),prev in zip(bars,bars[1:]))/14
                    if not 0<atr<ref/2:continue
                    tp,sl=ref+sign*2*atr,ref-sign*atr
                    if any(not -atr<sign*(q-ref)<2*atr for q in (mark,price)):continue
                    qty=cost*lev/price
                    exit=quotes[s][sign<0]*(1-sign*SLIP)
                    net=cost+sign*qty*(exit-price)-qty*(price+exit)*FEE
                    if net<=0 or cost+sign*qty*(mark-price)-qty*price*FEE<=.005*mark*qty:continue
                    if max_loss_net and net-cost<=-max_loss_net:continue
                    if target_net or max_loss_net:
                        sl,tp=map(float,money154.levels(D(str(price)),D(str(qty)),sign,D(str(FEE)),D(str(target_net)),D(str(max_loss_net)),D(str(sl)),D(str(tp))))
                        if min(sl,tp)<=0 or not (sl<mark<tp if sign==1 else tp<mark<sl):continue
                    decision=profit15.predict(c,'Paper',profit15.features(s,m,side,lev,p,target,now,ref,price,sl))
                    if profit15.veto(c,'Paper',decision,bool(use_filter and use_filter[0]),now):continue
                    c.execute("""INSERT INTO trades6(wid,s,m,target,p,bought,entry,cost,qty,mark,marked,side,tp,sl,nextfund,rate,value)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",(wid,s,m,target,p,now,price,cost,qty,mark,now,side,tp,sl,due if due>now else 0,rate,net))
                    c.execute('INSERT INTO forecast15 VALUES(last_insert_rowid(),?)',(json.dumps(decision),))
                    cash-=cost
                    held.add(s)
            value=c.execute('SELECT coalesce(sum(value),0) FROM trades6 WHERE wid=? AND sold IS NULL',(wid,)).fetchone()[0]
            c.execute('INSERT OR REPLACE INTO curve6 VALUES(?,?,?)',(wid,now,cash+value))
            c.execute('UPDATE wallets6 SET cash=?,mode=? WHERE id=?',(cash,mode,wid))
        self.status='Ціни оновлено' if wanted<=quotes.keys() else 'Частина цін недоступна'
    def loop(self):
        while not self.stop.is_set():
            wait=10
            self.wake.clear()
            try:self.tick()
            except Exception as e:
                self.status='Ціни недоступні · '+str(e)[:120]
                wait=300 if isinstance(e,urllib.error.HTTPError) and e.code in (418,429) else 25
            self.wake.wait(wait)
    def state(self):
        with self.s.db() as c:
            c.execute('BEGIN')
            r=self.current(c)
            history=c.execute("SELECT start,initial,cash,leverage FROM wallets6 WHERE mode='done' ORDER BY id DESC LIMIT 10").fetchall()
            if not r:return dict(mode='empty',history=history)
            wid,start,initial,cash,mode,lev=r
            opened=c.execute("""SELECT s,m,bought,entry,mark,cost,value-cost,target+m*60000,marked,side,tp,sl,funding
               FROM trades6 WHERE wid=? AND sold IS NULL""",(wid,)).fetchall()
            closed=c.execute('SELECT s,m,bought,sold,entry,exit,net-cost,side,reason,funding FROM trades6 WHERE wid=? AND sold IS NOT NULL ORDER BY sold DESC LIMIT 100',(wid,)).fetchall()
            n,wins,fees,realized=c.execute("""SELECT count(sold),sum(net>cost),sum(qty*entry*?+coalesce(qty*exit*?,0)),
                sum(net-cost) FROM trades6 WHERE wid=?""",(FEE,FEE,wid)).fetchone()
            equity=cash+sum(x[5]+x[6] for x in opened)
            if mode=='run' and equity<=initial*.95:mode='pause'
            curve=c.execute('SELECT t,e FROM curve6 WHERE wid=? ORDER BY t DESC LIMIT 300',(wid,)).fetchall()[::-1]
            if len(curve)<300:curve.insert(0,(start,initial))
            filtering=c.execute('SELECT enabled FROM filters15 WHERE wid=?',(wid,)).fetchone()
            target_net,max_loss_net=self.money(c,wid)
            return dict(minutes=self.minutes(c,wid),targetNet=target_net,maxLossNet=max_loss_net,leverage=lev,profitFilter=bool(filtering and filtering[0]),limits=self.limits(c),curve=curve,id=wid,start=start,initial=initial,cash=cash,mode=mode,equity=equity,
              pnl=equity-initial,realized=realized or 0,fees=fees or 0,n=n,wins=wins or 0,
              opened=opened,closed=closed,history=history,status=self.status,
              stale=any(now_ms()-x[8]>30000 for x in opened))
