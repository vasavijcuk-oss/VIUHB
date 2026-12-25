"""Small, deterministic research model trained from random initial weights."""
import csv, hashlib, io, json, math, random, re, statistics, time
from datetime import datetime, timezone

SYMBOLS = ('BTCUSDT', 'ETHUSDT', 'SOLUSDT')
HOUR = 3600000
VERSION = 'mlp-v1'
FEE = .001
SLIPPAGE = .0005
FEATURES = ('return_1h', 'return_3h', 'return_12h', 'ma_gap', 'volatility', 'volume_ratio', 'range', 'news_tone')
POS = {'approval','approved','adoption','rally','surge','inflows','growth','positive','partnership','upgrade','record','зростання','схвалення','впровадження','прибуток'}
NEG = {'hack','hacked','exploit','ban','fraud','lawsuit','crash','plunge','outflows','liquidation','bankruptcy','loss','breach','sanctions','падіння','заборона','злам','банкрутство','збитки','атака'}

def now_ms(): return int(time.time()*1000)
def stable_id(*parts): return hashlib.sha256(json.dumps(parts,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def clamp(x,a,b): return min(b,max(a,x))
def sigmoid(x): return 1/(1+math.exp(-clamp(x,-40,40)))

def news_tag(title, summary=''):
    words=set(re.findall(r"[^\W\d_]+",(title+' '+summary).lower()))
    score=len(words&POS)-len(words&NEG)
    return 1 if score>0 else -1 if score<0 else 0

def news_asset(text,symbol):
    asset=symbol[:-4].lower()
    aliases={'btc':['bitcoin','біткоїн','btc'],'eth':['ethereum','ether','ефір','eth'],'sol':['solana','sol']}
    words=set(re.findall(r"[^\W\d_]+",text.lower()))
    return bool(words&set(aliases.get(asset,[asset])))

def demo_candles(symbol,count=1440):
    """Fixed artificial data. Never present it as actual exchange history."""
    rng=random.Random(236+SYMBOLS.index(symbol))
    start=1735689600000
    price={'BTCUSDT':42000,'ETHUSDT':2400,'SOLUSDT':95}[symbol]
    result=[]
    prev=0
    for i in range(count):
        mood=.0018*math.sin(i/43)+.001*math.sin(i/173)
        ret=.32*prev+mood+rng.gauss(0,.0045)
        op=price; price=max(.01,op*(1+ret))
        high=max(op,price)*(1+rng.random()*.003)
        low=min(op,price)*(1-rng.random()*.003)
        volume=(100+800*abs(ret)*100)*(1+rng.random())
        result.append({'symbol':symbol,'source':'demo','t':start+i*HOUR,'o':op,'h':high,'l':low,'c':price,'v':volume})
        prev=ret
    return result

def validate_candle(x):
    if not isinstance(x,dict) or x.get('symbol') not in SYMBOLS or x.get('source') not in ('demo','binance','csv'): return None
    try:
        t=int(x['t']); o,h,l,c,v=[float(x[k]) for k in ('o','h','l','c','v')]
        if t<1230768000000 or t+HOUR>now_ms() or t%HOUR or not all(math.isfinite(z) for z in (o,h,l,c,v)): return None
        if min(o,h,l,c)<=0 or v<0 or l>min(o,c) or h<max(o,c): return None
        return dict(symbol=x['symbol'],source=x['source'],t=t,o=o,h=h,l=l,c=c,v=v)
    except (ValueError,TypeError,KeyError,OverflowError): return None

def import_csv(content,symbol):
    rows=[]
    for row in csv.DictReader(io.StringIO(content.lstrip('\ufeff'))):
        t=row.get('timestamp',row.get('t',''))
        try:
            if not str(t).isdigit():
                dt=datetime.fromisoformat(t.replace('Z','+00:00'))
                if dt.tzinfo is None: dt=dt.replace(tzinfo=timezone.utc)
                t=int(dt.timestamp()*1000)
            else:
                t=int(t)
                if t<10**11: t*=1000
            candle=validate_candle({'symbol':symbol,'source':'csv','t':t,**{short:row.get(long,row.get(short)) for short,long in zip('ohlcv',('open','high','low','close','volume'))}})
            if candle is None: raise ValueError()
            rows.append(candle)
        except Exception as e: raise ValueError('Некоректний рядок CSV: потрібні timestamp, open, high, low, close, volume з годинним кроком.') from e
    if not rows: raise ValueError('CSV порожній.')
    return rows

def features_at(candles, i, relevant):
    if i<24 or any(candles[k]['t']-candles[k-1]['t']!=HOUR for k in range(i-23,i+1)): return None
    prev=[r['c'] for r in candles[i-24:i+1]]; p=prev[-1]
    vols=[r['v'] for r in candles[i-24:i+1]]
    rets=[prev[j]/prev[j-1]-1 for j in range(1,len(prev))]
    cutoff=candles[i]['t']+HOUR
    tones=[v for ts,v in relevant if cutoff-24*HOUR<ts<=cutoff]
    return [p/prev[-2]-1,p/prev[-4]-1,p/prev[-13]-1,p/statistics.mean(prev)-1,statistics.pstdev(rets),math.log((vols[-1]+1)/(statistics.mean(vols[:-1])+1)),(candles[i]['h']-candles[i]['l'])/p,statistics.mean(tones) if tones else 0]

def relevant_news(candles, news):
    if not candles or candles[0]['source']=='demo': return []
    return [(max(n['published'],n['observed']),n['tone']) for n in news if news_asset(n['title'],candles[0]['symbol'])]

def feature_rows(candles,news):
    rows=[]; relevant=relevant_news(candles,news)
    for i in range(24,len(candles)-1):
        nxt=candles[i+1]
        if nxt['t']-candles[i]['t']!=HOUR: continue
        x=features_at(candles,i,relevant)
        if x is None: continue
        ret=nxt['c']/nxt['o']-1
        rows.append((x,int(ret>0),ret,nxt['t']))
    return rows

def dataset_id(candles, rows):
    return stable_id(VERSION,candles[0]['symbol'],candles[0]['source'],rows)

def predict_latest(candles,news,model):
    if model.get('version')!=VERSION or model.get('features')!=list(FEATURES): raise ValueError('Несумісна модель')
    x=features_at(candles,len(candles)-1,relevant_news(candles,news))
    if x is None: raise ValueError('Недостатньо послідовних свічок')
    x=[clamp((v-model['means'][j])/model['scales'][j],-8,8) for j,v in enumerate(x)]
    z=[math.tanh(sum(w*v for w,v in zip(row,x))+b) for row,b in zip(model['w'],model['bias'])]
    return sigmoid(sum(v*h for v,h in zip(model['u'],z))+model['out'])

def train(candles,news,epochs=36,prepared=None):
    rows=feature_rows(candles,news) if prepared is None else prepared
    if len(rows)<160: raise ValueError('Потрібно щонайменше 160 послідовних навчальних прикладів (приблизно 185 годинних свічок).')
    n=len(rows); a=int(n*.65); b=int(n*.8)
    means=[statistics.mean(r[0][j] for r in rows[:a]) for j in range(len(FEATURES))]
    scales=[max(1e-8,statistics.pstdev(r[0][j] for r in rows[:a])) for j in range(len(FEATURES))]
    X=[[clamp((v-means[j])/scales[j],-8,8) for j,v in enumerate(r[0])] for r in rows]
    rng=random.Random(104); d=len(FEATURES); hidden=12
    w=[[rng.uniform(-.3,.3) for _ in range(d)] for _ in range(hidden)]
    bias=[0.0]*hidden; u=[rng.uniform(-.3,.3) for _ in range(hidden)]; out=0.0
    def forward(x):
        z=[math.tanh(sum(w[k][j]*x[j] for j in range(d))+bias[k]) for k in range(hidden)]
        return z,sigmoid(sum(v*h for v,h in zip(u,z))+out)
    def loss(lo,hi):
        return -statistics.mean(rows[i][1]*math.log(max(1e-8,forward(X[i])[1]))+(1-rows[i][1])*math.log(max(1e-8,1-forward(X[i])[1])) for i in range(lo,hi))
    best=None; best_loss=float('inf'); hist=[]
    for e in range(epochs):
        order=list(range(a)); rng.shuffle(order)
        for i in order:
            x=X[i]; z,p=forward(x); delta=p-rows[i][1]; lr=.015
            dh=[delta*u[k]*(1-z[k]**2) for k in range(hidden)]
            for k in range(hidden):
                u[k]-=lr*delta*z[k]; bias[k]-=lr*dh[k]
                for j in range(d): w[k][j]-=lr*(dh[k]*x[j]+.0001*w[k][j])
            out-=lr*delta
        val=loss(a,b)
        hist.append(round(val,6))
        if val<best_loss:
            best_loss=val; best=([r[:] for r in w],bias[:],u[:],out,e+1)
    w,bias,u,out,best_epoch=best
    predictions=[forward(X[i])[1] for i in range(b,n)]
    actual=[r[1] for r in rows[b:]]
    accuracy=sum((p>=.5)==bool(y) for p,y in zip(predictions,actual))/len(actual)
    base=max(sum(actual),len(actual)-sum(actual))/len(actual)
    equity=1000.; peak=equity; dd=0.; trades=0; curve=[]; bench=1000.
    # Simulated next-candle open to close, long or cash, independent of neural training.
    for p,r in zip(predictions,rows[b:]):
        if p>=.55:
            # Buy/sell both charge fees and adverse fill assumptions.
            equity*= (1-FEE)*(1+r[2])*(1-SLIPPAGE)/(1+SLIPPAGE)*(1-FEE)
            trades+=1
        bench*=1+r[2]
        peak=max(peak,equity); dd=max(dd,1-equity/peak)
        curve.append({'t':r[3],'equity':round(equity,2),'baseline':round(bench,2)})
    dataset=dataset_id(candles,rows)
    model={'version':VERSION,'features':list(FEATURES),'means':means,'scales':scales,'w':w,'bias':bias,'u':u,'out':out}
    return {'id':dataset,'symbol':candles[0]['symbol'],'source':candles[0]['source'],'version':VERSION,'samples':n,'train_count':a,'validation_count':b-a,'test_count':n-b,'test_from':rows[b][3],'test_to':rows[-1][3],'epoch':best_epoch,'validation_loss':round(best_loss,6),'test_loss':round(loss(b,n),6),'accuracy':round(accuracy,5),'baseline_accuracy':round(base,5),'return':round(equity/1000-1,5),'drawdown':round(dd,5),'trades':trades,'equity':round(equity,2),'fee':FEE,'slippage':SLIPPAGE,'curve':curve,'loss_curve':hist,'model':model,'created':now_ms()}
