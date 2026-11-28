package main

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func fakeTME(t *testing.T) *httptest.Server {
	t.Helper()
	return httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, "/existsbot") {
			_, _ = w.Write([]byte(`<html><div class="tgme_page_title">x</div></html>`))
			return
		}
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte(`<html><body>not found</body></html>`))
	}))
}

func TestCheck(t *testing.T) {
	ts := fakeTME(t)
	defer ts.Close()
	c := NewChecker(4, ts.URL+"/", 5*time.Second)
	if !c.Check(context.Background(), "existsbot") {
		t.Fatal("expected exists")
	}
	if c.Check(context.Background(), "missingbot") {
		t.Fatal("expected not exists")
	}
}

func TestBatchEndpoint(t *testing.T) {
	ts := fakeTME(t)
	defer ts.Close()
	// start the real server pointed at the fake t.me
	checker := NewChecker(4, ts.URL+"/", 5*time.Second)
	mux := http.NewServeMux()
	mux.HandleFunc("POST /batch", func(w http.ResponseWriter, r *http.Request) {
		var req batchRequest
		_ = json.NewDecoder(r.Body).Decode(&req)
		out := make([]result, len(req.Handles))
		for i, h := range req.Handles {
			out[i] = result{Handle: h, Exists: checker.Check(r.Context(), h)}
		}
		writeJSON(w, http.StatusOK, out)
	})
	srv := httptest.NewServer(mux)
	defer srv.Close()

	resp, err := http.Post(srv.URL+"/batch", "application/json",
		strings.NewReader(`{"handles":["existsbot","missingbot"]}`))
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	var got []result
	_ = json.NewDecoder(resp.Body).Decode(&got)
	if len(got) != 2 || !got[0].Exists || got[1].Exists {
		t.Fatalf("bad batch result: %+v", got)
	}
}
