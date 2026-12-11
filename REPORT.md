# Homework 1 — Paper Trading: relazione

DSBD 2026/27 · Gruppo: _(nomi e matricole)_ · Repository: <https://github.com/Boppoauga/hw1>, tag `hw1`

Le figure (architettura e flusso di un ordine) sono in fondo e non rientrano nelle 3 pagine.

## 1. Architettura e scelte progettuali

**Servizi.** Abbiamo seguito la scomposizione proposta, con quattro servizi. Ognuno ha il proprio database PostgreSQL, a cui nessun altro servizio accede.

| Servizio | Responsabilità | Tecnologia | Porta |
|---|---|---|---|
| users | registrazione e cancellazione; dice se un utente esiste | Python, FastAPI | 8001 |
| market-data | watchlist, raccolta giornaliera OHLCV, ultima chiusura e media | Python, FastAPI | 8002 |
| portfolio | cash e posizioni; applica gli ordini (server gRPC) | Go, grpc-go, pgx | 8003, gRPC 50051 interno |
| orders | riceve gli ordini, li esegue o li rifiuta, ne conserva l'esito | Python, FastAPI, client gRPC | 8004 |

**Tecnologie.**
- **Python/FastAPI** per tre servizi: lo stack visto a lezione, a livelli (route, service, repository).
- **Go per portfolio**, il servizio che custodisce gli invarianti e l'unico server gRPC: supporto gRPC nativo e binario statico in un'immagine distroless di pochi MB. Il contratto `proto/portfolio.proto` rende indipendenti i linguaggi dei due lati.
- **PostgreSQL** per tutti: transazioni, vincoli `UNIQUE`/`CHECK` e `SELECT … FOR UPDATE` sono la base di idempotenza e concorrenza. Scartato SQLite, che serializza le scritture su un file.

**Alternative considerate.** Unire orders e portfolio avrebbe dato gli invarianti con una transazione locale, ma il testo chiede la chiamata remota tra i due, che rende esplicito il problema: può fallire a metà. Code e broker sono esclusi; tutte le chiamate sono sincrone e, tranne orders → portfolio (gRPC), HTTP/JSON provabili con `curl`.

**Altre scelte.** Importi in **centesimi interi**, mai in virgola mobile, così la conservazione del cash si verifica con un confronto esatto. Utenti identificati dall'email, in minuscolo. **Utente cancellato: portafoglio congelato e conservato.** Senza una transazione che copra più database, una cancellazione a cascata su tre servizi lascerebbe stati intermedi incoerenti; il portafoglio resta come storico, e orders, che verifica l'utente su users prima di ogni ordine, rifiuta i nuovi ordini con `USER_NOT_FOUND`.

**Igiene.** Ogni richiesta ha un `X-Request-ID` (ricevuto o generato) presente in ogni riga di log e inoltrato da orders agli altri servizi, anche nei metadata gRPC: un ordine si segue nei log di tutti e quattro. Configurazione nell'ambiente (`.env`, fuori dal repository). Health check su `/health` (200 solo se il database risponde) e `depends_on: service_healthy`. I database stanno sulla rete interna `backend`, senza porte pubblicate, ognuno con un volume nominato.

## 2. Chiamate remote e idempotenza

| Chiamata | Protocollo | Timeout | Retry | Perché è sicuro ripeterla |
|---|---|---|---|---|
| orders → users `GET /users/{email}` | HTTP | 2 s | 3 tentativi, pausa 0,2 s e 0,4 s | lettura |
| orders → market-data `GET /prices/{s}/last` | HTTP | 2 s | come sopra | lettura |
| orders → portfolio `ApplyOrder` | gRPC | deadline 2 s | 3 tentativi su `UNAVAILABLE` e `DEADLINE_EXCEEDED` | stesso `order_id`, duplicati filtrati da portfolio |
| market-data, portfolio → users | HTTP | 2 s | 3 tentativi | lettura |
| market-data → Twelve Data `time_series` | HTTPS | 5 s | 3 tentativi su errori di rete e 5xx; su 429 una sola attesa di 60 s | lettura, ma ogni tentativo costa un credito |

Si ritenta solo ciò che è sicuro ripetere; errori definitivi (`INVALID_ARGUMENT`, 4xx) no.

**Il problema centrale.** Se `ApplyOrder` va in timeout, orders non sa se l'ordine è stato applicato. Semantica scelta: **at-least-once dal chiamante + filtro dei duplicati nel server**, cioè effetto *exactly-once* sul portafoglio. orders assegna l'`order_id` (UUID) una sola volta e lo riusa in ogni tentativo; portfolio registra ogni ordine in `applied_orders` (chiave primaria `order_id`) **nella stessa transazione** che modifica cash e posizione, rifiuti compresi. Un `order_id` già visto restituisce l'esito memorizzato con `duplicate = true`, senza riapplicare. Il prezzo è **fissato sull'ordine** una volta sola (`UPDATE … WHERE price_cents IS NULL`): un retry applica sempre lo stesso prezzo.

**Idempotenza verso il client.** `POST /orders` richiede l'header `Idempotency-Key`, salvato con vincolo `UNIQUE`: ordine nuovo 201; stessa chiave e stesso ordine 200 con l'ordine di allora; stessa chiave con ordine diverso 422; chiave mancante 400. Sono idempotenti anche registrazione utente (200 se esiste), apertura del portafoglio (`ON CONFLICT DO NOTHING`), watchlist e salvataggio dei prezzi (upsert su simbolo e giorno).

**Semantica dei fallimenti.** Un ordine (`PENDING` → `EXECUTED` | `REJECTED`) è memorizzato come `PENDING` **prima** di ogni chiamata remota, quindi non si perde. Se un servizio non risponde dopo i retry, orders risponde **202** con l'ordine `PENDING` invece di un errore ambiguo; l'ordine si completa quando il client ripete con la stessa chiave o grazie al **recupero automatico**, che ogni 30 s riprende i `PENDING` più vecchi di 10 s. Prima che il prezzo sia fissato nessuna chiamata a portfolio è partita, quindi orders può ancora rifiutare (`USER_NOT_FOUND`, `NO_PRICE`); dopo decide solo portfolio. Provato: portfolio spento → 202, alla riaccensione l'ordine è stato eseguito dal recupero automatico.

**Nessuna connessione al database durante le chiamate remote.** In un prototipo le sessioni aperte durante le chiamate esaurivano il pool con 180 richieste parallele; ora ogni passo usa una sessione breve, chiusa prima di chiamare un altro servizio.

## 3. Richieste concorrenti

| Conflitto | Chi decide |
|---|---|
| Due `POST /orders` con la stessa chiave, in parallelo | Il vincolo `UNIQUE` su `idempotency_key`: una sola `INSERT` riesce, l'altra riceve `IntegrityError` e legge l'ordine esistente. |
| Lo stesso ordine `PENDING` completato due volte, dal client e dal recupero automatico | Entrambi possono chiamare `ApplyOrder` con lo stesso `order_id`, e portfolio lo applica una volta. L'esito si scrive con `UPDATE … WHERE status = 'PENDING'`, quindi il primo vince e il secondo non sovrascrive. |
| Due ordini diversi dello stesso utente, in parallelo (es. due acquisti che insieme superano il cash) | Il lock di riga: portfolio apre una transazione con `SELECT … FROM portfolios … FOR UPDATE`. Il secondo aspetta, poi legge il cash già aggiornato e valuta le regole su quello. Il controllo e la scrittura avvengono sotto lo stesso lock, quindi nessuno dei due legge un cash vecchio. |
| Due copie dello stesso `ApplyOrder`, in parallelo | Dentro il lock, `applied_orders` si legge **dopo** averlo preso, così la seconda copia vede il commit della prima. Se non c'è un portafoglio da bloccare, decide la chiave primaria di `applied_orders`: chi perde riceve l'errore `23505` e legge l'esito memorizzato. |
| Ultima difesa contro saldi negativi | Vincoli `CHECK (cash_cents >= 0)` e `CHECK (quantity >= 0)` nel database. |
| Registrazioni, watchlist e prezzi concorrenti | Le chiavi primarie su email, (email, simbolo) e (simbolo, giorno). |
| Due raccolte contemporanee (pianificata e manuale) | Un lock nel processo ne fa partire una sola; l'altra viene saltata. Con più repliche l'upsert impedirebbe comunque i duplicati, al costo di crediti sprecati. |

**Verifica.** `tools/check_invariants.py` invia ordini casuali, ognuno 3 volte con la stessa chiave, 24 richieste alla volta, poi controlla i tre invarianti confrontando gli ordini eseguiti in orders con cash e posizioni in portfolio.

| Prova | Risultato |
|---|---|
| 120 ordini, 360 richieste | 102 eseguiti, 18 rifiutati; invarianti rispettati |
| 200 ordini, 600 richieste, con un **riavvio di portfolio durante il carico** | invarianti rispettati; portfolio ha riconosciuto 37 richieste duplicate e non le ha riapplicate |

## 4. Fonte esterna

**Fonte e limiti.** **Twelve Data**, endpoint `time_series` giornaliero. Piano gratuito Basic: **8 crediti al minuto, 800 al giorno**; una richiesta per un simbolo costa 1 credito. La chiave API sta in `.env` e viaggia nell'header `Authorization`, non nell'URL, così non finisce nei log.

**Frequenza.** **Una raccolta per giorno feriale alle 17:00 di New York**, un'ora dopo la chiusura NYSE. Il fuso di New York evita lo sfasamento dell'ora legale tra USA ed Europa. Una raccolta si avvia anche a mano con `POST /collections` (202).

**Numero di chiamate.** **Una chiamata per simbolo distinto**, non per utente: dieci utenti che seguono AAPL costano 1 credito. Con una pausa di 8 s tra le chiamate (≤ 7,5 al minuto) una raccolta di S simboli costa S crediti più gli eventuali retry, tutti contati, e dura circa 8·S secondi: 800 crediti al giorno coprono centinaia di simboli. Il primo `watch` di un simbolo scarica 30 giorni di storico (1 credito). Ogni giorno chiediamo le **ultime 5 giornate**: stesso costo, e i giorni mancanti si recuperano da soli. Su 429 (crediti del minuto finiti) si aspettano 60 s e si ritenta una volta sola.

**Se la raccolta fallisce o salta un giorno.**
- Ogni raccolta lascia una riga in `collection_runs` (`GET /collections`): orario, stato `ok`/`partial`/`failed`, simboli, chiamate, righe salvate, errore. Un simbolo che fallisce non ferma gli altri.
- Recupero: all'avvio di market-data parte subito una raccolta (servizio rimasto spento), e le 5 giornate richieste ogni giorno, salvate con upsert, coprono i giorni saltati.
- **Il client se ne accorge**: `GET /prices/{s}/last` restituisce la data della chiusura e `stale: true` se è precedente all'ultima giornata di borsa attesa; l'ordine memorizza `price_date`; senza alcun prezzo l'ordine è rifiutato con `NO_PRICE`.
- La fonte restituisce anche la giornata in corso, con il prezzo del momento come chiusura: le giornate non chiuse sono scartate.

**Semplificazione dichiarata.** Il calendario ignora le festività NYSE: in un giorno festivo `stale` risulta `true` fino alla giornata successiva.

## 5. Uso di strumenti AI

Come consentito dal testo, abbiamo usato Claude (Anthropic) per parte del codice e per la prima stesura della relazione (i commit relativi lo indicano con `Co-authored-by`). Le scelte progettuali sono nostre; abbiamo rivisto e provato codice e testo, e ne rispondiamo come gruppo.

---

## Figure (non conteggiate nelle 3 pagine)

**Figura 1 — Architettura.**

```mermaid
flowchart LR
  client([client: curl / script])
  subgraph backend [rete Docker backend]
    users[users<br/>Python] --- udb[(users-db)]
    md[market-data<br/>Python] --- mdb[(market-db)]
    pf[portfolio<br/>Go] --- pdb[(portfolio-db)]
    ord[orders<br/>Python] --- odb[(orders-db)]
  end
  td[(Twelve Data)]
  client -->|HTTP 8001-8004| users & md & pf & ord
  ord -->|HTTP: utente esiste?| users
  ord -->|HTTP: ultima chiusura| md
  ord ==>|gRPC ApplyOrder| pf
  md -->|HTTP: utente esiste?| users
  pf -->|HTTP: utente esiste?| users
  md -->|HTTPS time_series, 1 volta al giorno| td
```

**Figura 2 — Inserimento di un ordine, con un timeout su portfolio.**

```mermaid
sequenceDiagram
  participant C as client
  participant O as orders
  participant U as users
  participant M as market-data
  participant P as portfolio
  C->>O: POST /orders (Idempotency-Key: k1)
  O->>O: INSERT ordine PENDING, order_id = X (UNIQUE su k1)
  O->>U: GET /users/{email}
  U-->>O: 200
  O->>M: GET /prices/AAPL/last
  M-->>O: close 351.19, date 2026-12-01
  O->>O: fissa price_cents e price_date sull'ordine
  O->>P: ApplyOrder(order_id = X)
  Note over P: FOR UPDATE sul portafoglio, applica,<br/>INSERT applied_orders(X), commit
  P--xO: la risposta si perde (deadline 2 s)
  O->>P: retry ApplyOrder(order_id = X)
  P-->>O: APPLIED, duplicate = true (nessuna nuova modifica)
  O->>O: status = EXECUTED (solo se ancora PENDING)
  O-->>C: 201 ordine EXECUTED
  C->>O: POST /orders (Idempotency-Key: k1) ripetuto
  O-->>C: 200 stesso ordine
```
