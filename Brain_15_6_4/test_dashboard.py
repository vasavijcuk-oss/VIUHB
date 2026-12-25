import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock,patch
from app import Store,Engine,make_handler,request_url
from dashboard import Market,signals
from multi import Lab
from tests.test_multi import END,fixture

def public(url,**kwargs):
    if '/exchangeInfo' in url:
        return json.dumps({'symbols':[dict(symbol=s+'USDT',baseAsset=s,quoteAsset='USDT',
                status='BREAK' if s=='OFF' else 'TRADING',contractType='PERPETUAL' if s!='NO' else 'DELIVERY')
                for s in ['BTC','ETH','OFF','NO','USDC']]}).encode()
    assert url.endswith('/fapi/v1/ticker/24hr')
    return json.dumps([dict(symbol=s,lastPrice='0.00000032',priceChangePercent='-4.1',quoteVolume='123')
                   for s in ['BTCUSDT','ETHUSDT','ETHBTC','OFFUSDT','NOUSDT','USDCUSDT']]).encode()

class Pages(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(Path(tmp.name)/'brain.sqlite')
        self.e=Engine(self.store)
        self.e.lab=Lab(self.store,fixture,self.e.stop)
    def test_public_cache(self):
        get=Mock(side_effect=public)
        market=Market(get)
        self.assertFalse(market.snapshot(False)['rows'])
        get.assert_not_called()
        d=market.snapshot(True)
        self.assertEqual([x['base'] for x in d['rows']],['BTC','ETH','USDC'])
        self.assertEqual(d['rows'][0]['change'],-4.1)
        self.assertEqual(d['rows'][0]['volume'],123)
        self.assertEqual(market.snapshot(True),d)
        self.assertEqual(get.call_count,2)
        market.next=0
        get.side_effect=TimeoutError()
        stale=market.snapshot(True)
        self.assertTrue(stale['warning'])
        self.assertEqual(stale['rows'],d['rows'])
    def test_futures_signals(self):
        clock=patch('dashboard.time.time',return_value=END/1000+15)
        clock.start();self.addCleanup(clock.stop)
        with self.store.db() as c:
            for s,p in [('BTCUSDT',.52),('ETHUSDT',.48),('SOLUSDT',.51)]:
                c.execute("INSERT INTO decisions10 VALUES(?,?,?,?,?,NULL)",(s,1,END,1-p,'LONG' if p>=.52 else 'SHORT' if p<=.48 else 'WAIT'))
                c.execute('INSERT INTO calls3 VALUES(?,?,?,?,?,?,NULL,NULL)',(s,1,END,END+2000,p,100))
                for i in range(16):
                    c.execute('INSERT INTO bars3 VALUES(?,?,?,?,?,?,?,?)',(s,1,END-i*60000,100,101 if i else 900,99,100,1))
        buy,sell=signals(self.store)['rows']
        self.assertEqual((buy['side'],buy['tp'],buy['sl']),('LONG',104,98))
        self.assertEqual((sell['side'],sell['tp'],sell['sl']),('SHORT',96,102))
        self.assertEqual(sell['expires'],END+60000)
        with self.store.db() as c:
            c.execute('DELETE FROM bars3 WHERE t=?',(END-60000,))
        self.assertIsNone(signals(self.store)['rows'][0]['tp'])
    def test_local_routes(self):
        self.e.market_view=Market(public)
        with ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.store,self.e)) as srv:
            threading.Thread(target=srv.serve_forever,daemon=True).start()
            url='http://127.0.0.1:'+str(srv.server_port)
            try:
                self.assertEqual(len(json.loads(request_url(url+'/api/market'))['rows']),3)
                self.assertFalse(json.loads(request_url(url+'/api/signals'))['rows'])
                html=request_url(url+'/').decode()
                for key in ['signals','all72','binance','secret72','marketRows72']:
                    self.assertEqual(html.count('id="'+key+'"'),1)
                self.assertIn('id="secret72" type="password"',html)
            finally:srv.shutdown()
