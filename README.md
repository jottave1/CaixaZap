<div align="center">

<img src="static/icon.svg" width="72" alt="CaixaZap">

# CaixaZap

**Seu caixa, em conversa.**

Uma assistente para organizar vendas, gastos, metas, ideias e lembretes.

![Python](https://img.shields.io/badge/Python-3.13-22664e?style=flat-square)
![FastAPI](https://img.shields.io/badge/API-FastAPI-22664e?style=flat-square)
![SQLite](https://img.shields.io/badge/Database-SQLite-22664e?style=flat-square)
[![CI](https://github.com/jottave1/CaixaZap/actions/workflows/ci.yml/badge.svg)](https://github.com/jottave1/CaixaZap/actions)
[![MIT](https://img.shields.io/badge/Licença-MIT-22664e?style=flat-square)](LICENSE)

[Executar](#executar) · [Testes](#testes) · [Configuração](#configuração)

<img src="docs/images/inicio.png" width="100%" alt="Interface inicial do CaixaZap">

</div>

## Sobre

Uma implementação nova, com código, API e interface escritos para este projeto. Python cuida dos dados e das regras; HTML, CSS e JavaScript compõem a experiência web, sem Node ou build obrigatórios para executar.

<img src="docs/images/painel.png" width="100%" alt="Painel funcional do CaixaZap">

## Executar

Requisito: **Python 3.13**. Na pasta do projeto:

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python server.py
```

No Linux/macOS, use `.venv/bin/python` nos dois últimos comandos.

Abra **http://localhost:8104**. O banco local é criado automaticamente em `data/`. A documentação da API fica em **http://localhost:8104/docs** e o schema em `/openapi.json`.

Com Docker:

```bash
docker compose up --build
```

O Compose usa um volume persistente e expõe a porta apenas na interface local do computador. Para configurar credenciais no container, passe variáveis no Compose ou um `env_file`; o `.env` não é copiado para a imagem.

## O que você pode fazer

- Registrar vendas e gastos em conversa ou formulário.
- Ver entradas, saídas e saldo calculados a partir do banco.
- Organizar lançamentos por categoria e mês.
- Ver a proporção dos gastos por categoria em relação às entradas.
- Criar metas e acompanhar o progresso das novas vendas.
- Guardar ideias e agendar lembretes.
- Apagar um lançamento ou o último gasto pelo chat.
- Separar os dados de cada conta e de cada número do WhatsApp.
- Conectar opcionalmente IA Anthropic e WhatsApp Cloud API.

<img src="docs/images/assistente.png" width="100%" alt="Conversa financeira na interface do CaixaZap">

## Experimente

Entre na demonstração e abra **Assistente**. Algumas mensagens suportadas no modo local:

```text
vendi 3 bolos por 90
gastei 16 em salgado
27 compras
quanto gastei esse mês?
quero juntar 2000
anota a ideia de vender brigadeiro de pistache
me lembra amanhã às 9h de pagar o fornecedor
apaga o último gasto
```

Sem chave de IA, o projeto usa um interpretador determinístico e informa isso na interface. Ele reconhece os formatos acima, não qualquer frase arbitrária. Para uma meta com prazo no modo local, use uma data ISO, por exemplo `quero juntar 2000 até 2027-12-31`. A meta usa as entradas recebidas depois de sua criação; a estimativa de dias é baseada no ritmo observado e não é uma garantia.

<img src="docs/images/metas.png" width="100%" alt="Metas, ideias e lembretes no CaixaZap">

## IA e WhatsApp opcionais

| Variável | Função |
| --- | --- |
| `ANTHROPIC_API_KEY` | Ativa a interpretação de mensagens por IA |
| `ANTHROPIC_MODEL` | Modelo disponibilizado na sua conta Anthropic |
| `DAILY_LIMIT` | Limite por conta em uma janela de 24h; padrão 100 |
| `WHATSAPP_TOKEN` | Token do seu aplicativo Meta |
| `WHATSAPP_PHONE_NUMBER_ID` | Número conectado ao aplicativo |
| `WHATSAPP_APP_SECRET` | Conferência da assinatura dos webhooks |
| `WHATSAPP_VERIFY_TOKEN` | Validação do cadastro do webhook |
| `WHATSAPP_GRAPH_VERSION` | Versão configurada da Graph API |

O modelo retorna uma intenção estruturada validada por Pydantic. O banco e as funções Python registram e somam os valores. O saldo não vem de um número inventado pela IA. Consultas à Anthropic são feitas apenas quando a chave está configurada; podem gerar cobrança no provedor.

O webhook é `/webhook/whatsapp`, com GET de verificação e POST de mensagens. Um app secret é obrigatório para aceitar mensagens; não existe fallback que aceite webhook sem assinatura. A conta de cada número é distinta, e o identificador da mensagem evita duplicar o lançamento em reenvios. Respostas e lembretes saem por uma fila com até cinco tentativas e espera crescente. A entrega real depende das permissões, regras e credenciais da sua conta Meta.

## API

| Método | Rota | Finalidade |
| --- | --- | --- |
| POST | `/api/register`, `/api/login`, `/api/logout` | Conta e sessão |
| GET | `/api/overview?month=AAAA-MM` | Resumo, categorias, metas, notas e lembretes |
| POST | `/api/chat` | Processar uma mensagem com `text` e `nonce` |
| GET | `/api/messages` | Histórico da própria conversa |
| POST | `/api/entries` | Registrar uma ação por formulário |
| DELETE | `/api/entries/{id}` | Remover o próprio lançamento |
| GET | `/api/integrations` | Estado público das integrações, sem segredos |

## Escopo

Esta é uma aplicação de portfólio, não um serviço de banco ou contabilidade. Os valores são guardados como centavos inteiros. O modo local não é uma IA e tem vocabulário limitado. Os lembretes web aparecem na lista; o envio de mensagens exige WhatsApp configurado. Não há movimentação de dinheiro nem conexão com conta bancária.

Os testes usam dados fictícios e não consultam a Anthropic nem enviam mensagens à Meta. As integrações reais ainda precisam ser verificadas com as credenciais do responsável pela instalação. O worker é local, de processo único, e a entrega externa tem semântica de pelo menos uma tentativa: uma interrupção após o provedor aceitar pode ocasionar reenvio.

## Configuração

Copie `.env.example` para `.env`. Variáveis do sistema têm prioridade.

| Variável | Uso |
| --- | --- |
| `HOST`, `PORT` | Interface e porta do servidor |
| `PUBLIC_URL` | Origem aceita para escritas do navegador |
| `DATABASE_PATH` | Caminho do banco local |
| `DEMO_MODE` | `1` habilita demonstração; `0` desativa |
| `COOKIE_SECURE` | `1` para cookies de sessão sob HTTPS |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_TLS` | Transporte de e-mail |
| `SMTP_FROM`, `SMTP_USER`, `SMTP_PASSWORD` | Remetente e autenticação SMTP |

Sem SMTP, os e-mails permanecem na fila local. Configurar um provedor exige as credenciais do responsável pela instalação. Os testes não enviam e-mails reais. O worker local verifica a fila a cada dez segundos.

Para exposição pública, use HTTPS, uma origem explícita em `PUBLIC_URL`, `DEMO_MODE=0`, um banco novo sem contas fictícias e backup. Desativar o modo demo não apaga dados já existentes. Os projetos usam um único processo de aplicação e não têm infraestrutura distribuída.

## Estrutura

```text
server.py           Entrada da API e regras do produto
core.py             Persistência, sessões e fila de e-mails
platform_app.py     Inicialização e infraestrutura HTTP
static/             Interface e interações do navegador
test_api.py         Testes com banco temporário
docs/images/        Capturas da implementação nova
```

## Testes

```bash
python -m unittest -v
```

As suítes usam um banco temporário e cobrem os fluxos e falhas relevantes do produto. O workflow no GitHub também compila o Python e verifica a sintaxe do JavaScript, com execução automática em pushes e pull requests e acionamento manual por **Run workflow**.

A interface foi exercitada em Chrome com larguras de 1440 e 390 px. As capturas mostram dados fictícios usados na verificação local; não são números de clientes reais.

<details><summary>Interface no celular</summary>

<img src="docs/images/mobile.png" width="340" alt="Interface responsiva no celular">

</details>

## Licença

[MIT](LICENSE).
