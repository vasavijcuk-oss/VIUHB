"""Offline regression fixtures. All exchange calls go to test doubles."""
import copy,json,unittest
from decimal import Decimal as D
from tests import test_live11 as base, test_v6 as v6
from tests.test_multi import END
import live11,profit15 as ai,settle15 as reconcile
from paper import Wallet

def negative(c,mode='Testnet',n=30,s=base.S):
    for i in range(n):
        t=END-(n-i)*60000
        f=ai.features(s,1,'LONG',1,.7,t,t+5000,100,100.01,98)
        f=ai.predict(c,mode,f)
        assert ai.record(c,mode,str(i),f,t+5000,t+55000,100,99,100,-1,.1,0,-1.1,'Час')
        assert not ai.record(c,mode,str(i),f,t+5000,t+55000,100,99,100,-1,.1,0,-1.1,'Час')

class PaperProfit(unittest.TestCase):
    setUp=v6.V6.setUp
    quotes=v6.V6.quotes
    seed=v6.V6.seed
    def test_fee_eats_gain_and_reopen(self):
        self.seed(lev=5)
        self.assertEqual(ai.report(self.store,'Paper')['n'],0)
        self.bid=100.15
        self.now.return_value=END+61000
        self.wallet.tick()
        d=ai.report(self.store,'Paper')
        self.assertEqual((d['n'],d['win'],d['eaten'],d['checked']),(3,0,3,0))
        self.assertEqual(len(d['pairs']),3)
        self.assertEqual(d['leverage'][0][0],5)
        self.assertLess(d['net'],0)
        self.assertAlmostEqual(d['net'],self.wallet.state()['realized'])
        self.assertAlmostEqual(d['fees'],self.wallet.state()['fees'])
        self.assertEqual(d['duration'][0][1],3)
        with self.store.db() as c:
            n,w,_=ai.model(c,'Paper')
            self.assertTrue(any(w))
            self.assertEqual(n,3)
            self.assertFalse(c.execute('SELECT * FROM forecast15').fetchall())
        Wallet(self.store,self.quotes,self.stop)
        self.assertEqual(ai.report(self.store,'Paper'),d)
        with self.store.db() as c:
            c.execute('DELETE FROM lessons15')
            c.execute('DELETE FROM models15')
        Wallet(self.store,self.quotes,self.stop)
        self.assertEqual(ai.report(self.store,'Paper'),d)
    def test_funding_short(self):
        self.rate=.001
        self.seed(3,short=True)
        self.bid=99
        self.now.return_value=END+61000
        self.wallet.tick()
        d=ai.report(self.store,'Paper')
        self.assertGreater(d['funding'],0)
        self.assertEqual(d['win'],3)
        self.assertAlmostEqual(d['net'],sum(a[6] for a in d['recent'])+d['funding']-d['fees'])
    def test_thresholds_modes_and_veto(self):
        with self.store.db() as c:
            negative(c,n=31)
            f=ai.features(base.S,1,'LONG',1,.7,END,END+5000,100,100.01,98)
            for mode in ('Mainnet','Paper'):
                self.assertIsNone(ai.predict(c,mode,f)['estimate'])
            for patch in [dict(s='ETHUSDT'),dict(m=5),dict(side='SHORT')]:
                self.assertFalse(ai.predict(c,'Testnet',dict(f,**patch))['eligible'])
            pred=ai.predict(c,'Testnet',f)
            self.assertEqual(pred['seen'],31)
            self.assertTrue(pred['eligible'])
            self.assertLess(pred['estimate'],0)
            self.assertFalse(ai.veto(c,'Testnet',pred,False,END))
            for i in range(3):self.assertTrue(ai.veto(c,'Testnet',pred,True,END+i))
            self.assertFalse(ai.veto(c,'Testnet',dict(pred,target=END+60000,estimate=.001),True,END))
        d=ai.report(self.store,'Testnet')
        self.assertEqual((d['n'],d['skips'],d['checked'],d['avoided']),(31,1,1,1))
        self.assertAlmostEqual(d['saved'],1.1)
    def test_wallet_filter_option(self):
        with self.assertRaises(ValueError):self.wallet.action(dict(action='start',amount=1000,profitFilter='yes'))
        self.wallet.action(dict(action='start',amount=1000,profitFilter=True))
        self.assertTrue(self.wallet.state()['profitFilter'])

class TradeLearn(unittest.TestCase):
    setUp=base.Trading.setUp
    seed=base.Trading.seed
    def orders(self,short=False):
        self.t.action(self.start)
        self.seed('SHORT' if short else 'LONG')
        call=self.api.call
        def submit(path,method='GET',**kw):
            r=call(path,method,**kw)
            if path=='v1/order' and method=='POST':
                r.update(orderId=123 if kw['type']=='LIMIT' else 124,updateTime=self.clock.return_value)
            return r
        self.api.call=submit
        self.t.tick(self.t.active)
        self.clock.return_value=END+61000
        self.t.tick(self.t.active)
        self.t.tick(self.t.active)
        with self.store.db() as c:
            raw=c.execute('SELECT payload FROM pending15').fetchone()[0]
            self.assertNotIn('never-log-it',raw)
            p=json.loads(raw)
        self.assertEqual(p['exitId'],'124')
        self.clock.return_value=END+101000
        qty=D(p['qty'])
        self.fills=[]
        for i,k,q,price in [(1,123,qty/2,99),(2,123,qty/2,101),(3,124,qty,101)]:
            self.fills.append(dict(id=i,time=END+(5000 if k==123 else 61000),symbol=base.S,
              side='BUY' if (k==123)!=short else 'SELL',positionSide='BOTH',price=str(price),
              commission='0.003',realizedPnl='0' if k==123 else str(-qty if short else qty),
              qty=str(q),orderId=k,commissionAsset='USDT'))
        self.gets=[]
        def get(path,method='GET',**kw):
            self.assertEqual(method,'GET')
            self.gets.append(path)
            if path=='v1/order':
                client=kw['origClientOrderId']
                return dict(clientOrderId=client,symbol=base.S,orderId=123 if client==p['client'] else 124,
                            executedQty=str(qty),time=END+5000,status='FILLED')
            if path=='v1/userTrades':return self.fills
            if path=='v1/algoOrder':
                cid=kw['clientAlgoId']
                return dict(symbol=base.S,clientAlgoId=cid,actualOrderId=124 if cid.endswith('sl') else '')
            if path=='v1/income':
                self.assertEqual(kw['incomeType'],'FUNDING_FEE')
                return [dict(symbol=base.S,incomeType='FUNDING_FEE',time=END+30000,income='-.001',tranId=12,asset='USDT')]
            raise AssertionError(path)
        self.api.call=get
        return p
    def test_reconciled_once(self):
        p=self.orders()
        reconcile.review(self.t)
        self.assertEqual(len(self.gets),4)
        reconcile.review(self.t)
        self.assertEqual(len(self.gets),4)
        d=ai.report(self.store,'Testnet')
        self.assertEqual((d['n'],d['pending']),(1,[]))
        self.assertAlmostEqual(d['net'],float(p['qty'])-.010)
        self.assertEqual(d['recent'][0][14],100)
        self.assertEqual(ai.report(self.store,'Mainnet')['n'],0)
        self.assertEqual(ai.report(self.store,'Paper')['n'],0)
    def test_guard_exit_short(self):
        p=self.orders(short=True)
        del p['exitClient'],p['exitId']
        ex=reconcile.reconcile(self.api.call,p,self.clock.return_value)
        self.assertAlmostEqual(ex[-2],-float(p['qty'])-.010)
        self.assertEqual(ex[-1],'SL')
    def test_incomplete_or_unrelated(self):
        p=self.orders()
        bad=copy.deepcopy(self.fills)
        for fills in [bad[:2],bad+[dict(bad[0],id=5,orderId=786,time=END+19000)],bad+[bad[0]],
                      [dict(bad[0],commissionAsset='BNB')]+bad[1:],
                      [dict(bad[0],qty='0.00000001')]+bad[1:],bad[:2]+[dict(bad[2],realizedPnl='15')]]:
            self.fills=fills
            with self.assertRaises(reconcile.Incomplete):reconcile.reconcile(self.api.call,p,self.clock.return_value)
        reconcile.review(self.t)
        d=ai.report(self.store,'Testnet')
        self.assertEqual(d['n'],0)
        self.assertEqual(d['pending'][0][1],1)
        self.assertTrue(self.t.active)
        self.fills=bad
        self.clock.return_value+=31000
        reconcile.review(self.t)
        self.assertEqual(ai.report(self.store,'Testnet')['n'],1)
    def test_filter_prevents_orders(self):
        with self.store.db() as c:negative(c)
        with self.assertRaises(live11.Stop):live11.settings(dict(base.OPTIONS,profitFilter='false'))
        self.t.action(dict(self.start,profitFilter=True))
        self.seed('LONG')
        self.t.tick(self.t.active)
        self.assertFalse(self.api.pos or self.api.open)
        self.assertTrue(all(m=='GET' for path,m,k in self.api.calls))
        self.assertEqual(ai.report(self.store,'Testnet')['skips'],1)
    def test_disabled_allows_entry(self):
        with self.store.db() as c:negative(c)
        self.t.action(self.start)
        self.seed('LONG')
        self.t.tick(self.t.active)
        self.assertTrue(self.api.pos)
        self.assertEqual(ai.report(self.store,'Testnet')['skips'],0)
