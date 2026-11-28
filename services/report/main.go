// Command report is the citizen-facing Sentinel reporting service.
package main

import (
	"context"
	"log"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"sentinel/report/internal/report"
)

func env(key, def string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return def
}

func main() {
	addr := env("REPORT_ADDR", ":8095")
	dbPath := env("REPORT_DB", "reports.jsonl")
	adminURL := env("ADMIN_API_URL", "")
	token := env("INTERNAL_TOKEN", "")
	contactKey := env("REPORT_CONTACT_KEY", "")
	syncInterval := 30 * time.Second
	if v := env("SYNC_INTERVAL", ""); v != "" {
		if d, err := time.ParseDuration(v); err == nil {
			syncInterval = d
		}
	}

	store, err := report.OpenStore(dbPath)
	if err != nil {
		log.Fatalf("open store: %v", err)
	}
	srv := report.NewServer(store, contactKey, env("REPORT_CORS_ORIGIN", "*"))

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	go report.NewSyncer(store, adminURL, token, syncInterval).Run(ctx)

	httpSrv := &http.Server{
		Addr:              addr,
		Handler:           srv.Handler(),
		ReadHeaderTimeout: 10 * time.Second,
	}
	go func() {
		<-ctx.Done()
		shutCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = httpSrv.Shutdown(shutCtx)
	}()

	log.Printf("sentinel-report listening on %s (db=%s)", addr, dbPath)
	if err := httpSrv.ListenAndServe(); err != http.ErrServerClosed {
		log.Fatalf("serve: %v", err)
	}
}
