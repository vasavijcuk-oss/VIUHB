"""Contract checks with a local fake exchange. Never use real credentials."""
import io,json,threading,unittest,urllib.error
from unittest.mock import patch
from http.server import ThreadingHTTPServer
import live11,dashboard
from app import make_handler,request_url
from multi import Lab
from tests import test_live11 as base
from tests.test_multi import END,fixture

S=base.S
class V14(unittest.TestCase):
    setUp=base.Trading.setUp
    seed=base.Trading.seed

    def add(self,m=5,confidence=.73,created=1000,side='LONG',h=72):
        with self.store.db() as c:
            c.execute('INSERT INTO pairs7 VALUES(?,?,100,?)',(S,m,h))
            c.execute('INSERT INTO calls3 VALUES(?,?,?,?,?,?,NULL,NULL)',(S,m,END,END+created,confidence,100))
            c.execute('INSERT INTO decisions10 VALUES(?,?,?,?,?,NULL)',(S,m,END,.2,side))
            for i in range(1,16):
                c.execute('INSERT INTO bars3 VALUES(?,?,?,?,?,?,?,?)',(S,m,END-m*60000*i,100,101,99,100,1))
        self.clock.return_value=END+55000

    def test_top_delayed_and_exit(self):
        self.api.env='Mainnet' # Fake router, no network.
        self.t.action(dict(self.start,source='top',confirm='Mainnet',minutes=5,margin=2,lev=5,threshold=70,symbol=S,direction='LONG'))
        self.add()
        with patch('dashboard.time.time',return_value=(END+55000)/1000):
            a=dashboard.top_signals(self.store)['rows'][0]
            self.assertEqual(a['expires'],END+300000)
        self.t.tick(self.t.active)
        self.assertTrue(self.api.pos)
        p=self.t.held[S]
        self.assertEqual((float(p['tp']),float(p['sl']),p['due']),(a['tp'],a['sl'],a['expires']))
        self.assertLessEqual(float(p['price'])*float(p['qty']),10)
        for t in (110000,180000,240000,301000,307000):
            self.clock.return_value=END+t
            self.t.tick(self.t.active)
        self.assertFalse(self.api.pos or self.api.open)
        self.assertEqual([k['side'] for path,_,k in self.api.calls if path=='v1/order'],['BUY','SELL'])

    def test_top_and_regular_exclusions(self):
        self.t.action(dict(self.start,minutes=5))
        self.add(h=61)
        for cfg in [dict(source='top',strict=True,threshold=70),dict(symbol='ETHUSDT'),
                    dict(direction='SHORT'),dict(minutes=3),dict(threshold=74)]:
            self.assertEqual(live11.signals(self.store,dict(self.t.cfg,**cfg),END,END+55000),[])
        for now in (END+300,END+290000,END+300000):
            self.assertFalse(live11.signals(self.store,self.t.cfg,END,now))
        with self.store.db() as c:c.execute('DELETE FROM pairs7')
        self.assertTrue(live11.signals(self.store,dict(self.t.cfg,source='top',threshold=70),END,END+55000))
        self.assertTrue(live11.signals(self.store,self.t.cfg,END,END+55000))
    def test_top_60_independent_of_display_filter(self):
        self.t.action(dict(self.start,source='top',threshold=60,minutes=5))
        self.add(confidence=.60)
        with self.store.db() as c:c.execute('DELETE FROM pairs7')
        with patch('dashboard.time.time',return_value=(END+55000)/1000):
            self.assertFalse(dashboard.top_signals(self.store,minimum=70)['rows'])
            self.assertTrue(dashboard.top_signals(self.store,minimum=60)['rows'])
        self.assertEqual(self.t.cfg['threshold'],60)
        self.t.tick(self.t.active)
        self.assertTrue(self.api.pos)
    def test_reject_legacy_interval(self):
        for opts in [dict(minutes=60),dict(source='top',threshold=51),dict(direction='BOTH'),dict(symbol='ETH/USDT')]:
            with self.assertRaises(live11.Stop):live11.settings(dict(base.OPTIONS,**opts))
    def test_wait_and_threshold(self):
        self.t.action(dict(self.start,minutes=3))
        self.add(3,.58)
        self.t.tick(self.t.active)
        self.assertIn('нижче порога',self.t.scan)
        with self.store.db() as c:c.execute("UPDATE decisions10 SET side='WAIT'")
        self.t.tick(self.t.active)
        self.assertIn('WAIT',self.t.scan)
        self.assertFalse(self.api.pos)
    def test_size_log(self):
        self.api.min=10
        self.t.action(dict(self.start,margin=2,lev=5))
        self.seed('LONG')
        self.t.tick(self.t.active)
        self.assertIn('мінімуму 10',self.t.detail)
        self.assertFalse(self.api.pos or self.api.open)
    def test_updated_price_server_time(self):
        self.t.action(dict(self.start))
        self.seed('LONG')
        call=self.api.call
        def changed(path,*args,**kw):
            r=call(path,*args,**kw)
            if path in ('v1/premiumIndex','v1/ticker/bookTicker'):
                r[0]['time']=END+25000
                if 'symbol' in kw:
                    if path=='v1/ticker/bookTicker':r[0].update(bidPrice='100.02',askPrice='100.03')
                    return r[0]
            return r
        with patch.object(self.api,'timestamp',return_value=END+25000),patch.object(self.api,'call',changed):
            self.t.tick(self.t.active)
        self.assertEqual(self.t.held[S]['price'],'100.03')
    def test_wrong_margin_mode(self):
        self.t.action(self.start)
        self.seed()
        call=self.api.call
        def crossed(path,*args,**kw):
            if path=='v1/symbolConfig':return [dict(symbol=S,marginType='CROSSED',leverage=1)]
            return call(path,*args,**kw)
        with patch.object(self.api,'call',crossed),self.assertRaisesRegex(live11.Stop,'ізольовану'):
            self.t.tick(self.t.active)
        self.assertFalse(self.api.pos or self.api.open)
    def test_zero_ioc_no_duplicate(self):
        self.t.action(self.start)
        self.seed()
        call=self.api.call
        def expired(path,*args,**kw):
            if path=='v1/order':return dict(status='EXPIRED',executedQty='0',symbol=S,side=kw['side'],orderId=123,clientOrderId=kw['newClientOrderId'])
            return call(path,*args,**kw)
        with patch.object(self.api,'call',side_effect=expired) as mock:
            self.t.tick(self.t.active)
            self.t.tick(self.t.active)
            self.assertEqual(sum(m.args[0]=='v1/order' for m in mock.call_args_list),1)
        self.assertFalse(self.api.pos or self.api.open)
    def test_timer_on_pause_and_restart(self):
        lab=self.e.lab
        def pause(*args):
            self.assertTrue(lab.timer()['running'])
            raise InterruptedError
        with patch.object(lab,'train_cycle',pause),self.assertRaises(InterruptedError):lab.cycle(3,[S],END)
        a=lab.timer()
        self.assertFalse(a['running'])
        self.assertEqual(a['last']['outcome'],'Зупинено')
        self.assertEqual(a,Lab(self.store,fixture,self.e.stop).timer())
        with patch.object(lab,'train_cycle'):lab.cycle(5,[S],END)
        self.assertEqual(lab.timer()['last']['outcome'],'Завершено')
    def test_http_and_chart(self):
        self.add()
        with self.store.db() as c:
            c.execute('INSERT INTO bars3 VALUES(?,?,?,?,?,?,?,?)',(S,5,END,100,101,98,99,1))
        with ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.store,self.e)) as srv:
            threading.Thread(target=srv.serve_forever,daemon=True).start()
            url='http://127.0.0.1:'+str(srv.server_port)
            try:
                self.assertFalse(json.loads(request_url(url+'/api/timer'))['running'])
                for invalid in ['51','101','0','-1','abc','60.5','60&min=70','']:
                    with self.assertRaises(urllib.error.HTTPError) as err:
                        request_url(url+'/api/signals/top?min='+invalid)
                    self.assertEqual(err.exception.code,400)
                with patch('dashboard.time.time',return_value=(END+55000)/1000):
                    for path in ['/api/signals/top','/api/signals/top/active']:
                        for value,count in [(52,1),(73,1),(74,0),(100,0)]:
                            self.assertEqual(len(json.loads(request_url(url+path+'?min='+str(value)))['rows']),count)
                html=request_url(url+'/').decode()
                for old in ['data-tab="hourly"','data-tab="news"','data-tab="top13"']:self.assertNotIn(old,html)
                with patch('dashboard.time.time',return_value=(END+301000)/1000):
                    chart=json.loads(request_url(url+'/api/signals/chart?symbol=BTCUSDT&m=5&source=top'))
                    self.assertEqual(chart['bars'][-1][-1],'LONG')
                    chart=json.loads(request_url(url+'/api/signals/chart?symbol=BTCUSDT&m=5&source=top&min=74'))
                    self.assertIsNone(chart['bars'][-1][-1])
            finally:srv.shutdown()

class Transport14(unittest.TestCase):
    def test_reasons_no_secrets(self):
        for code,word in [(-2015,'IP'),(-2019,'маржі'),(-4164,'Номінал'),(-4023,'лота')]:
            api=live11.Binance('Mainnet','A'*32,'B'*32)
            err=urllib.error.HTTPError('private',400,'error',{},io.BytesIO(json.dumps(dict(code=code,msg='SECRET')).encode()))
            with patch.object(api,'timestamp',return_value=END),patch.object(api.http,'open',side_effect=err) as op:
                with self.assertRaises(live11.Stop) as e:api.call('v1/order','POST',symbol=S,type='LIMIT')
                msg=str(e.exception)
                self.assertIn(word,msg);self.assertIn(str(code),msg);self.assertIn(S,msg)
                self.assertNotIn('SECRET',msg);self.assertNotIn(api.key,msg)
                self.assertEqual(op.call_count,1)
                self.assertEqual(op.call_args.args[0].get_header('X-mbx-apikey'),api.key)
    def test_clock_retry_reads_only(self):
        for method in ('GET','POST'):
            api=live11.Binance('Testnet','A'*32,'B'*32)
            err=urllib.error.HTTPError('private',400,'error',{},io.BytesIO(b'{"code":-1021}'))
            with patch.object(api,'timestamp',return_value=END),patch.object(api.http,'open',side_effect=[err,io.BytesIO(b'{}')]) as op:
                if method=='GET':self.assertEqual(api.call('v3/balance'),{})
                else:
                    with self.assertRaises(live11.Stop):api.call('v1/order','POST')
                self.assertEqual(op.call_count,2 if method=='GET' else 1)

class Refusals14(unittest.TestCase):
    setUp=base.Trading.setUp
    seed=base.Trading.seed

    def simulate(self,kind):
        self.t.action(self.start)
        self.seed()
        call=self.api.call
        def fail_entry(path,*args,**kw):
            if path=='v1/order':raise kind('відмова або втрата зв’язку')
            return call(path,*args,**kw)
        with patch.object(self.api,'call',side_effect=fail_entry),self.assertRaises(live11.Stop):
            self.t.tick(self.t.active)
        self.assertFalse(self.api.pos)

    def test_explicit_refusal_removes_guards_if_flat(self):
        self.simulate(live11.Rejected)
        self.assertFalse(self.api.open)

    def test_unknown_status_stops_without_inventing_a_fill(self):
        self.simulate(live11.Stop)
        self.assertFalse(self.api.open)
        self.assertTrue(self.t.urgent)
