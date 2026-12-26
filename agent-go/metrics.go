package main

import (
	"fmt"
	"strconv"
	"strings"
)

// /proc/stat reports cumulative CPU time. Guest time is already included in
// user and nice, so only count the first eight counters.
type counters [8]uint64

func parseCPU(data []byte) (c counters, err error) {
	line, _, _ := strings.Cut(string(data), "\n")
	fields := strings.Fields(line)
	if len(fields) < 9 || fields[0] != "cpu" {
		return c, invalid
	}
	for i := range c {
		c[i], err = strconv.ParseUint(fields[i+1], 10, 64)
		if err != nil {
			return c, invalid
		}
	}
	return c, nil
}

func cpuUsage(start, end counters) (float64, error) {
	var total, busy float64
	for i, n := range end {
		if n < start[i] {
			return 0, invalid
		}
		delta := float64(n - start[i])
		total += delta
		// Idle and I/O wait are both excluded from busy CPU time.
		if i != 3 && i != 4 {
			busy += delta
		}
	}
	if total == 0 {
		return 0, invalid
	}
	return 100 * busy / total, nil
}

func memoryUsage(data []byte) (float64, error) {
	var total, available uint64
	found := 0
	for _, line := range strings.Split(string(data), "\n") {
		var name, unit string
		var n uint64
		if _, err := fmt.Sscan(line, &name, &n, &unit); err != nil || unit != "kB" {
			continue
		}
		switch name {
		case "MemTotal:":
			total = n
			found |= 1
		case "MemAvailable:":
			available = n
			found |= 2
		}
	}
	if found != 3 || total == 0 || available > total {
		return 0, invalid
	}
	return 100 * float64(total-available) / float64(total), nil
}

// Exclude blocks reserved for root from space available to normal users.
func diskUsage(total, free, available uint64) (float64, error) {
	if free > total || available > free {
		return 0, invalid
	}
	used := total - free
	if used+available == 0 {
		return 0, invalid
	}
	return 100 * float64(used) / float64(used+available), nil
}
