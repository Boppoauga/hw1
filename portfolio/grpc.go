package main

// grpc.go: il server gRPC chiamato da orders.

import (
	"context"
	"log/slog"
	"regexp"
	"strings"
	"time"

	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"

	pb "github.com/Boppoauga/hw1/portfolio/gen/portfoliov1"
)

type grpcServer struct {
	pb.UnimplementedPortfolioServer
	store *Store
}

var dateRe = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)

func (s *grpcServer) ApplyOrder(ctx context.Context, req *pb.ApplyOrderRequest) (*pb.ApplyOrderResponse, error) {
	log := loggerFrom(ctx)

	// richiesta malformata: InvalidArgument, che il client non deve ritentare
	side := map[pb.Side]string{pb.Side_BUY: "BUY", pb.Side_SELL: "SELL"}[req.GetSide()]
	switch {
	case req.GetOrderId() == "", req.GetUserEmail() == "", req.GetSymbol() == "":
		return nil, status.Error(codes.InvalidArgument, "order_id, user_email and symbol are required")
	case side == "":
		return nil, status.Error(codes.InvalidArgument, "side must be BUY or SELL")
	case req.GetQuantity() <= 0 || req.GetPriceCents() <= 0:
		return nil, status.Error(codes.InvalidArgument, "quantity and price_cents must be positive")
	case !dateRe.MatchString(req.GetPriceDate()):
		return nil, status.Error(codes.InvalidArgument, "price_date must be YYYY-MM-DD")
	}

	res, err := s.store.Apply(ctx, Order{
		ID: req.GetOrderId(), Email: strings.ToLower(req.GetUserEmail()), Symbol: strings.ToUpper(req.GetSymbol()),
		Side: side, Quantity: req.GetQuantity(), PriceCents: req.GetPriceCents(), PriceDate: req.GetPriceDate(),
	})
	if err != nil {
		log.Error("apply failed", "order_id", req.GetOrderId(), "err", err)
		// Unavailable: il client puo' ritentare, tanto ApplyOrder e' idempotente su order_id
		return nil, status.Error(codes.Unavailable, "database error")
	}
	log.Info("order applied", "order_id", req.GetOrderId(), "outcome", res.Outcome,
		"duplicate", res.Duplicate, "cash_after", res.CashAfter, "position", res.Position)
	return &pb.ApplyOrderResponse{
		Outcome:   pb.Outcome(pb.Outcome_value[res.Outcome]),
		CashCents: res.CashAfter,
		Position:  res.Position,
		Duplicate: res.Duplicate,
	}, nil
}

// requestIDInterceptor legge x-request-id dai metadata gRPC (l'equivalente degli header HTTP)
// e mette nel contesto un logger che lo scrive in ogni riga.
func requestIDInterceptor(base *slog.Logger) grpc.UnaryServerInterceptor {
	return func(ctx context.Context, req any, info *grpc.UnaryServerInfo, handler grpc.UnaryHandler) (any, error) {
		rid := "-"
		if md, ok := metadata.FromIncomingContext(ctx); ok && len(md.Get("x-request-id")) > 0 {
			rid = md.Get("x-request-id")[0]
		}
		log := base.With("request_id", rid)
		start := time.Now()
		resp, err := handler(withLogger(ctx, log), req)
		log.Info("grpc", "method", info.FullMethod, "code", status.Code(err).String(),
			"ms", time.Since(start).Milliseconds())
		return resp, err
	}
}
