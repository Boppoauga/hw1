package main

// http.go: l'API per il client (curl): aprire e leggere un portafoglio.

import (
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"strings"
	"time"

	"github.com/google/uuid"
)

type httpAPI struct {
	store *Store
	users *UsersClient
	log   *slog.Logger
}

func (a *httpAPI) routes() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("POST /portfolios/{email}", a.open)
	mux.HandleFunc("GET /portfolios/{email}", a.get)
	mux.HandleFunc("GET /portfolios/{email}/check", a.check)
	mux.HandleFunc("GET /health", a.health)
	return a.withRequestID(mux)
}

// POST /portfolios/{email}: 201 se aperto ora, 200 se esisteva gia' (idempotente),
// 404 se l'utente non esiste, 503 se users non risponde.
func (a *httpAPI) open(w http.ResponseWriter, r *http.Request) {
	email := strings.ToLower(r.PathValue("email"))
	exists, err := a.users.Exists(r.Context(), email, requestID(r))
	if errors.Is(err, ErrUsersUnavailable) {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"detail": "users service unavailable"})
		return
	}
	if err != nil {
		a.fail(w, r, err)
		return
	}
	if !exists {
		writeJSON(w, http.StatusNotFound, map[string]string{"detail": "unknown user"})
		return
	}
	created, err := a.store.Open(r.Context(), email)
	if err != nil {
		a.fail(w, r, err)
		return
	}
	p, err := a.store.Get(r.Context(), email)
	if err != nil {
		a.fail(w, r, err)
		return
	}
	code := http.StatusOK
	if created {
		code = http.StatusCreated
	}
	writeJSON(w, code, p)
}

func (a *httpAPI) get(w http.ResponseWriter, r *http.Request) {
	p, err := a.store.Get(r.Context(), strings.ToLower(r.PathValue("email")))
	if errors.Is(err, ErrNotFound) {
		writeJSON(w, http.StatusNotFound, map[string]string{"detail": "portfolio not found"})
		return
	}
	if err != nil {
		a.fail(w, r, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

// GET /portfolios/{email}/check: verifica l'invariante di conservazione del cash.
func (a *httpAPI) check(w http.ResponseWriter, r *http.Request) {
	c, err := a.store.Check(r.Context(), strings.ToLower(r.PathValue("email")))
	if errors.Is(err, ErrNotFound) {
		writeJSON(w, http.StatusNotFound, map[string]string{"detail": "portfolio not found"})
		return
	}
	if err != nil {
		a.fail(w, r, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (a *httpAPI) health(w http.ResponseWriter, r *http.Request) {
	if err := a.store.pool.Ping(r.Context()); err != nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"detail": "database unreachable"})
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"service": "portfolio", "status": "ok"})
}

func (a *httpAPI) fail(w http.ResponseWriter, r *http.Request, err error) {
	loggerFrom(r.Context()).Error("request failed", "err", err)
	writeJSON(w, http.StatusServiceUnavailable, map[string]string{"detail": "temporarily unavailable"})
}

// withRequestID: come il middleware dei servizi Python.
func (a *httpAPI) withRequestID(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		rid := r.Header.Get("X-Request-ID")
		if rid == "" {
			rid = uuid.NewString()
			r.Header.Set("X-Request-ID", rid)
		}
		w.Header().Set("X-Request-ID", rid)
		log := a.log.With("request_id", rid)
		rec := &statusRecorder{ResponseWriter: w, code: 200}
		start := time.Now()
		next.ServeHTTP(rec, r.WithContext(withLogger(r.Context(), log)))
		log.Info("http", "method", r.Method, "path", r.URL.Path, "status", rec.code,
			"ms", time.Since(start).Milliseconds())
	})
}

type statusRecorder struct {
	http.ResponseWriter
	code int
}

func (s *statusRecorder) WriteHeader(code int) { s.code = code; s.ResponseWriter.WriteHeader(code) }

func requestID(r *http.Request) string { return r.Header.Get("X-Request-ID") }

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	json.NewEncoder(w).Encode(v)
}
