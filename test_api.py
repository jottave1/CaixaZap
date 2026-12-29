import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
import core
import server


class CashTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();core.DB_PATH=Path(self.temp.name)/'test.db'
        self.ctx=TestClient(server.app);self.client=self.ctx.__enter__()
        self.client.post('/api/register',json={'name':'Ana','email':'ana@example.com','password':'Minha-senha-2026'})
        self.index=0
    def tearDown(self):self.ctx.__exit__(None,None,None);self.temp.cleanup()
    def chat(self,text,nonce=None):
        self.index+=1
        return self.client.post('/api/chat',json={'text':text,'nonce':nonce or f'test-message-{self.index:04d}'})
    def test_cash_messages_and_deduplication(self):
        self.assertEqual(self.chat('vendi 3 bolos por 90','message-sale-123').status_code,200)
        self.chat('vendi 3 bolos por 90','message-sale-123')
        self.chat('gastei 16 em salgado');self.chat('27 compras')
        data=self.client.get('/api/overview').json()
        self.assertEqual(data['income'],9000);self.assertEqual(data['expense'],4300);self.assertEqual(data['balance'],4700)
        self.assertIn('R$ 47,00',self.chat('quanto gastei esse mês?').json()['reply'])
        self.chat('apaga o último gasto')
        self.assertEqual(self.client.get('/api/overview').json()['expense'],1600)
    def test_goals_notes_and_reminders(self):
        self.chat('quero juntar 2000');self.chat('vendi 3 bolos por 90')
        self.chat('anota a ideia de vender brigadeiro de pistache')
        reply=self.chat('me lembra amanhã às 9h de pagar o fornecedor')
        self.assertEqual(reply.status_code,200,reply.text)
        data=self.client.get('/api/overview').json()
        self.assertEqual(data['goals'][0]['progress'],9000)
        self.assertEqual(data['goals'][0]['target'],200000)
        self.assertIn('pistache',data['notes'][0]['body'])
        self.assertEqual(len(data['reminders']),1)
        with core.database(True) as db:db.execute('UPDATE reminders SET due=0')
        server.tick()
        self.assertEqual(self.client.get('/api/overview').json()['reminders'][0]['done'],1)
    def test_user_data_isolation(self):
        self.chat('gastei 16 em salgado');eid=self.client.get('/api/overview').json()['entries'][0]['id']
        self.client.post('/api/register',json={'name':'Outra','email':'outra@example.com','password':'Outra-senha-2026'})
        self.assertEqual(self.client.get('/api/overview').json()['entries'],[])
        self.assertEqual(self.client.delete('/api/entries/'+str(eid)).status_code,404)
        self.assertEqual(self.client.get('/api/messages').json(),[])
    def test_manual_validation_and_webhook_rejection(self):
        self.assertEqual(self.client.post('/api/entries',json={'action':'expense','amount':-1}).status_code,422)
        self.assertEqual(self.client.post('/api/entries',json={'action':'reminder','description':'Teste','due':'2020-01-01T10:00:00-03:00'}).status_code,422)
        self.assertEqual(self.client.post('/webhook/whatsapp',json={}).status_code,503)
        self.assertEqual(self.client.get('/webhook/whatsapp?hub.mode=subscribe&hub.verify_token=wrong').status_code,403)


if __name__=='__main__':unittest.main()
