import os, sys, tempfile, threading, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import *

class BrainTests(unittest.TestCase):
    def test_deterministic_learning(self):
        candles=demo_candles('BTCUSDT',240)
        a=train(candles,[],epochs=3)
        b=train(candles,[],epochs=3)
        self.assertEqual(a['id'],b['id'])
        self.assertEqual(a['model'],b['model'])
        self.assertEqual(a['samples'],a['train_count']+a['validation_count']+a['test_count'])
        self.assertEqual(len(a['curve']),a['test_count'])
        self.assertEqual(a['source'],'demo')
        self.assertGreaterEqual(a['drawdown'],0)
    def test_reject_bad_candle(self):
        a=demo_candles('BTCUSDT',1)[0]
        self.assertIsNone(validate_candle({**a,'c':float('nan')}))
        self.assertIsNone(validate_candle({**a,'h':0}))
        self.assertIsNone(validate_candle({**a,'t':a['t']+1}))
    def test_news_no_lookahead(self):
        candles=[{**r,'source':'csv'} for r in demo_candles('BTCUSDT',60)]
        n={'title':'Bitcoin hack','published':candles[0]['t'],'observed':candles[-2]['t']+HOUR,'tone':-1}
        base=feature_rows(candles,[])
        later=feature_rows(candles,[n])
        self.assertEqual(base[:-1],later[:-1])
        self.assertEqual(later[-1][0][-1],-1)
    def test_csv(self):
        a=demo_candles('BTCUSDT',1)[0]
        raw='timestamp,open,high,low,close,volume\n'+','.join(str(a[k]) for k in ('t','o','h','l','c','v'))
        self.assertEqual(import_csv(raw,'BTCUSDT')[0]['source'],'csv')
        with self.assertRaises(ValueError): import_csv('timestamp,open,high,low,close,volume\n0,0,0,0,0,0','BTCUSDT')
