// portfolio: tiene cash e posizioni di ogni utente.
//   - gRPC (porta 50051, solo sulla rete interna): ApplyOrder, chiamato da orders
//   - HTTP (porta 8000): aprire e leggere un portafoglio, per il client
package main

import (
	"context"
	"log/slog"
	"net"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"google.golang.org/grpc"

	pb "github.com/Boppoauga/hw1/portfolio/gen/portfoliov1"
)

type ctxKey struct{}

func withLogger(ctx context.Context, l *slog.Logger) context.Context {
	return context.WithValue(ctx, ctxKey{}, l)
}

func loggerFrom(ctx context.Context) *slog.Logger {
	if l, ok := ctx.Value(ctxKey{}).(*slog.Logger); ok {
		return l
	}
	return slog.Default()
}

func env(key, def string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return def
}

// healthcheck: l'immagine distroless non ha shell ne' curl, quindi il binario stesso
// fa da sonda per il HEALTHCHECK di Docker Compose (`/portfolio healthcheck`).
func healthcheck() {
	c := http.Client{Timeout: 2 * time.Second}
	resp, err := c.Get("http://127.0.0.1:8000/health")
	if err != nil || resp.StatusCode != http.StatusOK {
		os.Exit(1)
	}
	os.Exit(0)
}

func main() {
	if len(os.Args) > 1 && os.Args[1] == "healthcheck" {
		healthcheck()
	}
	log := slog.New(slog.NewTextHandler(os.Stdout, nil)).With("service", "portfolio")
	slog.SetDefault(log)
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()

	// configurazione dall'ambiente; il pool limita le connessioni al database
	cfg, err := pgxpool.ParseConfig(env("DATABASE_URL", "postgres://app:app@localhost:5432/portfolio"))
	if err != nil {
		log.Error("bad DATABASE_URL", "err", err)
		os.Exit(1)
	}
	cfg.MaxConns = 10
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		log.Error("database", "err", err)
		os.Exit(1)
	}
	defer pool.Close()

	store := &Store{pool: pool}
	if err := store.Migrate(ctx); err != nil {
		log.Error("migration failed", "err", err) // exit 1: Docker lo riavvia (restart: on-failure)
		os.Exit(1)
	}

	// gRPC
	lis, err := net.Listen("tcp", ":"+env("GRPC_PORT", "50051"))
	if err != nil {
		log.Error("grpc listen", "err", err)
		os.Exit(1)
	}
	gs := grpc.NewServer(grpc.UnaryInterceptor(requestIDInterceptor(log)))
	pb.RegisterPortfolioServer(gs, &grpcServer{store: store})
	go gs.Serve(lis)

	// HTTP
	users := &UsersClient{BaseURL: env("USERS_URL", "http://users:8000"), Timeout: 2 * time.Second, Attempts: 3}
	hs := &http.Server{Addr: ":" + env("HTTP_PORT", "8000"),
		Handler: (&httpAPI{store: store, users: users, log: log}).routes()}
	go hs.ListenAndServe()
	log.Info("started", "grpc", lis.Addr().String(), "http", hs.Addr)

	// docker stop manda SIGTERM: finiamo le richieste in corso e usciamo con codice 0
	<-ctx.Done()
	log.Info("shutting down")
	gs.GracefulStop()
	shutdownCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	hs.Shutdown(shutdownCtx)
}
