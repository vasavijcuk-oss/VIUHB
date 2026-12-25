import unittest
from unittest.mock import patch
from decimal import Decimal as D
from tests import test_v154,test_live11
import live11,money154

class Numeric1562(unittest.TestCase):
    def setUp(self):
        test_v154.LiveMoney.setUp(self)
    def change_response(self,value,position_price='100',missing=False):
        f=self.fixture;old=f.api.call
        def call(path,method='GET',public=False,**kw):
            r=old(path,method,public,**kw)
            if path=='v1/order' and method=='POST' and kw.get('type')=='LIMIT':
                if missing:r.pop('avgPrice',None)
                else:r['avgPrice']=value
                f.api.pos[0]['entryPrice']=position_price
            return r
        f.api.call=call
    def start(self):
        f=self.fixture
        f.t.action(dict(f.start,lev=2,exitMode='fixed',targetNet=.5,maxLossNet=.10))
        f.seed('LONG')
        return f
    def test_missing_avg_price_recovered_from_position(self):
        self.change_response(None,missing=True)
        f=self.start();f.t.tick(f.t.active)
        self.assertEqual(len(f.api.open),2)
        p=f.t.held[test_live11.S]
        self.assertGreaterEqual(money154.net(D(100),D(p['tp']),D(p['qty']),1,D('.0005')),D('.5'))
        self.assertTrue(any('positionRisk.entryPrice' in msg for _,msg in f.t.log))
        self.assertEqual(len([1 for path,method,_ in f.api.calls if path=='v1/order' and method=='POST']),1)
    def test_empty_avg_price_recovered(self):
        self.change_response('')
        f=self.start();f.t.tick(f.t.active)
        self.assertEqual(len(f.api.open),2)
    def test_zero_avg_price_recovered(self):
        self.change_response('0.00000')
        f=self.start();f.t.tick(f.t.active)
        self.assertEqual(len(f.api.open),2)
    def test_no_confirmed_price_emergency_close(self):
        self.change_response(None,position_price='')
        f=self.start()
        with patch.object(live11.time,'sleep'):
            with self.assertRaisesRegex(live11.Stop,r'order.avgPrice.*positionRisk.entryPrice.*Закриття підтверджено'):
                f.t.tick(f.t.active)
        self.assertFalse(f.api.pos);self.assertFalse(f.api.open)
        orders=[kw for path,m,kw in f.api.calls if path=='v1/order' and m=='POST']
        self.assertEqual(len(orders),2)
        self.assertEqual(orders[1]['reduceOnly'],'true')
    def test_invalid_guard_trigger_remains_fail_closed(self):
        f=self.fixture;old=f.api.call
        def call(path,method='GET',public=False,**kw):
            r=old(path,method,public,**kw)
            if path=='v1/openAlgoOrders' and r:
                return [dict(x,triggerPrice='') for x in r]
            return r
        f.api.call=call
        self.start()
        with self.assertRaisesRegex(live11.Stop,r'openAlgoOrders.sl.triggerPrice.*Закриття підтверджено'):
            f.t.tick(f.t.active)
        self.assertFalse(f.api.pos)
        self.assertFalse(f.api.open)
    def test_invalid_fee_does_not_send_orders(self):
        f=self.fixture;old=f.api.call
        def call(path,method='GET',public=False,**kw):
            r=old(path,method,public,**kw)
            if path=='v1/commissionRate':r['takerCommissionRate']=''
            return r
        f.api.call=call
        self.start();f.t.tick(f.t.active)
        self.assertIn('commissionRate.takerCommissionRate',f.t.detail)
        self.assertFalse(any(m!='GET' for _,m,_ in f.api.calls))
    def test_number_never_logs_raw_value(self):
        for v in ('',None,'not-a-number-secret', 'NaN','Infinity',True):
            with self.assertRaises(live11.NumericError) as err:
                live11.number(v,'test.field')
            self.assertIn('test.field',str(err.exception))
            self.assertNotIn('not-a-number-secret',str(err.exception))
    def test_fallback_refuses_mismatched_quantity(self):
        f=self.fixture
        p=dict(qty='0.1',side='BUY')
        f.api.pos=[dict(symbol=test_live11.S,positionSide='BOTH',positionAmt='0.2',entryPrice='100')]
        with self.assertRaisesRegex(live11.Stop,'Обсяг або напрямок'):
            f.t.confirmed_fill_price(test_live11.S,p,{'avgPrice':''})
        self.assertTrue(f.t.urgent)
        self.assertFalse(any(m!='GET' for _,m,_ in f.api.calls))
