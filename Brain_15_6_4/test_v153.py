import unittest
from decimal import Decimal as D
from live11 import exit_reason,settings,Stop
class ExitModes(unittest.TestCase):
 def test_time_and_fixed(self):
  self.assertTrue(exit_reason({'due':10},{},10))
  self.assertIsNone(exit_reason({'exitMode':'fixed','due':10},{},100))
 def test_trailing(self):
  for side,peak,back in [('BUY','102','101'),('SELL','98','99')]:
   p={'exitMode':'trail','side':side,'trail':D('.5')}
   self.assertIsNone(exit_reason(p,{'entryPrice':'100','markPrice':peak},0))
   self.assertTrue(exit_reason(p,{'entryPrice':'100','markPrice':back},1))
 def test_settings(self):
  b=dict(lev=5,slots=1,threshold=52,minutes=3,budget=10,margin=2,loss=1)
  self.assertEqual(settings(b)['exitMode'],'time')
  self.assertEqual(settings(dict(b,exitMode='fixed',gain=.2))['gain'],D('.2'))
  with self.assertRaises(Stop):settings(dict(b,drop=0))
