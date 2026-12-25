import unittest
from unittest.mock import patch
from tests import test_live11
import net156,live11
class OrderBudget1564(unittest.TestCase):
    def test_orders_headers_and_windows(self):
        b=net156.OrderBudget()
        b.configure([dict(rateLimitType='ORDERS',interval='SECOND',intervalNum=10,limit=20),dict(rateLimitType='ORDERS',interval='MINUTE',intervalNum=1,limit=1000)])
        with patch.object(net156.time,'monotonic',return_value=100):
            b.attempt();b.observe({'X-MBX-ORDER-COUNT-10S':'12','X-MBX-ORDER-COUNT-1M':'20'});b.attempt()
            d=b.state();self.assertEqual(d['10']['used'],13);self.assertEqual(d['10']['cap'],20)
            self.assertEqual(d['60']['used'],21);self.assertEqual(d['60']['cap'],300)
        with patch.object(net156.time,'monotonic',return_value=111):
            self.assertEqual(b.state()['10']['used'],0)
            self.assertEqual(b.state()['60']['used'],21)
    def test_invalid_rate_headers_ignored(self):
        b=net156.OrderBudget();b.observe({'X-MBX-ORDER-COUNT-10S':'not-a-number'})
        self.assertEqual(b.state()['10']['used'],0)
    def test_418_without_retry_header_has_long_pause(self):
        g=net156.Budget();g.observe({},418);self.assertGreaterEqual(g.state()['pause'],1799)
class Cooldown1564(unittest.TestCase):
    def setUp(self):
        self.f=test_live11.Trading()
        self.f.setUp();self.addCleanup(self.f.doCleanups)
    def test_default_and_validation(self):
        cfg=test_live11.OPTIONS
        self.assertEqual(live11.settings(cfg)['entryPause'],60)
        for n in (5,60,3600):self.assertEqual(live11.settings(dict(cfg,entryPause=n))['entryPause'],n)
        for n in (0,4,3601,True,60.5):
            with self.assertRaises(live11.Stop):live11.settings(dict(cfg,entryPause=n))
    def test_timer_and_adjustment_while_active(self):
        f=self.f;f.t.action(f.start);f.seed('LONG')
        with patch.object(live11.time,'monotonic',return_value=100):
            f.t.tick(f.t.active)
            self.assertTrue(f.t.held)
            self.assertEqual(f.t.entry_delay()['remaining'],60)
        with patch.object(live11.time,'monotonic',return_value=110):
            self.assertEqual(f.t.entry_delay()['remaining'],50)
            f.t.action(dict(action='entryPause',entryPause=30,env='Testnet',epoch=f.t.generation))
            self.assertEqual(f.t.entry_delay()['remaining'],20)
            b=dict(action='closePosition',symbol=test_live11.S,env='Testnet',ticket=f.t.state()['manualClose1563'][test_live11.S])
            f.t.action(b)
            self.assertFalse(f.api.pos)
            self.assertEqual(f.t.entry_delay()['remaining'],20)
            self.assertEqual(len([1 for p,m,k in f.api.calls if p=='v1/order' and m=='POST']),2)
        with patch.object(live11.time,'monotonic',return_value=131):
            self.assertFalse(f.t.entry_delay()['blocked'])
    def test_cooldown_blocks_fresh_candidate(self):
        f=self.f;f.t.action(f.start);f.seed('LONG')
        f.t.last_entry_attempt=100
        with patch.object(live11.time,'monotonic',return_value=120):
            f.t.tick(f.t.active)
            self.assertIn('Пауза між входами',f.t.status)
            self.assertFalse(any(m!='GET' for _,m,_ in f.api.calls))
    def test_pressure_adaptive_and_hard_block(self):
        f=self.f;f.t.action(f.start)
        f.api.order_budget=net156.OrderBudget()
        f.t.last_entry_attempt=100
        with patch.object(net156,'GATE',net156.Budget()),patch.object(live11.time,'monotonic',return_value=110):
            f.api.order_budget.observe({'X-MBX-ORDER-COUNT-10S':'35'})
            d=f.t.entry_delay();self.assertEqual(d['effective'],120);self.assertEqual(d['remaining'],110)
            f.api.order_budget.observe({'X-MBX-ORDER-COUNT-10S':'45'})
            self.assertIn('Резерв',f.t.entry_delay()['reason'])
    def test_stale_session_rejected(self):
        f=self.f;f.t.action(f.start)
        with self.assertRaises(live11.Stop):f.t.action(dict(action='entryPause',entryPause=5,env='Testnet',epoch=f.t.generation+1))
        self.assertEqual(f.t.cfg['entryPause'],60)
