"""Verifica le 3 regole dei saldi sotto carico, contro il sistema avviato con Docker Compose.

  1. cash e posizioni non diventano mai negativi;
  2. un ordine si applica al massimo una volta (anche se la stessa richiesta arriva piu' volte, in parallelo);
  3. cash = iniziale - acquisti + vendite.

Cosa fa: crea alcuni utenti di prova, apre i loro portafogli e invia in parallelo molti ordini
casuali di acquisto e vendita. Ogni ordine viene spedito piu' volte con la stessa Idempotency-Key,
anche contemporaneamente, come farebbe un client che ripete dopo un timeout. Alla fine confronta
cio' che risulta a orders con cio' che risulta a portfolio.

Usa solo la libreria standard di Python:
    python tools/check_invariants.py                 (Python installato sul PC)
    docker run --rm --network hw1_backend -v "${PWD}/tools:/t" -e IN_COMPOSE=1 python:3.12-slim python /t/check_invariants.py
"""
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

if os.environ.get("IN_COMPOSE"):
    USERS, MARKET, PORTFOLIO, ORDERS = (f"http://{h}:8000" for h in ("users", "market-data", "portfolio", "orders"))
else:
    USERS, MARKET, PORTFOLIO, ORDERS = (f"http://localhost:{p}" for p in (8001, 8002, 8003, 8004))

SYMBOL = os.environ.get("SYMBOL", "AAPL")
N_USERS = int(os.environ.get("N_USERS", 4))
N_ORDERS = int(os.environ.get("N_ORDERS", 120))
REPEATS = int(os.environ.get("REPEATS", 3))       # quante volte si spedisce lo stesso ordine
WORKERS = int(os.environ.get("WORKERS", 24))      # richieste contemporanee


def call(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"content-type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or "null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or "null")


def main():
    run = uuid.uuid4().hex[:8]
    emails = [f"inv-{run}-{i}@example.com" for i in range(N_USERS)]
    print(f"run {run}: {N_USERS} utenti, {N_ORDERS} ordini x {REPEATS} invii, {WORKERS} in parallelo")

    for e in emails:
        assert call("POST", f"{USERS}/users", {"email": e, "name": "test"})[0] in (200, 201)
        assert call("POST", f"{PORTFOLIO}/portfolios/{e}")[0] in (200, 201)
    code, _ = call("POST", f"{MARKET}/watchlist/{emails[0]}", {"symbol": SYMBOL})
    assert code in (200, 201), f"watchlist: {code}"
    code, price = call("GET", f"{MARKET}/prices/{SYMBOL}/last")
    assert code == 200, f"nessun prezzo per {SYMBOL}: {code} {price}"
    print(f"prezzo {SYMBOL}: {price['close']} ({price['date']})")

    # ordini casuali; con le quantita' scelte molti acquisti finiscono la cassa e molte vendite
    # superano la posizione: i rifiuti sono voluti, mettono alla prova la regola 1
    rnd = random.Random(run)
    orders = [(f"{run}-{i}", {"user_email": rnd.choice(emails), "symbol": SYMBOL,
                              "side": rnd.choice(["BUY", "BUY", "SELL"]), "quantity": rnd.randint(1, 12)})
              for i in range(N_ORDERS)]
    sends = [o for o in orders for _ in range(REPEATS)]
    rnd.shuffle(sends)

    t0 = time.time()
    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(lambda o: (o[0], *call("POST", f"{ORDERS}/orders", o[1],
                                                       {"Idempotency-Key": o[0]})), sends))
    print(f"{len(sends)} richieste in {time.time() - t0:.1f} s")

    errors = []
    by_key = {}
    for key, code, body in results:
        if code not in (200, 201, 202):
            errors.append(f"risposta inattesa {code} per {key}: {body}")
            continue
        by_key.setdefault(key, set()).add(body["id"])
    for key, ids in by_key.items():
        if len(ids) != 1:
            errors.append(f"la chiave {key} ha prodotto {len(ids)} ordini diversi")

    # aspetta che non restino ordini PENDING (li completa il recupero automatico di orders)
    deadline = time.time() + 120
    while True:
        all_orders = []
        for e in emails:
            code, lst = call("GET", f"{ORDERS}/orders?user={e}")
            all_orders += lst
        pending = [o for o in all_orders if o["status"] == "PENDING"]
        if not pending or time.time() > deadline:
            break
        print(f"{len(pending)} ordini ancora PENDING, attendo...")
        time.sleep(5)
    if pending:
        errors.append(f"{len(pending)} ordini ancora PENDING dopo 2 minuti")

    if len(all_orders) != N_ORDERS:
        errors.append(f"orders conta {len(all_orders)} ordini, ne sono stati inviati {N_ORDERS} distinti")

    status = {}
    for o in all_orders:
        k = o["status"] if o["status"] != "REJECTED" else f"REJECTED {o['reason']}"
        status[k] = status.get(k, 0) + 1
    print("esiti:", ", ".join(f"{k}={v}" for k, v in sorted(status.items())))

    for e in emails:
        code, p = call("GET", f"{PORTFOLIO}/portfolios/{e}")
        mine = [o for o in all_orders if o["user_email"] == e and o["status"] == "EXECUTED"]
        cash = p["initial_cents"]
        qty = 0
        for o in mine:
            sign = -1 if o["side"] == "BUY" else 1
            cash += sign * o["price_cents"] * o["quantity"]
            qty -= sign * o["quantity"]
        pos = {x["symbol"]: x["quantity"] for x in p["positions"]}.get(SYMBOL, 0)

        # regola 1
        if p["cash_cents"] < 0 or any(x["quantity"] < 0 for x in p["positions"]):
            errors.append(f"{e}: saldo negativo {p}")
        # regole 2 e 3: se un ordine fosse applicato due volte, cassa e posizione non tornerebbero
        if p["cash_cents"] != cash:
            errors.append(f"{e}: cash {p['cash_cents']} ma dagli ordini eseguiti risulta {cash}")
        if pos != qty:
            errors.append(f"{e}: posizione {pos} ma dagli ordini eseguiti risulta {qty}")
        code, chk = call("GET", f"{PORTFOLIO}/portfolios/{e}/check")
        if not chk.get("ok"):
            errors.append(f"{e}: check di portfolio fallito {chk}")
        print(f"  {e}: cash {p['cash_cents'] / 100:.2f} $, {SYMBOL} {pos}, ordini eseguiti {len(mine)}")

    if errors:
        print("\nFALLITO")
        for err in errors:
            print(" -", err)
        sys.exit(1)
    print("\nOK: saldi mai negativi, ogni ordine applicato una sola volta, cash = iniziale - acquisti + vendite")


if __name__ == "__main__":
    main()
