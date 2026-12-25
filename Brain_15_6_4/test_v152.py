"""Offline Binance Futures state machine, including ambiguous writes and partial fills."""
import unittest,json
from unittest.mock import patch
import live11 as live
from tests import test_live11 as base
from tests.test_multi import END

S=base.S

class Protection152(unittest.TestCase):
    seed=base.Trading.seed
    def setUp(self):
        base.Trading.setUp(self)
        self.t.action(dict(self.start,source='top',threshold=52,margin=2,lev=5))
        self.seed('LONG')
        self.original=self.api.call
        self.trace=[]
        self.hook=None
        def call(path,method='GET',**kw):
            self.trace.append((path,method,kw))
            if self.hook:return self.hook(path,method,kw)
            return self.original(path,method,**kw)
        self.api.call=call
    def tick(self):
        self.t.tick(self.t.active)
    def writes(self):
        return [k for p,m,k in self.trace if m=='POST' and p in ('v1/order','v1/algoOrder')]
    def types(self):
        return [v['type'] for v in self.writes()]
    def fail(self,field='STOP_MARKET',extra=None):
        def hook(path,method,k):
            if k.get('type')==field:
                raise live.refusal(path,method,k,-4509)
            if extra:return extra(path,method,k)
            return self.original(path,method,**k)
        self.hook=hook
    def test_fill_before_guards_and_one_way(self):
        self.tick()
        self.assertEqual(self.types(),['LIMIT','STOP_MARKET','TAKE_PROFIT_MARKET'])
        i=next(i for i,(_,_,k) in enumerate(self.trace) if k.get('type')=='LIMIT')
        j=next(i for i,(_,_,k) in enumerate(self.trace) if k.get('type')=='STOP_MARKET')
        self.assertTrue(any(p=='v3/positionRisk' and m=='GET' for p,m,k in self.trace[i+1:j]))
        self.assertTrue(all(k['closePosition']=='true' and k['side']=='SELL' for k in self.writes()[1:]))
        self.assertFalse(self.t.urgent)
    def test_4509_stop_closes_and_halts_loop(self):
        self.fail()
        with patch.object(self.t.stop,'wait',side_effect=[False,True]):
            self.t.loop()
        self.assertFalse(self.t.active or self.t.busy or self.api.pos or self.api.open)
        self.assertIn('-4509',self.t.status)
        self.assertIn('Закриття підтверджено',self.t.safety)
        self.assertFalse(self.t.urgent)
        self.assertEqual(self.types(),['LIMIT','STOP_MARKET','MARKET'])
        q=self.writes()[-1]
        self.assertEqual(q['reduceOnly'],'true')
        self.assertEqual(q['side'],'SELL')
        self.assertEqual(q['quantity'],self.writes()[0]['quantity'])
        with self.store.db() as c:
            lesson=json.loads(c.execute('SELECT payload FROM pending15').fetchone()[0])
        self.assertTrue(lesson['emergency'])
        self.assertEqual(lesson['exitId'],'124')
    def test_tp_failure_cleanup_after_close(self):
        self.fail('TAKE_PROFIT_MARKET')
        with self.assertRaisesRegex(live.Stop,'4509'):self.tick()
        self.assertFalse(self.api.pos or self.api.open)
        out=next(i for i,(_,_,k) in enumerate(self.trace) if k.get('type')=='MARKET')
        delete=next(i for i,(_,m,k) in enumerate(self.trace) if m=='DELETE')
        self.assertGreaterEqual(sum(p=='v3/positionRisk' for p,m,k in self.trace[out+1:delete]),2)
    def test_partial_ioc_only_close_fill(self):
        def partial(path,method,k):
            r=self.original(path,method,**k)
            if k.get('type')=='LIMIT':
                r.update(status='EXPIRED',executedQty='0.012')
                self.api.pos[0]['positionAmt']='0.012'
            return r
        self.fail(extra=partial)
        with self.assertRaises(live.Stop):self.tick()
        self.assertEqual(self.writes()[-1]['quantity'],'0.012')
        self.assertFalse(self.api.pos)
    def test_wait_for_visible_position(self):
        stale=[0]
        def hook(path,method,k):
            if path=='v3/positionRisk' and self.api.pos and stale[0]<2:
                stale[0]+=1
                return []
            return self.original(path,method,**k)
        self.hook=hook
        self.tick()
        self.assertEqual(stale[0],2)
        self.assertEqual(len(self.api.open),2)
    def test_unknown_ioc_get_by_id_no_retry(self):
        reply={}
        def lost(path,method,k):
            if path=='v1/order' and method=='GET':
                self.assertEqual(k['origClientOrderId'],reply['clientOrderId'])
                return reply
            r=self.original(path,method,**k)
            if k.get('type')=='LIMIT':
                reply.update(r)
                raise live.Stop('timeout')
            return r
        self.hook=lost
        self.tick()
        self.assertEqual(self.types(),['LIMIT','STOP_MARKET','TAKE_PROFIT_MARKET'])
    def test_exit_timeout_while_still_open_preserves_sl(self):
        def timeout(path,method,k):
            if k.get('type')=='MARKET':raise live.Stop('timeout')
            return self.original(path,method,**k)
        self.fail('TAKE_PROFIT_MARKET',timeout)
        with self.assertRaisesRegex(live.Stop,'НЕ підтверджено'):self.tick()
        self.assertTrue(self.t.urgent)
        self.assertTrue(self.api.pos)
        self.assertEqual(len(self.api.open),1)
        self.assertNotIn('DELETE',[m for p,m,k in self.trace])
        self.assertEqual(self.types().count('MARKET'),1)
        with self.assertRaises(live.Stop):self.t.close(self.t.active,S,self.t.held[S],True)
        self.assertEqual(self.types().count('MARKET'),1)
    def test_lost_exit_response_already_flat(self):
        def lost(path,method,k):
            r=self.original(path,method,**k)
            if k.get('type')=='MARKET':raise live.Stop('timeout')
            return r
        self.fail('TAKE_PROFIT_MARKET',lost)
        with self.assertRaisesRegex(live.Stop,'нульова'):self.tick()
        self.assertEqual(self.types().count('MARKET'),1)
        self.assertFalse(self.api.pos or self.api.open or self.t.urgent)
    def test_foreign_change_no_exit_or_delete(self):
        def hook(path,method,k):
            if k.get('type')=='TAKE_PROFIT_MARKET':
                self.api.pos[0]['positionAmt']='-0.123'
                raise live.Stop('stale')
            return self.original(path,method,**k)
        self.hook=hook
        with self.assertRaises(live.Stop):self.tick()
        self.assertTrue(self.t.urgent and self.api.pos and self.api.open)
        self.assertNotIn('MARKET',self.types())
    def test_guard_triggered_before_confirmation(self):
        def trigger(path,method,k):
            if k.get('type')=='TAKE_PROFIT_MARKET':
                self.api.pos=[]
                self.api.open.clear()
                raise live.Stop('triggered')
            return self.original(path,method,**k)
        self.hook=trigger
        with self.assertRaisesRegex(live.Stop,'нульову'):self.tick()
        self.assertNotIn('MARKET',self.types())
        self.assertFalse(self.t.urgent)
    def test_wrong_trigger_price_during_supervision(self):
        self.tick()
        next(iter(self.api.open.values()))['triggerPrice']='1'
        with self.assertRaisesRegex(live.Stop,'Захист зник'):self.tick()
        self.assertFalse(self.api.pos or self.api.open)
        self.assertEqual(self.types().count('MARKET'),1)
    def test_stop_before_ioc_prevents_entry(self):
        def stop(path,method,k):
            if path=='v1/symbolConfig':self.t.off()
            return self.original(path,method,**k)
        self.hook=stop
        with self.assertRaises(live.Stop):self.tick()
        self.assertEqual(self.types(),[])
    def test_open_orders_not_owned_never_cancelled(self):
        def other(path,method,k):
            if k.get('type')=='TAKE_PROFIT_MARKET':
                self.api.open['foreign']={'clientAlgoId':'foreign'}
                raise live.Stop('error')
            return self.original(path,method,**k)
        self.hook=other
        with self.assertRaises(live.Stop):self.tick()
        self.assertEqual(list(self.api.open),['foreign'])
        self.assertTrue(self.t.urgent)
