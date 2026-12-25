import unittest
from unittest.mock import patch
from decimal import Decimal as D
import live11
from tests import test_live11
class SlotsManual1563(unittest.TestCase):
    def setUp(self):
        self.f=test_live11.Trading()
        self.f.setUp();self.addCleanup(self.f.doCleanups)
    def slot(self,n):
        t=self.f.t
        return t.action(dict(action='slots',slots=n,env='Testnet',epoch=t.generation))
    def open(self):
        f=self.f
        f.t.action(f.start);f.seed('LONG');f.t.tick(f.t.active)
        self.assertTrue(f.api.pos);self.assertEqual(len(f.api.open),2)
        return f
    def close_args(self):
        t=self.f.t;s=test_live11.S
        return dict(action='closePosition',symbol=s,env='Testnet',ticket=t.state()['manualClose1563'][s])
    def test_limit_zero_and_twenty(self):
        for n in range(21):
            self.assertEqual(live11.settings(dict(test_live11.OPTIONS,slots=n,budget=100,margin=1))['slots'],n)
        for n in (-1,21,True,1.5):
            with self.assertRaises(live11.Stop):live11.settings(dict(test_live11.OPTIONS,slots=n,budget=100,margin=1))
        with self.assertRaises(live11.Stop):live11.settings(dict(test_live11.OPTIONS,slots=20))
    def test_zero_disables_new_entries(self):
        f=self.f;f.t.action(dict(f.start,slots=0));f.seed('LONG');f.t.tick(f.t.active)
        self.assertFalse(any(m!='GET' for _,m,_ in f.api.calls))
        self.assertTrue(f.t.active)
        self.assertIn('Ліміт 0',f.t.status)
        self.slot(1)
        f.t.tick(f.t.active)
        self.assertFalse(f.api.pos) # require genuinely new predictions after resume
    def test_live_limit_does_not_close_existing(self):
        f=self.open()
        changes=len([1 for _,m,_ in f.api.calls if m!='GET'])
        self.slot(0);f.t.tick(f.t.active)
        self.assertTrue(f.api.pos);self.assertEqual(len(f.api.open),2)
        self.assertEqual(len([1 for _,m,_ in f.api.calls if m!='GET']),changes)
        with self.assertRaises(live11.Stop):self.slot(20)
        self.assertEqual(f.t.cfg['slots'],0)
    def test_manual_close_safe_and_no_repeat(self):
        f=self.open();b=self.close_args()
        f.t.action(b)
        self.assertTrue(f.t.active);self.assertFalse(f.api.pos);self.assertFalse(f.api.open)
        self.assertIn('Ручне закриття',f.t.status)
        orders=[kw for p,m,kw in f.api.calls if p=='v1/order' and m=='POST']
        self.assertEqual(len(orders),2);self.assertEqual(orders[-1]['reduceOnly'],'true')
        with self.assertRaises(live11.Stop):f.t.action(b)
        f.t.tick(f.t.active)
        self.assertEqual(len([1 for p,m,_ in f.api.calls if p=='v1/order' and m=='POST']),2)
    def test_manual_close_after_off(self):
        f=self.open();b=self.close_args();f.t.off()
        f.t.action(b)
        self.assertFalse(f.t.active);self.assertFalse(f.api.pos)
    def test_wrong_ticket_or_env_no_close(self):
        f=self.open();b=self.close_args()
        for change in (dict(ticket='old'),dict(env='Mainnet'),dict(symbol='ETHUSDT')):
            with self.assertRaises(live11.Stop):f.t.action(dict(b,**change))
        self.assertTrue(f.api.pos)
        self.assertEqual(len([1 for p,m,_ in f.api.calls if p=='v1/order' and m=='POST']),1)
    def test_changed_qty_no_manual_exit(self):
        f=self.open();b=self.close_args()
        f.api.pos[0]['positionAmt']='999'
        with self.assertRaises(live11.Stop):f.t.action(b)
        self.assertFalse(f.t.active);self.assertTrue(f.t.urgent)
        self.assertEqual(len([1 for p,m,_ in f.api.calls if p=='v1/order' and m=='POST']),1)
    def test_batch_guard_checks_many(self):
        f=self.open();t=f.t
        existing=t.held[test_live11.S]
        # Simulated independent confirmed positions, not submitted.
        for i in range(1,20):
            symbol='TEST'+str(i)+'USDT'
            p=dict(existing,guards=[(symbol+'sl','STOP_MARKET','sl'),(symbol+'tp','TAKE_PROFIT_MARKET','tp')])
            t.held[symbol]=p
            f.api.pos.append(dict(f.api.pos[0],symbol=symbol))
            for k,typ,field in p['guards']:
                f.api.open[k]=dict(symbol=symbol,clientAlgoId=k,algoStatus='NEW',side=p['exit'],orderType=typ,closePosition='true',workingType='MARK_PRICE',triggerPrice=p[field])
        before=len(f.api.calls)
        t.tick(t.active)
        new=f.api.calls[before:]
        self.assertEqual(len([1 for path,method,_ in new if path=='v1/openAlgoOrders' and method=='GET']),1)
        self.assertFalse(any(m!='GET' for _,m,_ in new))
        self.assertEqual(len(t.held),20)
