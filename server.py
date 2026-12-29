"""Cash journal and tool-driven assistant, with an optional WhatsApp adapter."""
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from datetime import datetime,timedelta,timezone

import httpx
from fastapi import HTTPException,Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel,Field

from core import DEMO,current_user,database,initialize,limit
from platform_app import create_app,demo_user

BR=timezone(timedelta(hours=-3))
SCHEMA='''
CREATE TABLE IF NOT EXISTS entries(id INTEGER PRIMARY KEY,owner INTEGER REFERENCES users(id),kind TEXT,amount INTEGER,category TEXT,description TEXT,created INTEGER);
CREATE TABLE IF NOT EXISTS goals(id INTEGER PRIMARY KEY,owner INTEGER REFERENCES users(id),name TEXT,target INTEGER,baseline INTEGER,deadline TEXT,created INTEGER);
CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY,owner INTEGER REFERENCES users(id),body TEXT,created INTEGER);
CREATE TABLE IF NOT EXISTS reminders(id INTEGER PRIMARY KEY,owner INTEGER REFERENCES users(id),body TEXT,due INTEGER,done INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY,owner INTEGER REFERENCES users(id),nonce TEXT UNIQUE,input TEXT,reply TEXT,created INTEGER);
CREATE TABLE IF NOT EXISTS contacts(owner INTEGER PRIMARY KEY REFERENCES users(id),phone TEXT);
CREATE TABLE IF NOT EXISTS wa_outbox(id INTEGER PRIMARY KEY,phone TEXT,body TEXT,sent INTEGER,attempts INTEGER DEFAULT 0,next_try INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS entry_owner_time ON entries(owner,created);
'''


def now():return int(time.time())


def seed():
    initialize(SCHEMA)
    with database(True) as db:
        uid=demo_user(db)
        if not uid or db.execute('SELECT id FROM entries WHERE owner=?',(uid,)).fetchone():return
        for kind,amount,category,label in [('income',18000,'vendas','Encomenda de bolos'),('income',9500,'vendas','Vendas da manhã'),('expense',4200,'insumos','Ingredientes'),('expense',1800,'transporte','Entrega de encomendas'),('income',12000,'vendas','Brigadeiros para evento'),('expense',2600,'alimentação','Almoço da equipe')]:
            db.execute('INSERT INTO entries(owner,kind,amount,category,description,created) VALUES(?,?,?,?,?,?)',(uid,kind,amount,category,label,now()))
        db.execute('INSERT INTO goals(owner,name,target,baseline,deadline,created) VALUES(?,?,?,?,?,?)',(uid,'Novo equipamento',200000,39500,'2027-12-31',now()))
        db.execute('INSERT INTO notes(owner,body,created) VALUES(?,?,?)',(uid,'Testar uma edição de brigadeiro de pistache.',now()))


def queue_whatsapp(db,uid,text):
    contact=db.execute('SELECT phone FROM contacts WHERE owner=?',(uid,)).fetchone()
    if contact:db.execute('INSERT INTO wa_outbox(phone,body) VALUES(?,?)',(contact[0],text[:4000]))


def tick():
    with database(True) as db:
        rows=db.execute('SELECT * FROM reminders WHERE due<=? AND done=0',(now(),)).fetchall()
        for row in rows:
            queue_whatsapp(db,row['owner'],'Lembrete CaixaZap: '+row['body'])
            db.execute('UPDATE reminders SET done=1 WHERE id=?',(row['id'],))
    token=os.getenv('WHATSAPP_TOKEN');phone_id=os.getenv('WHATSAPP_PHONE_NUMBER_ID')
    if not token or not phone_id:return
    with database() as db:rows=db.execute('SELECT * FROM wa_outbox WHERE sent IS NULL AND attempts<5 AND next_try<=? LIMIT 10',(now(),)).fetchall()
    for row in rows:
        try:
            response=httpx.post('https://graph.facebook.com/'+os.getenv('WHATSAPP_GRAPH_VERSION','v23.0')+'/'+phone_id+'/messages',headers={'Authorization':'Bearer '+token},json={'messaging_product':'whatsapp','to':row['phone'],'type':'text','text':{'body':row['body']}},timeout=10)
            response.raise_for_status()
            with database(True) as db:db.execute('UPDATE wa_outbox SET sent=? WHERE id=?',(now(),row['id']))
        except httpx.HTTPError:
            with database(True) as db:db.execute('UPDATE wa_outbox SET attempts=attempts+1,next_try=? WHERE id=?',(now()+min(3600,30*2**row['attempts']),row['id']))


app=create_app('CaixaZap',seed,tick)


def reais(value):return 'R$ '+f'{value/100:,.2f}'.replace(',','X').replace('.',',').replace('X','.')


def cents(text):
    value=text.replace('R$','').replace(' ','')
    if ',' in value:value=value.replace('.','').replace(',','.')
    return round(float(value)*100)


def deterministic(text):
    low=text.lower().strip()
    if re.search(r'apag[au]|exclu[ia]|remov',low) and 'gasto' in low:return {'action':'delete_last_expense'}
    if any(word in low for word in ['saldo','quanto gastei','resumo','meu mês','meu mes','relatório','relatorio']):return {'action':'summary'}
    if low.startswith(('anota a ideia','anote a ideia','ideia:','nota:')):return {'action':'note','description':re.sub(r'^(anot[ae] a ideia(?: de)?|ideia:|nota:)\s*','',text,flags=re.I)}
    if 'lembra' in low or 'lembrete' in low:
        due=datetime.now(BR)+timedelta(days=1 if 'amanh' in low else 0)
        match=re.search(r'(?:às|as|a)\s*(\d{1,2})(?:[h:](\d{2})?)?',low)
        if not match:return {'action':'help','description':'Para lembrar: “me lembra amanhã às 9h de pagar o fornecedor”.'}
        hour,minute=int(match[1]),int(match[2] or 0)
        if hour>23 or minute>59:return {'action':'help','description':'Informe um horário válido para o lembrete.'}
        due=due.replace(hour=hour,minute=minute,second=0,microsecond=0)
        if due.timestamp()<=now():due+=timedelta(days=1)
        task=re.split(r'\bde\b',text,flags=re.I,maxsplit=1)[-1].strip()
        return {'action':'reminder','description':task,'due':due.isoformat()}
    numbers=re.findall(r'\d+(?:[.,]\d+)?',low)
    if ('juntar' in low or 'meta' in low) and numbers:
        deadline=re.search(r'\d{4}-\d{2}-\d{2}',low)
        return {'action':'goal','amount':cents(numbers[0]),'description':text,'deadline':deadline[0] if deadline else ''}
    if numbers:
        incoming=any(word in low for word in ['vendi','venda','recebi','ganhei','entrada'])
        amount=cents(numbers[-1] if incoming else numbers[0])
        categories=[('alimentação',['salgado','almoço','lanche','comida','café']),('transporte',['uber','gasolina','ônibus','entrega']),('insumos',['ingrediente','farinha','embalagem','compras']),('moradia',['aluguel','energia','internet'])]
        category='vendas' if incoming else next((name for name,words in categories if any(word in low for word in words)),'outros')
        return {'action':'income' if incoming else 'expense','amount':amount,'category':category,'description':text}
    return {'action':'help','description':'Posso registrar vendas e gastos, criar metas, notas e lembretes. Experimente “vendi 3 bolos por 90” ou “quanto gastei esse mês?”.'}


class Intent(BaseModel):
    action:str=Field(pattern='^(income|expense|summary|goal|note|reminder|delete_last_expense|help)$')
    amount:int=Field(default=0,ge=0,le=100000000)
    category:str=Field(default='outros',max_length=80)
    description:str=Field(default='',max_length=2000)
    deadline:str=Field(default='',max_length=10)
    due:str=Field(default='',max_length=40)


def interpret(text):
    key=os.getenv('ANTHROPIC_API_KEY')
    if not key:return Intent.model_validate(deterministic(text))
    schema=Intent.model_json_schema()
    try:
        response=httpx.post('https://api.anthropic.com/v1/messages',headers={'x-api-key':key,'anthropic-version':'2023-06-01'},json={'model':os.getenv('ANTHROPIC_MODEL','claude-haiku-4-5-20251001'),'max_tokens':600,'system':'Você interpreta mensagens de um diário financeiro. Use exclusivamente a ferramenta interpretar. Valores são centavos inteiros. Não calcule saldo: use summary. Datas em ISO 8601 com fuso -03:00. Data atual: '+datetime.now(BR).isoformat(),'tools':[{'name':'interpretar','description':'Extrair uma ação financeira explícita da mensagem do usuário.','input_schema':schema}],'tool_choice':{'type':'tool','name':'interpretar'},'messages':[{'role':'user','content':text}]},timeout=20)
        response.raise_for_status()
        block=next(block for block in response.json()['content'] if block['type']=='tool_use')
        return Intent.model_validate(block['input'])
    except (httpx.HTTPError,ValueError,KeyError,StopIteration):raise HTTPException(502,'Não foi possível consultar a IA. Nenhum lançamento foi criado.')


def overview_for(db,uid,month=''):
    if not month:month=datetime.now(BR).strftime('%Y-%m')
    try:
        start=datetime.strptime(month,'%Y-%m').replace(tzinfo=BR)
        end=(start.replace(day=28)+timedelta(days=4)).replace(day=1)
    except ValueError:raise HTTPException(422,'Mês inválido. Use AAAA-MM.')
    rows=[dict(row) for row in db.execute('SELECT * FROM entries WHERE owner=? AND created>=? AND created<? ORDER BY id DESC LIMIT 5000',(uid,int(start.timestamp()),int(end.timestamp())))]
    income=sum(row['amount'] for row in rows if row['kind']=='income');expense=sum(row['amount'] for row in rows if row['kind']=='expense')
    categories={}
    for row in rows:
        if row['kind']=='expense':categories[row['category']]=categories.get(row['category'],0)+row['amount']
    goals=[dict(row) for row in db.execute('SELECT * FROM goals WHERE owner=? ORDER BY id DESC',(uid,))]
    lifetime=db.execute("SELECT COALESCE(sum(amount),0) FROM entries WHERE owner=? AND kind='income'",(uid,)).fetchone()[0]
    for goal in goals:
        goal['progress']=max(0,lifetime-goal['baseline'])
        elapsed=max(1,(now()-goal['created'])/86400)
        rate=goal['progress']/elapsed
        goal['days_estimate']=round(max(0,goal['target']-goal['progress'])/rate) if rate else None
    return {'income':income,'expense':expense,'balance':income-expense,'entries':rows,'categories':[{'name':name,'amount':value,'percentage':round(value/max(income,1)*100,1)} for name,value in categories.items()],'goals':goals,'month':month,'notes':[dict(row) for row in db.execute('SELECT * FROM notes WHERE owner=? ORDER BY id DESC LIMIT 100',(uid,))],'reminders':[dict(row) for row in db.execute('SELECT * FROM reminders WHERE owner=? ORDER BY due DESC LIMIT 100',(uid,))]}


def apply_intent(db,uid,intent):
    action=intent.action
    if action in {'income','expense'}:
        if intent.amount<=0:raise HTTPException(422,'O valor precisa ser maior que zero.')
        db.execute('INSERT INTO entries(owner,kind,amount,category,description,created) VALUES(?,?,?,?,?,?)',(uid,action,intent.amount,intent.category,intent.description,now()))
        return ('Entrada' if action=='income' else 'Saída')+' registrada: '+reais(intent.amount)+' em '+intent.category+'.'
    if action=='summary':
        data=overview_for(db,uid)
        return f"Seu mês: entradas {reais(data['income'])}, saídas {reais(data['expense'])}, saldo {reais(data['balance'])}. "+' '.join(f"{item['name']}: {reais(item['amount'])} ({item['percentage']}% das entradas)." for item in data['categories'])
    if action=='note':
        db.execute('INSERT INTO notes(owner,body,created) VALUES(?,?,?)',(uid,intent.description,now()));return 'Ideia salva no seu caderno.'
    if action=='goal':
        if intent.amount<=0:raise HTTPException(422,'Informe o valor da meta.')
        if intent.deadline:
            try:datetime.strptime(intent.deadline,'%Y-%m-%d')
            except ValueError:raise HTTPException(422,'Prazo da meta inválido.')
        baseline=db.execute("SELECT COALESCE(sum(amount),0) FROM entries WHERE owner=? AND kind='income'",(uid,)).fetchone()[0]
        db.execute('INSERT INTO goals(owner,name,target,baseline,deadline,created) VALUES(?,?,?,?,?,?)',(uid,intent.description,intent.amount,baseline,intent.deadline,now()))
        return 'Meta criada: '+reais(intent.amount)+'. Novas vendas contam para seu progresso. A projeção é uma estimativa baseada no ritmo de entradas.'
    if action=='reminder':
        try:
            due=datetime.fromisoformat(intent.due)
            if due.tzinfo is None or due.timestamp()<=now():raise ValueError()
        except ValueError:raise HTTPException(422,'Informe uma data futura e com fuso horário.')
        db.execute('INSERT INTO reminders(owner,body,due) VALUES(?,?,?)',(uid,intent.description,int(due.timestamp())))
        return 'Lembrete agendado para '+due.astimezone(BR).strftime('%d/%m às %H:%M')+'. No chat web ele aparece na lista; pelo WhatsApp depende da integração configurada.'
    if action=='delete_last_expense':
        row=db.execute("SELECT id,amount FROM entries WHERE owner=? AND kind='expense' ORDER BY id DESC LIMIT 1",(uid,)).fetchone()
        if not row:return 'Você ainda não tem gastos para apagar.'
        db.execute('DELETE FROM entries WHERE id=?',(row['id'],));return 'Último gasto removido: '+reais(row['amount'])+'.'
    return intent.description or 'Como posso ajudar com seu caixa?'


class Chat(BaseModel):
    text:str=Field(min_length=1,max_length=2000)
    nonce:str=Field(min_length=10,max_length=150)


def process(uid,text,nonce,whatsapp=False):
    with database() as db:
        old=db.execute('SELECT reply,owner FROM messages WHERE nonce=?',(nonce,)).fetchone()
        if old:
            if old['owner']!=uid:raise HTTPException(409,'Identificador de mensagem já utilizado.')
            return {'reply':old['reply'],'replayed':True}
    intent=interpret(text)
    with database(True) as db:
        old=db.execute('SELECT reply,owner FROM messages WHERE nonce=?',(nonce,)).fetchone()
        if old:
            if old['owner']!=uid:raise HTTPException(409,'Identificador de mensagem já utilizado.')
            return {'reply':old['reply'],'replayed':True}
        limit(db,'chat:'+str(uid),int(os.getenv('DAILY_LIMIT','100')),86400)
        reply=apply_intent(db,uid,intent)
        db.execute('INSERT INTO messages(owner,nonce,input,reply,created) VALUES(?,?,?,?,?)',(uid,nonce,text,reply,now()))
        if whatsapp:queue_whatsapp(db,uid,reply)
    return {'reply':reply,'replayed':False}


@app.post('/api/chat')
def chat(body:Chat,request:Request):
    with database() as db:user=current_user(request,db)
    return process(user['id'],body.text,body.nonce)


@app.get('/api/overview')
def overview(request:Request,month:str=''):
    with database() as db:
        user=current_user(request,db);return overview_for(db,user['id'],month)


@app.get('/api/messages')
def messages(request:Request):
    with database() as db:
        user=current_user(request,db)
        return [dict(row) for row in db.execute('SELECT input,reply,created FROM messages WHERE owner=? ORDER BY id DESC LIMIT 60',(user['id'],))][::-1]


@app.post('/api/entries')
def manual_entry(body:Intent,request:Request):
    if body.action not in {'income','expense','goal','note','reminder'}:raise HTTPException(422,'Ação não disponível neste formulário.')
    with database(True) as db:
        user=current_user(request,db);return {'message':apply_intent(db,user['id'],body)}


@app.delete('/api/entries/{eid}')
def delete_entry(eid:int,request:Request):
    with database(True) as db:
        user=current_user(request,db)
        if not db.execute('DELETE FROM entries WHERE id=? AND owner=?',(eid,user['id'])).rowcount:raise HTTPException(404,'Lançamento não encontrado.')
    return {'ok':True}


@app.get('/webhook/whatsapp')
def verify_webhook(request:Request):
    params=request.query_params
    configured=os.getenv('WHATSAPP_VERIFY_TOKEN','')
    if not configured or params.get('hub.mode')!='subscribe' or not secrets.compare_digest(params.get('hub.verify_token',''),configured):raise HTTPException(403,'Verificação recusada.')
    return PlainTextResponse(params.get('hub.challenge',''))


@app.post('/webhook/whatsapp')
async def whatsapp(request:Request):
    body=await request.body()
    if len(body)>65536:raise HTTPException(413,'Payload muito grande.')
    secret=os.getenv('WHATSAPP_APP_SECRET')
    if not secret:raise HTTPException(503,'WhatsApp não configurado.')
    expected='sha256='+hmac.new(secret.encode(),body,hashlib.sha256).hexdigest()
    if not secrets.compare_digest(expected,request.headers.get('x-hub-signature-256','')):raise HTTPException(403,'Assinatura inválida.')
    try:data=json.loads(body)
    except ValueError:raise HTTPException(400,'JSON inválido.')
    for entry in data.get('entry',[]):
        for change in entry.get('changes',[]):
            for message in change.get('value',{}).get('messages',[]):
                if message.get('type')!='text':continue
                phone=message.get('from','')
                if not re.fullmatch(r'\d{8,16}',phone):continue
                identity='wa-'+hashlib.sha256(phone.encode()).hexdigest()+'@whatsapp.local'
                with database(True) as db:
                    row=db.execute('SELECT id FROM users WHERE email=?',(identity,)).fetchone()
                    uid=row[0] if row else db.execute("INSERT INTO users(name,email,password) VALUES('Conta WhatsApp',?,?)",(identity,secrets.token_urlsafe(60))).lastrowid
                    db.execute('INSERT INTO contacts VALUES(?,?) ON CONFLICT(owner) DO UPDATE SET phone=excluded.phone',(uid,phone))
                import asyncio
                await asyncio.to_thread(process,uid,message['text']['body'][:2000],'wa-'+message['id'],True)
    return {'ok':True}


@app.get('/api/integrations')
def integrations():return {'ai':bool(os.getenv('ANTHROPIC_API_KEY')),'whatsapp':bool(os.getenv('WHATSAPP_TOKEN') and os.getenv('WHATSAPP_APP_SECRET')),'mode':'IA Anthropic' if os.getenv('ANTHROPIC_API_KEY') else 'Interpretação local por regras explícitas'}


if __name__=='__main__':
    import uvicorn
    uvicorn.run('server:app',host=os.getenv('HOST','127.0.0.1'),port=int(os.getenv('PORT','8104')))
