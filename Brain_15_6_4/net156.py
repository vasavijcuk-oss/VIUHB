"""One process-wide REST budget and read-only USD-M WebSocket caches.
No order submission, no retry of trading requests, no credentials in status.
"""
import json, math, threading, time, urllib.error, urllib.parse
from collections import deque

class RatePause(urllib.error.HTTPError):
    def __init__(self):
        super().__init__('',429,'Локальна пауза API',{},None)

class Budget:
    def __init__(self,limit=1800):
        self.lock=threading.Lock()
        self.limit=limit
        self.q=deque()
        self.until=0.
        self.used=0
        self.reported_at=0.
        self.requests=0
    def trim(self,now):
        while self.q and self.q[0][0]<=now-60:self.q.popleft()
        if now-self.reported_at>=60:self.used=0
    def reserve(self,weight,priority=False):
        now=time.monotonic()
        with self.lock:
            self.trim(now)
            # Reserve space for order reconciliation and protection, not background training.
            cap=self.limit if priority else self.limit-300
            if now<self.until or max(sum(w for _,w in self.q),self.used)+weight>cap:raise RatePause()
            self.q.append((now,weight));self.requests+=1
    def observe(self,headers,code=200):
        if headers is None:headers={}
        now=time.monotonic()
        with self.lock:
            try:
                value=int(headers.get('X-MBX-USED-WEIGHT-1M',-1))
                if value>=0:self.used=value;self.reported_at=now
            except (TypeError,ValueError):pass
            if code in (418,429):
                delay=1800 if code==418 else 60
                try:
                    retry=float(headers.get('Retry-After',0))
                    if math.isfinite(retry) and retry>0:delay=max(120 if code==418 else 60,retry)
                except (TypeError,ValueError):pass
                self.until=max(self.until,now+delay)
    def state(self):
        now=time.monotonic()
        with self.lock:
            self.trim(now)
            return dict(localWeight=sum(w for _,w in self.q),reportedWeight=self.used if self.reported_at and now-self.reported_at<60 else None,
                        limit=self.limit,pause=max(0,math.ceil(self.until-now)),requests=self.requests)

class OrderBudget:
    """Conservative local/account order counters; never used to delay an exit.
    Defaults are local caps, not asserted exchange limits. Tighten from exchangeInfo.
    """
    def __init__(self):
        self.lock=threading.Lock()
        self.caps={10:50,60:300}
        self.q=deque()
        self.serial=0
        self.reported={}
    def configure(self,limits):
        with self.lock:
            for r in limits if isinstance(limits,list) else []:
                if not isinstance(r,dict) or r.get('rateLimitType') not in ('ORDERS','ORDER'):continue
                try:
                    seconds=int(r['intervalNum'])*{'SECOND':1,'MINUTE':60}[r['interval']]
                    cap=int(r['limit'])
                except (KeyError,ValueError,TypeError):continue
                if seconds in self.caps and cap>0:self.caps[seconds]=min(self.caps[seconds],cap)
    def attempt(self):
        with self.lock:
            now=time.monotonic()
            while self.q and self.q[0]<=now-60:self.q.popleft()
            self.q.append(now);self.serial+=1
    def observe(self,headers):
        if not headers:return
        with self.lock:
            now=time.monotonic()
            for seconds,label in ((10,'10S'),(60,'1M')):
                try:n=int(headers.get('X-MBX-ORDER-COUNT-'+label,-1))
                except (TypeError,ValueError):continue
                if n>=0:self.reported[seconds]=(now,n,self.serial)
    def state(self):
        with self.lock:
            now=time.monotonic()
            while self.q and self.q[0]<=now-60:self.q.popleft()
            out={}
            for seconds,cap in self.caps.items():
                local=sum(t>now-seconds for t in self.q)
                at,n,serial=self.reported.get(seconds,(-float('inf'),0,0))
                reported=n+self.serial-serial if now-at<seconds else None
                out[str(seconds)]=dict(local=local,reported=reported,cap=cap,used=max(local,reported or 0))
            return out

# Conservative shared process budget across both networks; no bypass via a second key.
GATE=Budget()
def socket_error(exc):
    response=getattr(exc,'response',None)
    code=getattr(response,'status_code',0)
    if code in (418,429):GATE.observe(getattr(response,'headers',None),code)

def binance_url(url):
    return urllib.parse.urlsplit(url).hostname in ('fapi.binance.com','demo-fapi.binance.com')
def weight(url,params=None):
    u=urllib.parse.urlsplit(url);p=dict(urllib.parse.parse_qsl(u.query));p.update(params or {})
    path=u.path.rsplit('/',1)[-1]
    if path=='klines':
        n=int(p.get('limit',500));return 1 if n<100 else 2 if n<500 else 5 if n<=1000 else 10
    if path=='income':return 30
    if path in ('commissionRate','symbolConfig','openAlgoOrders','openOrders','userTrades','allOrders'):return 40
    if path in ('ticker','24hr','bookTicker','premiumIndex'):return 5 if p.get('symbol') else 40
    if path in ('positionRisk','balance','account'):return 10
    return 5

HOST={'Mainnet':'wss://fstream.binance.com','Testnet':'wss://demo-fstream.binance.com'}

class Market:
    def __init__(self,env,stop,enabled=lambda:True,connector=None):
        self.env,self.stop,self.enabled=env,stop,enabled
        self.connector=connector
        self.lock=threading.Lock()
        self.books={};self.marks={};self.up={'book':False,'mark':False}
        self.started=False
    def start(self):
        if self.started:return
        self.started=True
        for kind in ('book','mark'):
            threading.Thread(target=self.loop,args=(kind,),daemon=True).start()
    def ingest(self,kind,data):
        if isinstance(data,dict) and 'data' in data:data=data['data']
        for r in data if isinstance(data,list) else [data]:
            try:
                s=r['s'];t=int(r['E'])
                if not s.endswith('USDT') or abs(int(time.time()*1000)-t)>30000:continue
                if kind=='book':
                    if r.get('e')!='bookTicker' or not 0<float(r['b'])<=float(r['a'])<math.inf:continue
                    value=dict(symbol=s,bidPrice=r['b'],askPrice=r['a'],time=t)
                else:
                    if r.get('e')!='markPriceUpdate' or not 0<float(r['p'])<math.inf or not math.isfinite(float(r['r'])):continue
                    value=dict(symbol=s,markPrice=r['p'],lastFundingRate=r['r'],nextFundingTime=int(r['T']),time=t)
                with self.lock:
                    bucket=self.books if kind=='book' else self.marks
                    if s not in bucket or t>=bucket[s][1]['time']:bucket[s]=(time.monotonic(),value)
            except (KeyError,ValueError,TypeError,OverflowError):continue
    def quotes(self,symbol=None):
        now=time.monotonic()
        with self.lock:
            def fresh(kind,bucket):
                return {s:dict(r) for s,(at,r) in bucket.items() if self.up[kind] and now-at<10 and (symbol is None or s==symbol)}
            return fresh('book',self.books),fresh('mark',self.marks)
    def status(self):
        a,b=self.quotes()
        return dict(book=len(a),mark=len(b))
    def loop(self,kind):
        # Mainnet uses routed endpoints. Demo uses its own host only.
        route='/public/ws/!bookTicker' if kind=='book' else '/market/ws/!markPrice@arr@1s'
        delay=2
        attempt=0
        while not self.stop.is_set():
            if not self.enabled() or GATE.state()['pause']:self.stop.wait(2);continue
            ws=None
            try:
                from websockets.sync.client import connect
                path=route if self.env=='Mainnet' or attempt%2==0 else route[route.index('/ws/'): ]
                attempt+=1
                ws=(self.connector or connect)(HOST[self.env]+path,open_timeout=10,close_timeout=2,max_size=4*1024*1024,ping_interval=None)
                with self.lock:self.up[kind]=True
                start=time.monotonic()
                next_check=start+2
                while not self.stop.is_set():
                    if time.monotonic()>=next_check:
                        if not self.enabled():break
                        next_check=time.monotonic()+2
                    raw=ws.recv(timeout=12)
                    if not raw:break
                    self.ingest(kind,json.loads(raw))
                    if time.monotonic()-start>30:delay=2
            except Exception as e:socket_error(e)
            finally:
                with self.lock:
                    self.up[kind]=False
                    (self.books if kind=='book' else self.marks).clear()
                if ws:
                    try:ws.close()
                    except Exception:pass
            self.stop.wait(delay)
            delay=min(60,delay*2)

class UserEvents:
    """Private stream invalidates the last REST account snapshot; never treats deltas as full positions."""
    def __init__(self,api,stop,enabled=lambda:True,connector=None):
        self.api,self.stop,self.enabled,self.connector=api,stop,enabled,connector
        self.closed=threading.Event()
        self.lock=threading.Lock()
        self.connected=False;self.serial=0;self.last='';self.last_at=0
    def start(self):
        threading.Thread(target=self.loop,daemon=True).start()
    def close(self):self.closed.set()
    def state(self):
        with self.lock:return dict(connected=self.connected,serial=self.serial,event=self.last,at=self.last_at)
    def ingest(self,data):
        if isinstance(data,dict) and 'data' in data:data=data['data']
        e=data.get('e') if isinstance(data,dict) else None
        if e=='listenKeyExpired':raise ValueError('expired')
        if e in ('ACCOUNT_UPDATE','ORDER_TRADE_UPDATE','ALGO_UPDATE','MARGIN_CALL','CONDITIONAL_ORDER_TRIGGER_REJECT'):
            with self.lock:self.serial+=1;self.last=e;self.last_at=int(time.time()*1000)
    def loop(self):
        delay=2
        attempt=0
        while not self.stop.is_set() and not self.closed.is_set():
            if not self.enabled() or GATE.state()['pause']:self.closed.wait(2);continue
            ws=None
            try:
                from websockets.sync.client import connect
                key=self.api.call('v1/listenKey','POST')['listenKey']
                if not isinstance(key,str) or not key or not key.replace('-','').replace('_','').isalnum():raise ValueError('listenKey')
                url=HOST[self.api.env]+('/private/ws/' if self.api.env=='Mainnet' or attempt%2==0 else '/ws/')+key
                attempt+=1
                ws=(self.connector or connect)(url,open_timeout=10,close_timeout=2,ping_interval=None)
                with self.lock:self.connected=True;self.serial+=1
                last=time.monotonic()
                while not self.stop.is_set() and not self.closed.is_set() and self.enabled():
                    if time.monotonic()-last>=25*60:
                        self.api.call('v1/listenKey','PUT');last=time.monotonic()
                    try:raw=ws.recv(timeout=5)
                    except TimeoutError:continue
                    if not raw:break
                    self.ingest(json.loads(raw));delay=2
            except Exception as e:socket_error(e)
            finally:
                with self.lock:self.connected=False;self.serial+=1
                if ws:
                    try:ws.close()
                    except Exception:pass
            self.closed.wait(delay);delay=min(60,delay*2)
