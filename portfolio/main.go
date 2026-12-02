// portfolio: per ora solo /health su HTTP; il server gRPC arriva sabato.
package main

import (
	"context"
	"log/slog"
	"net/http"
	"os"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
)

func main() {
	logger := slog.New(slog.NewTextHandler(os.Stdout, nil)).With("service", "portfolio")

	// configurazione nell'ambiente, come nei servizi Python
	dbURL := os.Getenv("DATABASE_URL")
	pool, err := pgxpool.New(context.Background(), dbURL)
	if err != nil {
		logger.Error("bad DATABASE_URL", "err", err)
		os.Exit(1)
	}
	defer pool.Close()

	http.HandleFunc("GET /health", func(w http.ResponseWriter, r *http.Request) {
		rid := r.Header.Get("X-Request-ID")
		if rid == "" {
			rid = uuid.NewString()
		}
		w.Header().Set("X-Request-ID", rid)
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		if err := pool.Ping(ctx); err != nil {
			logger.Error("database unreachable", "request_id", rid, "err", err)
			http.Error(w, `{"detail":"database unreachable"}`, http.StatusServiceUnavailable)
			return
		}
		logger.Info("health ok", "request_id", rid)
		w.Header().Set("Content-Type", "application/json")
		w.Write([]byte(`{"service":"portfolio","status":"ok"}`))
	})

	logger.Info("started", "http", ":8000")
	if err := http.ListenAndServe(":8000", nil); err != nil {
		logger.Error("server stopped", "err", err)
		os.Exit(1)
	}
}
