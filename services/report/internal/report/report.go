// Package report implements the citizen-facing reporting service: report
// intake, tracking codes, local persistence, and sync to the Admin API.
package report

import (
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"strings"
	"time"
)

// Report is a single citizen submission.
type Report struct {
	ID               string    `json:"id"`
	TrackingCodeHash string    `json:"tracking_code_hash"`
	Category         string    `json:"category"`
	SubjectHandles   []string  `json:"subject_handles"`
	SubjectURLs      []string  `json:"subject_urls"`
	Description      string    `json:"description"`
	Region           string    `json:"region"`
	ContactEnc       string    `json:"contact_enc,omitempty"`
	Language         string    `json:"language"`
	ReceivedAt       time.Time `json:"received_at"`
	Synced           bool      `json:"synced"`
}

// Submission is the payload accepted from citizens.
type Submission struct {
	Category string   `json:"category"`
	Handles  []string `json:"handles"`
	URLs     []string `json:"urls"`
	Describe string   `json:"description"`
	Region   string   `json:"region"`
	Contact  string   `json:"contact"`
	Language string   `json:"language"`
	Honeypot string   `json:"website"` // must stay empty
}

var allowedCategories = map[string]bool{
	"storefront": true,
	"channel":    true,
	"group":      true,
	"other":      true,
}

// Validate checks the submission for required fields and sane values.
func (s *Submission) Validate() error {
	if s.Honeypot != "" {
		return fmt.Errorf("spam rejected")
	}
	if !allowedCategories[s.Category] {
		return fmt.Errorf("category must be one of storefront|channel|group|other")
	}
	if len(s.Handles) == 0 && len(s.URLs) == 0 {
		return fmt.Errorf("at least one handle or URL is required")
	}
	if len(s.Describe) > 4000 {
		return fmt.Errorf("description too long (max 4000 chars)")
	}
	for _, h := range s.Handles {
		h = strings.TrimPrefix(strings.TrimSpace(h), "@")
		if len(h) < 4 || len(h) > 32 {
			return fmt.Errorf("invalid handle %q", h)
		}
	}
	return nil
}

// NewTrackingCode returns a human-readable tracking code and its SHA-256 hash.
// Only the hash is persisted; the code is shown to the citizen once.
func NewTrackingCode() (code, hash string, err error) {
	b := make([]byte, 8)
	if _, err := rand.Read(b); err != nil {
		return "", "", err
	}
	raw := strings.ToUpper(hex.EncodeToString(b))
	code = raw[:4] + "-" + raw[4:8] + "-" + raw[8:12] + "-" + raw[12:]
	sum := sha256.Sum256([]byte(code))
	return code, hex.EncodeToString(sum[:]), nil
}

func newID() string {
	b := make([]byte, 12)
	_, _ = rand.Read(b)
	return "rpt-" + hex.EncodeToString(b)
}

// FromSubmission builds a Report. contactEnc is pre-encrypted ciphertext (or "").
func FromSubmission(s *Submission, trackingHash, contactEnc string) *Report {
	handles := make([]string, 0, len(s.Handles))
	for _, h := range s.Handles {
		handles = append(handles, strings.TrimPrefix(strings.TrimSpace(h), "@"))
	}
	urls := make([]string, 0, len(s.URLs))
	for _, u := range s.URLs {
		u = strings.TrimSpace(u)
		if u != "" {
			urls = append(urls, u)
		}
	}
	return &Report{
		ID:               newID(),
		TrackingCodeHash: trackingHash,
		Category:         s.Category,
		SubjectHandles:   handles,
		SubjectURLs:      urls,
		Description:      strings.TrimSpace(s.Describe),
		Region:           strings.TrimSpace(s.Region),
		ContactEnc:       contactEnc,
		Language:         s.Language,
		ReceivedAt:       time.Now().UTC(),
	}
}
