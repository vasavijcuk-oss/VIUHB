import tempfile,unittest,threading,json,math,random
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse,parse_qs
from app import Store
from multi import Lab,WINDOW

END=1800000000000
def fixture(url,**kwargs):
    if 'exchangeInfo' in url:
        return json.dumps(dict(symbols=[dict(symbol='C'+str(i)+'USDT',contractType='PERPETUAL',status='TRADING',quoteAsset='USDT',baseAsset='C'+str(i)) for i in range(110)]))
    if 'ticker' in url:
        return json.dumps([dict(symbol='C'+str(i)+'USDT',quoteVolume=i+1) for i in range(110)])
    q={k:v[0] for k,v in parse_qs(urlparse(url).query).items()}
    d={'1m':1,'3m':3,'5m':5}[q['interval']]*60000
    a,b=int(q['startTime']),int(q['endTime'])
    assert b-a<1000*d
    out=[]
    for t in range(a,b+1,d):
        p=100+math.sin(t/d)+math.sin(t/d*.03)
        out.append([t,100,104,96,p,200,t+d-1])
    return json.dumps(out)

class TestMulti(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(Path(tmp.name)/'brain.sqlite')
        self.lab=Lab(self.store,fixture,threading.Event())
    def test_select_pause(self):
        for n in (10,50,100):
            self.assertEqual(len(self.lab.universe(n)),n)
        self.store.set({'automatic':False})
        with self.assertRaises(InterruptedError):self.lab.universe(50)
    def test_restart(self):
        for m in WINDOW:
            with patch('multi.now_ms',return_value=END+10000):
                self.lab.cycle(m,['BTCUSDT'],END)
            new=Lab(self.store,fixture,threading.Event())
            new.cycle(m,['BTCUSDT'],END)
            with self.store.db() as c:
                c.execute('DELETE FROM bars3 WHERE m=? AND t=?',(m,END-100*m*60000))
            end=END+3*m*60000
            with patch('multi.now_ms',return_value=end+10000):
                new.cycle(m,['BTCUSDT'],end)
            s=new.state()
            r=s['runs'][0]
            self.assertEqual(r['bars'],WINDOW[m])
            self.assertLessEqual(r['loss'],r['previous'])
            self.assertEqual(len([v for v in s['runs'] if v['m']==m]),2)
            self.assertEqual(next(v for v in s['stats'] if v[0]==m)[1::2],(1,1))
    def test_stale(self):
        with patch('multi.now_ms',return_value=END+300000):
            self.lab.cycle(5,['BTCUSDT'],END)
        self.assertFalse(self.lab.state()['calls'])
    def test_api(self):
        from app import Engine,make_handler,request_url
        from http.server import ThreadingHTTPServer
        engine=Engine(self.store)
        engine.lab=self.lab
        with ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.store,engine)) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            url='http://127.0.0.1:'+str(server.server_port)
            try:
                self.assertIn(b'id="multi"', request_url(url+'/'))
                self.assertEqual(json.loads(request_url(url+'/api/multi'))['n'],100)
                request_url(url+'/api/settings',{'pairs3':50})
                self.assertEqual(json.loads(request_url(url+'/api/multi'))['n'],50)
            finally: server.shutdown()
    def test_v5(self):
        self.assertEqual(list(WINDOW),[1,3,5])
        with self.store.db() as c:
            c.execute("INSERT INTO calls3 VALUES('BTCUSDT',60,?,?,0.6,100,1,0.1)",(END,END))
        with patch('multi.now_ms',return_value=END+8000):
            for m in WINDOW:
                self.lab.cycle(m,['BTCUSDT','ETHUSDT'],END)
            new=Lab(self.store,fixture,threading.Event())
            d=new.state()
            self.assertEqual((d['hour'],d['day'],len(d['calls'])),(6,6,6))
            self.assertEqual({row[0] for row in d['stats']},{1,3,5})
        with self.store.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM calls3').fetchone()[0],7)

    def test_minute_delayed_and_slow_fit(self):
        import multi
        symbols=['BTCUSDT','ETHUSDT']
        with patch('multi.now_ms',return_value=END+22000) as clock:
            self.lab.cycle(1,symbols,END)
            self.assertEqual(len(self.lab.state()['calls']),2)
            clock.return_value=END+81000
            original=multi.fit
            def slow(*args):
                calls=self.lab.state()['calls']
                self.assertEqual(len(calls),4)
                self.assertEqual(sum(r[5] is not None for r in calls),2)
                clock.return_value=END+123000
                return original(*args)
            with patch('multi.fit',side_effect=slow):
                self.lab.cycle(1,symbols,END+60000)
            self.lab.cycle(1,symbols,END+60000)
            d=self.lab.state()
            self.assertEqual(len(d['calls']),4)
            self.assertEqual(d['calls'][0][3],END+81000)
            self.assertEqual(len(d['runs']),2)

    def test_minute_skip_late_then_recover(self):
        with patch('multi.now_ms',return_value=END+45000) as clock:
            self.lab.cycle(1,['BTCUSDT'],END)
            self.assertFalse(self.lab.state()['calls'])
            self.assertEqual(self.lab.state()['runs'][0]['late'],1)
            clock.return_value=END+75000
            self.lab.cycle(1,['BTCUSDT'],END+60000)
            self.assertEqual(len(self.lab.state()['calls']),1)
