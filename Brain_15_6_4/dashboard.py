"""Read-only public market snapshot and futures signal views."""
import json
from league import leaders
import math
import threading
import time
from urllib.error import HTTPError
from stage2 import BINANCE

# The public ticker and exchangeInfo typically provide codes only.
NAMES = dict(item.split(':',1) for item in (
    'BTC:Bitcoin Біткоїн Біткоін Биткоин|ETH:Ethereum Ефір Ефіріум Эфириум|BNB:BNB Binance Coin|'
    'XRP:XRP Ripple Ріпл|SOL:Solana Солана|DOGE:Dogecoin Догікоїн|ADA:Cardano Кардано|'
    'TRX:TRON Трон|AVAX:Avalanche|LINK:Chainlink|BCH:Bitcoin Cash|LTC:Litecoin Лайткоїн|'
    'DOT:Polkadot|SHIB:Shiba Inu|TON:Toncoin|SUI:Sui|USDC:USD Coin|FDUSD:First Digital USD|'
    'DAI:Dai|USDE:Ethena USDe|USD1:World Liberty Financial USD|POL:Polygon|UNI:Uniswap|'
    'XLM:Stellar Lumens|HBAR:Hedera|NEAR:NEAR Protocol|APT:Aptos|ATOM:Cosmos|XMR:Monero|'
    'ETC:Ethereum Classic|FIL:Filecoin|AAVE:Aave|VET:VeChain|ICP:Internet Computer|'
    'ARB:Arbitrum|OP:Optimism|INJ:Injective|RENDER:Render|TAO:Bittensor|FET:Artificial Superintelligence Alliance Fetch.ai|'
    'WLD:Worldcoin|XEC:eCash|ALGO:Algorand|ZEC:Zcash|AXS:Axie Infinity|MANA:Decentraland|'
    'SAND:The Sandbox|PAXG:PAX Gold|XAUT:Tether Gold|WBTC:Wrapped Bitcoin|RUNE:THORChain|'
    'GRT:The Graph|LDO:Lido DAO|MKR:Maker|IMX:Immutable|ENA:Ethena|WIF:dogwifhat|'
    'BONK:Bonk|PEPE:Pepe|W:Wormhole|TIA:Celestia|JUP:Jupiter|SEI:Sei|QNT:Quant|'
    'GALA:Gala|EGLD:MultiversX|LUNC:Terra Classic|LUNA:Terra|XTZ:Tezos|STX:Stacks|'
    'THETA:Theta Network|CRV:Curve DAO|COMP:Compound|CAKE:PancakeSwap|DASH:Dash|'
    'ZIL:Zilliqa|IOTA:IOTA|SUSHI:SushiSwap|DYDX:dYdX|CHZ:Chiliz|DIA:DIA|WLFI:World Liberty Financial'
).split('|'))

def listed(info):
    return {r['symbol']:r['baseAsset'] for r in info['symbols']
            if r.get('quoteAsset')=='USDT' and r.get('status')=='TRADING'
            and r.get('contractType')=='PERPETUAL' and r.get('baseAsset')
            and r.get('symbol')==r['baseAsset']+'USDT'}

def market_rows(tickers,assets):
    out=[]
    for r in tickers:
        if not isinstance(r,dict):continue
        symbol=r.get('symbol','')
        if not symbol.endswith('USDT') or not symbol[:-4]:continue
        if assets is not None and symbol not in assets:continue
        try:
            price,change,vol=[float(r[k]) for k in ('lastPrice','priceChangePercent','quoteVolume')]
            if not all(map(math.isfinite,(price,change,vol))) or price<=0 or vol<0:continue
        except (KeyError,ValueError,TypeError,OverflowError):continue
        base=symbol[:-4]
        out.append(dict(symbol=symbol,base=base,name=NAMES.get(base,''),price=price,change=change,volume=vol))
    return out

class Market:
    def __init__(self,get):
        self.get=get
        self.lock=threading.Lock()
        self.rows=[]
        self.assets=None
        self.stamp=self.next=self.next_info=0
        self.warning=''
    def snapshot(self,online):
        with self.lock:
            if not online:
                return dict(rows=self.rows,stamp=self.stamp,warning='Офлайн. Оновлення вимкнено.')
            now=time.monotonic()
            if now>=self.next:
                self.next=now+30
                try:
                    if now>=self.next_info:
                        self.next_info=now+90
                        try:
                            info=listed(json.loads(self.get(BINANCE+'/exchangeInfo',timeout=6,limit=24000000)))
                            if info:
                                self.assets=info
                                self.next_info=now+600
                        except HTTPError as exc:
                            if exc.code in (418,429):raise
                        except (OSError,ValueError,KeyError,TypeError):pass
                    if not self.assets:raise ValueError("contracts")
                    data=json.loads(self.get(BINANCE+'/ticker/24hr',timeout=8))
                    rows=market_rows(data,self.assets)
                    if not rows:raise ValueError('empty')
                    self.rows=rows
                    self.stamp=int(time.time()*1000)
                    self.warning='' if self.assets else 'Статус активності пар не перевірено.'
                except Exception as exc:
                    self.warning='Binance недоступна. Свіжих даних немає.'
                    if isinstance(exc,HTTPError) and exc.code in (418,429):
                        self.next=self.next_info=now+300
                        self.warning='Ліміт Binance. Оновлення ринку зупинено на 5 хв.'
            return dict(rows=self.rows,stamp=self.stamp,warning=self.warning)

def levels(c,symbol,m,t,entry,side):
    # Only prior closed candles, never the predicted candle.
    bars=c.execute('SELECT t,h,l,p FROM bars3 WHERE s=? AND m=? AND t<? ORDER BY t DESC LIMIT 15',
                   (symbol,m,t)).fetchall()
    sign=1 if side=="LONG" else -1
    tp=sl=None
    if len(bars)==15 and all(b[0]==t-(i+1)*m*60000 for i,b in enumerate(bars)):
        atr=sum(max(h-l,abs(h-prev[3]),abs(l-prev[3])) for (_,h,l,_),prev in zip(bars,bars[1:]))/14
        if 0<atr<entry/2:
            tp=entry+sign*2*atr
            sl=entry-sign*atr
    return tp,sl

def live_rows(c,now,minutes=None):
    """One indexed window for the screen and the executor, including WAIT for diagnostics."""
    params=[now-300000,now]
    where=''
    if minutes:
        where=' AND a.m=?'
        params.append(minutes)
    rows=c.execute("""SELECT a.s,a.m,a.target,a.created,a.price,d.side,a.p,d.down
      FROM calls3 a INDEXED BY recent3 CROSS JOIN decisions10 d USING(s,m,target)
      WHERE a.created BETWEEN ? AND ? AND a.hit IS NULL AND a.m IN (1,3,5)"""
      +where+" ORDER BY a.created DESC,a.s",params).fetchall()
    for symbol,m,t,created,entry,side,p,down in rows:
        expires=t+m*60000
        if not (t<=created<=now<expires and 0<entry<math.inf and symbol.endswith('USDT')
                and symbol[:-4].isalnum() and 0<=p<=1 and 0<=down<=1):continue
        confidence=p if side=='LONG' else down if side=='SHORT' else max(p,down)
        yield dict(symbol=symbol,m=m,created=created,expires=expires,side=side,entry=entry,
                   p=p,down=down,confidence=confidence,hit=None,move=None)

def enrich(c,rows):
    for a in rows:
        a['tp'],a['sl']=levels(c,a['symbol'],a['m'],a['expires']-60000*a['m'],a['entry'],a['side'])
    return rows

def signals(store):
    now=int(time.time()*1000)
    with store.db() as c:
        c.execute('BEGIN')
        out=[r for r in live_rows(c,now) if r['side'] in ('LONG','SHORT')]
        rows=c.execute("""SELECT s,m,target,created,p,price,side,down,move FROM
          (SELECT s,m,target,created,p,price,move FROM calls3 INDEXED BY recent3
           WHERE m IN (1,3,5) AND created<=? ORDER BY created DESC LIMIT 3000)
          JOIN decisions10 USING(s,m,target) WHERE side IN ('LONG','SHORT')
          AND target+m*60000<=? ORDER BY created DESC,s,m LIMIT 300""",(now,now)).fetchall()
        for symbol,m,t,created,p,entry,side,down,move in rows:
            if not symbol.endswith('USDT') or not symbol[:-4].isalnum() or not (entry>0 and 0<=p<=1):continue
            hit=None if move is None else (move>0 if side=='LONG' else move<0)
            out.append(dict(symbol=symbol,side=side,down=down,entry=entry,hit=hit,move=move,
                            confidence=p if side=='LONG' else down,created=created,expires=t+m*60000,m=m,p=p))
        enrich(c,out)
    return dict(rows=out,now=now)

TOP_PERCENT=60
TOP_MIN=TOP_PERCENT/100

def chart(store,s,m,top,minimum=TOP_PERCENT):
    now=int(time.time()*1000)
    with store.db() as c:
        c.execute('BEGIN')
        rows=c.execute("""SELECT b.t,b.o,b.h,b.l,b.p,d.side,a.p,d.down
            FROM bars3 b LEFT JOIN calls3 a ON b.s=a.s AND b.m=a.m AND b.t=a.target
            LEFT JOIN decisions10 d ON b.s=d.s AND b.m=d.m AND b.t=d.target
            WHERE b.s=? AND b.m=? AND b.t<=? ORDER BY b.t DESC LIMIT 68""",(s,m,now-m*60000))
        bars=[]
        for t,o,h,l,close,side,p,down in rows:
            confidence=p if side=='LONG' else down
            mark=side if side in ('LONG','SHORT') and (not top or confidence>=minimum/100) else None
            bars.append([t,o,h,l,close,mark])
    return dict(symbol=s,m=m,bars=bars[::-1])

def top_signals(store,active_only=False,minimum=TOP_PERCENT,ranked=False):
    """The optional ranking uses the same snapshot as the active feed."""
    now=int(time.time()*1000)
    with store.db() as c:
        c.execute('BEGIN')
        board=leaders(c) if ranked else []
        ranks={(s,m):i for i,(s,m,n,h) in enumerate(board,1)}
        rows=[a for a in live_rows(c,now) if (not ranked or (a['symbol'],a['m']) in ranks) and a['side'] in ('LONG','SHORT') and a['confidence']>=minimum/100]
        rows.sort(key=lambda a:(-a['confidence'],-a['created'],a['symbol'],a['m']))
        if active_only:
            return dict(now=now,rows=rows)
        condition=''
        bindings=[]
        if ranked:
            if not board:return dict(now=now,rows=[],total=0,leaders=[])
            condition=' AND (a.s,a.m) IN (VALUES '+','.join('(?,?)' for _ in board)+')'
            bindings=[value for pair in ranks for value in pair]
        history=c.execute("""SELECT a.s,a.m,a.target,a.created,a.price,d.side,a.p,d.down,a.move
              FROM calls3 a INDEXED BY recent3 CROSS JOIN decisions10 d USING(s,m,target)
              WHERE a.created BETWEEN ? AND ? AND a.m IN (1,3,5) AND a.target+a.m*60000<=?
              AND a.created>=a.target AND a.created<a.target+a.m*60000
              AND ((d.side='LONG' AND a.p BETWEEN ? AND 1) OR (d.side='SHORT' AND d.down BETWEEN ? AND 1))
              """+condition+" ORDER BY a.created DESC LIMIT 300",(now-86400000,now,now,minimum/100,minimum/100,*bindings)).fetchall()
        for s,m,t,created,entry,side,p,down,move in history:
            if not (s.endswith('USDT') and s[:-4].isalnum() and 0<entry<math.inf):continue
            hit=None if move is None else (move>0 if side=='LONG' else move<0)
            rows.append(dict(symbol=s,m=m,entry=entry,side=side,confidence=p if side=='LONG' else down,
                             created=created,expires=t+m*60000,hit=hit,move=move))
        rows.sort(key=lambda a:(a['expires']<=now,-a['confidence'] if a['expires']>now else -a['created'],a['symbol'],a['m']))
        # Optional historical-accuracy filter only. Missing history is fine by default.
        stats={(s,m):(n,h) for s,m,n,h in c.execute('SELECT s,m,n,h FROM pairs7')}
        for r in rows:
            key=r['symbol'],r['m']
            r['n'],r['h']=stats.get(key,(0,0))
            if ranked:r['rank']=ranks[key]
        if ranked:rows.sort(key=lambda r:(r['expires']<=now,r['rank'] if r['expires']>now else -r['created']))
        enrich(c,rows)
    return dict(now=now,rows=rows,total=len(rows),leaders=board)
