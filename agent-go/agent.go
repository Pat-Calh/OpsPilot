// Command agent sends aggregate percentages to the isolated OpsPilot lab.
package main

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"math"
	rand2 "math/rand/v2"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"
)

const endpoint = "http://127.0.0.1:8010/api/v1/telemetry"
const interval = 15 * time.Second

var alias = regexp.MustCompile("^[a-z][a-z0-9-]{0,31}$")
var secret = regexp.MustCompile("^[A-Za-z0-9_-]{32,128}$")
var invalid = errors.New("invalid measurement")

type metrics struct {
	CPU    float64 `json:"cpu_pct"`
	Memory float64 `json:"memory_pct"`
	Disk   float64 `json:"disk_pct"`
}

// Create one UUID per observation. Reusing the encoded bytes on retries lets
// the Python API identify a lost receipt without counting the sample twice.
func payload(host string, m metrics, now time.Time) ([]byte, error) {
	if !alias.MatchString(host) {
		return nil, invalid
	}
	for _, v := range []float64{m.CPU, m.Memory, m.Disk} {
		if math.IsNaN(v) || v < 0 || v > 100 {
			return nil, invalid
		}
	}
	var id [16]byte
	if _, err := rand.Read(id[:]); err != nil {
		return nil, err
	}
	id[6] = id[6]&15 | 64
	id[8] = id[8]&63 | 128
	return json.Marshal(struct {
		Version  int    `json:"schema_version"`
		ID       string `json:"sample_id"`
		Host     string `json:"host_id"`
		Observed string `json:"observed_at"`
		metrics
	}{1, fmt.Sprintf("%x-%x-%x-%x-%x", id[:4], id[4:6], id[6:8], id[8:10], id[10:]), host, now.UTC().Format("2006-01-02T15:04:05.000000Z"), m})
}

func localClient() *http.Client {
	// A zero-value Transport ignores environment proxies. Never forward a token.
	return &http.Client{Transport: &http.Transport{DisableCompression: true}, Timeout: 3 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
}

func retryAfter(value string, now time.Time) time.Duration {
	value = strings.TrimSpace(value)
	if value != "" && strings.Trim(value, "0123456789") == "" {
		n, err := strconv.Atoi(value)
		if err != nil || n >= 15 {
			return interval
		}
		return time.Duration(n) * time.Second
	}
	if t, err := http.ParseTime(value); err == nil {
		return max(0, t.Sub(now))
	}
	return 0
}

func wait(ctx context.Context, d time.Duration) bool {
	select {
	case <-ctx.Done():
		return false
	case <-time.After(d):
		return true
	}
}

type agent struct {
	host, token string
	client      *http.Client
	sample      func(context.Context) (metrics, error)
	pause       func(context.Context, time.Duration) bool
}

// The parent deadline covers all attempts, including time spent waiting.
func (a agent) deliver(ctx context.Context, data []byte) string {
	for attempt := 0; attempt < 3; attempt++ {
		req, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, bytes.NewReader(data))
		if err != nil {
			return "configuration_error"
		}
		req.Header.Set("Authorization", "Bearer "+a.token)
		req.Header.Set("Content-Type", "application/json")
		resp, err := a.client.Do(req)
		delay := time.Second<<attempt + time.Duration(rand2.IntN(250))*time.Millisecond
		if err == nil {
			resp.Body.Close()
			switch resp.StatusCode {
			case 201:
				return "accepted"
			case 200:
				return "duplicate"
			case 409, 413, 415, 422:
				return "rejected"
			default:
				if resp.StatusCode != 429 && (resp.StatusCode < 500 || resp.StatusCode >= 600) {
					return "configuration_error"
				}
				delay = max(delay, retryAfter(resp.Header.Get("Retry-After"), time.Now()))
			}
		}
		deadline, _ := ctx.Deadline()
		if attempt == 2 || time.Until(deadline) <= delay || !a.pause(ctx, delay) {
			break
		}
	}
	return "dropped"
}

func (a agent) tick(ctx context.Context) string {
	m, err := a.sample(ctx)
	if err != nil {
		return "measurement_failed"
	}
	data, err := payload(a.host, m, time.Now())
	if err != nil {
		return "measurement_failed"
	}
	return a.deliver(ctx, data)
}

// Keep a fixed schedule. Skip missed slots rather than sending a backlog.
func (a agent) run(ctx context.Context) bool {
	counts := map[string]int{}
	next := time.Now()
	for ctx.Err() == nil && wait(ctx, time.Until(next)) {
		next = next.Add(interval)
		if !next.After(time.Now()) {
			continue
		}
		tick, cancel := context.WithDeadline(ctx, next)
		outcome := a.tick(tick)
		cancel()
		if ctx.Err() != nil {
			break
		}
		counts[outcome]++
		log.Printf(`{"event":"collector_tick","outcome":"%s","count":%d}`, outcome, counts[outcome])
		if outcome == "configuration_error" {
			return false
		}
		for next.Before(time.Now()) {
			next = next.Add(interval)
		}
	}
	return true
}
