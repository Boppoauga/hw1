# Homework 1 — Paper Trading (DSBD 2026/27)

Piattaforma di paper trading a microservizi: `users`, `market-data`, `orders` (Python, FastAPI) e `portfolio` (Go, gRPC).

## Avvio

```bash
cp .env.example .env      # poi metti la password e la API key di Twelve Data
docker compose up -d --build
docker compose ps         # i quattro database devono essere "healthy"
```

| Servizio    | Porta sull'host | Linguaggio |
|-------------|-----------------|------------|
| users       | 8001            | Python     |
| market-data | 8002            | Python     |
| portfolio   | 8003 (HTTP), 50051 solo interna (gRPC) | Go |
| orders      | 8004            | Python     |

## Verifica

```bash
for p in 8001 8002 8003 8004; do curl -s -H "X-Request-ID: prova-$p" localhost:$p/health; echo; done
docker compose logs orders | grep prova-8004   # lo stesso request_id nei log
```

`docker compose ps` mostra ogni servizio come `healthy` quando il suo `/health` risponde (cioè quando raggiunge il proprio database). Ogni servizio parte solo dopo che quelli da cui dipende sono `healthy`.

### Le 3 regole dei saldi sotto carico

`tools/check_invariants.py` crea alcuni utenti di prova e invia in parallelo molti ordini casuali, ognuno spedito più volte con la stessa `Idempotency-Key`. Alla fine controlla che:

1. cash e posizioni non siano mai negativi;
2. ogni ordine sia applicato una sola volta;
3. cash = iniziale − acquisti + vendite, confrontando gli ordini eseguiti in orders con il portafoglio in portfolio.

```bash
python tools/check_invariants.py
# senza Python sul PC, da un container sulla rete del progetto:
docker run --rm --network hw1_backend -v "${PWD}/tools:/t" -e IN_COMPOSE=1 python:3.12-slim python /t/check_invariants.py
```

Parametri opzionali tramite variabili d'ambiente: `N_USERS`, `N_ORDERS`, `REPEATS`, `WORKERS`, `SYMBOL`.

## API

### users (porta 8001)

| Metodo e path | Risposta |
|---|---|
| `POST /users` con `{"email": "ada@example.org"}` | 201 se creato, 200 se esisteva già (idempotente), 422 se l'email non è valida |
| `GET /users/{email}` | 200 con l'utente, 404 se non esiste |
| `DELETE /users/{email}` | 204 se cancellato, 404 se non esiste |

L'email viene normalizzata in minuscolo: `Ada@Example.org` e `ada@example.org` sono lo stesso utente.

```bash
curl -X POST localhost:8001/users -H "Content-Type: application/json" -d '{"email":"ada@example.org"}'
curl localhost:8001/users/ada@example.org
curl -X DELETE localhost:8001/users/ada@example.org
```

### market-data (porta 8002)

| Metodo e path | Risposta |
|---|---|
| `POST /watchlist/{email}` con `{"symbol": "AAPL"}` | 201 se aggiunto (con esito del recupero dello storico a 30 giorni), 200 se già seguito, 404 se l'utente non esiste, 503 se users non risponde |
| `GET /watchlist/{email}` | 200, la lista dei simboli |
| `DELETE /watchlist/{email}/{symbol}` | 204, o 404 |
| `GET /prices/{symbol}/last` | 200 con `date`, `close` e `stale` (true se manca una giornata più recente), 404 se non c'è ancora nessun prezzo |
| `GET /prices/{symbol}/average?days=N` | 200 con la media delle ultime N chiusure e quante ne ha trovate davvero |
| `GET /prices/{symbol}?days=N` | 200, le ultime N righe OHLCV |
| `POST /collections` | 202, avvia a mano una raccolta in background |
| `GET /collections` | 200, le ultime raccolte con esito, chiamate alla fonte e righe scritte |

La raccolta automatica parte ogni giorno feriale alle 17:00 di New York (un'ora dopo la chiusura NYSE) e una volta all'avvio del servizio.

### Provare senza consumare crediti

`compose.fake.yaml` sostituisce Twelve Data con una finta (`tools/fake-twelvedata`) che può simulare i guasti:

```bash
docker compose -f compose.yaml -f compose.fake.yaml up -d --build
curl -X POST localhost:8099/mode/error500    # la fonte risponde 500
curl -X POST localhost:8002/collections      # raccolta: status "failed"
curl localhost:8002/collections
curl -X POST localhost:8099/mode/ok          # la fonte torna a funzionare
```

### portfolio (porta 8003 HTTP, gRPC 50051 sulla rete interna)

| Metodo e path | Risposta |
|---|---|
| `POST /portfolios/{email}` | 201 se aperto ora con 10.000 USD, 200 se esisteva già, 404 se l'utente non esiste, 503 se users non risponde |
| `GET /portfolios/{email}` | 200 con cash (in centesimi) e posizioni, 404 |
| `GET /portfolios/{email}/check` | 200 con `ok: true` se cash = iniziale − acquisti + vendite |
| gRPC `portfolio.v1.Portfolio/ApplyOrder` | chiamato solo da orders; idempotente su `order_id` |

Il contratto gRPC è in `proto/portfolio.proto`. Il codice generato (Go in `portfolio/gen`, Python in `orders/app/gen`) è nel repository: dopo una modifica al `.proto` si rigenera con `scripts/gen-proto.sh`.

### orders (porta 8004)

| Metodo e path | Risposta |
|---|---|
| `POST /orders` con header `Idempotency-Key` | 201 ordine nuovo con esito finale, 200 se la chiave era già stata usata (stesso ordine di allora), 202 se l'ordine è `PENDING` perché un servizio non risponde, 400 senza chiave, 422 se la chiave è stata usata per un ordine diverso |
| `GET /orders/{id}` | 200, 404 |
| `GET /orders?user={email}` | 200 con gli ordini dell'utente, dal più recente |

Corpo di `POST /orders`: `{"user_email": "...", "symbol": "AAPL", "side": "BUY" | "SELL", "quantity": 3}`.

Esiti: `EXECUTED`, oppure `REJECTED` con `reason` tra `USER_NOT_FOUND`, `NO_PRICE`, `INSUFFICIENT_CASH`, `INSUFFICIENT_QUANTITY`, `NO_PORTFOLIO`. Il prezzo è l'ultima chiusura di market-data e viene fissato sull'ordine una volta sola. Un ordine `PENDING` si completa ripetendo la richiesta con la stessa chiave, oppure da solo: orders riprende gli ordini in sospeso ogni 30 secondi (`RECONCILE_INTERVAL`).

Esempio (PowerShell):

```powershell
curl.exe -X POST localhost:8004/orders -H "content-type: application/json" -H "Idempotency-Key: ordine-1" -d '{\"user_email\":\"mario@example.com\",\"symbol\":\"AAPL\",\"side\":\"BUY\",\"quantity\":3}'
```
