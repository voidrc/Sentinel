package report

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"time"
)

// Syncer pushes pending reports to the Admin API on an interval.
type Syncer struct {
	store    *Store
	adminURL string
	token    string
	interval time.Duration
	client   *http.Client
	MaxBatch int
}

// NewSyncer builds a Syncer. If adminURL or token is empty, Sync is a no-op.
func NewSyncer(store *Store, adminURL, token string, interval time.Duration) *Syncer {
	return &Syncer{
		store:    store,
		adminURL: adminURL,
		token:    token,
		interval: interval,
		client:   &http.Client{Timeout: 15 * time.Second},
		MaxBatch: 50,
	}
}

// Run syncs until ctx is cancelled.
func (s *Syncer) Run(ctx context.Context) {
	if s.adminURL == "" || s.token == "" {
		log.Println("sync disabled: ADMIN_API_URL or INTERNAL_TOKEN unset")
		return
	}
	t := time.NewTicker(s.interval)
	defer t.Stop()
	for {
		if err := s.Sync(ctx); err != nil {
			log.Printf("sync error: %v", err)
		}
		select {
		case <-ctx.Done():
			return
		case <-t.C:
		}
	}
}

type syncPayload struct {
	ExternalID       string   `json:"external_id"`
	TrackingCodeHash string   `json:"tracking_code_hash"`
	Language         string   `json:"language,omitempty"`
	Category         string   `json:"category,omitempty"`
	SubjectHandles   []string `json:"subject_handles"`
	SubjectURLs      []string `json:"subject_urls"`
	Description      string   `json:"description,omitempty"`
	Region           string   `json:"region,omitempty"`
	ContactEnc       string   `json:"contact_enc,omitempty"`
}

// Sync pushes one batch of pending reports. Exported for tests.
func (s *Syncer) Sync(ctx context.Context) error {
	if s.adminURL == "" || s.token == "" {
		return nil
	}
	pending := s.store.Pending()
	if len(pending) > s.MaxBatch {
		pending = pending[:s.MaxBatch]
	}
	for _, r := range pending {
		if err := s.push(ctx, r); err != nil {
			return err // stop on first failure; retry next tick
		}
		if err := s.store.MarkSynced(r.ID); err != nil {
			return err
		}
	}
	return nil
}

func (s *Syncer) push(ctx context.Context, r *Report) error {
	body, err := json.Marshal(syncPayload{
		ExternalID:       r.ID,
		TrackingCodeHash: r.TrackingCodeHash,
		Language:         r.Language,
		Category:         r.Category,
		SubjectHandles:   r.SubjectHandles,
		SubjectURLs:      r.SubjectURLs,
		Description:      r.Description,
		Region:           r.Region,
		ContactEnc:       r.ContactEnc,
	})
	if err != nil {
		return err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost,
		s.adminURL+"/api/internal/reports", bytes.NewReader(body))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-Internal-Token", s.token)
	resp, err := s.client.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK && resp.StatusCode != http.StatusCreated {
		return fmt.Errorf("admin api returned %s", resp.Status)
	}
	return nil
}
