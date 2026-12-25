import sys,tempfile,unittest,threading,time
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app,stage2
from app import Store,Engine,now_ms,HOUR,demo_candles,train,jsonstr,decode,request_url,make_handler
import http.server, urllib.error

class Stage2Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/'db.sqlite'
        self.s=Store(self.path)
        self.e=Engine(self.s)
        from multi import Lab
        self.e.lab=Lab(self.s,request_url,self.e.stop)
        self.n=now_ms(); self.target=self.n//HOUR*HOUR
    def tearDown(self): self.temp.cleanup()
    def rawquote(self,price=42000,ts=None):
        return dict(symbol='BTCUSDT',lastPrice=str(price),volume='500',quoteVolume='21000000',priceChangePercent='0.5',closeTime=self.n if ts is None else ts)
    def candle(self,t,o=42000,c=42010):
        return [t,str(o),str(max(o,c)+10),str(min(o,c)-10),str(c),'12',t+HOUR-1]
    def fixtures(self):
        rows=[{**r,'source':'binance','t':self.target-(240-i)*HOUR} for i,r in enumerate(demo_candles('BTCUSDT',240))]
        self.s.add_candles(rows)
        model=train(rows,[],epochs=2)
        self.s.experiment(model)
        return model
    def test_ticker_validation_staleness(self):
        q=stage2.ticker(self.rawquote(), 'BTCUSDT', self.n)
        self.assertEqual(q['price'],42000)
        self.assertTrue(stage2.quote_fresh(q,self.n))
        self.assertFalse(stage2.quote_fresh(q,self.n+90001))
        self.assertFalse(stage2.quote_fresh(stage2.ticker(self.rawquote(ts=self.n-100000),'BTCUSDT',self.n),self.n))
        with self.assertRaises(ValueError): stage2.ticker(self.rawquote('NaN'),'BTCUSDT',self.n)
        with self.assertRaises(ValueError): stage2.ticker(self.rawquote(),'ETHUSDT',self.n)
    def test_feedback_api(self):
        server=http.server.ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.s,self.e))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        url=f'http://127.0.0.1:{server.server_port}'
        try:
            self.assertIn('0.15.6',decode(request_url(url+'/api/state'))['version'])
            self.assertTrue(decode(request_url(url+'/api/feedback',{'id':'goal-v5','answer':'Перевірити моделі'}))['ok'])
            self.assertEqual(decode(request_url(url+'/api/state'))['memory']['answered_count'],1)
            with self.assertRaises(urllib.error.HTTPError):request_url(url+'/api/feedback',{'id':'goal-v5','answer':'rewrite'})
            with self.assertRaises(urllib.error.HTTPError):request_url(url+'/api/action',{'kind':'trade'})
        finally:server.shutdown();server.server_close();thread.join()

if __name__=='__main__':unittest.main()
