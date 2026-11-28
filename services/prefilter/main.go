// Command prefilter is a cheap existence-check service for Telegram
// handles: it fetches the public t.me page and looks for the
// tgme_page_title marker the same way the Python ExistencePrefilter
// does. Stdlib only.
package main

import (
	"context"
	"encoding/json"
	"io"
	"log"
	"net/http"
	"os"
	"regexp"
	"sync"
	"time"
)

var existsRe = regexp.MustCompile(`tgme_page_title`)

type Checker struct {
	client *http.Client
	sem    chan struct{}
	base   string
}

func NewChecker(concurrency int, baseURL string, timeout time.Duration) *Checker {
	return &Checker{
		client: &http.Client{Timeout: timeout},
		sem:    make(chan struct{}, concurrency),
		base:   baseURL,
	}
}

// Check reports whether the handle's public t.me page exists.
func (c *Checker) Check(ctx context.Context, handle string) bool {
	c.sem <- struct{}{}
	defer func() { <-c.sem }()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, c.base+handle, nil)
	if err != nil {
		return false
	}
	resp, err := c.client.Do(req)
	if err != nil {
		return false
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return false
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return false
	}
	return existsRe.Match(body)
}

type batchRequest struct {
	Handles []string `json:"handles"`
}

type result struct {
	Handle string `json:"handle"`
	Exists bool   `json:"exists"`
}

func main() {
	addr := getenv("PREFILTER_ADDR", ":8088")
	base := getenv("TME_BASE", "https://t.me/")
	timeout := 10 * time.Second
	if v := getenv("CHECK_TIMEOUT", ""); v != "" {
		if d, err := time.ParseDuration(v); err == nil {
			timeout = d
		}
	}
	checker := NewChecker(200, base, timeout)

	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, map[string]bool{"ok": true})
	})
	mux.HandleFunc("GET /check", func(w http.ResponseWriter, r *http.Request) {
		h := r.URL.Query().Get("handle")
		if h == "" {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "handle required"})
			return
		}
		writeJSON(w, http.StatusOK, result{Handle: h, Exists: checker.Check(r.Context(), h)})
	})
	mux.HandleFunc("POST /batch", func(w http.ResponseWriter, r *http.Request) {
		var req batchRequest
		if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<20)).Decode(&req); err != nil {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid JSON"})
			return
		}
		if len(req.Handles) == 0 || len(req.Handles) > 5000 {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "handles 1..5000"})
			return
		}
		out := make([]result, len(req.Handles))
		var wg sync.WaitGroup
		for i, h := range req.Handles {
			wg.Add(1)
			go func(i int, h string) {
				defer wg.Done()
				out[i] = result{Handle: h, Exists: checker.Check(r.Context(), h)}
			}(i, h)
		}
		wg.Wait()
		writeJSON(w, http.StatusOK, out)
	})

	log.Printf("sentinel-prefilter listening on %s (base=%s)", addr, base)
	log.Fatal(http.ListenAndServe(addr, mux))
}

func getenv(k, def string) string {
	if v := os.Getenv(k); v != "" {
		return v
	}
	return def
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}
