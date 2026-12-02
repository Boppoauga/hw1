package main

// users.go: chiede al servizio users se un utente esiste (GET idempotente, con timeout e retry).

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"time"
)

var ErrUsersUnavailable = errors.New("users service unavailable")

type UsersClient struct {
	BaseURL  string
	Timeout  time.Duration
	Attempts int
}

func (c *UsersClient) Exists(ctx context.Context, email, requestID string) (bool, error) {
	client := &http.Client{Timeout: c.Timeout}
	for attempt := 1; attempt <= c.Attempts; attempt++ {
		req, _ := http.NewRequestWithContext(ctx, http.MethodGet,
			fmt.Sprintf("%s/users/%s", c.BaseURL, url.PathEscape(email)), nil)
		req.Header.Set("X-Request-ID", requestID)
		resp, err := client.Do(req)
		if err == nil {
			resp.Body.Close()
			switch {
			case resp.StatusCode == http.StatusOK:
				return true, nil
			case resp.StatusCode == http.StatusNotFound:
				return false, nil
			case resp.StatusCode < 500:
				return false, fmt.Errorf("users answered %d", resp.StatusCode)
			}
		}
		// errore di rete, timeout o 5xx: si riprova con una pausa crescente (backoff)
		if attempt < c.Attempts {
			time.Sleep(time.Duration(attempt) * 200 * time.Millisecond)
		}
	}
	return false, ErrUsersUnavailable
}
