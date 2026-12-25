import unittest
from decimal import Decimal as D
from unittest.mock import patch
import money154,live11
from tests import test_live11,test_v6

class Money(unittest.TestCase):
    def test_long_short_and_fees(self):
        for sign in (1,-1):
            for target in (D('.5'),D('-.3')):
                price=money154.level(D(100),D('.1'),sign,D('.0005'),target)
                self.assertAlmostEqual(money154.net(D(100),price,D('.1'),sign,D('.0005')),target)
        for value in (float('nan'),float('inf'),-1,.001,True,1000001):
            with self.assertRaises(ValueError):money154.amount(value)
        self.assertEqual(money154.amount(0),0)
    def test_tighter_stop(self):
        for sign,sl,tp in [(1,D(99),D(102)),(-1,D(101),D(98))]:
            a,b=money154.levels(D(100),D(1),sign,D('.001'),D('.5'),D(5),sl,tp)
            self.assertEqual(a,sl)
            self.assertAlmostEqual(money154.net(D(100),b,D(1),sign,D('.001')),D('.5'))
    def test_validation(self):
        b=test_live11.OPTIONS
        self.assertEqual(live11.settings(b)['targetNet'],0)
        self.assertEqual(live11.settings(dict(b,targetNet=.5,maxLossNet=.2))['targetNet'],D('.5'))
        with self.assertRaises(live11.Stop):live11.settings(dict(b,maxLossNet=1))

class LiveMoney(unittest.TestCase):
    def setUp(self):
        self.fixture=test_live11.Trading()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        f=self.fixture
        old=f.api.call
        def call(path,method='GET',public=False,**kw):
            if path=='v1/commissionRate':
                f.api.calls.append((path,method,kw))
                return dict(symbol=kw['symbol'],makerCommissionRate='.0002',takerCommissionRate='.0005')
            return old(path,method,public,**kw)
        f.api.call=call
    def test_fee_guard_actual_fill(self):
        f=self.fixture
        f.t.action(dict(f.start,lev=2,exitMode='fixed',targetNet=.5,maxLossNet=.10))
        f.seed('LONG')
        f.t.tick(f.t.active)
        self.assertEqual(len(f.api.open),2)
        p=f.t.held[test_live11.S]
        qty=D(p['qty'])
        self.assertGreaterEqual(money154.net(D(100),D(p['tp']),qty,1,D('.0005')),D('.5'))
        self.assertGreaterEqual(money154.net(D(100),D(p['sl']),qty,1,D('.0005')),D('-.10'))
        self.assertTrue(any(x[0]=='v1/commissionRate' and x[1]=='GET' for x in f.api.calls))
    def test_missing_fee_no_entry(self):
        f=self.fixture
        old=f.api.call
        def call(path,*args,**kw):
            if path=='v1/commissionRate':raise live11.Stop('fee unavailable')
            return old(path,*args,**kw)
        f.api.call=call
        f.t.action(dict(f.start,targetNet=.5))
        f.seed('LONG')
        with self.assertRaises(live11.Stop):f.t.tick(f.t.active)
        self.assertFalse(any(m!='GET' for _,m,_ in f.api.calls))
    def test_partial_fill_reprice_short(self):
        p=dict(qty='0.05',side='SELL',fee=D('.0005'),targetNet=D('.5'),maxLossNet=D('.1'),
               baseSL=D('101'),baseTP=D('98'),tick=D('.01'),low=D('.01'),high=D(1000))
        live11.reprice_fill(p,{'avgPrice':'100'},D(1),D(2))
        self.assertGreaterEqual(money154.net(D(100),D(p['tp']),D('.05'),-1,D('.0005')),D('.5'))
        self.assertGreaterEqual(money154.net(D(100),D(p['sl']),D('.05'),-1,D('.0005')),D('-.1'))

class PaperMoney(unittest.TestCase):
    def setUp(self):
        f=self.fixture=test_v6.V6()
        f.setUp()
        self.addCleanup(f.doCleanups)
    def seed(self,short=False):
        f=self.fixture
        original=f.wallet.action
        with patch.object(f.wallet,'action',side_effect=lambda b:original(dict(b,targetNet=.5,maxLossNet=.4))):
            f.seed(short=short)
        self.assertEqual(len(f.wallet.state()['opened']),3)
    def test_target_persisted_long(self):
        f=self.fixture
        self.seed()
        from paper import Wallet
        w=Wallet(f.store,f.quotes,f.stop)
        self.assertEqual(w.state()['targetNet'],.5)
        f.bid=101
        f.now.return_value+=1000
        w.tick()
        self.assertEqual(w.state()['n'],3)
        self.assertTrue(all(x[8]=='Ціль USDT' and x[6]>=.5 for x in w.state()['closed']))
    def test_loss_short(self):
        f=self.fixture
        self.seed(short=True)
        f.bid=101
        f.now.return_value+=1000
        f.wallet.tick()
        self.assertEqual(f.wallet.state()['n'],3)
        self.assertTrue(all(x[8]=='Збиток USDT' and x[6]<=-.4 for x in f.wallet.state()['closed']))
