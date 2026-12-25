import urllib.error,json,tempfile,threading,unittest,re
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from app import Store,Engine,make_handler,request_url
from multi import Lab
from tests.test_multi import END,fixture
from assistant9 import Assistant
class V9(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(Path(tmp.name)/'brain.sqlite')
        self.e=Engine(self.store)
        self.e.lab=Lab(self.store,fixture,self.e.stop)
    def test_sessions_notes_votes(self):
        chat=self.e.assistant
        self.assertIn('50',self.e.answer('Скільки 5% від 1000?')['text'])
        chat.action(dict(action='note',text='Моя стратегія Каштан має назву Буковина'))
        result=self.e.answer('Каштан')
        self.assertIn('Буковина',result['text'])
        i=result['messages'][-1]['id']
        for _ in range(2):chat.action(dict(action='vote',id=i,vote=1))
        with self.store.db() as c:self.assertEqual(c.execute("select score from votes9 where ref='note1'").fetchone()[0],1)
        d=chat.action(dict(action='new'))
        self.assertFalse(d['messages'])
        self.assertEqual(len(Assistant(self.store).state(1)['messages']),4)
        self.assertIn('Буковина',self.e.answer('Каштан',d['sid'])['text'])
        chat.action(dict(action='remove',id=1))
        self.assertFalse(chat.state()['notes'])
    def test_local_llm_and_failure(self):
        with patch('assistant9.ollama',side_effect=[{'models':[{'name':'local-model'}]},{'message':{'content':'Ось пояснення'}}]):
            self.assertIn('Ось пояснення',self.e.answer('Що таке BTC?',1,'local-model')['text'])
        with patch('assistant9.ollama',side_effect=OSError()):
            self.assertIn('недоступна',self.e.answer('Що таке BTC?',1,'local-model')['text'])
    def test_http(self):
        with ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.store,self.e)) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            url='http://127.0.0.1:'+str(server.server_port)
            try:
                for route,body in [('/api/hour',None),('/api/duel',{'action':'start'}),('/api/action',{'kind':'news'})]:
                    with self.assertRaises(urllib.error.HTTPError) as err:request_url(url+route,body)
                    self.assertEqual(err.exception.code,404)
                self.assertNotIn('news',self.e.state())
                ids=re.findall(' id="([^"]+)"',request_url(url+'/').decode())
                self.assertEqual(len(ids),len(set(ids)))
                self.assertEqual(json.loads(request_url(url+'/api/assistant',{'action':'new'}))['sid'],2)
                self.assertIn('Довідник',json.loads(request_url(url+'/api/chat',{'text':'Що таке Ethereum?', 'sid':2}))['text'])
            finally:server.shutdown()
