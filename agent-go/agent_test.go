package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"math"
	"net/http"
	"os"
	"strings"
	"testing"
	"time"
)

func TestGeneratedCounters(t *testing.T) {
	start, _ := parseCPU([]byte("cpu 10 0 0 0 0 0 0 0 0 0"))
	end, err := parseCPU([]byte("cpu 40 0 20 40 10 0 0 0 20 0\ncpu0 0"))
	if err != nil {
		t.Fatal(err)
	}
	if cpu, e := cpuUsage(start, end); cpu != 50 || e != nil {
		t.Fatal(cpu, e)
	}
	if mem, e := memoryUsage([]byte("MemTotal: 1000 kB\nMemAvailable: 400 kB")); mem != 60 || e != nil {
		t.Fatal(mem, e)
	}
	if disk, e := diskUsage(100, 40, 20); disk != 75 || e != nil {
		t.Fatal(disk, e)
	}
	if _, e := cpuUsage(end, start); e == nil {
		t.Fatal("counter reset")
	}
	if _, e := memoryUsage([]byte("MemTotal: 100 kB")); e == nil {
		t.Fatal("missing available")
	}
	if _, e := diskUsage(0, 0, 0); e == nil {
		t.Fatal("empty volume")
	}
}

func TestContract(t *testing.T) {
	now := time.Unix(1800000000, 0)
	data, err := payload("lab-01", metrics{95, 60, 75}, now)
	if err != nil {
		t.Fatal(err)
	}
	var obj map[string]any
	if json.Unmarshal(data, &obj) != nil || len(obj) != 7 || obj["cpu_pct"] != 95.0 || obj["host_id"] != "lab-01" || obj["observed_at"] != "2027-01-15T08:00:00.000000Z" {
		t.Fatal("wire contract")
	}
	other, _ := payload("lab-01", metrics{95, 60, 75}, now)
	if bytes.Equal(data, other) {
		t.Fatal("reused ID")
	}
	for _, bad := range []float64{-1, 101, math.NaN(), math.Inf(1)} {
		if _, err = payload("lab-01", metrics{bad, 0, 0}, now); err == nil {
			t.Fatal("accepted invalid percentage")
		}
	}
	// Optional handoff to the Python TestClient compatibility check.
	if path := os.Getenv("OPSPILOT_TEST_OUTPUT"); path != "" {
		f, e := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
		if e != nil {
			t.Fatal(e)
		}
		defer f.Close()
		if _, e = f.Write(data); e != nil {
			t.Fatal(e)
		}
	}
}

type fakeTransport func(*http.Request) (*http.Response, error)

func (f fakeTransport) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestDelivery(t *testing.T) {
	for _, tc := range []struct {
		codes []int
		want  string
		retry string
	}{
		{[]int{0, 429, 200}, "duplicate", "2"},
		{[]int{503, 201}, "accepted", ""},
		{[]int{500, 500, 500}, "dropped", ""},
		{[]int{429}, "dropped", "60"},
		{[]int{401}, "configuration_error", ""},
		{[]int{302}, "configuration_error", ""},
		{[]int{409}, "rejected", ""},
	} {
		calls := 0
		var original []byte
		client := localClient()
		if client.Transport.(*http.Transport).Proxy != nil || client.Timeout != 3*time.Second {
			t.Fatal("transport settings")
		}
		client.Transport = fakeTransport(func(r *http.Request) (*http.Response, error) {
			if r.URL.String() != endpoint || r.Method != "POST" || r.Header.Get("Authorization") != "Bearer fixture" {
				t.Fatal("unexpected destination or auth")
			}
			data, _ := io.ReadAll(r.Body)
			r.Body.Close()
			if calls == 0 {
				original = data
			} else if !bytes.Equal(original, data) {
				t.Fatal("retry changed")
			}
			status := tc.codes[calls]
			calls++
			if status == 0 {
				return nil, errors.New("lost receipt")
			}
			return &http.Response{StatusCode: status, Header: http.Header{"Retry-After": {tc.retry}, "Location": {"/other"}}, Body: io.NopCloser(strings.NewReader(""))}, nil
		})
		a := agent{"lab-01", "fixture", client, func(context.Context) (metrics, error) { return metrics{90, 40, 30}, nil }, func(context.Context, time.Duration) bool { return true }}
		ctx, cancel := context.WithTimeout(context.Background(), interval)
		got := a.tick(ctx)
		cancel()
		if got != tc.want || calls != len(tc.codes) {
			t.Fatal(tc, got, calls)
		}
	}
}
