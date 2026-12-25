import json,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
import feedback
from paper import Wallet
from multi import Lab
from app import Store
from tests.test_multi import END,fixture

class V6(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(Path(tmp.name)/'brain.sqlite')
        self.stop=threading.Event()
        self.lab=Lab(self.store,fixture,self.stop)
        self.bid=100
        self.wallet=Wallet(self.store,self.quotes,self.stop)
        clock=patch('paper.now_ms',return_value=END)
        self.now=clock.start()
        self.addCleanup(clock.stop)
    def quotes(self,url,**kw):
        assert url.startswith('https://fapi.binance.com/fapi/v1/')
        if url.endswith('/premiumIndex'):
            return json.dumps([dict(symbol=s+'USDT',markPrice=self.bid,time=self.now.return_value,
                nextFundingTime=END+20000,lastFundingRate=getattr(self,'rate',0)) for s in 'ABCDE'])
        assert url.endswith('/ticker/bookTicker')
        return json.dumps([dict(symbol=s+'USDT',bidPrice=self.bid,askPrice=self.bid+.01) for s in 'ABCDE'])
    def seed(self,lev=1,short=False):
        self.wallet.action(dict(action='start',amount=1000,leverage=lev))
        with self.store.db() as c:
            for i,s in enumerate('ABCDE'):
                for j in range(1,16):
                    c.execute('INSERT INTO bars3 VALUES(?,?,?,?,?,?,?,?)',(s+'USDT',1,END-j*60000,100,101,99,100,1))
                c.execute("INSERT INTO decisions10 VALUES(?,?,?,?,?,NULL)",(s+'USDT',1,END,.7 if short else .3,'SHORT' if short else 'LONG'))
                c.execute('INSERT INTO calls3 VALUES(?,?,?,?,?,?,NULL,NULL)',(s+'USDT',1,END,END+1000,.2 if short else .6+i*.01,100))
        self.now.return_value=END+10000
        self.wallet.tick()
    def test_book_exit_and_persistence(self):
        self.seed()
        d=self.wallet.state()
        self.assertEqual(len(d['opened']),3)
        self.assertEqual(d['cash'],700)
        self.assertLess(d['equity'],1000)
        w=Wallet(self.store,self.quotes,self.stop)
        self.assertEqual(w.state()['opened'],d['opened'])
        self.bid=102
        self.now.return_value=END+61000
        w.tick();w.tick()
        d=w.state()
        expected=700-.3+300/(100.01*1.0005)*102*.9995*.999
        self.assertAlmostEqual(d['cash'],expected)
        self.assertEqual(d['wins'],3)
        self.assertEqual(d['n'],3)
        self.assertAlmostEqual(d['realized'],d['pnl'])
    def test_loss_offline_pause_finish(self):
        self.seed()
        w=self.wallet
        w.action(dict(action='pause',id=1))
        self.store.set({'internet':False})
        w.action(dict(action='finish',id=1))
        w.tick()
        self.assertEqual(w.state()['mode'],'closing')
        self.store.set({'internet':True})
        self.bid=90
        w.tick()
        self.assertLess(w.state()['pnl'],-30)
        self.assertEqual(w.state()['mode'],'done')
        w.action(dict(action='start',amount=500))
        self.assertEqual(len(w.state()['history']),1)
        self.assertEqual(w.state()['equity'],500)
    def test_no_old_signals_and_invalid_amount(self):
        with self.assertRaises(ValueError):self.wallet.action(dict(action='start',amount=-1))
        self.seed()
        with self.assertRaises(ValueError):self.wallet.action(dict(action='start',amount=500))
        self.wallet.action(dict(action='finish',id=1))
        self.wallet.tick()
        self.wallet.action(dict(action='start',amount=500))
        self.wallet.tick()
        self.assertFalse(self.wallet.state()['opened'])
    def test_learn_only_once_after_close(self):
        x=np.ones(17)
        with self.store.db() as c:
            feedback.record(c,'A',1,END,END+1000,.65,100,x,None)
            c.execute('UPDATE calls3 SET hit=0,move=-.03')
        with self.store.db() as c:feedback.learn(c,1,END+59000)
        self.assertFalse(self.lab.state()['learned'])
        with self.store.db() as c:feedback.learn(c,1,END+60000)
        lab=Lab(self.store,fixture,self.stop)
        with self.store.db() as c:feedback.learn(c,1,END+120000)
        self.assertEqual(lab.state()['learned'][0][:4],(1,1,1,0))
        with self.store.db() as c:
            feedback.record(c,'A',1,END+120000,END+121000,.65,100,x,feedback.weights(c,1))
            self.assertLess(c.execute('SELECT p FROM calls3 ORDER BY target DESC').fetchone()[0],.65)
            self.assertIsNone(feedback.weights(c,3))
    def test_short_funding_once_liquidation(self):
        for v in (0,-1,1.5,11,True):
            with self.assertRaises(ValueError):self.wallet.action(dict(action='start',amount=1000,leverage=v))
        self.rate=.001
        self.seed(10,True)
        self.now.return_value=END+22000
        self.bid=99
        self.wallet.tick()
        d=self.wallet.state()
        self.assertEqual(d['leverage'],10)
        self.assertGreater(d['pnl'],15)
        self.assertGreater(d['opened'][0][-1],0)
        self.wallet.tick()
        self.assertEqual(d['pnl'],self.wallet.state()['pnl'])
        self.bid=112
        self.wallet.tick()
        d=self.wallet.state()
        self.assertEqual(d['mode'],'pause')
        self.assertEqual(d['equity'],700)
        self.assertTrue(all(x[8]=='Ліквідація' for x in d['closed']))
    def test_tp_and_sl(self):
        self.seed(3,True)
        self.bid=95
        self.wallet.tick()
        self.assertEqual(self.wallet.state()['closed'][0][8],'TP')
        self.assertEqual(self.wallet.state()['wins'],3)
    def test_all_intervals(self):
        for m in (1,3,5):
            for i in range(3):
                t=END+i*m*60000
                with patch('multi.now_ms',return_value=t+9000):
                    self.lab.cycle(m,['BTCUSDT'],t)
        self.assertEqual(sorted(r[:2] for r in self.lab.state()['learned']),[(1,2),(3,2),(5,2)])
