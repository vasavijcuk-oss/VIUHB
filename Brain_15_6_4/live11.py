"""Explicitly armed, process-local USD-M execution. No startup resume or order retries."""
import time,math,hashlib,hmac,json,re,secrets,threading,urllib.request,urllib.error,urllib.parse
from decimal import Decimal as D, ROUND_DOWN, ROUND_UP, InvalidOperation
import profit15,settle15,money154,timing155,net156
from brain import now_ms
from dashboard import live_rows,levels
from league import leaders
from collections import Counter

ERRORS={
    -4509:'Не вдалося підтвердити умови ордера. Потрібна звірка позиції та захисту.',
    -1003:'Ліміт запитів Binance. Зачекай перед повторною перевіркою.',
    -1007:'Час відповіді минув. Стан виконання невідомий.',
    -1021:'Розбіжність часу Binance та ПК.',-1022:'Підпис не пройшов. Перевір пару HMAC-ключів.',
    -1111:'Забагато знаків після коми для ціни або лота.',
    -2010:'Ордер відхилено. Перевір обмеження контракту та рахунку.',
    -2014:'Неправильний формат ключа API.',
    -2015:'Перевір мережу ключа, дозволи читання та Futures і список IP.',
    -2018:'Недостатньо балансу.',-2019:'Недостатньо вільної маржі.',
    -2021:'Ціна вже перетнула рівень захисного ордера.',
    -2022:'Відхилено Reduce Only. Перевір позицію та ордери закриття.',
    -2027:'Розмір перевищує ліміт для цього плеча.',
    -4003:'Неправильний обсяг.',-4004:'Обсяг нижче мінімального лота.',
    -4005:'Обсяг більший за максимальний лот.',-4014:'Ціна не кратна кроку.',
    -4023:'Обсяг не кратний кроку лота.',-4028:'Неприпустиме плече.',
    -4047:'Зміну типу маржі блокують ордери.',-4048:'Зміну типу маржі блокує позиція.',
    -4061:'Перевір режим One-way.',-4164:'Номінал нижче мінімуму контракту.',
    -4120:'Тип ордера не підтримується цим методом.',
    403:'Доступ заблоковано. Перевір мережу та доступність Binance.',
    418:'Тимчасове блокування IP.',429:'Перевищено ліміт запитів.'}

def refusal(path,method,params,code):
    # No raw response, signed URL or user credentials in errors.
    label=' · '.join(str(x) for x in (params.get('symbol'),method,path,params.get('type')) if x)
    cls=Rejected if code in (-1111,-2010,-2018,-2019,-2021,-2022,-2027,-4003,-4004,-4005,-4014,-4023,-4061,-4164) else Stop
    return cls(f"{label} · Binance {code} · "+ERRORS.get(code,'Запит відхилено або стан невідомий.')+' Перевір позиції та умовні ордери на Binance.')


HOST={'Testnet':'https://demo-fapi.binance.com','Mainnet':'https://fapi.binance.com'}
class Stop(Exception):pass
class Rejected(Stop):pass
class ClockUnavailable(Stop):pass
class NumericError(Stop):pass
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a):return None

class Binance:
    def __init__(self,env,key,secret):
        if env not in HOST or not all(isinstance(v,str) and re.fullmatch('[a-zA-Z0-9_-]{16,256}',v) for v in (key,secret)):
            raise Stop('Перевір мережу та обидва HMAC-ключі.')
        self.env,self.key,self.secret=env,key,secret.encode()
        self.http=urllib.request.build_opener(NoRedirect())
        self.clock_anchor=None
        self.order_budget=net156.OrderBudget()
        self.clock_lock=threading.Lock()
        self.clock_retry_at=0
        self.clock_status={'status':'Очікування синхронізації','attempts':0,'rtt':None}
    def timestamp(self,force=False):
        with self.clock_lock:
            now=time.monotonic_ns()//1000000
            if force or self.clock_anchor is None or now-self.clock_anchor[1]>30000:
                # A forced refresh means the previous timestamp was rejected by Binance.
                # Never sign with an unconfirmed clock or retry a trading POST.
                self.clock_anchor=None
                if not force and now<self.clock_retry_at:
                    raise ClockUnavailable('Час Binance ще не підтверджено.')
                for attempt in range(1,4):
                    if net156.GATE.state()['pause']:
                        break
                    before=time.monotonic_ns()//1000000
                    try:
                        reply=self.call('v1/time',public=True)
                        server=reply.get('serverTime') if isinstance(reply,dict) else None
                    except Stop:
                        server=None
                    after=time.monotonic_ns()//1000000
                    rtt=after-before
                    self.clock_status=dict(status='Повторна синхронізація',attempts=attempt,rtt=rtt)
                    if type(server)==int and server>0 and 0<=rtt<=2000:
                        self.clock_anchor=(server,(before+after)//2)
                        self.clock_retry_at=0
                        self.clock_status=dict(status='Синхронізовано',attempts=attempt,rtt=rtt)
                        break
                    if attempt<3 and not net156.GATE.state()['pause']:
                        time.sleep((.25,.75)[attempt-1])
                if self.clock_anchor is None:
                    self.clock_retry_at=time.monotonic_ns()//1000000+5000
                    self.clock_status=dict(self.clock_status,status='Час не підтверджено · пауза')
                    raise ClockUnavailable('Не вдалося підтвердити час Binance після повторних спроб.')
            server,anchor=self.clock_anchor
            return server+time.monotonic_ns()//1000000-anchor

    def call(self,path,method='GET',public=False,_retry=True,**params):
        headers={}
        key_only=path=='v1/listenKey'
        if not public:
            if not key_only:params.update(timestamp=self.timestamp(),recvWindow=4000)
            headers['X-MBX-APIKEY']=self.key
        q=urllib.parse.urlencode(params)
        if not public and not key_only:q+='&signature='+hmac.new(self.secret,q.encode(),hashlib.sha256).hexdigest()
        url=HOST[self.env]+'/fapi/'+path
        data=None
        if method=='POST':data=q.encode()
        elif q:url+='?'+q
        try:
            net156.GATE.reserve(net156.weight(url,params),priority=True)
            if method=='POST' and path in ('v1/order','v1/algoOrder','v1/batchOrders'):
                self.order_budget.attempt()
            with self.http.open(urllib.request.Request(url,data,headers,method=method),timeout=5) as r:
                net156.GATE.observe(getattr(r,'headers',None))
                self.order_budget.observe(getattr(r,'headers',None))
                reply=json.load(r)
        except net156.RatePause:
            raise Stop('Пауза API · локальний ліміт запитів. Перевір стан позицій на Binance.') from None
        except urllib.error.HTTPError as e:
            net156.GATE.observe(e.headers,e.code)
            self.order_budget.observe(e.headers)
            try:code=int(json.loads(e.read(4096))['code'])
            except Exception:code=e.code
            if code in (-1003,418,429):net156.GATE.observe(e.headers,418 if code==418 else 429)
            if code==-1021 and not public and not key_only:
                self.timestamp(force=True)
                if method=='GET' and _retry:
                    return self.call(path,method,public,_retry=False,**params)
                raise Stop('Binance −1021: час синхронізовано. Торговий запит не повторено; перевір позиції та ордери.') from None
            if code==-4046 and path=='v1/marginType':return {}
            raise refusal(path,method,params,code) from None
        except Exception:
            raise Stop(f'{method} {path} · Немає підтвердження Binance. Перевір позиції та ордери на біржі.') from None
        if isinstance(reply,dict) and int(reply.get('code',200))!=200:
            code=int(reply['code'])
            if code in (-1003,418,429):net156.GATE.observe(None,418 if code==418 else 429)
            raise refusal(path,method,params,code)
        return reply

def number(v,field='число'):
    # Do not log raw API values: they may contain unexpected sensitive text.
    try:x=D(str(v))
    except (InvalidOperation,ValueError,TypeError):
        raise NumericError(f'Помилка числового параметра · {field}: відсутнє або некоректне число.') from None
    if not x.is_finite():raise NumericError(f'Помилка числового параметра · {field}: число не скінченне.')
    return x

def positive(v,field):
    x=number(v,field)
    if x<=0:raise NumericError(f'Помилка числового параметра · {field}: має бути більше нуля.')
    return x

def settings(b):
    for k,lo,hi in [('lev',1,10),('slots',0,20),('threshold',52,100)]:
        if type(b.get(k))!=int or not lo<=b[k]<=hi:raise Stop('Перевір плече, кількість позицій і поріг.')
    if b.get('minutes',0) not in [0,1,3,5] or type(b.get('minutes',0))!=int:raise Stop('Некоректний інтервал.')
    pause=b.get('entryPause',60)
    if type(pause)!=int or not 5<=pause<=3600:raise Stop('Пауза між входами: ціле число від 5 до 3600 секунд.')
    budget,margin,loss=[number(b.get(k),'налаштування.'+k) for k in ('budget','margin','loss')]
    if not (D('.01')<=margin and margin*max(1,b['slots'])<=budget<=1000000 and D('.01')<=loss<=budget):
        raise Stop('Сума маржі всіх місць і ліміт збитку мають вкладатися в бюджет.')
    mode=b.get('exitMode','time')
    if mode not in ('time','fixed','trail'):raise Stop('Некоректний режим виходу.')
    gain,drop,trail=[number(b.get(k,d),'налаштування.'+k) for k,d in [('gain',1),('drop',1),('trail',0.5)]]
    if not all(D('.01')<=v<=D('50') for v in (gain,drop,trail)):raise Stop('Відсотки виходу: 0,01–50.')
    try:target_net,max_loss_net=[money154.amount(b.get(k,0)) for k in ('targetNet','maxLossNet')]
    except ValueError as e:raise Stop(str(e)) from None
    if max_loss_net>min(margin,loss):raise Stop('Максимальний збиток угоди не може перевищувати маржу або денний ліміт.')
    profit_filter=b.get('profitFilter',False)
    if type(profit_filter)!=bool:raise Stop('Перевір фільтр угод.')
    source=b.get('source','regular')
    symbol=b.get('symbol','')
    direction=b.get('direction','')
    strict=b.get('strict',False)
    if source not in ('regular','top','leaders') or type(strict)!=bool or direction not in ('','LONG','SHORT'):
        raise Stop('Перевір джерело та напрямок сигналів.')
    if not isinstance(symbol,str) or (symbol and not re.fullmatch('[A-Z0-9]{1,30}USDT',symbol)):
        raise Stop('Укажи повну пару, наприклад BTCUSDT.')
    return dict(entryPause=pause,targetNet=target_net,maxLossNet=max_loss_net,exitMode=mode,gain=gain,drop=drop,trail=trail,profitFilter=profit_filter,source=source,symbol=symbol,direction=direction,strict=strict and source=='top',budget=budget,margin=margin,loss=loss,lev=b['lev'],slots=b['slots'],threshold=b['threshold'],minutes=b.get('minutes',0))

def rounded(v,step,up=False):
    return (v/step).to_integral_value(rounding=ROUND_UP if up else ROUND_DOWN)*step

def plan(info,signal,quote,mark,cfg,reasons=None,fee=None,preflight=False):
    def skip(msg):
        if reasons is not None:reasons.append(msg)
    if not info or info.get('status')!='TRADING' or info.get('contractType')!='PERPETUAL' or info.get('quoteAsset')!='USDT':
        return skip('Немає активного контракту USDT у цій мережі')
    f={r['filterType']:r for r in info['filters']}
    lot,price_filter=f['LOT_SIZE'],f['PRICE_FILTER']
    tick,step=positive(price_filter.get('tickSize'),'PRICE_FILTER.tickSize'),positive(lot.get('stepSize'),'LOT_SIZE.stepSize')
    bid,ask=positive(quote.get('bidPrice'),'bookTicker.bidPrice'),positive(quote.get('askPrice'),'bookTicker.askPrice')
    ref=positive(signal.get('entry'),'signal.entry')
    if not 0<bid<=ask<=bid*D('1.001') or min(tick,step,ref,mark)<=0:return skip('Спред понад 0,10% або хибна ціна')
    long=signal['side']=='LONG'
    price=ask if long else bid
    if abs(price/ref-1)>D('.01') or price%tick:return skip('Ціна відхилилася понад 1% або не відповідає кроку')
    if cfg.get('exitMode','time')=='trail':
        sign=1 if long else -1
        sl=rounded(price*(1-sign*cfg['drop']/100),tick,long)
        tp=rounded(price*(1+sign*cfg['gain']/100),tick,not long)
    else:
        sl=rounded(positive(signal.get('sl'),'signal.sl'),tick,long)
        tp=rounded(positive(signal.get('tp'),'signal.tp'),tick,not long)
    qty=rounded(cfg['margin']*cfg['lev']/max(price,mark),step)
    for rule in (lot,f.get('MARKET_LOT_SIZE')):
        if not rule:continue
        stride=number(rule.get('stepSize'),rule.get('filterType','LOT')+'.stepSize')
        if not number(rule.get('minQty'),rule.get('filterType','LOT')+'.minQty')<=qty<=number(rule.get('maxQty'),rule.get('filterType','LOT')+'.maxQty') or (stride and qty%stride):
            return skip(f"Лот {qty:f} поза межами {rule['minQty']}–{rule['maxQty']} або кроком {stride:f}")
    rule=f.get('MIN_NOTIONAL') or f.get('NOTIONAL') or {}
    minimum=number(rule.get('notional',rule.get('minNotional')),'MIN_NOTIONAL.notional')
    nominal=qty*min(price,mark)
    if nominal<minimum:return skip(f'Номінал після округлення {nominal:f} USDT < мінімуму {minimum:f} USDT')
    if rule.get('maxNotional') and qty*max(price,mark)>number(rule.get('maxNotional'),'NOTIONAL.maxNotional'):return skip('Номінал перевищує ліміт')
    if preflight:return True
    base_sl,base_tp=sl,tp
    target,loss=cfg.get('targetNet',D(0)),cfg.get('maxLossNet',D(0))
    if target or loss:
        if fee is None:return skip('Немає підтвердженої ставки комісії')
        sign=1 if long else -1
        sl,tp=money154.levels(price,qty,sign,fee,target,loss,sl,tp)
        sl,tp=rounded(sl,tick,long),rounded(tp,tick,long if target else not long)
    if min(sl,tp)<=0 or not all((sl<v<tp if long else tp<v<sl) for v in [price,mark]):
        return skip('Ціна вже поза межами SL і TP після округлення; перевір ціль і витрати')
    low,high=[number(price_filter.get(k,0),'PRICE_FILTER.'+k) for k in ('minPrice','maxPrice')]
    if min(price,sl,tp)<low or high and max(price,sl,tp)>high:return skip('Ціна поза межами PRICE_FILTER')
    risk=qty*(abs(price-sl)+price*max(D('.003'),2*fee if fee is not None else D(0)))
    if risk>=cfg['margin'] or risk>cfg['loss']:return skip(f"Розрахунковий ризик {risk:.4f} USDT перевищує ліміт або маржу ({cfg['loss']} / {cfg['margin']} USDT)")
    return dict(price=format(price,'f'),qty=format(qty,'f'),sl=format(sl,'f'),tp=format(tp,'f'),
                side='BUY' if long else 'SELL',exit='SELL' if long else 'BUY',risk=risk,
                **(dict(fee=fee,targetNet=target,maxLossNet=loss,baseSL=base_sl,baseTP=base_tp,tick=tick,low=low,high=high) if target or loss else {}))

def reprice_fill(p,order,remaining,margin):
    if not (p.get('targetNet') or p.get('maxLossNet')):return
    entry,qty=positive(order.get('avgPrice'),'order.avgPrice'),positive(p.get('qty'),'позиція.qty')
    sign=1 if p['side']=='BUY' else -1
    fee=p['fee']
    sl,tp=money154.levels(entry,qty,sign,fee,p['targetNet'],p['maxLossNet'],p['baseSL'],p['baseTP'])
    sl=rounded(sl,p['tick'],sign==1)
    tp=rounded(tp,p['tick'],sign==1 if p['targetNet'] else sign==-1)
    risk=qty*(abs(entry-sl)+entry*max(D('.003'),2*fee))
    if not (min(sl,tp,entry)>0 and (sl<entry<tp if sign==1 else tp<entry<sl)
        and min(sl,tp)>=p['low'] and (not p['high'] or max(sl,tp)<=p['high'])
        and risk<margin and risk<=remaining):
        raise Stop('Після виконання входу сума або ризик не дозволяють встановити SL/TP.')
    p.update(sl=format(sl,'f'),tp=format(tp,'f'),risk=risk)

def signals(store,cfg,since,now,stats=None,skip=None,mode=None):
    selected=cfg.get('minutes',0)
    stats=stats if stats is not None else Counter()
    out=[]
    with store.db() as c:
        c.execute('BEGIN')
        ranked=cfg.get('source')=='leaders'
        ranks={(s,k):i for i,(s,k,n,h) in enumerate(leaders(c),1)} if ranked else {}
        for a in live_rows(c,now,selected):
            m=a['m']
            s,side,p,due=a['symbol'],a['side'],a['confidence'],a['expires']
            t=due-m*60000
            candidate=dict(symbol=s,m=m,side=side,entry=a['entry'],p=p,due=due,created=a['created'],
                           until=due-5000,id=f'{s}/{m}/{t}',rank=ranks.get((s,m)))
            def reject(label,why=None):
                stats[label]+=1
                if skip:skip(candidate,why or label)
            if cfg.get('symbol') and s!=cfg['symbol']:continue
            if not re.fullmatch('[A-Z0-9]{1,30}USDT',s):reject('формат пари');continue
            if a['created']<=since:reject('до запуску','Створено до запуску AI');continue
            if side not in ('LONG','SHORT'):reject('WAIT','WAIT · немає напрямку входу');continue
            if cfg.get('direction') and side!=cfg['direction']:reject('інший напрямок');continue
            if ranked and not candidate['rank']:reject('поза десяткою','Пара на цьому інтервалі поза десяткою «Розвитку AI»');continue
            if cfg.get('source')=='top' and cfg.get('strict'):
                record=c.execute('SELECT n,h FROM pairs7 WHERE s=? AND m=?',(s,m)).fetchone()
                if not record or record[0]<100 or record[1]/record[0]<.7:
                    reject('менше 100 перевірок або точність <70%');continue
            if p<cfg['threshold']/100:
                reject('нижче порога',f"AI {p:.3%} нижче порога {cfg['threshold']}%");continue
            if due<=now+12000:reject('близько закриття','До закриття свічки не більше 12 с');continue
            tp,sl=levels(c,s,m,t,a['entry'],side)
            if sl is None:reject('немає ATR','Немає даних для розрахунку TP і SL');continue
            if not selected:
                score,why=timing155.experience(c,s,m,side,p,mode)
                candidate.update(score=score,why=why)
            out.append(dict(candidate,sl=sl,tp=tp))
    return sorted(out,key=lambda a:(a['rank'] or 0,-a['p'],a['symbol'])) if selected else sorted(out,key=lambda a:(-a['score'],a['rank'] or 0,-a['p'],a['symbol'],a['m']))

def inspect_signals(store,b):
    """Pure local screening. No client, account, network or order methods."""
    cfg=settings(b)
    now=now_ms()
    rows=[]
    def row(a,reason):
        return [a['id'],now,a['symbol'],a['m'],a['side'],a['p'],a['due'],reason]
    passed=signals(store,cfg,0,now,skip=lambda a,r:rows.append(row(a,r)))
    return {'now':now,'pass':len(passed),'rows':[row(a,a.get('why','Проходить відбір сигналів')) for a in passed]+rows}

def exit_reason(p,row,now):
    mode=p.get('exitMode','time')
    if mode=='time':return 'Вихід за часом' if now>=p['due'] else None
    if mode!='trail':return None
    entry,mark=positive(row.get('entryPrice'),'positionRisk.entryPrice'),positive(row.get('markPrice'),'positionRisk.markPrice')
    if min(entry,mark)<=0:raise Stop('Некоректна ціна супроводу.')
    move=(mark/entry-1)*100*(1 if p['side']=='BUY' else -1)
    peak=max(p.get('peak',D(0)),move)
    p['peak']=peak
    distance=positive(p.get('trail'),'налаштування.trail')
    if peak>=distance and peak-move>=distance:return 'Динамічний вихід за відступом'
    return None

class Trader:
    def __init__(self,store,stop):
        self.store,self.stop=store,stop
        self.lock=threading.Lock()
        self.guard=threading.Lock()
        self.client=None
        self.token=None
        self.active=None
        self.held={}
        self.held_client=None
        self.manual_cutoff={}
        self.last_entry_attempt=None
        self.status='Вимкнено'
        self.account={}
        self.log=[]
        self.decisions=[]
        self.scan=""
        self.detail=""
        self.latest=0
        self.used=set()
        self.last=0
        self.busy=False
        self.generation=0
        self.safety=''
        self.urgent=False
    def safety_state(self,s,text,urgent=False):
        self.urgent=urgent
        self.safety=(self.client.env+' · ' if self.client else '')+s+' · '+text
    def uncertain(self,s,text):
        self.safety_state(s,text+' Перевір позицію й умовні ордери на Binance негайно.',True)
        raise Stop(self.safety)
    def note(self,msg):
        self.status=msg
        try:self.store.log('Торгівля · '+msg)
        except Exception:pass
        self.log=([ [now_ms(),msg] ]+self.log)[:30]
    def decision(self,a,why):
        # Replace an earlier check of the same candle. No keys, URLs or exchange payloads.
        item=[a['id'],now_ms(),a['symbol'],a['m'],a['side'],a['p'],a['due'],why]
        self.decisions=[item]+[d for d in self.decisions if d[0]!=item[0]][:299]
    def entry_delay(self):
        base=getattr(self,'cfg',{}).get('entryPause',60)
        now=time.monotonic()
        orders=getattr(self.client,'order_budget',None)
        counts=orders.state() if orders else {}
        gate=net156.GATE.state() if orders or getattr(self,'streams',{}).get(getattr(self.client,'env',None)) else {}
        weight=max(gate.get('localWeight',0),gate.get('reportedWeight') or 0)
        cap=gate.get('limit',1800)
        pressure=weight>=.70*cap or any(r['used']>=.70*r['cap'] for r in counts.values())
        hard=weight>cap-350 or any(r['used']>=.80*r['cap'] or r['used']+4>=r['cap'] for r in counts.values())
        effective=max(base,120) if pressure else base
        remaining=max(0,effective-(now-self.last_entry_attempt)) if self.last_entry_attempt is not None else 0
        api_pause=gate.get('pause',0)
        if api_pause:reason='Пауза API Binance'
        elif hard:reason='Резерв API / ордерів для захисту'
        elif remaining:reason='Адаптивна пауза' if pressure else 'Пауза між входами'
        else:reason=''
        remaining=max(remaining,api_pause,5 if hard else 0)
        return dict(base=base,effective=effective,remaining=math.ceil(remaining),reason=reason,orders=counts,pressure=pressure,blocked=bool(remaining))

    def state(self):
        market=getattr(self,'streams',{}).get(self.client.env) if self.client else None
        user=getattr(self,'user_events',None)
        manual={}
        if self.client is not None and self.held_client is self.client and not self.urgent:
            manual={s:p['guards'][0][0] for s,p in list(self.held.items()) if p.get('filled') and p.get('guards') and not p.get('exitSent')}
        return dict(entryDelay1564=self.entry_delay(),manualClose1563=manual,slotEpoch1563=self.generation,clock1561=getattr(self.client,'clock_status',{}),clockPaused=bool(getattr(self,'clock_pause_since',None) is not None and self.active),api156=net156.GATE.state(),market156=market.status() if market else {},user156=user.state() if user else {},safety=self.safety,urgent=self.urgent,on=bool(self.active),env=self.client.env if self.client else None,status=self.status,
                    account=self.account,stamp=self.latest,events=self.log,busy=self.busy,
                    scan=self.scan,detail=self.detail,decisions=self.decisions,config={k:float(v) if isinstance(v,D) else v for k,v in getattr(self,'cfg',{}).items()})
    def off(self,msg='Вимкнено. Перевір позиції та умовні ордери на Binance.'):
        with self.guard:
            self.generation+=1
            self.active=self.token=None
            if getattr(self,'user_events',None):self.user_events.close();self.user_events=None
            self.note(msg)
    def ensure(self,run):
        cfg=self.store.config()
        if not run or run!=self.active or self.stop.is_set() or not cfg['internet'] or not cfg['automatic']:raise Stop('Вимкнено')
    def snapshot(self,api):
        b=next(r for r in api.call('v3/balance') if r['asset']=='USDT')
        rows=api.call('v3/positionRisk')
        pos={r['symbol']:r for r in rows if number(r.get('positionAmt'),'positionRisk.positionAmt')}
        pnl=sum((number(r.get('unRealizedProfit'),'positionRisk.unRealizedProfit') for r in pos.values()),D(0))
        day=api.timestamp()//86400000*86400000
        income=api.call('v1/income',startTime=day,limit=1000)
        if len(income)>=1000:raise Stop('Неповна історія за добу. Нові входи вимкнено.')
        def total(types):
            return sum((number(r.get('income'),'income.income') for r in income if r['asset']=='USDT' and r['incomeType'] in types),D(0))
        fees=total(['COMMISSION'])
        net=fees+total(['REALIZED_PNL','FUNDING_FEE','INSURANCE_CLEAR'])+pnl
        free=number(b.get('availableBalance'),'balance.availableBalance')
        self.account=dict(balance=b['balance'],free=str(free),pnl=str(net),fees=str(fees),positions=[
          [s,'LONG' if number(r.get('positionAmt'),'positionRisk.positionAmt')>0 else 'SHORT',r['positionAmt'],r['entryPrice'],r['markPrice'],r.get('isolatedMargin','—'),r.get('initialMargin','—'),r['unRealizedProfit']] for s,r in pos.items()],
          realized=str(total(['REALIZED_PNL'])),closed_net=str(net-pnl),
          income_rows=[[r.get('time'),r.get('symbol',''),r['incomeType'],r['income'],r['asset']] for r in sorted(income,key=lambda r:r.get('time',0),reverse=True)])
        details={}
        for s,r in pos.items():
            p=self.held.get(s,{})
            gross=number(r.get('unRealizedProfit'),'positionRisk.unRealizedProfit')
            fee=p.get('fee')
            if fee is None:
                cached=getattr(self,'fee_cache',{}).get((api.env,s))
                if cached:fee=cached[1]
            estimate=None
            if fee is not None:
                estimate=gross-abs(number(r.get('positionAmt'),'positionRisk.positionAmt'))*(positive(r.get('entryPrice'),'positionRisk.entryPrice')+positive(r.get('markPrice'),'positionRisk.markPrice'))*fee
            details[s]=dict(minutes=p.get('m'),choice=p.get('choice',''),net=str(estimate) if estimate is not None else None,
                            target=str(p.get('targetNet',0)),loss=str(p.get('maxLossNet',0)))
        self.account['position_details']=details
        self.latest=now_ms()
        return pos,net,free
    def action(self,b):
        action=b.get('action')
        if action=='off':
            self.off()
            return self.state()
        if not self.lock.acquire(False):raise Stop('Дочекайся завершення перевірки.')
        try:
            gen=self.generation
            if action=='entryPause':
                if not self.active or b.get('env')!=self.client.env or b.get('epoch')!=self.generation:
                    raise Stop('Сеанс змінився. Онови стан.')
                pause=b.get('entryPause')
                if type(pause)!=int or not 5<=pause<=3600:raise Stop('Пауза між входами: 5–3600 секунд.')
                with self.guard:
                    if gen!=self.generation or not self.active:raise Stop('Сеанс вимкнено.')
                    self.cfg['entryPause']=pause
                    self.note('Пауза між новими входами: '+str(pause)+' с. Захисні та ручні виходи без додаткової паузи.')
                return self.state()
            if action=='slots':
                if not self.active or b.get('env')!=self.client.env or b.get('epoch')!=self.generation:
                    raise Stop('Сеанс змінився. Онови стан і вибери ліміт повторно.')
                n=b.get('slots')
                if type(n)!=int or not 0<=n<=20:raise Stop('Кількість одночасних позицій: 0–20.')
                if self.cfg['margin']*max(1,n)>self.cfg['budget']:
                    raise Stop('Маржа всіх місць перевищує заданий бюджет. Зменш кількість або зміни бюджет після вимкнення.')
                with self.guard:
                    if gen!=self.generation or not self.active:raise Stop('Сеанс вимкнено.')
                    previous=self.cfg['slots']
                    self.cfg['slots']=n
                    if previous==0 and n>0:self.since=now_ms()
                    self.note('Ліміт одночасних позицій: '+str(n)+(' · нові входи на паузі; захист діє.' if n==0 else ' · відкриті позиції не закриваються примусово.'))
                return self.state()
            if action=='closePosition':
                return self.manual_close(b)
            if self.active:raise Stop('Спочатку вимкни автоматичну торгівлю.')
            if action=='disconnect':
                self.off('Відключено. Перевір позиції на біржі.')
                self.client=None
                self.account={}
                self.latest=0
                return self.state()
            if not self.store.config()['internet']:raise Stop('Інтернет вимкнено.')
            if action=='connect':
                self.token=self.client=None
                self.account={}
                api=Binance(b.get('env'),b.get('key'),b.get('secret'))
                self.snapshot(api)
                self.decisions=[]
                self.client=api
                market=getattr(self,'streams',{}).get(api.env)
                if market:market.start()
                self.note(api.env+' · баланс отримано. Автоторгівля вимкнена.')
                self.token=secrets.token_urlsafe(24)
                return dict(self.state(),token=self.token)
            api=self.client
            if not api:raise Stop('Спочатку підключи Binance.')
            if action=='refresh':
                self.snapshot(api)
                with self.guard:
                    if gen!=self.generation:raise Stop('Перевірку скасовано.')
                    self.token=secrets.token_urlsafe(24)
                    return dict(self.state(),token=self.token)
            if action!='on' or not self.token or b.get('token')!=self.token or b.get('confirm')!=api.env:
                raise Stop('Підключи рахунок повторно й підтвердь запуск.')
            self.token=None
            cfg=settings(b)
            if not self.store.config()['automatic']:raise Stop('Увімкни автонавчання.')
            if api.call('v1/positionSide/dual')['dualSidePosition'] is not False:raise Stop('Потрібен режим One-way.')
            if api.call('v1/multiAssetsMargin')['multiAssetsMargin'] is not False:raise Stop('Потрібен режим Single-Asset.')
            pos,net,free=self.snapshot(api)
            if pos or api.call('v1/openOrders') or api.call('v1/openAlgoOrders'):raise Stop('Потрібен рахунок без позицій і відкритих ордерів.')
            if free<cfg['budget']:raise Stop('Недостатньо доступних USDT для бюджету.')
            if net<=-cfg['loss']:raise Stop('Досягнуто денного ліміту збитку.')
            exchange=api.call('v1/exchangeInfo',public=True)
            self.info={r['symbol']:r for r in exchange['symbols']}
            if getattr(api,'order_budget',None):api.order_budget.configure(exchange.get('rateLimits',[]))
            if cfg['symbol'] and cfg['symbol'] not in self.info:raise Stop('Контракт відсутній у вибраній мережі.')
            with self.guard:
                if gen!=self.generation:raise Stop('Запуск скасовано.')
                self.cfg,self.held,self.used=cfg,{},set()
                self.held_client=api
                self.manual_cutoff={}
                self.fee_cache={}
                self.safety=''
                self.urgent=False
                self.since=self.last=now_ms()
                self.clock_pause_since=None
                self.scan=self.detail=''
                self.decisions=[]
                self.last_scan=None
                self.active=secrets.token_hex(12)
                self.note(api.env+' · увімкнено вручну. Очікую новий сигнал.')
                if getattr(self,'streams',{}).get(api.env):
                    self.user_events=net156.UserEvents(api,self.stop,lambda:self.store.config()['internet'])
                    self.user_events.start()
                    self.account_event_serial=-1
            return self.state()
        except Stop as e:
            self.note(str(e))
            raise
        except Exception as e:
            self.note('Не вдалося перевірити відповідь Binance · '+type(e).__name__)
            raise Stop(self.status) from None
        finally:self.lock.release()
    def manual_close(self,b):
        # Called only by action() under the execution lock. A stale UI ticket
        # must never close a newer position, or a position on another account.
        s=b.get('symbol')
        if not isinstance(s,str) or not re.fullmatch('[A-Z0-9]{1,30}USDT',s):
            raise Stop('Некоректна пара.')
        p=self.held.get(s)
        if (self.client is None or self.held_client is not self.client or b.get('env')!=self.client.env
                or self.urgent or not p or not p.get('filled') or not p.get('guards')
                or p.get('exitSent') or b.get('ticket')!=p['guards'][0][0]):
            raise Stop('Позиція або сеанс змінилися. Перевір стан на Binance; повторного ордера немає.')
        if not self.store.config()['internet'] or self.stop.is_set():raise Stop('Немає доступу до Binance.')
        self.busy=True
        try:
            result=self.close(p['run'],s,p,manual=True)
            self.manual_cutoff[s]=now_ms()
            self.safety_state(s,'Ручне закриття · '+result)
            self.note(self.safety)
            # Do not reuse a startup permission issued before this account change.
            self.token=None
        except Exception as e:
            message=str(e) if isinstance(e,Stop) else 'Ручне закриття не підтверджено. Перевір Binance.'
            self.off(message)
            raise Stop(message) from None
        finally:self.busy=False
        return self.state()

    def send(self,run,path,method='POST',**fields):
        self.ensure(run)
        if path=='order' and fields.get('type')=='LIMIT' and now_ms()-self.latest>20000:
            raise Stop('Баланс застарів. Перевір умовні ордери.')
        return self.client.call('v1/'+path,method,**fields)
    def pending(self,s=None):
        rows=self.client.call('v1/openAlgoOrders',**({'symbol':s} if s else {}))
        if not isinstance(rows,list):raise Stop('Некоректна відповідь умовних ордерів.')
        return {r['clientAlgoId']:r for r in rows}
    def protected(self,s,p,pending=None):
        if pending is None:pending=self.pending(s)
        return all(k in pending and pending[k]['algoStatus']=='NEW' and pending[k]['side']==p['exit']
                   and pending[k]['symbol']==s and pending[k]['orderType']==typ
                   and str(pending[k]['closePosition']).lower()=='true'
                   and pending[k]['workingType']=='MARK_PRICE'
                   and positive(pending[k].get('triggerPrice'),'openAlgoOrders.'+field+'.triggerPrice')==positive(p.get(field),'план.'+field)
                   for k,typ,field in p['guards'])
    def position_row(self,s):
        rows=self.client.call('v3/positionRisk',symbol=s)
        if not isinstance(rows,list) or len(rows)>1:raise Stop('Некоректна відповідь позиції.')
        if not rows:return None
        r=rows[0]
        if r['symbol']!=s or r.get('positionSide')!='BOTH':raise Stop('Позиція не відповідає One-way.')
        return r
    def position(self,s):
        r=self.position_row(s)
        return number(r.get('positionAmt'),'positionRisk.positionAmt') if r is not None else D(0)

    def confirmed_fill_price(self,s,p,order):
        # RESULT can contain an unusable avgPrice. Never replace it with a
        # requested price, live quote or zero. Use the actual matching position.
        try:return positive(order.get('avgPrice'),'order.avgPrice')
        except NumericError as initial:
            expected=positive(p.get('qty'),'позиція.qty')*(1 if p['side']=='BUY' else -1)
            for delay in (0,.10,.20):
                if delay:time.sleep(delay)
                row=self.position_row(s)
                if row is None:continue
                amount=number(row.get('positionAmt'),'positionRisk.positionAmt')
                if amount and amount!=expected:
                    self.uncertain(s,'Обсяг або напрямок позиції не відповідає підтвердженому входу.')
                if amount!=expected:continue
                p['seen']=True
                try:entry=positive(row.get('entryPrice'),'positionRisk.entryPrice')
                except NumericError:continue
                self.note(s+' · order.avgPrice недоступна · фактична ціна входу звірена через positionRisk.entryPrice.')
                return entry
            raise NumericError(str(initial)+' positionRisk.entryPrice також не підтверджено.') from None

    def size(self,s,p):
        amount=self.position(s)
        if amount and amount!=positive(p.get('qty'),'позиція.qty')*(1 if p['side']=='BUY' else -1):
            self.uncertain(s,'Змінився напрямок або обсяг. Чужу позицію не закриваю.')
        return amount

    def flat(self,s,p):
        # A missing row on one stale account snapshot is insufficient.
        zeros=0
        for delay in (0,.10,.20,.35):
            if delay:time.sleep(delay)
            zeros=0 if self.size(s,p) else zeros+1
            if zeros==2:return True
        return False

    def clean(self,run,s,p):
        # Caller has verified two flat readings. Never cancel by symbol alone.
        pending=self.pending(s)
        for k,_,_ in p['guards']:
            if k in pending:
                if self.size(s,p):self.uncertain(s,'Позиція знову відкрита. Захист залишено.')
                self.client.call('v1/algoOrder','DELETE',clientAlgoId=k)
        if self.pending(s):raise Stop('Залишилися умовні ордери. Перевір Binance.')

    def finish_flat(self,run,s,p):
        try:self.clean(run,s,p)
        except Exception:
            self.uncertain(s,'Позиція була нульовою, але очищення умовних ордерів не підтверджено.')
        self.stage_lesson(p,now_ms()+30000)
        self.held.pop(s,None)
        self.account['positions']=[r for r in self.account.get('positions',[]) if r[0]!=s]
    def stage_lesson(self,p,at):
        if 'lesson' not in p:return
        try:settle15.save(self.store,p['lesson'],at)
        except Exception:self.note('Звірку угоди не збережено. Перевір локальну базу.')
    def close(self,run,s,p,emergency=False,manual=False):
        # While holding the same execution lock, finish only the exit of our confirmed fill.
        # An off request prevents new entries, including another entry for this symbol.
        if self.held.get(s) is not p or not p.get('filled') or p.get('run')!=run:
            self.uncertain(s,'Немає підтвердженого власного входу.')
        if not emergency and not manual:self.ensure(run)
        if p.get('exitSent'):self.uncertain(s,'Вихід уже надіслано. Повтору немає.')
        try:
            if not self.size(s,p):
                if not p.get('seen') or not self.flat(s,p):
                    self.uncertain(s,'Виконання входу є, стан позиції не підтверджено.')
                self.finish_flat(run,s,p)
                return 'Біржа вже показує нульову позицію.'
        except Exception:
            if self.urgent:raise
            self.uncertain(s,'Не вдалося звірити обсяг перед виходом.')
        cid='exit'+secrets.token_hex(10)
        p['exitSent']=True
        self.safety_state(s,'Аварійний вихід · перевіряю виконання' if emergency else 'Ручне закриття · перевіряю виконання' if manual else 'Закриваю позицію')
        problem=''
        try:
            r=self.client.call('v1/order','POST',symbol=s,side=p['exit'],type='MARKET',reduceOnly='true',
                               quantity=p['qty'],newClientOrderId=cid,newOrderRespType='RESULT')
            if r.get('status')!='FILLED' or number(r.get('executedQty'),'exit.executedQty')!=positive(p.get('qty'),'позиція.qty'):
                problem='Неповне виконання виходу.'
            if 'lesson' in p and r.get('orderId'):
                p['lesson'].update(exitClient=cid,exitId=str(r['orderId']),emergency=emergency,manual=manual)
        except Exception as e:
            problem=str(e) if isinstance(e,Stop) else 'Немає відповіді про вихід.'
        try:flat=self.flat(s,p)
        except Exception:flat=False
        if not flat:
            self.uncertain(s,problem+' Закриття НЕ підтверджено. Можлива відкрита позиція. Повторного ордера немає.')
        self.finish_flat(run,s,p)
        return 'Позиція нульова за двома перевірками.' if problem else 'Закриття підтверджено.'

    def abort_exposure(self,run,s,p,err):
        cause=str(err) if isinstance(err,Stop) else 'Помилка перевірки захисту.'
        if self.urgent:raise Stop(self.safety) from None
        try:result=self.close(run,s,p,True)
        except Exception as e:
            detail=str(e) if isinstance(e,Stop) else 'Вихід не підтверджено. Перевір Binance негайно.'
            if self.urgent:detail=detail.removeprefix(self.client.env+' · '+s+' · ')
            self.safety_state(s,cause+' · '+detail,True)
        else:
            self.safety_state(s,cause+' · Аварійна перевірка. '+result)
        raise Stop(self.safety) from None

    def read_fill(self,order,s,p,prefix):
        if (order['symbol']!=s or order['clientOrderId']!=prefix or order['side']!=p['side']
                or order['status'] not in ('FILLED','EXPIRED','CANCELED','EXPIRED_IN_MATCH')
                or not order.get('orderId')):
            raise Stop('Не підтверджено відповідність ордера.')
        q=number(order.get('executedQty'),'order.executedQty')
        if q<0 or q>positive(p.get('qty'),'позиція.qty') or (order['status']=='FILLED' and q!=positive(p.get('qty'),'позиція.qty')):
            raise Stop('Обсяг входу не підтверджено.')
        return q

    def submit_entry(self,run,s,p,prefix):
        self.ensure(run)
        if self.client.timestamp()>=p['due']-5000 or now_ms()-self.latest>20000:
            raise Stop('Застарів сигнал або баланс до входу.')
        self.last_entry_attempt=time.monotonic()
        self.safety_state(s,'Надсилаю вхід IOC · очікую підтвердження')
        try:
            order=self.send(run,'order',symbol=s,side=p['side'],type='LIMIT',price=p['price'],quantity=p['qty'],
                            timeInForce='IOC',newClientOrderId=prefix,newOrderRespType='RESULT')
            return order,self.read_fill(order,s,p,prefix)
        except Rejected as e:
            self.safety_state(s,'Вхід відхилено. '+str(e))
            raise
        except Exception as e:
            # Unknown POST outcome: only GET by this exact client id. Never resubmit the IOC.
            problem=str(e) if isinstance(e,Stop) else 'Немає підтвердження входу.'
            for delay in (0,.15,.35):
                if delay:time.sleep(delay)
                try:
                    order=self.client.call('v1/order',symbol=s,origClientOrderId=prefix)
                    return order,self.read_fill(order,s,p,prefix)
                except Exception:pass
            self.uncertain(s,problem+' Невідомий стан входу. Повтору немає.')

    def protect_fill(self,run,s,p):
        for delay in (0,.08,.16,.32):
            if delay:time.sleep(delay)
            if self.size(s,p):
                p['seen']=True
                break
        if not p.get('seen'):raise Stop('Біржа ще не показала виконаний вхід.')
        for k,typ,field in p['guards']:
            if p.get('exitMode','time')=='time' and self.client.timestamp()>=p['due']:raise Stop('Інтервал завершився під час входу.')
            self.safety_state(s,'Позицію підтверджено · встановлюю '+field.upper())
            self.send(run,'algoOrder',symbol=s,side=p['exit'],algoType='CONDITIONAL',type=typ,
                      triggerPrice=p[field],workingType='MARK_PRICE',closePosition='true',clientAlgoId=k)
        if not self.protected(s,p):raise Stop('Не підтверджено обидва ордери SL і TP.')
        if not self.size(s,p):raise Stop('Позиція зникла під час встановлення захисту.')
        if p.get('exitMode','time')=='time' and self.client.timestamp()>=p['due']:raise Stop('Інтервал завершився під час захисту.')
        self.safety_state(s,'SL і TP підтверджені на біржі')
    def enter(self,run,a,p,remaining):
        s=a['symbol']
        self.used.add(a['id'])
        self.note(f"{s} · {a['side']} · {a['m']} хв · AI {a['p']:.1%} · перевірка перед входом")
        if self.position(s) or self.pending(s) or self.client.call('v1/openOrders',symbol=s):
            raise Stop('На парі вже є ордер або позиція.')
        self.send(run,'marginType',symbol=s,marginType='ISOLATED')
        lev=self.send(run,'leverage',symbol=s,leverage=self.cfg['lev'])
        if int(lev['leverage'])!=self.cfg['lev']:raise Stop('Плече не підтверджено.')
        account=next((x for x in self.client.call('v1/symbolConfig',symbol=s) if x['symbol']==s),{})
        if (str(account.get('marginType')).upper()!='ISOLATED' or int(account.get('leverage',0))!=self.cfg['lev']
                or str(account.get('isAutoAddMargin')).lower()!='false'):
            raise Stop(s+' · не підтверджено ізольовану маржу, плече або вимкнення автододавання маржі.')
        prefix='brain'+secrets.token_hex(10)
        p.update(m=a['m'],choice=a.get('why',''),exitMode=self.cfg.get('exitMode','time'),trail=self.cfg.get('trail',D('.5')),due=a['due'],guards=[(prefix+'sl','STOP_MARKET','sl'),(prefix+'tp','TAKE_PROFIT_MARKET','tp')])
        if self.position(s) or self.pending(s) or self.client.call('v1/openOrders',symbol=s):
            raise Stop('Перед входом на парі з’явилась позиція або ордер.')
        quotes,marks=self.prices(s)
        reasons=[]
        fresh=self.evaluate(a,quotes,marks,remaining,reasons)
        if not fresh or self.client.timestamp()>=a['until'] or now_ms()-self.latest>20000:
            msg=reasons[0] if reasons else 'Застарів сигнал або баланс'
            self.decision(a,msg)
            self.note(s+' · '+msg)
            return
        delay=self.entry_delay()
        if delay['blocked']:
            self.decision(a,delay['reason']+' · '+str(delay['remaining'])+' с')
            self.note(s+' · '+delay['reason'])
            return
        p.update(fresh)
        order,qty=self.submit_entry(run,s,p,prefix)
        if qty==0:
            self.safety_state(s,'IOC · за обраною ціною немає виконання')
            self.decision(a,self.safety)
            self.note(self.safety)
            return
        p.update(qty=format(qty,'f'),filled=True,run=run)
        self.held[s]=p
        self.safety_state(s,'Вхід виконано · звіряю позицію, захист ще не підтверджено')
        if p.get('decision'):
            p['lesson']=dict(mode=self.client.env,client=prefix,oid=str(order['orderId']),qty=p['qty'],
                             features=p['decision'],guards=[[k,field.upper()] for k,typ,field in p['guards']])
        try:
            order=dict(order,avgPrice=format(self.confirmed_fill_price(s,p,order),'f'))
            reprice_fill(p,order,remaining,self.cfg['margin'])
            self.protect_fill(run,s,p)
        except Exception as e:self.abort_exposure(run,s,p,e)
        self.decision(a,'Виконано · '+p['qty']+' за '+str(order.get('avgPrice','—'))+' · SL і TP підтверджені'+(' · '+p['choice'] if p.get('choice') else ''))
        if p.get('exitMode','time')=='time':self.stage_lesson(p,p['due']+30000)
        self.note(f"{s} · {a['side']} · {p['qty']} за {order.get('avgPrice','—')} · SL {p['sl']} · TP {p['tp']}")
    def prices(self,symbol=None):
        market=getattr(self,'streams',{}).get(self.client.env)
        if market:return market.quotes(symbol)
        def read(path):
            rows=self.client.call('v1/'+path,public=True,**({'symbol':symbol} if symbol else {}))
            if isinstance(rows,dict):rows=[rows]
            return {r['symbol']:r for r in rows}
        return read('ticker/bookTicker'),read('premiumIndex')
    def commission(self,s):
        cache=getattr(self,'fee_cache',{})
        key=(self.client.env,s)
        old=cache.get(key)
        if old and time.monotonic()-old[0]<600:return old[1]
        r=self.client.call('v1/commissionRate',symbol=s)
        fee=max(number(r.get('makerCommissionRate'),'commissionRate.makerCommissionRate'),number(r.get('takerCommissionRate'),'commissionRate.takerCommissionRate'))
        if r.get('symbol')!=s or not 0<=fee<D('.1'):raise Stop('Не вдалося підтвердити комісію для '+s)
        cache[key]=(time.monotonic(),fee)
        self.fee_cache=cache
        return fee

    def evaluate(self,a,quotes,marks,remaining,reasons):
        try:return self.evaluate_checked(a,quotes,marks,remaining,reasons)
        except NumericError as e:
            reasons.append(str(e))
            return None

    def evaluate_checked(self,a,quotes,marks,remaining,reasons):
        s=a['symbol']
        now=self.client.timestamp()
        if s not in quotes or s not in marks:reasons.append('Немає котирування у вибраній мережі')
        elif now>=a['until']:reasons.append('Вікно входу закрилося')
        elif any(abs(now-number(r.get('time',0),'котирування.time'))>15000 for r in (quotes[s],marks[s])):reasons.append('Котирування старше 15 с або немає часу')
        else:
            if not plan(self.info.get(s),a,quotes[s],positive(marks[s].get('markPrice'),'premiumIndex.markPrice'),self.cfg,reasons,preflight=True):return
            # One scan may need many pairs, but never burst commission reads.
            cache=getattr(self,'fee_cache',{}).get((self.client.env,s))
            if getattr(self,'streams',{}).get(self.client.env) and (not cache or time.monotonic()-cache[0]>=600):
                if getattr(self,'fee_reads156',0)>=3:
                    reasons.append('Комісія · відкладено до наступної перевірки API');return
                self.fee_reads156=getattr(self,'fee_reads156',0)+1
            fee=self.commission(s) if self.cfg.get('targetNet') or self.cfg.get('maxLossNet') or not self.cfg.get('minutes',0) or getattr(self,'streams',{}).get(self.client.env) else None
            p=plan(self.info.get(s),a,quotes[s],positive(marks[s].get('markPrice'),'premiumIndex.markPrice'),self.cfg,reasons,fee)
            if p and p['risk']>remaining:reasons.append('Недостатній залишок денного ліміту')
            elif p:
                if fee is not None:p['fee']=fee
                m=a['m']
                try:
                    f=profit15.features(s,m,a['side'],self.cfg['lev'],a['p'],a['due']-m*60000,
                                        now,float(a['entry']),float(p['price']),float(p['sl']))
                    with self.store.db() as c:
                        c.execute('PRAGMA busy_timeout=200')
                        decision=profit15.predict(c,self.client.env,f)
                        if profit15.veto(c,self.client.env,decision,self.cfg['profitFilter'],now):
                            reasons.append('Фільтр AI · сигнал пропущено за прогнозом після витрат')
                            return
                        p['decision']=decision
                except Exception:
                    if self.cfg['profitFilter']:
                        reasons.append('Фільтр угод недоступний')
                        return
                return p
    def tick(self,run):
        self.ensure(run)
        if now_ms()-self.last>90000:raise Stop('Довга перерва. Перевір Binance та ввімкни повторно.')
        self.last=now_ms()
        cfg=self.cfg
        self.fee_reads156=0
        delay=self.entry_delay()
        # Scan locally first. No repeated REST account queries while idle unless an account
        # event arrives or the periodic reconciliation is due. A candidate always gets a fresh snapshot.
        stream=getattr(self,'streams',{}).get(self.client.env)
        if stream and not self.held:
            local_stats=Counter()
            candidates=signals(self.store,cfg,self.since,now_ms(),local_stats,skip=lambda a,r:self.decision(a,r) if a['id'] not in self.used else None,mode=self.client.env)
            pending=[a for a in candidates if a['id'] not in self.used and a['created']>self.manual_cutoff.get(a['symbol'],0)]
            if cfg['slots']==0 or delay['blocked']:pending=[]
            local_quotes,local_marks=stream.quotes()
            eligible=any(a['symbol'] in local_quotes and a['symbol'] in local_marks for a in pending)
            user=getattr(self,'user_events',None)
            event=user.state() if user else {}
            serial=event.get('serial',-1)
            if getattr(self,'clock_pause_since',None) is None and not eligible and now_ms()-self.latest<45000 and serial==getattr(self,'account_event_serial',-2):
                self.scan=(f"{cfg['minutes']} хв" if cfg['minutes'] else 'Авто 1/3/5 хв')+' · '+('WebSocket · очікую актуальні ціни' if pending else 'Локальна перевірка · немає нових придатних сигналів')+' · '+', '.join(f'{k} {v}' for k,v in local_stats.items())
                self.status='Очікування актуальних котирувань WebSocket' if pending else 'Очікування сигналу · без зайвих REST запитів'
                if cfg['slots']==0:self.scan=self.status='Ліміт 0 · нові входи на паузі.'
                elif delay['blocked']:self.scan=self.status=delay['reason']+' · '+str(delay['remaining'])+' с; нові входи на паузі.'
                if not pending and local_stats.get('до запуску'):
                    self.status+=' · старі сигнали не торгуються; потрібен новий прогноз після старту.'
                return
            self.account_event_serial=serial
        # Only the read-only, pre-order reconciliation may pause and resume.
        # Errors after an order attempt still take the original stop/uncertainty path.
        try:
            pos,net,free=self.snapshot(self.client)
        except ClockUnavailable:
            since=getattr(self,'clock_pause_since',None)
            if since is None:self.clock_pause_since=since=now_ms()
            if self.held and now_ms()-since>=30000:
                raise Stop('Час Binance не підтверджено понад 30 с. Перевір відкриті позиції та захист на Binance.')
            msg='Пауза синхронізації часу Binance · нових ордерів немає · повторна перевірка автоматично.'
            if self.held:msg+=' Перевір відкриті позиції та захисні ордери на біржі.'
            if self.status!=msg:self.note(msg)
            return
        if getattr(self,'clock_pause_since',None) is not None:
            self.clock_pause_since=None
            self.note('Час Binance підтверджено · рахунок звірено · перевірка нових сигналів відновлена.')
        if pos.keys()-self.held.keys():raise Stop('Виявлено сторонню позицію. Перевір рахунок.')
        # One account-wide read for multiple positions instead of N requests
        # every cycle. Exact client IDs and all guard fields are still verified.
        batch_guards=self.pending() if len(self.held)>1 else None
        for s,p in list(self.held.items()):
            if s not in pos:
                if not self.flat(s,p):self.uncertain(s,'Позиція ще синхронізується.')
                self.finish_flat(run,s,p)
                self.safety_state(s,'Позиція закрита на біржі.')
                self.note(self.safety)
                return
            amount=number(pos[s].get('positionAmt'),'positionRisk.positionAmt')
            if amount!=positive(p.get('qty'),'позиція.qty')*(1 if p['side']=='BUY' else -1):
                self.uncertain(s,'Розмір позиції змінився.')
            try:
                if not self.protected(s,p,batch_guards):raise Stop('Захист зник або змінився.')
            except Exception as e:self.abort_exposure(run,s,p,e)
            reason=exit_reason(p,pos[s],self.client.timestamp())
            if reason:
                result=self.close(run,s,p)
                self.safety_state(s,reason+'. '+result)
                self.note(self.safety)
                return
        if net<=-cfg['loss']:raise Stop('Денний ліміт збитку. Нові входи вимкнено. Перевір Binance.')
        block=''
        if cfg['slots']==0:
            block='Ліміт 0 · нові входи на паузі; супровід відкритих угод.'
        elif len(pos)>=cfg['slots']:
            block='Ліміт позицій · супровід відкритих угод.'
        elif free<cfg['margin'] or (len(pos)+1)*cfg['margin']>cfg['budget']+min(net,0):
            block=f"Недостатньо маржі або бюджету · доступно {free:f} USDT · бюджет {cfg['budget']:f} USDT · результат {net:f} USDT"
        delay=self.entry_delay()
        if not block and delay['blocked']:block=delay['reason']+' · '+str(delay['remaining'])+' с; супровід позицій триває.'
        stats=Counter()
        options=[]
        def skipped(a,why):
            if a['id'] not in self.used:self.decision(a,why)
        for a in signals(self.store,cfg,self.since,now_ms(),stats,skipped,mode=self.client.env):
            if a['id'] in self.used:stats['вже опрацьовано']+=1
            elif a['symbol'] in pos:skipped(a,'Позиція вже відкрита')
            elif a['created']<=self.manual_cutoff.get(a['symbol'],0):skipped(a,'Ручне закриття · потрібен новий прогноз')
            elif block:skipped(a,block)
            else:options.append(a)
        if stream and not block:
            budget=net156.GATE.state()
            if budget['pause'] or max(budget['localWeight'],budget['reportedWeight'] or 0)>budget['limit']-350:
                block='Пауза нових входів · резерв API для захисту та звірки'
                for a in options:skipped(a,block)
        if block:
            self.scan=self.status=block
            return
        self.scan=f"{str(cfg['minutes'])+' хв' if cfg['minutes'] else 'Авто 1/3/5 хв'} · поріг {cfg['threshold']}% · кандидатів {len(options)}"
        if stats:self.scan+=' · '+', '.join(f'{k} {v}' for k,v in stats.items())
        if not options:
            if stats.get('до запуску'):self.scan+=' · старі сигнали не торгуються; очікую новий після старту'
            if self.scan!=getattr(self,'last_scan',None):
                self.last_scan=self.scan
                self.note(self.scan)
            self.status='Немає нових прогнозів на цьому інтервалі.' if not stats else 'Нових входів немає. Дивись перевірку сигналів.'
            return
        quotes,marks=self.prices()
        remaining=cfg['loss']+min(net,0)-sum(x['risk'] for x in self.held.values())
        skips=[]
        for i,a in enumerate(options):
            reasons=[]
            p=self.evaluate(a,quotes,marks,remaining,reasons)
            if p:
                delay=self.entry_delay()
                if delay['blocked']:
                    self.scan=self.status=delay['reason']+' · '+str(delay['remaining'])+' с'
                    skipped(a,self.status)
                    return
                for other in options[i+1:]:skipped(other,'Очікує · у цьому циклі вибрано '+a['symbol'])
                self.decision(a,a.get('why','')+' · Перевірка захисту та ціни')
                try:self.enter(run,a,p,remaining)
                except Exception as e:
                    # Do not label an uncertain submission as a rejection or retry the order.
                    self.decision(a,str(e) if isinstance(e,Stop) else 'Невідомий стан · перевір Binance')
                    raise
                return
            skipped(a,reasons[0])
            skips.append(a['symbol']+' · '+reasons[0])
        msg=' | '.join(skips[:3])
        if self.detail!=msg:self.note(msg)
        self.detail=self.status=msg
    def loop(self):
        while not self.stop.wait(5):
            if not self.active:continue
            with self.lock:
                run=self.active
                if not run:continue
                self.busy=True
                try:self.tick(run)
                except Exception as e:
                    message=str(e) if isinstance(e,Stop) else 'Помилка даних. Перевір відкриті позиції та ордери Binance.'
                    if self.held:
                        message+=' Перевір також позиції та ордери '+', '.join(self.held)+'. Супровід зупинено.'
                        self.safety=message
                        self.urgent=True
                    self.off(message)
                finally:
                    self.busy=False
                    if not self.active:self.status+=' · Автоторгівля вимкнена.'
