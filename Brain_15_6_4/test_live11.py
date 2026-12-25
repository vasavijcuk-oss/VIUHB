import json,tempfile,threading,unittest,urllib.request,urllib.error
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer
import live11 as live
from tests.test_multi import END,fixture
from app import Store,Engine,make_handler
from multi import Lab

OPTIONS=dict(budget=10,margin=6,lev=1,slots=1,threshold=60,minutes=1,loss=.5)
S='BTCUSDT'
class Exchange:
    env='Testnet'
    def __init__(self):
        self.open={}
        self.calls=[]
        self.pos=[]
        self.income=[]
        self.interrupt=None
        self.min=5
    def timestamp(self):return live.now_ms()
    def call(self,path,method='GET',public=False,**kw):
        self.calls.append((path,method,kw))
        if path=='v3/balance':return [dict(asset='USDT',balance='10',availableBalance='10')]
        if path=='v3/positionRisk':return self.pos
        if path=='v1/income':return self.income
        if path=='v1/positionSide/dual':return dict(dualSidePosition=False)
        if path=='v1/multiAssetsMargin':return dict(multiAssetsMargin=False)
        if path=='v1/openOrders':return []
        if path=='v1/openAlgoOrders':return list(self.open.values())
        if path=='v1/exchangeInfo':
            return dict(symbols=[dict(symbol=S,quoteAsset='USDT',contractType='PERPETUAL',status='TRADING',filters=[
               dict(filterType='LOT_SIZE',minQty='.001',maxQty='100',stepSize='.001'),
               dict(filterType='PRICE_FILTER',tickSize='.01'),
               dict(filterType='MIN_NOTIONAL',notional=self.min)])])
        if path=='v1/ticker/bookTicker':return [dict(symbol=S,bidPrice=100,askPrice=100.01,time=live.now_ms())]
        if path=='v1/premiumIndex':return [dict(symbol=S,markPrice=100,time=live.now_ms())]
        if path=='v1/marginType':
            assert kw['marginType']=='ISOLATED'
            return {}
        if path=='v1/symbolConfig':return [dict(symbol=S,marginType='ISOLATED',isAutoAddMargin=False,leverage=next(k['leverage'] for p,m,k in reversed(self.calls) if p=='v1/leverage'))]
        if path=='v1/leverage':return kw
        if path=='v1/algoOrder':
            cid=kw['clientAlgoId']
            if method=='DELETE':return self.open.pop(cid)
            if not self.pos:raise live.refusal(path,method,kw,-4509)
            self.open[cid]=dict(kw,algoStatus='NEW',orderType=kw['type'])
            if self.interrupt:self.interrupt()
            return self.open.get(cid,{})
        if path=='v1/order':
            if kw['type']=='LIMIT':
                assert not self.open and kw['timeInForce']=='IOC'
                amt=kw['quantity'] if kw['side']=='BUY' else '-'+kw['quantity']
                self.pos=[dict(symbol=S,positionSide="BOTH",positionAmt=amt,entryPrice='100',markPrice='100',unRealizedProfit='0')]
            else:
                assert kw['reduceOnly']=='true'
                self.pos=[]
            return dict(status='FILLED',avgPrice='100',executedQty=kw['quantity'],symbol=S,
                        orderId=123 if kw['type']=='LIMIT' else 124,clientOrderId=kw['newClientOrderId'],side=kw['side'])
        raise AssertionError(path)
class Trading(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(Path(tmp.name)/'futures_v10.sqlite')
        self.e=Engine(self.store)
        self.e.lab=Lab(self.store,fixture,self.e.stop)
        self.t=self.e.live
        self.api=Exchange()
        for key,val in [('Binance',self.api),('now_ms',END)]:
            p=patch('live11.'+key,return_value=val)
            mock=p.start()
            self.addCleanup(p.stop)
            if key=='now_ms':self.clock=mock
        self.conn=self.t.action(dict(action='connect',env='Testnet',key='test',secret='never-log-it'))
        self.start=dict(action='on',confirm='Testnet',token=self.conn['token'],**OPTIONS)
    def seed(self,side='SHORT',created=END+1000):
        with self.store.db() as c:
            c.execute('INSERT INTO calls3 VALUES(?,?,?,?,?,?,NULL,NULL)',(S,1,END,created,.7 if side=='LONG' else .2,100))
            c.execute('INSERT INTO decisions10 VALUES(?,?,?,?,?,NULL)',(S,1,END,.7 if side=='SHORT' else .2,side))
            for i in range(1,16):
                c.execute('INSERT INTO bars3 VALUES(?,?,?,?,?,?,?,?)',(S,1,END-60000*i,100,101,99,100,1))
        self.clock.return_value=END+5000
    def test_explicit_and_restart(self):
        self.assertFalse(self.t.active)
        self.assertNotIn('never-log-it',json.dumps(self.conn))
        self.assertNotIn('token',self.t.state())
        with self.assertRaises(live.Stop):self.t.action(dict(self.start,confirm='Mainnet'))
        self.t.action(self.start)
        self.assertFalse(live.Trader(self.store,self.e.stop).active)
        self.t.action(dict(action='off'))
        with self.assertRaises(live.Stop):self.t.action(self.start)
        self.assertFalse(any(m!='GET' for _,m,_ in self.api.calls))
    def test_refresh_reauthorizes_without_orders(self):
        self.t.action(dict(action='off'))
        fresh=self.t.action(dict(action='refresh'))
        self.assertTrue(fresh['token'])
        self.assertNotEqual(fresh['token'],self.start['token'])
        self.assertFalse(self.t.active)
        self.assertNotIn('token',self.t.state())
        self.t.action(dict(self.start,token=fresh['token']))
        self.assertTrue(self.t.active)
        self.assertFalse(any(m!='GET' for _,m,_ in self.api.calls))
    def test_short_once_and_off_keeps_guards(self):
        self.t.action(self.start)
        self.seed()
        self.t.tick(self.t.active)
        self.t.tick(self.t.active)
        self.assertEqual(len([v for v in self.api.calls if v[0]=='v1/order']),1)
        self.assertLess(float(self.api.pos[0]['positionAmt']),0)
        self.t.off()
        self.assertEqual(len(self.api.open),2)
        self.assertTrue(self.api.pos)
    def test_timed_exit(self):
        self.t.action(dict(self.start,lev=2))
        self.seed('LONG')
        self.t.tick(self.t.active)
        self.assertGreater(float(self.api.pos[0]['positionAmt']),0)
        self.clock.return_value=END+61000
        self.t.tick(self.t.active)
        self.t.tick(self.t.active)
        self.assertFalse(self.api.pos or self.api.open)
    def test_old_signal(self):
        self.t.action(self.start)
        self.seed(created=END)
        self.t.tick(self.t.active)
        self.assertFalse(self.api.pos or self.api.open)
    def test_below_minimum(self):
        self.api.min=50
        self.t.action(self.start)
        self.seed()
        self.t.tick(self.t.active)
        self.assertFalse(any(m!='GET' for _,m,_ in self.api.calls))
    def test_interrupt_during_protection(self):
        self.t.action(self.start)
        self.seed()
        self.api.interrupt=self.t.off
        with self.assertRaises(live.Stop):self.t.tick(self.t.active)
        self.assertFalse(self.api.pos or self.t.active)
    def test_guard_rejection(self):
        self.t.action(self.start)
        self.seed()
        self.api.interrupt=self.api.open.clear
        with self.assertRaises(live.Stop):self.t.tick(self.t.active)
        self.assertFalse(self.api.pos)
    def test_loss_limit(self):
        self.api.income=[dict(incomeType='COMMISSION',asset='USDT',income='-.5')]
        with self.assertRaises(live.Stop):self.t.action(self.start)
        self.assertFalse(self.t.active)
    def test_config(self):
        for opt in [dict(lev=12),dict(margin=12),dict(slots=3),dict(loss=-1),dict(threshold=30),dict(budget='NaN')]:
            with self.assertRaises(live.Stop):live.settings(dict(OPTIONS,**opt))
    def test_origin(self):
        with ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.store,self.e)) as srv:
            threading.Thread(target=srv.serve_forever,daemon=True).start()
            origin='http://127.0.0.1:'+str(srv.server_port)
            try:
                for ref in ('https://unrelated.invalid',origin):
                    req=urllib.request.Request(origin+'/api/live',json.dumps(self.start).encode(),
                        {'Origin':ref,'Content-Type':'application/json','X-Brain':'11'})
                    if ref!=origin:
                        with self.assertRaises(urllib.error.HTTPError):urllib.request.urlopen(req)
                    else:
                        with urllib.request.urlopen(req) as r:self.assertTrue(json.load(r)['on'])
            finally:srv.shutdown()

class SignedTransport(unittest.TestCase):
    def test_signed_hosts_and_encoding(self):
        import hashlib,hmac
        from io import BytesIO
        for env,host in live.HOST.items():
            api=live.Binance(env,'K'*32,'S'*32)
            with patch.object(api.http,'open',side_effect=[
                    BytesIO(b'{"serverTime":1800000000000}'),BytesIO(b'{}')]) as mocked:
                api.call('v1/order','POST',symbol=S,type='LIMIT')
                req=mocked.call_args.args[0]
                self.assertEqual(mocked.call_count,2)
                clock=mocked.call_args_list[0].args[0]
                self.assertEqual(clock.full_url,host+'/fapi/v1/time')
                self.assertNotIn('K'*32,str(clock.headers))
                self.assertEqual(req.full_url,host+'/fapi/v1/order')
                payload,sig=req.data.split(b'&signature=')
                self.assertEqual(sig,hmac.new(b'S'*32,payload,hashlib.sha256).hexdigest().encode())
                self.assertNotIn(b'S'*32,req.data)
            with patch.object(api.http,'open',return_value=BytesIO(b'[]')) as mocked:
                api.call('v1/premiumIndex',public=True)
                req=mocked.call_args.args[0]
                self.assertNotIn('signature',req.full_url)
                self.assertNotIn('K'*32,str(req.headers))
