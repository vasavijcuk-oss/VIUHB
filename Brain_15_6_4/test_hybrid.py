import json,tempfile,threading,unittest
from pathlib import Path
from http.server import ThreadingHTTPServer
import numpy as np
from app import Store,Engine,make_handler,request_url
import hybrid,feedback
from multi import Lab
from tests.test_multi import END,fixture

class HybridTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(Path(tmp.name)/'brain.sqlite')
        self.stop=threading.Event()
        self.lab=Lab(self.store,fixture,self.stop)
    def issue(self,s,m,t):
        with self.store.db() as c:
            feedback.record(c,s,m,t,t+5000,.4,100,np.ones(17),None,({},(0.,0.,0.)))
    def settle(self,s,m,t,y):
        with self.store.db() as c:
            c.execute('UPDATE calls3 SET hit=((p>.5)=?),move=? WHERE s=? AND m=? AND target=?',
                      (int(y),.01 if y else -.01,s,m,t))
    def learn(self,m,now):
        with self.store.db() as c:feedback.learn(c,m,now)
    def weights(self,s,m):
        with self.store.db() as c:return c.execute('SELECT weights FROM local8 WHERE s=? AND m=?',(s,m)).fetchone()[0]
    def test_isolation_pending_and_restart(self):
        for s,m in [('BTCUSDT',1),('ETHUSDT',1),('BTCUSDT',3)]:self.issue(s,m,END)
        old=self.weights('BTCUSDT',1)
        self.settle('BTCUSDT',1,END,1)
        self.learn(1,END+59999)
        self.assertEqual(self.weights('BTCUSDT',1),old)
        self.learn(1,END+60000)
        self.assertNotEqual(self.weights('BTCUSDT',1),old)
        self.assertEqual(self.weights('BTCUSDT',3),old)
        self.assertEqual(self.weights('ETHUSDT',1),old)
        before=hybrid.report(self.store)
        self.store.set({'pairs3':50})
        Lab(self.store,fixture,self.stop)
        self.learn(1,END+70000)
        self.assertEqual(hybrid.report(self.store),before)
        self.assertEqual(self.store.config()['pairs3'],50)
    def test_real_gradient_adaptation_and_hybrid(self):
        for i in range(120):
            t=END+i*60000
            self.issue('BTCUSDT',1,t)
            self.issue('ETHUSDT',1,t)
            self.settle('BTCUSDT',1,t,1)
            self.settle('ETHUSDT',1,t,0)
            self.learn(1,t+60000)
        a,b=hybrid.report(self.store)['models']
        self.assertGreater(a['share'],.5)
        self.assertGreater(a['hits'][1],a['hits'][0])
        self.assertEqual(a['n'],120)
        aa=hybrid.report(self.store,'BTCUSDT',1)['items']
        bb=hybrid.report(self.store,'ETHUSDT',1)['items']
        self.assertGreater(aa[0][2],.80)
        self.assertLess(bb[0][2],.20)
        self.assertEqual(len(aa),100)
        t,g,l,h,w,y=aa[0]
        self.assertAlmostEqual(g*(1-w)+l*w,h)
        self.assertGreater(h,g)
        with self.store.db() as c:
            self.assertEqual(h,c.execute("SELECT p FROM calls3 WHERE s='BTCUSDT' AND target=?",(t,)).fetchone()[0])
    def test_warmup_and_negative_evidence(self):
        self.assertEqual(hybrid.share(19,4),0)
        self.assertLess(hybrid.share(20,4),.2)
        self.assertLess(hybrid.share(500,-2),.2)
        self.assertGreater(hybrid.share(500,2),.8)
        self.assertLessEqual(hybrid.share(500,4),.9)
    def test_seed_does_not_count_as_forward_test(self):
        with self.store.db() as c:
            hybrid.seed(c,'ETHUSDT',5,np.ones((100,17)),np.zeros(100))
        model=hybrid.report(self.store)['models'][0]
        self.assertEqual((model['seeded'],model['n'],model['share']),(100,0,0))
        w=self.weights('ETHUSDT',5)
        with self.store.db() as c:
            hybrid.seed(c,'ETHUSDT',5,np.ones((100,17)),np.ones(100))
        self.assertEqual(self.weights('ETHUSDT',5),w)
    def test_local_api(self):
        self.issue('BTCUSDT',1,END)
        engine=Engine(self.store)
        engine.lab=self.lab
        with ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.store,engine)) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            url='http://127.0.0.1:'+str(server.server_port)
            try:
                self.assertIn(b'id="individual"',request_url(url+'/'))
                data=json.loads(request_url(url+'/api/hybrid'))
                self.assertEqual(data['models'][0]['s'],'BTCUSDT')
                x=json.loads(request_url(url+'/api/hybrid?symbol=BTCUSDT&m=1'))
                self.assertIsNone(x['items'][0][-1])
            finally:server.shutdown()
