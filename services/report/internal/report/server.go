package report

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"html/template"
	"log"
	"net"
	"net/http"
	"strings"
	"sync"
	"time"
)

// Server serves the citizen reporting UI and API.
type Server struct {
	store      *Store
	contactKey string
	corsOrigin string
	mux        *http.ServeMux
	rl         *rateLimiter
}

// NewServer builds the HTTP handler tree. corsOrigin, if non-empty, is
// emitted as Access-Control-Allow-Origin on /api/* responses so the
// static front page may call the track endpoint cross-origin.
func NewServer(store *Store, contactKey string, corsOrigin ...string) *Server {
	s := &Server{
		store:      store,
		contactKey: contactKey,
		mux:        http.NewServeMux(),
		rl:         newRateLimiter(5, time.Minute), // 5 submissions/min/IP
	}
	if len(corsOrigin) > 0 {
		s.corsOrigin = corsOrigin[0]
	}
	s.mux.HandleFunc("GET /{$}", s.handleForm)
	s.mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, map[string]any{"ok": true, "reports": store.Count()})
	})
	s.mux.HandleFunc("POST /api/reports", s.handleSubmit)
	s.mux.HandleFunc("GET /api/track", s.handleTrack)
	return s
}

// Handler returns the root http.Handler.
func (s *Server) Handler() http.Handler {
	if s.corsOrigin == "" {
		return s.mux
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasPrefix(r.URL.Path, "/api/") {
			w.Header().Set("Access-Control-Allow-Origin", s.corsOrigin)
			w.Header().Set("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
			w.Header().Set("Access-Control-Allow-Headers", "Content-Type")
			if r.Method == http.MethodOptions {
				w.WriteHeader(http.StatusNoContent)
				return
			}
		}
		s.mux.ServeHTTP(w, r)
	})
}

func (s *Server) handleForm(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	if err := formTemplate.Execute(w, nil); err != nil {
		log.Printf("render form: %v", err)
	}
}

func (s *Server) handleSubmit(w http.ResponseWriter, r *http.Request) {
	ip, _, _ := net.SplitHostPort(r.RemoteAddr)
	if ip == "" {
		ip = r.RemoteAddr
	}
	if !s.rl.allow(ip) {
		writeJSON(w, http.StatusTooManyRequests, map[string]string{"error": "rate limited"})
		return
	}
	var sub Submission
	ct := r.Header.Get("Content-Type")
	if strings.Contains(ct, "application/json") {
		if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<20)).Decode(&sub); err != nil {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid JSON"})
			return
		}
	} else {
		if err := r.ParseForm(); err != nil {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid form"})
			return
		}
		sub = Submission{
			Category: r.FormValue("category"),
			Handles:  strings.FieldsFunc(r.FormValue("handles"), func(c rune) bool { return c == ',' || c == ' ' || c == '\n' }),
			URLs:     strings.FieldsFunc(r.FormValue("urls"), func(c rune) bool { return c == ',' || c == ' ' || c == '\n' }),
			Describe: r.FormValue("description"),
			Region:   r.FormValue("region"),
			Contact:  r.FormValue("contact"),
			Language: r.FormValue("language"),
			Honeypot: r.FormValue("website"),
		}
	}
	if err := sub.Validate(); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
		return
	}
	code, hash, err := NewTrackingCode()
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "tracking code failed"})
		return
	}
	contactEnc, err := EncryptContact(sub.Contact, s.contactKey)
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
		return
	}
	rep := FromSubmission(&sub, hash, contactEnc)
	if err := s.store.Add(rep); err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "persist failed"})
		return
	}
	writeJSON(w, http.StatusCreated, map[string]string{
		"id":            rep.ID,
		"tracking_code": code,
	})
}

func (s *Server) handleTrack(w http.ResponseWriter, r *http.Request) {
	code := strings.TrimSpace(r.URL.Query().Get("code"))
	if code == "" {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "code required"})
		return
	}
	sum := sha256.Sum256([]byte(code))
	rep := s.store.FindByTrackingHash(hex.EncodeToString(sum[:]))
	if rep == nil {
		writeJSON(w, http.StatusNotFound, map[string]string{"error": "not found"})
		return
	}
	status := "received"
	if rep.Synced {
		status = "under_review"
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"id":          rep.ID,
		"status":      status,
		"received_at": rep.ReceivedAt,
	})
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

// rateLimiter is a per-IP sliding-window counter.
type rateLimiter struct {
	mu      sync.Mutex
	limit   int
	window  time.Duration
	entries map[string][]time.Time
}

func newRateLimiter(limit int, window time.Duration) *rateLimiter {
	return &rateLimiter{limit: limit, window: window, entries: map[string][]time.Time{}}
}

func (r *rateLimiter) allow(key string) bool {
	r.mu.Lock()
	defer r.mu.Unlock()
	cutoff := time.Now().Add(-r.window)
	kept := r.entries[key][:0]
	for _, t := range r.entries[key] {
		if t.After(cutoff) {
			kept = append(kept, t)
		}
	}
	if len(kept) >= r.limit {
		r.entries[key] = kept
		return false
	}
	r.entries[key] = append(kept, time.Now())
	return true
}

var formTemplate = template.Must(template.New("form").Parse(`<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sentinel — Report a storefront</title>
<style>
body{font-family:system-ui,sans-serif;max-width:640px;margin:2rem auto;padding:0 1rem;color:#1a1a2e}
h1{font-size:1.4rem}label{display:block;margin:.8rem 0 .2rem;font-weight:600}
input,select,textarea{width:100%;padding:.5rem;border:1px solid #ccc;border-radius:4px;box-sizing:border-box}
button{margin-top:1rem;padding:.6rem 1.4rem;background:#1a4a8a;color:#fff;border:0;border-radius:4px;cursor:pointer}
.hp{position:absolute;left:-9999px}
.notice{background:#eef4ff;padding:.8rem;border-radius:4px;font-size:.9rem}
#result{margin-top:1rem}
</style>
</head>
<body>
<h1>Report a suspicious Telegram storefront</h1>
<p class="notice">Reports go to an authorized investigative team. You will receive a
tracking code — save it to check your report status. Do not include personal
information in the description.</p>
<form id="f">
<label for="cat">Category</label>
<select id="cat" name="category">
<option value="storefront">Bot storefront</option>
<option value="channel">Channel</option>
<option value="group">Group</option>
<option value="other">Other</option>
</select>
<label for="handles">Telegram handle(s)</label>
<input id="handles" name="handles" placeholder="@example_bot">
<label for="urls">Or URL(s)</label>
<input id="urls" name="urls" placeholder="https://t.me/example_bot">
<label for="desc">Description</label>
<textarea id="desc" name="description" rows="4"></textarea>
<label for="region">Region (optional)</label>
<input id="region" name="region">
<label for="contact">Contact (optional, encrypted)</label>
<input id="contact" name="contact">
<input class="hp" name="website" tabindex="-1" autocomplete="off">
<button type="submit">Submit report</button>
</form>
<div id="result"></div>
<script>
document.getElementById('f').addEventListener('submit', async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  const res = await fetch('/api/reports', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      category: f.get('category'),
      handles: f.get('handles').split(/[\s,]+/).filter(Boolean),
      urls: f.get('urls').split(/[\s,]+/).filter(Boolean),
      description: f.get('description'),
      region: f.get('region'),
      contact: f.get('contact'),
      website: f.get('website'),
    }),
  });
  const j = await res.json();
  const el = document.getElementById('result');
  if (res.ok) {
    el.innerHTML = '<p class="notice"><b>Report received.</b> Tracking code: <code>' +
      j.tracking_code + '</code></p>';
    e.target.reset();
  } else {
    el.innerHTML = '<p style="color:#a33">' + (j.error || 'submission failed') + '</p>';
  }
});
</script>
</body>
</html>`))
