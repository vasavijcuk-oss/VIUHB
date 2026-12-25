"""Signal filters, ranking and trade lifecycle, fully offline."""
import json,unittest,threading,urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import patch
import dashboard,league,live11
from app import make_handler
from tests import test_live11 as base, test_top13
from tests.test_multi import END

class Signals151(unittest.TestCase):
    setUp=base.Trading.setUp
    seed=test_top13.Top.seed

    def test_exact_floor_mainnet_route_no_network(self):
        self.api.env='Mainnet'  # Fake in-memory exchange only.
        self.t.action(dict(self.start,source='top',threshold=52,confirm='Mainnet',margin=2,lev=5))
        self.seed(base.S,1,.52,.45,'LONG',n=0,h=0)
        self.clock.return_value=END+5500
        self.t.tick(self.t.active)
        self.assertTrue(self.api.pos)
        self.assertEqual(len(self.api.open),2)
        self.assertIn('Виконано',self.t.state()['decisions'][0][-1])
        for offset in (11000,61000,67000):
            self.clock.return_value=END+offset
            self.t.tick(self.t.active)
        self.assertFalse(self.api.pos or self.api.open)
        orders=[kw for path,m,kw in self.api.calls if path=='v1/order']
        self.assertEqual([o['side'] for o in orders],['BUY','SELL'])
        self.assertEqual(orders[-1]['reduceOnly'],'true')

    def test_ranked_short_and_threshold(self):
        self.t.action(dict(self.start,source='leaders',threshold=57,minutes=3))
        self.seed(base.S,3,.39,.57,'SHORT',n=1000,h=729)
        self.seed('ETHUSDT',3,.79,.18,'LONG',n=99,h=98)
        self.seed('OTHERUSDT',3,.57,.29,'LONG',n=100,h=64)
        self.seed('OTHERUSDT',3,.57,.29,'LONG',n=100,h=64,t=END-180000,move=.01)
        self.clock.return_value=END+10000
        with patch('dashboard.time.time',return_value=self.clock.return_value/1000):
            feed=dashboard.top_signals(self.store,minimum=57,ranked=True)
            self.assertEqual([r['symbol'] for r in feed['rows']],[base.S,'OTHERUSDT','OTHERUSDT'])
            self.assertTrue(feed['rows'][-1]['hit'])
            self.assertEqual(feed['rows'][0]['h'],729)
            self.assertEqual(feed['rows'][0]['rank'],1)
            self.assertEqual(dashboard.top_signals(self.store,minimum=58,ranked=True)['rows'],[])
        self.t.tick(self.t.active)
        self.assertLess(float(self.api.pos[0]['positionAmt']),0)
        self.assertEqual(len(self.t.decisions),3)
        self.assertTrue(any('поза десяткою' in r[-1] for r in self.t.decisions))
        self.assertTrue(any('Очікує' in r[-1] for r in self.t.decisions))

    def test_same_leaderboard_and_interval(self):
        self.seed(base.S,1,.55,.41,'LONG',n=100,h=72)
        self.seed(base.S,5,.9,.09,'LONG',n=100,h=89)
        for i in range(9):self.seed('ALT'+str(i)+'USDT',1,.54,.4,'LONG',n=100,h=80)
        with self.store.db() as c:board=league.leaders(c)
        with patch('dashboard.time.time',return_value=(END+5000)/1000):
            feed=dashboard.top_signals(self.store,minimum=52,ranked=True)
        self.assertEqual(feed['leaders'],board)
        self.assertEqual(len(feed['rows']),10)
        cfg=dict(base.OPTIONS,threshold=52,source='leaders')
        selected=live11.signals(self.store,cfg,END,END+5000)
        self.assertEqual([x['symbol'] for x in selected],[s for s,m,n,h in board if m==1])
        self.assertNotIn(base.S,[x['symbol'] for x in selected])
        self.assertEqual(live11.signals(self.store,dict(cfg,minutes=5),END,END+5000)[0]['symbol'],base.S)

    def test_skips_logged_and_no_fallback(self):
        self.api.min=50
        self.t.action(dict(self.start,source='top',threshold=58))
        for i in range(6):self.seed('ALT'+str(i)+'USDT',1,.579,.38,'LONG')
        self.seed('ADAUSDT',1,.51,.44,'WAIT')
        self.seed(base.S,1,.58,.41,'LONG')
        self.clock.return_value=END+4000
        for i in range(2):self.t.tick(self.t.active)
        rows=self.t.state()['decisions']
        self.assertEqual(len(rows),8)
        self.assertEqual(sum('нижче порога' in r[-1] for r in rows),6)
        self.assertIn('мінімуму',next(r for r in rows if r[2]==base.S)[-1])
        self.assertFalse(any(m!='GET' for _,m,_ in self.api.calls))
        self.assertTrue(self.t.active)

    def test_no_old_entries_or_automatic_relaxation(self):
        self.t.action(dict(self.start,source='leaders',threshold=52))
        self.seed(base.S,1,.57,.38,'LONG',n=99,h=95)
        self.clock.return_value=END+5000
        self.t.tick(self.t.active)
        self.assertIn('поза десяткою',self.t.decisions[0][-1])
        with self.store.db() as c:
            c.execute('UPDATE pairs7 SET n=100')
            c.execute('UPDATE calls3 SET created=?',(END,))
        self.t.tick(self.t.active)
        self.assertIn('до запуску',self.t.decisions[0][-1])
        self.assertFalse(self.api.pos or self.api.open)
        self.assertEqual(len(self.t.decisions),1)

    def test_limits(self):
        for source in ('regular','top','leaders'):
            for floor in range(52,101):
                self.assertEqual(live11.settings(dict(base.OPTIONS,threshold=floor,source=source))['threshold'],floor)
            for floor in (True,51,101,52.5,None):
                with self.assertRaises(live11.Stop):live11.settings(dict(base.OPTIONS,threshold=floor,source=source))

    def test_http_preview_arm_and_exit(self):
        self.seed(base.S,1,.55,.4,'LONG',n=1000,h=729)
        self.clock.return_value=END+4000
        cfg=dict(base.OPTIONS,source='leaders',threshold=52)
        with ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.store,self.e)) as srv:
            threading.Thread(target=srv.serve_forever,daemon=True).start()
            url='http://127.0.0.1:'+str(srv.server_port)
            def request(path,b=None):
                req=urllib.request.Request(url+'/api/'+path,data=json.dumps(b).encode() if b else None,
                    headers={'Content-Type':'application/json','Origin':url,'X-Brain':'11'})
                with urllib.request.urlopen(req,timeout=3) as res:return json.load(res)
            try:
                calls=len(self.api.calls)
                d=request('inspect-signals',cfg)
                self.assertEqual(d['pass'],1)
                self.assertEqual(request('inspect-signals',dict(cfg,threshold=56))['pass'],0)
                self.assertEqual(calls,len(self.api.calls))
                self.assertFalse(self.t.active)
                with patch('dashboard.time.time',return_value=(END+4000)/1000):
                    self.assertEqual(request('signals/top?min=52&ranked=1')['rows'][0]['rank'],1)
                self.assertTrue(request('live',dict(self.start,**cfg))['on'])
                self.t.tick(self.t.active)
                self.assertFalse(self.api.pos)
                self.assertIn('до запуску',request('live')['decisions'][0][-1])
                self.seed(base.S,1,.53,.45,'LONG',t=END+60000)
                self.clock.return_value=END+65500
                self.t.tick(self.t.active)
                self.assertTrue(self.api.pos)
                self.assertIn('Виконано',request('live')['decisions'][0][-1])
                self.clock.return_value=END+121000
                self.t.tick(self.t.active)
                self.t.tick(self.t.active)
                self.assertFalse(self.api.pos or self.api.open)
                self.assertFalse(request('live',dict(action='off'))['on'])
            finally:srv.shutdown()
