"""Read-only ranking and confidence filter tests, no network required."""
import tempfile,unittest,threading
from pathlib import Path
from unittest.mock import patch
from app import Store
from multi import Lab
from tests.test_multi import END,fixture
import dashboard,league

class Top(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(Path(tmp.name)/'futures_v10.sqlite')
        self.lab=Lab(self.store,fixture,threading.Event())

    def seed(self,s,m,p,down,side,n=100,h=62,t=END,move=None):
        with self.store.db() as c:
            c.execute("INSERT OR IGNORE INTO pairs7 VALUES(?,?,?,?)",(s,m,n,h))
            c.execute("INSERT INTO calls3 VALUES(?,?,?,?,?,?,?,?)",(s,m,t,t+1000,p,100,None if move is None else 0,move))
            c.execute("INSERT INTO decisions10 VALUES(?,?,?,?,?,NULL)",(s,m,t,down,side))
            for i in range(1,16):
                c.execute("INSERT OR IGNORE INTO bars3 VALUES(?,?,?,?,?,?,?,?)",(s,m,t-i*60000*m,100,101,99,100,1))

    def read(self):
        with patch('dashboard.time.time',return_value=END/1000+15):
            return dashboard.top_signals(self.store)

    def test_exact_threshold_and_direction(self):
        self.seed('AAUSDT',1,.60,.2,'LONG')
        self.seed('BBUSDT',3,.11,.80,'SHORT')
        self.seed('CCUSDT',5,.59999,.25,'LONG')
        self.seed('DDUSDT',1,.12,.59999,'SHORT')
        self.seed('EEUSDT',1,.22,.71,'WAIT')
        self.seed('FFUSDT',1,.71,.22,'LONG',1,0)
        r=self.read()['rows']
        self.assertEqual([(i['side'],i['confidence'],i['tp'],i['sl']) for i in r],
                         [('SHORT',.8,96,102),('LONG',.71,104,98),('LONG',.6,104,98)])

    def test_top_includes_pairs_outside_leaderboard(self):
        self.assertFalse(self.read()['rows'])
        for i in range(10):
            self.seed(f'C{i}USDT',5,.75,.2,'LONG',150,120)
        self.seed('C0USDT',1,.92,.05,'LONG',150,119)
        d=self.read()
        self.assertEqual(len(league.report(self.store)['pairs']),10)
        self.assertEqual(len(d['rows']),11)
        self.assertEqual(d['rows'][0]['m'],1)

    def test_custom_percentage_history_alerts_and_no_stats(self):
        self.seed('AAUSDT',1,.58,.2,'LONG')
        self.seed('BBUSDT',3,.11,.63,'SHORT')
        self.seed('CCUSDT',5,.69,.2,'LONG',t=END-300000,move=.01)
        with self.store.db() as c:c.execute('DELETE FROM pairs7')
        with patch('dashboard.time.time',return_value=END/1000+15):
            for minimum,n,active in [(52,3,2),(58,3,2),(59,2,1),(63,2,1),(64,1,0),(70,0,0),(100,0,0)]:
                d=dashboard.top_signals(self.store,minimum=minimum)
                notices=dashboard.top_signals(self.store,minimum=minimum,active_only=True)
                self.assertEqual(len(d['rows']),n)
                self.assertEqual(len(notices['rows']),active)
                self.assertEqual([x['symbol'] for x in d['rows'] if x['expires']>d['now']],
                                 [x['symbol'] for x in notices['rows']])

    def test_expiry_and_no_movement(self):
        for i,move in enumerate((-.02,.02,0,None)):
            self.seed(f'A{i}USDT',1,.12,.71,'SHORT',t=END-60000,move=move)
        self.seed('OLDUSDT',3,.7,.2,'LONG',t=END-86580000)
        self.assertEqual([x['hit'] for x in self.read()['rows']],[True,False,False,None])

    def test_top_independent_of_general_feed_limit(self):
        self.seed('AAUSDT',5,.75,.1,'LONG')
        with self.store.db() as c:
            c.executemany("INSERT INTO calls3 VALUES(?,1,?,?,.51,100,NULL,NULL)",
                          [(f'B{i}USDT',END,END+2000) for i in range(3010)])
        self.assertEqual(self.read()['rows'][0]['symbol'],'AAUSDT')
