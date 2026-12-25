"""Automatic timeframes and position display, mocked exchange only."""
import unittest
from decimal import Decimal as D
import live11,timing155
from tests import test_live11 as base,test_top13
from tests.test_multi import END
from tests import test_v154

class AutoTiming(unittest.TestCase):
    setUp=base.Trading.setUp
    seed=test_top13.Top.seed
    def test_prefers_experience_and_checks_all_intervals(self):
        for m,p,n,h in [(1,.65,500,200),(3,.64,500,450),(5,.61,200,120)]:
            self.seed(base.S,m,p,.2,'LONG',n=n,h=h)
        cfg=dict(base.OPTIONS,minutes=0)
        rows=live11.signals(self.store,cfg,END,END+5000,mode='Testnet')
        self.assertEqual({r['m'] for r in rows},{1,3,5})
        self.assertEqual(rows[0]['m'],3)
        self.assertIn('точність',rows[0]['why'])
        self.assertEqual(live11.settings({k:v for k,v in base.OPTIONS.items() if k!='minutes'})['minutes'],0)
    def test_prior_and_no_sample(self):
        self.seed(base.S,1,.65,.25,'LONG',n=1,h=1)
        self.seed(base.S,3,.65,.25,'LONG',n=500,h=450)
        with self.store.db() as c:
            a=timing155.experience(c,base.S,1,'LONG',.65,'Testnet')
            b=timing155.experience(c,base.S,3,'LONG',.65,'Testnet')
        self.assertGreater(b[0],a[0])
    def test_net_return_changes_rank(self):
        self.seed(base.S,1,.65,.25,'LONG',n=100,h=65)
        self.seed(base.S,3,.65,.25,'LONG',n=100,h=65)
        import profit15
        with self.store.db() as c:
            for m,net in ((1,-.1),(3,.1)):
                for i in range(10):
                    f=profit15.features(base.S,m,'LONG',1,.65,END,END+1000,100,100,99)
                    profit15.record(c,'Testnet',str(m)+'-'+str(i),f,END,END+1000,100,101,1,net,0,0,net,'SL')
        rows=live11.signals(self.store,dict(base.OPTIONS,minutes=0),END,END+5000,mode='Testnet')
        self.assertEqual(rows[0]['m'],3)
        # Mainnet statistics remain separate from fake Testnet history.
        other=live11.signals(self.store,dict(base.OPTIONS,minutes=0),END,END+5000,mode='Mainnet')
        self.assertIn('недостатньо історії',other[0]['why'])

class AutoExecution(unittest.TestCase):
    setUp=test_v154.LiveMoney.setUp
    def test_selected_candle_timer_and_fee_estimate(self):
        f=self.fixture
        f.t.action(dict(f.start,minutes=0,lev=2,targetNet=.5,maxLossNet=.1))
        test_top13.Top.seed(f,base.S,3,.7,.25,'LONG',n=100,h=85)
        f.clock.return_value=END+5000
        f.t.tick(f.t.active)
        p=f.t.held[base.S]
        self.assertEqual(p['m'],3)
        self.assertEqual(p['due'],END+180000)
        self.assertIn('Інтервал 3 хв',p['choice'])
        f.t.snapshot(f.api)
        detail=f.t.account['position_details'][base.S]
        self.assertEqual(detail['minutes'],3)
        self.assertLess(D(detail['net']),0)
        f.clock.return_value=END+61000
        f.t.tick(f.t.active)
        self.assertTrue(f.api.pos)
        f.clock.return_value=END+120000
        f.t.tick(f.t.active)
        f.clock.return_value=END+181000
        f.t.tick(f.t.active)
        self.assertFalse(f.api.pos)
