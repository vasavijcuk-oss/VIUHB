"""Read-only reconciliation of this program's USD-M fills. Never recreate orders."""
import json
from decimal import Decimal as D
import profit15

class Incomplete(Exception):pass

def require(condition,text='Неповні дані виконання'):
    if not condition:raise Incomplete(text)

def num(x):
    v=D(str(x))
    require(v.is_finite())
    return v

def save(store,p,at):
    with store.db() as c:
        c.execute('PRAGMA busy_timeout=200')
        if c.execute('SELECT 1 FROM lessons15 WHERE mode=? AND ref=?',(p['mode'],p['client'])).fetchone():return
        c.execute('''INSERT INTO pending15 VALUES(?,?,?,?,0,?) ON CONFLICT(mode,ref)
                     DO UPDATE SET payload=excluded.payload,after=excluded.after,tries=0,status=excluded.status''',
                  (p['mode'],p['client'],json.dumps(p,allow_nan=False),at,'Очікує звірки'))

def reconcile(get,p,now):
    f=p['features']
    s=f['s']
    order=get('v1/order',symbol=s,origClientOrderId=p['client'])
    oid=str(p['oid'])
    require(order['symbol']==s and order['clientOrderId']==p['client'] and
            str(order['orderId'])==oid and num(order['executedQty'])==num(p['qty']),
            'Не підтверджено власника ордера')
    start=int(order['time'])-1000
    require(0<now-start<7*86400000,'Поза вікном звірки')
    trades=get('v1/userTrades',symbol=s,startTime=start,endTime=now,limit=1000)
    require(isinstance(trades,list) and 0<len(trades)<1000)
    trades=sorted(trades,key=lambda a:(int(a['time']),int(a['id'])))
    require(len({t['id'] for t in trades})==len(trades))
    entries=[a for a in trades if str(a['orderId'])==oid]
    require(entries)
    bought=int(entries[0]['time'])
    reason='Аварійне закриття' if p.get('emergency') else 'Ручне закриття' if p.get('manual') else 'Час / ризик'
    if 'exitClient' in p:
        exitorder=get('v1/order',symbol=s,origClientOrderId=p['exitClient'])
        require(exitorder['clientOrderId']==p['exitClient'] and exitorder['symbol']==s and
                str(exitorder['orderId'])==str(p['exitId']) and exitorder['status']=='FILLED')
        out=str(p['exitId'])
    else:
        matches=[]
        for client,kind in p['guards']:
            r=get('v1/algoOrder',clientAlgoId=client)
            require(r['clientAlgoId']==client and r['symbol']==s)
            if r.get('actualOrderId') and str(r['actualOrderId'])!='0':
                matches.append((str(r['actualOrderId']),kind))
        require(len(matches)==1,'Вихід TP/SL не підтверджений')
        out,reason=matches[0]
    require(out!=oid and int(out)>0)
    exits=[a for a in trades if str(a['orderId'])==out]
    require(exits)
    sold=int(exits[-1]['time'])
    require(start<=bought<=int(entries[-1]['time'])<=int(exits[0]['time'])<=sold<=now)
    require(sold+15000<=now,'Очікує проведення витрат')
    require(all(str(a['orderId']) in (oid,out) for a in trades if int(order['time'])<=int(a['time'])<=sold),
            'Стороння операція на парі')
    fills=entries+exits
    require(all(a['symbol']==s and a['positionSide']=='BOTH' and num(a['qty'])>0 and
                num(a['price'])>0 for a in fills))
    require(all(a['commissionAsset']=='USDT' or num(a['commission'])==0 for a in fills),
            'Комісію не можна точно перевести в USDT')
    qty=num(p['qty'])
    require(qty>0)
    def average(rows,side):
        require(all(a['side']==side for a in rows))
        require(sum(num(a['qty']) for a in rows)==qty,'Обсяг виконання неповний')
        return sum(num(a['qty'])*num(a['price']) for a in rows)/qty
    long=f['side']=='LONG'
    entry=average(entries,'BUY' if long else 'SELL')
    exit=average(exits,'SELL' if long else 'BUY')
    require(all(num(a['realizedPnl'])==0 for a in entries),'Вхід закрив іншу позицію')
    gross=sum(num(a['realizedPnl']) for a in fills)
    # A same-direction manual position can distort the realized PnL without closing the entry.
    expected=(exit-entry)*qty*(1 if long else -1)
    require(abs(gross-expected)<=max(D('0.0000001')*len(fills),entry*qty*D('0.00000001')),
            'Результат не відповідає цінам власних виконань')
    fees=sum(num(a['commission']) for a in fills)
    debt=get('v1/income',symbol=s,incomeType='FUNDING_FEE',startTime=bought,endTime=sold,limit=1000)
    require(isinstance(debt,list) and len(debt)<1000)
    require(all(a['incomeType']=='FUNDING_FEE' and a['symbol']==s and a['asset']=='USDT' and
                bought<=int(a['time'])<=sold for a in debt),'Неповна історія фінансування')
    require(len({a['tranId'] for a in debt})==len(debt))
    funding=sum((num(a['income']) for a in debt),D(0))
    return (p['mode'],p['client'],f,bought,sold,float(entry),float(exit),float(qty*entry/f['leverage']),
            float(gross),float(fees),float(funding),float(gross-fees+funding),reason)

def review(trader):
    api=trader.client
    if not api or not trader.store.config()['internet']:return
    def check():
        if trader.stop.is_set() or trader.client is not api or not trader.store.config()['internet']:
            raise InterruptedError
    def get(path,**params):
        check()
        return api.call(path,**params)
    with trader.store.db() as c:
        if not c.execute('SELECT 1 FROM pending15 WHERE mode=? AND tries<9 LIMIT 1',(api.env,)).fetchone():return
    now=api.timestamp()
    with trader.store.db() as c:
        todo=c.execute('SELECT ref,payload,tries FROM pending15 WHERE mode=? AND after<=? AND tries<9 ORDER BY after LIMIT 5',
                       (api.env,now)).fetchall()
    for ref,raw,tries in todo:
        p=json.loads(raw)
        if p['features']['s'] in trader.held and trader.active:continue
        try:
            require(p['mode']==api.env and p['client']==ref)
            example=reconcile(get,p,now)
            check()
            with trader.store.db() as c:
                c.execute('BEGIN IMMEDIATE')
                if c.execute('DELETE FROM pending15 WHERE mode=? AND ref=? AND payload=?',(api.env,ref,raw)).rowcount:
                    profit15.record(c,*example)
        except InterruptedError:return
        except Exception as e:
            status=str(e) if isinstance(e,Incomplete) else 'Не вдалося звірити виконання'
            delay=min(3600,30*2**tries)
            if tries>=8:status='Не зараховано · '+status
            with trader.store.db() as c:
                c.execute('UPDATE pending15 SET after=?,tries=tries+1,status=? WHERE mode=? AND ref=? AND payload=?',
                          (now+delay*1000,status,api.env,ref,raw))
        return

def loop(trader):
    while not trader.stop.wait(10):
        try:review(trader)
        except Exception:
            # This reader must never interfere with order or protection handling.
            trader.stop.wait(50)
