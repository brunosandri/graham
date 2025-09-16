# Graham Data API — pacote pronto

Este pacote entrega uma API simples para seu clone do Benjamin Graham obter **preços, séries históricas e fundamentos** atualizados usando `yfinance`.

## 1. Executar localmente
Requisitos: Python 3.10+

```bash
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8080
```

Teste:
```
http://localhost:8080/health
http://localhost:8080/quote?ticker=PETR4
http://localhost:8080/fundamentals?ticker=VALE3
http://localhost:8080/graham_check?ticker=ITUB4
```

Observação: a API adiciona `.SA` automaticamente para tickers da B3.

## 2. Deploy rápido no Render
1. Crie um repositório no GitHub com estes arquivos.
2. No Render, crie um **Web Service** conectado ao seu repositório.
3. Build Command: `pip install -r requirements.txt`
4. Start Command: `uvicorn app:app --host 0.0.0.0 --port $PORT`
5. Após o deploy, copie a URL pública, por exemplo `https://seuapp.onrender.com`.

## 3. Conectar ao seu GPT via Actions
- No Builder do ChatGPT, adicione uma **Action**.
- Importe o arquivo `openapi_gpt_action.yaml` e troque `https://RENDER_URL_REPLACE_ME` pela sua URL pública.
- Salve e teste com: “pegue o preço de PETR4 e aplique os filtros de Graham”.

## 4. Limitações
- `yfinance` não tem SLA. Para produção, considere provedores pagos como Finnhub.
- `fundamentals` podem variar por ativo e disponibilidade.
