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
| portfolio   | 8003 (HTTP), 50051 interna (gRPC) | Go |
| orders      | 8004            | Python     |

## Verifica

```bash
for p in 8001 8002 8003 8004; do curl -s -H "X-Request-ID: prova-$p" localhost:$p/health; echo; done
docker compose logs orders | grep prova-8004   # lo stesso request_id nei log
```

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
