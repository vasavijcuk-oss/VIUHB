import tempfile,unittest,threading
from pathlib import Path
import numpy as np
from app import Store,Engine
from multi import Lab
from tests.test_multi import END,fixture
import futures,feedback

class Futures(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(Path(tmp.name)/'futures_v10.sqlite')
        self.lab=Lab(self.store,fixture,threading.Event())

    def test_flat_and_short_are_distinct(self):
        with self.store.db() as c:
            for s,change in [('AAUSDT',0),('BBUSDT',-.01)]:
                futures.seed(c,s,1,np.zeros((100,17)),np.full(100,change))
                feedback.record(c,s,1,END,END+1,.2,100,np.zeros(17),None)
            self.assertEqual(list(c.execute('SELECT side FROM decisions10 ORDER BY s')),[('WAIT',),('SHORT',)])
            c.execute('UPDATE calls3 SET hit=1,move=0')
        for _ in range(2):
            with self.store.db() as c:feedback.learn(c,1,END+60000)
        self.assertIn((1,'SHORT',1,0),self.lab.state()['scores'])
        self.assertIn((1,'WAIT',1,0),self.lab.state()['scores'])

    def test_migration_once(self):
        old=Store(self.store.path.with_name('brain.sqlite'))
        old.set(dict(internet=False))
        Engine(old)
        with old.db() as c:
            c.execute("INSERT INTO notes9 VALUES(1,'old',1)")
            c.execute("INSERT INTO wallets6 VALUES(1,1,100,100,'run',1)")
        e=Engine(self.store)
        futures.migrate(self.store)
        self.assertFalse(self.store.config()['internet'])
        self.assertEqual(e.wallet.state()['mode'],'empty')
        with self.store.db() as c:
            self.assertEqual(c.execute('SELECT txt FROM notes9').fetchone()[0],'old')
            c.execute("UPDATE notes9 SET txt='new'")
        futures.migrate(self.store)
        with self.store.db() as c:
            self.assertEqual(c.execute('SELECT txt FROM notes9').fetchone()[0],'new')
