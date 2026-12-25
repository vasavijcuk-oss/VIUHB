"""Offline rate budget, quote/user stream parsers and entry safeguards."""
import unittest,threading,time
from decimal import Decimal as D
from unittest.mock import patch
import net156,live11
from tests import test_live11 as base,test_v154,test_top13,test_v6
from tests.test_multi import END

class Transport156(unittest.TestCase):
    def test_limit_and_pause(self):
        gate=net156.Budget(400)
        gate.reserve(90)
        with self.assertRaises(net156.RatePause):gate.reserve(11)
        gate.reserve(10,priority=True)
        gate.observe({'X-MBX-USED-WEIGHT-1M':'110','Retry-After':'90'},429)
        self.assertEqual(gate.state()['reportedWeight'],110)
        self.assertGreaterEqual(gate.state()['pause'],89)
        with self.assertRaises(net156.RatePause):gate.reserve(1,priority=True)
        with patch('net156.time.monotonic',return_value=time.monotonic()+91):
            gate.reserve(1)
            self.assertEqual(gate.state()['pause'],0)
    def test_stream_cache_freshness_and_network(self):
        m=net156.Market('Testnet',threading.Event())
        now=int(time.time()*1000)
        m.up={'book':True,'mark':True}
        m.ingest('book',dict(e='bookTicker',s='BTCUSDT',E=now,b='100',a='100.01'))
        m.ingest('mark',[dict(e='markPriceUpdate',s='BTCUSDT',E=now,p='100',r='.001',T=now+1000)])
        q,marks=m.quotes()
        self.assertEqual(q['BTCUSDT']['bidPrice'],'100')
        self.assertEqual(marks['BTCUSDT']['markPrice'],'100')
        m.ingest('book',dict(e='bookTicker',s='BTCUSDT',E=now-1,b='99',a='100'))
        self.assertEqual(m.quotes()[0]['BTCUSDT']['bidPrice'],'100')
        with patch('net156.time.monotonic',return_value=time.monotonic()+11):self.assertEqual(m.quotes(),({},{}))
        m.up['book']=False
        self.assertEqual(m.quotes()[0],{})
        self.assertIn('demo-fstream',net156.HOST[m.env])
    def test_websocket_wire_local_only(self):
        import json
        from websockets.sync.server import serve
        from websockets.sync.client import connect
        stop=threading.Event()
        seen=threading.Event()
        release=threading.Event()
        def handler(ws):
            ws.send(json.dumps(dict(e='bookTicker',s='BTCUSDT',E=int(time.time()*1000),b='100',a='100.01')))
            release.wait(3)
        with serve(handler,'127.0.0.1',0) as server:
            th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
            port=server.socket.getsockname()[1]
            def connector(url,**kw):
                self.assertEqual(url,'wss://fstream.binance.com/public/ws/!bookTicker')
                return connect('ws://127.0.0.1:'+str(port),**kw)
            market=net156.Market('Mainnet',stop,connector=connector)
            worker=threading.Thread(target=market.loop,args=('book',),daemon=True);worker.start()
            try:
                for _ in range(100):
                    if 'BTCUSDT' in market.quotes()[0]:
                        seen.set();break
                    time.sleep(.02)
                self.assertTrue(seen.is_set())
            finally:
                stop.set();release.set();worker.join(4);server.shutdown()
            self.assertFalse(worker.is_alive())
            self.assertEqual(market.quotes(),({},{}))
    def test_user_stream_event_invalidates_not_overwrites(self):
        u=net156.UserEvents(None,threading.Event())
        u.ingest({'data':{'e':'ACCOUNT_UPDATE','a':{'B':[]}}})
        u.ingest({'e':'ORDER_TRADE_UPDATE'})
        self.assertEqual(u.state()['serial'],2)
        self.assertEqual(u.state()['event'],'ORDER_TRADE_UPDATE')
        with self.assertRaises(ValueError):u.ingest({'e':'listenKeyExpired'})
    def test_listen_key_auth_only(self):
        from io import BytesIO
        api=live11.Binance('Testnet','K'*32,'S'*32)
        with patch.object(api.http,'open',return_value=BytesIO(b'{"listenKey":"example"}')) as call:
            api.call('v1/listenKey','POST')
            req=call.call_args.args[0]
            self.assertEqual(req.full_url,live11.HOST['Testnet']+'/fapi/v1/listenKey')
            self.assertEqual(req.data,b'')
            self.assertEqual(req.get_header('X-mbx-apikey'),'K'*32)

class Trade156(unittest.TestCase):
    setUp=test_v154.LiveMoney.setUp
    def test_fixed_money_not_hidden_percent(self):
        f=self.fixture
        info=f.api.call('v1/exchangeInfo')['symbols'][0]
        signal=dict(side='LONG',entry=100,sl=98,tp=104)
        quote=dict(bidPrice='100',askPrice='100.01')
        cfg=live11.settings(dict(base.OPTIONS,exitMode='fixed',targetNet=.5,maxLossNet=.1))
        a=live11.plan(info,signal,quote,D(100),cfg,fee=D('.0005'))
        b=live11.plan(info,signal,quote,D(100),dict(cfg,gain=D(45),drop=D('.01')),fee=D('.0005'))
        self.assertIsNotNone(a)
        self.assertEqual(a,b)
    def test_below_minimum_does_not_read_fee(self):
        f=self.fixture
        f.api.min=999
        f.t.action(dict(f.start,targetNet=.5,maxLossNet=.1))
        f.seed('LONG')
        f.t.tick(f.t.active)
        self.assertFalse(any(path=='v1/commissionRate' or method!='GET' for path,method,_ in f.api.calls))
    def test_actual_stream_path_fails_closed_and_idle_is_local(self):
        f=self.fixture
        f.t.action(f.start)
        m=net156.Market('Testnet',f.e.stop)
        f.t.streams={'Testnet':m}
        f.t.account_event_serial=-1
        before=len(f.api.calls)
        f.t.tick(f.t.active)
        self.assertEqual(len(f.api.calls),before)
        f.seed('LONG')
        f.t.tick(f.t.active)
        self.assertEqual(len(f.api.calls),before)
        self.assertIn('WebSocket',f.t.status)
        self.assertFalse(f.api.pos)
    def test_manual_choices(self):
        for m in (0,1,3,5):
            self.assertEqual(live11.settings(dict(base.OPTIONS,minutes=m))['minutes'],m)

class Paper156(unittest.TestCase):
    def test_selected_interval_persisted(self):
        f=test_v6.V6()
        f.setUp()
        self.addCleanup(f.doCleanups)
        old=f.wallet.action
        with patch.object(f.wallet,'action',side_effect=lambda b:old(dict(b,minutes=3))):
            f.seed()
        self.assertEqual(f.wallet.state()['minutes'],3)
        self.assertFalse(f.wallet.state()['opened']) # fixture provides only 1-minute signals
