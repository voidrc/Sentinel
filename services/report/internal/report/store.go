package report

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"
	"sync"
)

// Store is a JSONL file-backed report store. Safe for concurrent use.
type Store struct {
	mu      sync.Mutex
	path    string
	reports []*Report
}

// OpenStore loads (or creates) the JSONL store at path.
func OpenStore(path string) (*Store, error) {
	s := &Store{path: path}
	f, err := os.Open(path)
	if err != nil {
		if os.IsNotExist(err) {
			return s, nil
		}
		return nil, err
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 0, 1<<20), 1<<20)
	for sc.Scan() {
		var r Report
		if err := json.Unmarshal(sc.Bytes(), &r); err != nil {
			return nil, fmt.Errorf("store corrupt: %w", err)
		}
		s.reports = append(s.reports, &r)
	}
	return s, sc.Err()
}

// Add appends a report and persists the whole log.
func (s *Store) Add(r *Report) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.reports = append(s.reports, r)
	return s.flush()
}

// Pending returns reports not yet synced to the Admin API.
func (s *Store) Pending() []*Report {
	s.mu.Lock()
	defer s.mu.Unlock()
	var out []*Report
	for _, r := range s.reports {
		if !r.Synced {
			out = append(out, r)
		}
	}
	return out
}

// MarkSynced flags a report as synced and persists.
func (s *Store) MarkSynced(id string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, r := range s.reports {
		if r.ID == id {
			r.Synced = true
		}
	}
	return s.flush()
}

// FindByTrackingHash returns the report for a tracking-code hash, or nil.
func (s *Store) FindByTrackingHash(hash string) *Report {
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, r := range s.reports {
		if r.TrackingCodeHash == hash {
			return r
		}
	}
	return nil
}

// Count returns total stored reports.
func (s *Store) Count() int {
	s.mu.Lock()
	defer s.mu.Unlock()
	return len(s.reports)
}

func (s *Store) flush() error {
	tmp := s.path + ".tmp"
	f, err := os.Create(tmp)
	if err != nil {
		return err
	}
	w := bufio.NewWriter(f)
	for _, r := range s.reports {
		b, err := json.Marshal(r)
		if err != nil {
			f.Close()
			return err
		}
		if _, err := w.Write(append(b, '\n')); err != nil {
			f.Close()
			return err
		}
	}
	if err := w.Flush(); err != nil {
		f.Close()
		return err
	}
	if err := f.Close(); err != nil {
		return err
	}
	return os.Rename(tmp, s.path)
}
