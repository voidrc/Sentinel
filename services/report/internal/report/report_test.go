package report

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"
)

func TestValidate(t *testing.T) {
	cases := []struct {
		name string
		sub  Submission
		ok   bool
	}{
		{"valid handle", Submission{Category: "storefront", Handles: []string{"@shopbot"}}, true},
		{"valid url", Submission{Category: "channel", URLs: []string{"https://t.me/x"}}, true},
		{"honeypot filled", Submission{Category: "storefront", Handles: []string{"@shopbot"}, Honeypot: "x"}, false},
		{"no subject", Submission{Category: "storefront"}, false},
		{"bad category", Submission{Category: "nope", Handles: []string{"@shopbot"}}, false},
		{"short handle", Submission{Category: "storefront", Handles: []string{"@ab"}}, false},
	}
	for _, c := range cases {
		err := c.sub.Validate()
		if c.ok && err != nil {
			t.Errorf("%s: expected ok, got %v", c.name, err)
		}
		if !c.ok && err == nil {
			t.Errorf("%s: expected error", c.name)
		}
	}
}

func TestTrackingCode(t *testing.T) {
	code, hash, err := NewTrackingCode()
	if err != nil {
		t.Fatal(err)
	}
	if len(code) != 19 || !strings.Contains(code, "-") {
		t.Fatalf("bad code format: %q", code)
	}
	sum := sha256.Sum256([]byte(code))
	if hash != hex.EncodeToString(sum[:]) {
		t.Fatal("hash mismatch")
	}
	c2, _, _ := NewTrackingCode()
	if c2 == code {
		t.Fatal("codes not unique")
	}
}

func TestEncryptContact(t *testing.T) {
	if enc, _ := EncryptContact("", "key"); enc != "" {
		t.Fatal("empty contact should give empty ciphertext")
	}
	if _, err := EncryptContact("me@x", ""); err == nil {
		t.Fatal("expected error without key")
	}
	enc, err := EncryptContact("me@x", "key")
	if err != nil || enc == "" {
		t.Fatalf("encrypt failed: %v", err)
	}
}

func TestStoreRoundtrip(t *testing.T) {
	path := filepath.Join(t.TempDir(), "reports.jsonl")
	st, err := OpenStore(path)
	if err != nil {
		t.Fatal(err)
	}
	r := FromSubmission(&Submission{Category: "storefront", Handles: []string{"@shopbot"}}, "hash1", "")
	if err := st.Add(r); err != nil {
		t.Fatal(err)
	}
	st2, err := OpenStore(path)
	if err != nil {
		t.Fatal(err)
	}
	if st2.Count() != 1 || len(st2.Pending()) != 1 {
		t.Fatal("roundtrip failed")
	}
	if err := st2.MarkSynced(r.ID); err != nil {
		t.Fatal(err)
	}
	if len(st2.Pending()) != 0 {
		t.Fatal("mark synced failed")
	}
	if st2.FindByTrackingHash("hash1") == nil {
		t.Fatal("find by hash failed")
	}
}

func TestSubmitAndTrack(t *testing.T) {
	st, _ := OpenStore(filepath.Join(t.TempDir(), "r.jsonl"))
	srv := NewServer(st, "key")
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	body := `{"category":"storefront","handles":["@shopbot"],"description":"sells stuff","contact":"me@x"}`
	resp, err := http.Post(ts.URL+"/api/reports", "application/json", strings.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	if resp.StatusCode != http.StatusCreated {
		t.Fatalf("expected 201, got %d", resp.StatusCode)
	}
	var out struct {
		ID           string `json:"id"`
		TrackingCode string `json:"tracking_code"`
	}
	_ = json.NewDecoder(resp.Body).Decode(&out)
	resp.Body.Close()
	if out.TrackingCode == "" {
		t.Fatal("no tracking code")
	}
	if st.Pending()[0].ContactEnc == "" {
		t.Fatal("contact not encrypted")
	}

	resp2, err := http.Get(ts.URL + "/api/track?code=" + out.TrackingCode)
	if err != nil {
		t.Fatal(err)
	}
	defer resp2.Body.Close()
	if resp2.StatusCode != http.StatusOK {
		t.Fatalf("track failed: %d", resp2.StatusCode)
	}
}

func TestSubmitValidationAndRateLimit(t *testing.T) {
	st, _ := OpenStore(filepath.Join(t.TempDir(), "r.jsonl"))
	srv := NewServer(st, "")
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	// honeypot
	resp, _ := http.Post(ts.URL+"/api/reports", "application/json",
		strings.NewReader(`{"category":"storefront","handles":["@shopbot"],"website":"spam"}`))
	resp.Body.Close()
	if resp.StatusCode != http.StatusBadRequest {
		t.Fatal("honeypot not rejected")
	}
	// exhaust rate limit (5/min)
	for i := 0; i < 5; i++ {
		r, _ := http.Post(ts.URL+"/api/reports", "application/json",
			strings.NewReader(`{"category":"storefront","handles":["@shopbot"]}`))
		r.Body.Close()
	}
	r, err := http.Post(ts.URL+"/api/reports", "application/json",
		strings.NewReader(`{"category":"storefront","handles":["@shopbot"]}`))
	if err != nil {
		t.Fatal(err)
	}
	defer r.Body.Close()
	if r.StatusCode != http.StatusTooManyRequests {
		t.Fatalf("expected 429, got %d", r.StatusCode)
	}
}

func TestSyncer(t *testing.T) {
	var got []syncPayload
	var gotToken string
	admin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		gotToken = r.Header.Get("X-Internal-Token")
		var p syncPayload
		_ = json.NewDecoder(r.Body).Decode(&p)
		got = append(got, p)
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"id":"x","status":"received"}`))
	}))
	defer admin.Close()

	st, _ := OpenStore(filepath.Join(t.TempDir(), "r.jsonl"))
	r := FromSubmission(&Submission{
		Category: "storefront", Handles: []string{"@shopbot"}, Describe: "d",
	}, "hash1", "enc")
	_ = st.Add(r)

	sy := NewSyncer(st, admin.URL, "tok123", 0)
	if err := sy.Sync(t.Context()); err != nil {
		t.Fatal(err)
	}
	if len(got) != 1 || got[0].ExternalID != r.ID || gotToken != "tok123" {
		t.Fatalf("bad sync: %+v token=%q", got, gotToken)
	}
	if len(st.Pending()) != 0 {
		t.Fatal("report not marked synced")
	}
}
