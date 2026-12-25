import json,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from tests.test_multi import END,fixture
from app import Store
from multi import Lab
from paper import Wallet
import league,feedback

class LeagueTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(Path(tmp.name)/'brain.sqlite')
        self.stop=threading.Event()
        self.lab=Lab(self.store,fixture,self.stop)

    def test_book_precedes_target(self):
        ctx=self.lab.context
        ctx.snap=[(END-91000,{'bad':1}),(END-1000,{'ok':1}),(END+1000,{'bad':1})]
        book,reserved=ctx.before(self.store,END)
        self.assertEqual(book,{'ok':1})
        self.assertEqual(reserved,(0.,0.,0.))
    def test_warmup_and_reversion(self):
        st=dict(chosen=1,n=3000,rounds=59,score=[.21,.23,.22,.24,.25])
        self.assertEqual(league.choose(st),1)
        st['rounds']=60
        st['chosen']=league.choose(st)
        self.assertEqual(st['chosen'],0)
        st['score'][1]=.20
        self.assertEqual(league.choose(st),1)
    def test_no_mixed_counts_and_restart(self):
        for i in range(65):
            t=END+i*60000
            with self.store.db() as c:
                for j in range(5):
                    feedback.record(c,str(j),1,t,t+3000,.18,100,np.ones(17),None,({},(0.,0.,0.)))
                c.execute('UPDATE calls3 SET move=.02,hit=(p>.5) WHERE target=?',(t,))
            with self.store.db() as c:feedback.learn(c,1,t+59000)
            self.assertEqual(league.report(self.store)['states'][0]['n'],i*5)
            with self.store.db() as c:feedback.learn(c,1,t+60000)
        d=league.report(self.store)
        self.assertEqual(len(d['results']),6)
        self.assertTrue(all(r[2]==325 for r in d['results']))
        self.assertTrue(d['switches'])
        self.assertGreater(d['states'][0]['hard'],0)
        with self.store.db() as c:feedback.learn(c,1,t+120000)
        lab=Lab(self.store,fixture,self.stop)
        self.assertEqual(league.report(self.store),d)
        self.assertEqual(lab.state()['stats'][0][1],325)
        self.assertEqual(lab.state()['stats'][0][2],d['results'][-1][3])
        self.assertEqual(lab.state()['stats'][0][3],0)
    def test_paper_loss_gate(self):
        wallet=Wallet(self.store,fixture,self.stop)
        with self.store.db() as c:
            c.executemany('INSERT INTO trades6(m,sold,cost,net) VALUES(1,?,100,99)',[(i,) for i in range(20)])
            self.assertEqual(wallet.limits(c)[1][0],.56)
            self.assertEqual(wallet.limits(c)[3][0],.52)
            c.execute('UPDATE trades6 SET net=102')
            self.assertEqual(wallet.limits(c)[1][0],.52)
    def test_bounded_memory(self):
        with self.store.db() as c:
            st=league.load(c,1);st['seen']=4096
            c.execute('INSERT INTO model7 VALUES(1,?)',(json.dumps(st),))
            c.executemany('INSERT INTO replay7 VALUES(1,?,?,0,0)',((i,np.ones(24,dtype='<f4').tobytes()) for i in range(4096)))
            feedback.record(c,'BTCUSDT',1,END,END+1000,.4,100,np.ones(17),None,({},(0.,0.,0.)))
            c.execute('UPDATE calls3 SET move=.01,hit=0')
        with self.store.db() as c:
            feedback.learn(c,1,END+60000)
            self.assertEqual(c.execute('SELECT count(*) FROM replay7').fetchone()[0],4096)
