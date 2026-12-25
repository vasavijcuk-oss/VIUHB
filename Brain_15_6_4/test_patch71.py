import tempfile,unittest,threading
from pathlib import Path
from unittest.mock import patch
from multi import Lab,aggregate
from app import Store
from paper import Wallet
from tests.test_multi import END,fixture
class PatchTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(Path(tmp.name)/'brain.sqlite')
        self.stop=threading.Event()
        self.lab=Lab(self.store,fixture,self.stop)
    def test_empty_minutes_and_missing_bars(self):
        rows=[(0,8,8,8,8,0),(60000,10,14,9,13,5),(120000,13,13,13,13,0)]
        self.assertEqual(aggregate(rows,3,180000),(0,10,14,9,13,5))
        self.assertIsNone(aggregate(rows[1:],3,180000))
        self.assertIsNone(aggregate(rows,3,240000))
        self.assertIsNone(aggregate([rows[0],rows[2],rows[2]],3,180000))
    def test_delayed_runs(self):
        lab=self.lab
        with patch('multi.now_ms',return_value=END-3000) as clock:
            for m in (1,3,5):lab.cycle(m,['BTCUSDT'],END-m*60000)
            clock.return_value=END+29000
            lab.cycle(1,['BTCUSDT'],END)
            with self.store.db() as c:
                self.assertEqual(c.execute('select count(*) from calls3 where target=?',(END,)).fetchone()[0],3)
            for m in (3,5):
                clock.return_value=END+95000
                lab.cycle(m,['BTCUSDT'],END)
                self.assertEqual(lab.state()['runs'][0]['issued'],1)
            with self.store.db() as c:
                self.assertEqual(c.execute('select count(*) from calls3 where target=?',(END,)).fetchone()[0],3)
    def test_loss_pause_and_exits(self):
        wallet=Wallet(self.store,fixture,self.stop)
        wallet.action(dict(action='start',amount=1000))
        with self.store.db() as c:
            c.execute('UPDATE wallets6 SET cash=900')
            for i in range(5):c.execute("INSERT INTO trades6(s,sold,net,cost) VALUES('BTCUSDT',?,99,100)",(END-i,))
            self.assertTrue(wallet.blocked(c,'BTCUSDT',END))
            self.assertFalse(wallet.blocked(c,'BTCUSDT',END+21600001))
        wallet.tick()
        self.assertEqual(wallet.state()['mode'],'pause')
        with self.assertRaises(ValueError):wallet.action(dict(action='run',id=1))
        wallet.action(dict(action='finish',id=1))
        self.assertEqual(wallet.state()['mode'],'done')
    def test_flat_not_a_buy(self):
        with self.store.db() as c:
            c.execute("INSERT INTO calls3 VALUES('BTCUSDT',1,1,1,.65,1,NULL,NULL)")
            c.execute('UPDATE calls3 SET hit=0,move=0')
        self.assertEqual(self.lab.state()['directions'],[(1,1,1,0,1,0)])
