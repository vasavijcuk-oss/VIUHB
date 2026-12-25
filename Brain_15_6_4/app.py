"""Local Crypto AI Brain dashboard."""
import argparse, contextlib, hmac, html, http.server, json, os, re, secrets, sqlite3, threading, time, urllib.error, urllib.parse, urllib.request, webbrowser
from pathlib import Path
from brain import *
import dashboard,live11,profit15,settle15,net156
from stage2 import Memory, init_memory, market_url, ticker, closed_candles, quote_fresh, QUOTE_SECONDS

ROOT=Path(__file__).resolve().parent
DEFAULT={'source':'binance','symbol':'BTCUSDT','automatic':True,'internet':True,'interval':15,'hub_url':'','node':'PC-'+secrets.token_hex(3)}
MAX_BODY=12*1024*1024

def decode(raw): return json.loads(raw)
def jsonstr(x): return json.dumps(x,ensure_ascii=False,allow_nan=False)

def request_url(url, payload=None, token='',limit=MAX_BODY,timeout=12):
    req=urllib.request.Request(url,data=jsonstr(payload).encode() if payload is not None else None,headers={'User-Agent':'CryptoAIBrain/0.15.6.4 (research)','Accept':'application/json',**({'Content-Type':'application/json'} if payload is not None else {}),**({'Authorization':'Bearer '+token} if token else {})})
    # Never forward a hub authorization token to a redirect.
    if net156.binance_url(url):
        net156.GATE.reserve(net156.weight(url))
    if token:
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs): return None
        opener=urllib.request.build_opener(NoRedirect)
        stream=opener.open(req,timeout=timeout)
    else:
        try:stream=urllib.request.urlopen(req,timeout=timeout)
        except urllib.error.HTTPError as e:
            if net156.binance_url(url):net156.GATE.observe(e.headers,e.code)
            raise
    with stream as response:
        if net156.binance_url(url):net156.GATE.observe(getattr(response,'headers',None))
        raw=response.read(limit+1)
        if len(raw)>limit: raise ValueError('Відповідь завелика')
        return raw

class Store:
    def __init__(self,path):
        self.path=path; Path(path).parent.mkdir(parents=True,exist_ok=True)
        with self.db() as c:
            c.executescript('''PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS config(k TEXT PRIMARY KEY, v TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS candles(source TEXT, symbol TEXT, t INTEGER, payload TEXT NOT NULL, PRIMARY KEY(source,symbol,t));
            CREATE TABLE IF NOT EXISTS experiments(id TEXT PRIMARY KEY,source TEXT,symbol TEXT,created INTEGER,payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY AUTOINCREMENT, t INTEGER, level TEXT, msg TEXT);
            CREATE TABLE IF NOT EXISTS chat(id INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT NOT NULL);
            ''')
            init_memory(c)
            for k,v in DEFAULT.items(): c.execute('INSERT OR IGNORE INTO config VALUES(?,?)',(k,jsonstr(v)))
    @contextlib.contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=20)
        try:
            yield c; c.commit()
        except: c.rollback(); raise
        finally: c.close()
    def config(self):
        with self.db() as c: return {k:decode(v) for k,v in c.execute('SELECT k,v FROM config')}
    def set(self,values):
        with self.db() as c: c.executemany('INSERT OR REPLACE INTO config VALUES(?,?)',[(k,jsonstr(v)) for k,v in values.items()])
    def log(self,msg,level='info'):
        with self.db() as c:
            c.execute('INSERT INTO logs(t,level,msg) VALUES(?,?,?)',(now_ms(),level,str(msg)[:500]))
            c.execute('DELETE FROM logs WHERE id NOT IN (SELECT id FROM logs ORDER BY id DESC LIMIT 2000)')
    def add_candles(self,records,replace=False):
        rows=[v for r in records if (v:=validate_candle(r))]
        with self.db() as c:
            before=c.total_changes
            c.executemany(('INSERT OR REPLACE' if replace else 'INSERT OR IGNORE')+' INTO candles VALUES(?,?,?,?)',[(r['source'],r['symbol'],r['t'],jsonstr(r)) for r in rows])
            return c.total_changes-before
    def candles(self,source,symbol,limit=8000):
        with self.db() as c: return [decode(r[0]) for r in reversed(c.execute('SELECT payload FROM candles WHERE source=? AND symbol=? ORDER BY t DESC LIMIT ?',(source,symbol,limit)).fetchall())]
    def experiment(self,res):
        with self.db() as c: c.execute('INSERT OR REPLACE INTO experiments VALUES(?,?,?,?,?)',(res['id'],res['source'],res['symbol'],res['created'],jsonstr(res)))
    def latest(self,source,symbol):
        with self.db() as c: row=c.execute('SELECT payload FROM experiments WHERE source=? AND symbol=? ORDER BY created DESC,id DESC LIMIT 1',(source,symbol)).fetchone()
        return decode(row[0]) if row else None
    def chat_history(self):
        with self.db() as c: return [decode(r[0]) for r in reversed(c.execute('SELECT payload FROM chat ORDER BY id DESC LIMIT 24').fetchall())]
    def save_chat(self,items):
        with self.db() as c:
            c.executemany('INSERT INTO chat(payload) VALUES(?)',[(jsonstr(r),) for r in items])
            c.execute('DELETE FROM chat WHERE id NOT IN (SELECT id FROM chat ORDER BY id DESC LIMIT 1000)')
class Engine:
    def __init__(self,store):
        self.s=store; self.memory=Memory(store); self.lock=threading.Lock(); self.stop=threading.Event(); self.busy=False; self.job=''
        from paper import Wallet
        self.market_view=dashboard.Market(request_url)
        self.live=live11.Trader(store,self.stop)
        self.wallet=Wallet(store,request_url,self.stop)
        from assistant9 import Assistant
        self.assistant=Assistant(store)
        self.memory.question('goal-v5','goal','Які пари та інтервали хочеш відстежувати найуважніше?')
        self.s.log('Crypto AI Brain 0.15.6.4 · локальний запуск')
    def poll_market_once(self,symbol):
        # Independent from training: live quotes + recent closed/current candles.
        status_key='feed:'+symbol
        old=self.memory.get(status_key,{})
        status={'attempt':now_ms(),'quote_error':'','candle_error':''}
        q=None; wait=QUOTE_SECONDS
        try:
            q=ticker(decode(request_url(market_url('/ticker/24hr',symbol=symbol),timeout=8)),symbol)
            self.memory.save_quote(q)
        except Exception as e:
            status['quote_error']=str(e)[:200]
            if isinstance(e,urllib.error.HTTPError) and e.code in (418,429): wait=300
        self.memory.put(status_key,status)
        for key in ('quote_error','candle_error'):
            if status[key] and status[key]!=old.get(key): self.s.log(f'Binance {symbol}: {status[key]}','warn')
            elif old.get(key) and not status[key]: self.s.log(f'Binance {symbol}: зв’язок відновлено ({key}).')
        return wait
    def market_scheduler(self):
        due=0; last_symbol=None; enabled=False
        while not self.stop.is_set():
            try:
                cfg=self.s.config(); active=cfg['internet'] and cfg['source']=='binance'
                if active and (not enabled or last_symbol!=cfg['symbol'] or time.monotonic()>=due):
                    start=time.monotonic()
                    due=start+self.poll_market_once(cfg['symbol'])
                    last_symbol=cfg['symbol']
                enabled=active
            except Exception as e:
                self.s.log('Потік Binance: '+str(e)[:200],'warn'); due=time.monotonic()+QUOTE_SECONDS
                last_symbol=cfg['symbol'] if 'cfg' in locals() else None; enabled=True
            self.stop.wait(1)
    def state(self):
        cfg=self.s.config()
        with self.s.db() as c:
            chat=[dict(role=r,text=b,sources=json.loads(src)) for r,b,src in c.execute('SELECT role,body,sources FROM chat9 WHERE sid=1 ORDER BY id DESC LIMIT 24')][::-1]
            logs=[dict(t=t,level=l,msg=m) for t,l,m in c.execute('SELECT t,level,msg FROM logs ORDER BY id DESC LIMIT 60')]
            chart=c.execute('SELECT t,p FROM bars3 WHERE s=? AND m=1 ORDER BY t DESC LIMIT 180',(cfg['symbol'],)).fetchall()
        q=self.memory.quote(cfg['symbol'])
        return dict(version='0.15.6.4',memory=self.memory.questions(),config={k:cfg[k] for k in ('automatic','internet','symbol','node')},
            quote=q,quote_live=bool(cfg['internet'] and quote_fresh(q)),candles=chart[::-1],
            chat=chat,logs=logs,busy=self.busy)
    def answer(self,q,sid=1,model=''):
        return self.assistant.answer(self,q,sid,model)

def make_handler(store,engine):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*a): pass
        def respond(self,obj,code=200):
            raw=jsonstr(obj).encode(); self.send_response(code); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)
        def body(self):
            n=int(self.headers.get('Content-Length','0'))
            if n<1 or n>MAX_BODY: raise ValueError('Неправильний розмір запиту')
            if not self.headers.get('Content-Type','').startswith('application/json'): raise ValueError('Потрібен JSON')
            return decode(self.rfile.read(n))
        def same_origin(self):
            host=self.headers.get('Host','')
            if host.split(':')[0] not in ('127.0.0.1','localhost'): return False
            origin=self.headers.get('Origin')
            return not origin or origin in ('http://'+host,'https://'+host)
        def do_GET(self):
            path=urllib.parse.urlsplit(self.path).path
            if not self.same_origin(): return self.respond({'error':'Forbidden'},403)
            if path=='/api/timer' and hasattr(engine,'lab'):return self.respond(engine.lab.timer())
            if path in ('/api/signals/chart','/api/signals/top','/api/signals/top/active'):
                args=urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query,keep_blank_values=True)
                values=args.get('min',[str(dashboard.TOP_PERCENT)])
                if len(values)!=1 or not re.fullmatch('[0-9]{2,3}',values[0]) or not 52<=int(values[0])<=100:
                    return self.respond({'error':'Поріг перегляду має бути від 52 до 100%.'},400)
                minimum=int(values[0])
            if path=='/api/signals/chart':
                s=args.get('symbol',[''])[0]
                m=args.get('m',[''])[0]
                if not re.fullmatch('[A-Z0-9]{1,30}USDT',s) or m not in ('1','3','5'):
                    return self.respond({'error':'Пара або інтервал'},400)
                return self.respond(dashboard.chart(store,s,int(m),args.get('source')==['top'],minimum))
            if path=='/api/market': return self.respond(engine.market_view.snapshot(store.config()['internet']))
            if path in ('/api/signals/top','/api/signals/top/active'):
                if not hasattr(engine,'lab'):return self.respond({'error':'Лабораторія запускається'},503)
                return self.respond(dashboard.top_signals(store,active_only=path.endswith('/active'),minimum=minimum,ranked=args.get('ranked')==['1']))
            if path=='/api/signals':
                if not hasattr(engine,'lab'):return self.respond({'error':'Лабораторія запускається'},503)
                return self.respond(dashboard.signals(store))
            if path=='/api/multi' and hasattr(engine,'lab'): return self.respond(engine.lab.state())
            if path=='/api/hybrid':
                import hybrid
                args=urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                sym=args.get('symbol',[''])[0]
                period=args.get('m',['1'])[0]
                if period not in ('1','3','5') or (sym and not re.fullmatch('[A-Z0-9]{2,20}USDT',sym)):
                    return self.respond({'error':'Некоректна пара або інтервал'},400)
                return self.respond(hybrid.report(store,sym,int(period)))
            if path=='/api/outcomes':
                args=urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                mode=args.get('mode',['Paper'])[0]
                if mode not in profit15.MODES:return self.respond({'error':'Режим'},400)
                return self.respond(profit15.report(store,mode))
            if path=='/api/league':
                import league
                return self.respond(league.report(store))
            if path=='/api/paper': return self.respond(engine.wallet.state())
            if path=='/api/live':return self.respond(engine.live.state())
            if path=='/api/state': return self.respond(engine.state())
            files={'/':('index.html','text/html'),'/style.css':('style.css','text/css'),'/ui.js':('ui.js','text/javascript')}
            if path not in files: return self.respond({'error':'Not found'},404)
            name,typ=files[path]; raw=(ROOT/'static'/name).read_bytes()
            self.send_response(200); self.send_header('Content-Type',typ+'; charset=utf-8'); self.send_header('Content-Length',str(len(raw))); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'"); self.end_headers(); self.wfile.write(raw)
        def do_POST(self):
            path=urllib.parse.urlsplit(self.path).path
            try:
                if not self.same_origin(): return self.respond({'error':'Forbidden'},403)
                body=self.body()
                if not isinstance(body,dict): raise ValueError('Потрібен JSON-об’єкт')
                if path=='/api/inspect-signals':
                    try:return self.respond(live11.inspect_signals(store,body))
                    except live11.Stop as e:return self.respond({'error':str(e)},400)
                if path=='/api/live':
                    if self.headers.get('Origin')!='http://'+self.headers.get('Host','') or self.headers.get('X-Brain')!='11':
                        return self.respond({'error':'Forbidden'},403)
                    try:return self.respond(engine.live.action(body))
                    except live11.Stop as e:return self.respond({'error':str(e)},400)
                    except Exception:return self.respond({'error':'Не вдалося перевірити дані Binance.'},400)
                if path=='/api/paper':
                    engine.wallet.action(body)
                    return self.respond(engine.wallet.state())
                if path=='/api/settings':
                    cfg=store.config(); values={}
                    if 'symbol' in body:
                        if body['symbol'] not in SYMBOLS: raise ValueError('Невірна пара')
                        values['symbol']=body['symbol']
                    for k in ('automatic','internet'):
                        if k in body:
                            if type(body[k])!=bool: raise ValueError('Невірне налаштування')
                            values[k]=body[k]
                    if 'pairs3' in body:
                        if body['pairs3'] not in (10,50,100): raise ValueError('Оберіть 10, 50 або 100 пар')
                        values['pairs3']=int(body['pairs3'])
                    if False in values.values():engine.live.off('Автоторгівля зупинена в налаштуваннях.')
                    store.set(values)
                    if hasattr(engine,'lab'): engine.lab.wake.set()
                    return self.respond({'ok':True})
                if path=='/api/feedback':
                    return self.respond({'ok':True,'question':engine.memory.reply(body.get('id'),body.get('answer'))})
                if path=='/api/assistant':
                    return self.respond(engine.assistant.action(body))
                if path=='/api/chat':
                    q=str(body.get('text','')).strip()
                    if not q or len(q)>1500: raise ValueError('Введи запитання (до 1500 символів).')
                    return self.respond(engine.answer(q,int(body.get('sid',1)),str(body.get('model',''))))
                return self.respond({'error':'Not found'},404)
            except (ValueError,TypeError,KeyError,OverflowError) as e: return self.respond({'error':str(e)[:400]},400)
            except Exception as e:
                if engine: store.log(f'Помилка запиту: {type(e).__name__}','warn')
                return self.respond({'error':'Внутрішня помилка; дивись журнал.'},500)
    return Handler

def main():
    parser=argparse.ArgumentParser(description='Crypto AI Brain')
    parser.add_argument('--port',type=int); parser.add_argument('--host',default='127.0.0.1'); parser.add_argument('--data',type=Path); parser.add_argument('--no-browser',action='store_true')
    args=parser.parse_args()
    if args.host not in ('127.0.0.1','localhost'): parser.error('Local interface is localhost-only.')
    store=Store((args.data or ROOT/'data')/'futures_v10.sqlite')
    store.set({'source':'binance'})
    engine=Engine(store)
    enabled=lambda:store.config()['internet']
    engine.live.streams={env:net156.Market(env,engine.stop,enabled) for env in net156.HOST}
    engine.wallet.market155=engine.live.streams['Mainnet']
    engine.wallet.market155.start()
    port=args.port or 8765
    server=http.server.ThreadingHTTPServer((args.host,port),make_handler(store,engine))
    from multi import Lab
    engine.lab=Lab(store,request_url,engine.stop)
    import futures
    futures.migrate(store)
    for task in (lambda:engine.lab.context.loop(engine.lab),engine.lab.loop,engine.market_scheduler,engine.wallet.loop,lambda:settle15.loop(engine.live)):
        threading.Thread(target=task,daemon=True).start()
    # Allow an already submitted IOC to reach a protected or emergency exit state on Ctrl+C.
    trade_thread=threading.Thread(target=engine.live.loop,daemon=False)
    trade_thread.start()
    print(f'Crypto AI Brain local · http://{args.host}:{port}',flush=True)
    if not args.no_browser: threading.Timer(.5,lambda:webbrowser.open(f'http://127.0.0.1:{port}')).start()
    try: server.serve_forever()
    except KeyboardInterrupt: print('Stopped')
    finally:
        engine.live.off()
        engine.stop.set()
        trade_thread.join()
        server.server_close()

if __name__=='__main__': main()
