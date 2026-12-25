import unittest
from unittest.mock import patch
import live11,net156
from tests import test_live11
class Clock1561(unittest.TestCase):
    def setUp(self):
        self.api=live11.Binance('Testnet','K'*32,'S'*32)
        g=patch.object(net156,'GATE',net156.Budget())
        g.start();self.addCleanup(g.stop)
    def test_slow_first_response_then_valid(self):
        # initial now, first before/after, second before/after, return
        ticks=[0,0,3000,3500,3600,3600]
        with patch.object(live11.time,'monotonic_ns',side_effect=[i*1000000 for i in ticks]),patch.object(live11.time,'sleep'),patch.object(self.api,'call',side_effect=[{'serverTime':100000},{'serverTime':104000}]) as call:
            self.assertEqual(self.api.timestamp(),104050)
            self.assertEqual(call.call_count,2)
            self.assertEqual(self.api.clock_status['attempts'],2)
    def test_force_failure_discards_clock(self):
        self.api.clock_anchor=(100000,0)
        with patch.object(live11.time,'sleep'),patch.object(self.api,'call',side_effect=live11.Stop('offline')) as call:
            with self.assertRaises(live11.ClockUnavailable):self.api.timestamp(force=True)
            self.assertEqual(call.call_count,3)
            self.assertIsNone(self.api.clock_anchor)
            with self.assertRaises(live11.ClockUnavailable):self.api.timestamp()
            self.assertEqual(call.call_count,3)
    def test_rate_pause_no_request(self):
        net156.GATE.observe({},429)
        with patch.object(self.api,'call') as call:
            with self.assertRaises(live11.ClockUnavailable):self.api.timestamp()
            call.assert_not_called()
class Resume1561(unittest.TestCase):
    def setUp(self):
        self.f=test_live11.Trading()
        self.f.setUp();self.addCleanup(self.f.doCleanups)
    def test_snapshot_pause_then_resume(self):
        f=self.f
        f.t.action(f.start)
        f.seed('LONG')
        with patch.object(f.api,'timestamp',side_effect=live11.ClockUnavailable('clock')):
            f.t.tick(f.t.active)
            self.assertTrue(f.t.active)
            self.assertTrue(f.t.state()['clockPaused'])
            self.assertFalse(any(m!='GET' for _,m,_ in f.api.calls))
        f.t.tick(f.t.active)
        self.assertFalse(f.t.state()['clockPaused'])
        self.assertTrue(f.api.pos)
    def test_persistent_failure_with_position_stops(self):
        f=self.f
        f.t.action(f.start);f.seed('LONG');f.t.tick(f.t.active)
        self.assertTrue(f.t.held)
        with patch.object(f.api,'timestamp',side_effect=live11.ClockUnavailable('clock')):
            f.t.tick(f.t.active)
            f.clock.return_value+=31000
            with self.assertRaises(live11.Stop):f.t.tick(f.t.active)
    def test_manual_stop_during_pause(self):
        f=self.f
        f.t.action(f.start)
        with patch.object(f.api,'timestamp',side_effect=live11.ClockUnavailable('clock')):
            f.t.tick(f.t.active)
        f.t.off()
        self.assertFalse(f.t.state()['clockPaused'])
        with self.assertRaises(live11.Stop):f.t.tick(None)
        self.assertFalse(any(m!='GET' for _,m,_ in f.api.calls))
