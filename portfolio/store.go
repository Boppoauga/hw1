package main

// store.go: l'unico file che parla con PostgreSQL.
// I tre invarianti dell'homework li fa rispettare il database:
//   1. saldi non negativi      -> vincoli CHECK su cash_cents e quantity
//   2. un ordine una volta sola -> order_id chiave primaria di applied_orders
//   3. conservazione del cash   -> cash e storico degli ordini cambiano nella stessa transazione

import (
	"context"
	"errors"
	"fmt"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
)

const InitialCashCents = 1_000_000 // 10.000 USD

const schema = `
CREATE TABLE IF NOT EXISTS portfolios (
    user_email    TEXT PRIMARY KEY,
    initial_cents BIGINT NOT NULL,
    cash_cents    BIGINT NOT NULL CHECK (cash_cents >= 0),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS positions (
    user_email TEXT   NOT NULL REFERENCES portfolios(user_email),
    symbol     TEXT   NOT NULL,
    quantity   BIGINT NOT NULL CHECK (quantity >= 0),
    PRIMARY KEY (user_email, symbol)
);
CREATE TABLE IF NOT EXISTS applied_orders (
    order_id       TEXT PRIMARY KEY,
    user_email     TEXT   NOT NULL,
    symbol         TEXT   NOT NULL,
    side           TEXT   NOT NULL,
    quantity       BIGINT NOT NULL,
    price_cents    BIGINT NOT NULL,
    price_date     TEXT   NOT NULL,
    outcome        TEXT   NOT NULL,
    cash_after     BIGINT NOT NULL,
    position_after BIGINT NOT NULL,
    applied_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);`

type Store struct{ pool *pgxpool.Pool }

func (s *Store) Migrate(ctx context.Context) error {
	_, err := s.pool.Exec(ctx, schema)
	return err
}

// Portfolio e Position sono quello che restituiamo al client HTTP.
type Position struct {
	Symbol   string `json:"symbol"`
	Quantity int64  `json:"quantity"`
}

type Portfolio struct {
	UserEmail    string     `json:"user_email"`
	InitialCents int64      `json:"initial_cents"`
	CashCents    int64      `json:"cash_cents"`
	Positions    []Position `json:"positions"`
}

// Open apre il portafoglio con 10.000 USD. Idempotente: se esiste gia' non fa nulla.
// Restituisce true se l'ha creato ora.
func (s *Store) Open(ctx context.Context, email string) (bool, error) {
	tag, err := s.pool.Exec(ctx,
		`INSERT INTO portfolios (user_email, initial_cents, cash_cents) VALUES ($1, $2, $2)
		 ON CONFLICT (user_email) DO NOTHING`, email, InitialCashCents)
	if err != nil {
		return false, err
	}
	return tag.RowsAffected() == 1, nil
}

var ErrNotFound = errors.New("portfolio not found")

func (s *Store) Get(ctx context.Context, email string) (*Portfolio, error) {
	p := &Portfolio{UserEmail: email, Positions: []Position{}}
	err := s.pool.QueryRow(ctx,
		`SELECT initial_cents, cash_cents FROM portfolios WHERE user_email = $1`, email,
	).Scan(&p.InitialCents, &p.CashCents)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrNotFound
	}
	if err != nil {
		return nil, err
	}
	rows, err := s.pool.Query(ctx,
		`SELECT symbol, quantity FROM positions WHERE user_email = $1 AND quantity > 0 ORDER BY symbol`, email)
	if err != nil {
		return nil, err
	}
	p.Positions, err = pgx.CollectRows(rows, pgx.RowToStructByPos[Position])
	return p, err
}

// Order e Result sono la versione "interna" di ApplyOrderRequest/Response.
type Order struct {
	ID, Email, Symbol, Side, PriceDate string
	Quantity, PriceCents               int64
}

type Result struct {
	Outcome   string // APPLIED, REJECTED_...
	CashAfter int64
	Position  int64
	Duplicate bool
}

// Apply applica un ordine in UNA transazione:
//  1. blocca la riga del portafoglio (SELECT ... FOR UPDATE): due ordini dello
//     stesso utente non possono leggere lo stesso cash nello stesso momento;
//  2. se order_id e' gia' in applied_orders, restituisce l'esito salvato (duplicato);
//  3. controlla cash o quantita', aggiorna, e salva l'esito con order_id.
//
// Anche i rifiuti vengono salvati: ripetere un ordine rifiutato da' sempre lo stesso esito.
func (s *Store) Apply(ctx context.Context, o Order) (Result, error) {
	res, err := s.apply(ctx, o)
	var pgErr *pgconn.PgError
	if errors.As(err, &pgErr) && pgErr.Code == "23505" && pgErr.ConstraintName == "applied_orders_pkey" {
		// Due copie dello stesso ordine sono arrivate insieme e non c'era un portafoglio
		// da bloccare: ha vinto l'altra. Leggiamo il suo esito.
		return s.stored(ctx, o.ID)
	}
	return res, err
}

func (s *Store) apply(ctx context.Context, o Order) (Result, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return Result{}, err
	}
	defer tx.Rollback(ctx) // non fa nulla se c'e' stato il Commit

	// 1. il lucchetto sul portafoglio
	var cash int64
	err = tx.QueryRow(ctx,
		`SELECT cash_cents FROM portfolios WHERE user_email = $1 FOR UPDATE`, o.Email).Scan(&cash)
	noPortfolio := errors.Is(err, pgx.ErrNoRows)
	if err != nil && !noPortfolio {
		return Result{}, err
	}

	// 2. l'ordine e' gia' stato visto? (letto DOPO il lucchetto: vede i commit di chi lo teneva)
	if r, found, err := storedTx(ctx, tx, o.ID); err != nil || found {
		return r, err
	}

	// 3. le regole
	var position int64
	if !noPortfolio {
		err = tx.QueryRow(ctx,
			`SELECT quantity FROM positions WHERE user_email = $1 AND symbol = $2`, o.Email, o.Symbol).Scan(&position)
		if err != nil && !errors.Is(err, pgx.ErrNoRows) {
			return Result{}, err
		}
	}
	amount := o.Quantity * o.PriceCents
	outcome := "APPLIED"
	switch {
	case noPortfolio:
		outcome = "REJECTED_NO_PORTFOLIO"
	case o.Side == "BUY" && cash < amount:
		outcome = "REJECTED_INSUFFICIENT_CASH"
	case o.Side == "SELL" && position < o.Quantity:
		outcome = "REJECTED_INSUFFICIENT_QUANTITY"
	case o.Side == "BUY":
		cash, position = cash-amount, position+o.Quantity
	case o.Side == "SELL":
		cash, position = cash+amount, position-o.Quantity
	default:
		return Result{}, fmt.Errorf("unknown side %q", o.Side)
	}

	if outcome == "APPLIED" {
		if _, err := tx.Exec(ctx,
			`UPDATE portfolios SET cash_cents = $2 WHERE user_email = $1`, o.Email, cash); err != nil {
			return Result{}, err
		}
		if _, err := tx.Exec(ctx,
			`INSERT INTO positions (user_email, symbol, quantity) VALUES ($1, $2, $3)
			 ON CONFLICT (user_email, symbol) DO UPDATE SET quantity = EXCLUDED.quantity`,
			o.Email, o.Symbol, position); err != nil {
			return Result{}, err
		}
	}
	if _, err := tx.Exec(ctx,
		`INSERT INTO applied_orders (order_id, user_email, symbol, side, quantity, price_cents,
		                             price_date, outcome, cash_after, position_after)
		 VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)`,
		o.ID, o.Email, o.Symbol, o.Side, o.Quantity, o.PriceCents, o.PriceDate, outcome, cash, position); err != nil {
		return Result{}, err
	}
	// tutto insieme, o niente: cash, posizione ed esito dell'ordine
	return Result{Outcome: outcome, CashAfter: cash, Position: position}, tx.Commit(ctx)
}

func storedTx(ctx context.Context, q pgx.Tx, id string) (Result, bool, error) {
	r := Result{Duplicate: true}
	err := q.QueryRow(ctx,
		`SELECT outcome, cash_after, position_after FROM applied_orders WHERE order_id = $1`, id,
	).Scan(&r.Outcome, &r.CashAfter, &r.Position)
	if errors.Is(err, pgx.ErrNoRows) {
		return Result{}, false, nil
	}
	return r, err == nil, err
}

func (s *Store) stored(ctx context.Context, id string) (Result, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return Result{}, err
	}
	defer tx.Rollback(ctx)
	r, _, err := storedTx(ctx, tx, id)
	return r, err
}

// Check verifica l'invariante 3: cash = iniziale - acquisti + vendite (solo ordini APPLIED).
type CheckResult struct {
	CashCents     int64 `json:"cash_cents"`
	ExpectedCents int64 `json:"expected_cents"`
	Ok            bool  `json:"ok"`
}

func (s *Store) Check(ctx context.Context, email string) (*CheckResult, error) {
	c := &CheckResult{}
	err := s.pool.QueryRow(ctx, `
		SELECT p.cash_cents,
		       p.initial_cents
		       - COALESCE(SUM(o.quantity * o.price_cents) FILTER (WHERE o.side = 'BUY'), 0)
		       + COALESCE(SUM(o.quantity * o.price_cents) FILTER (WHERE o.side = 'SELL'), 0)
		FROM portfolios p
		LEFT JOIN applied_orders o ON o.user_email = p.user_email AND o.outcome = 'APPLIED'
		WHERE p.user_email = $1
		GROUP BY p.cash_cents, p.initial_cents`, email).Scan(&c.CashCents, &c.ExpectedCents)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrNotFound
	}
	c.Ok = c.CashCents == c.ExpectedCents
	return c, err
}
