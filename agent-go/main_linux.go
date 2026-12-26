//go:build linux

package main

import (
	"context"
	"io"
	"log"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"
)

// Check the open descriptor so a replaced path cannot change which file we read.
func readToken(path string) (string, error) {
	f, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return "", err
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Mode().Perm()&0077 != 0 || info.Sys().(*syscall.Stat_t).Uid != uint32(os.Geteuid()) {
		return "", invalid
	}
	data, err := io.ReadAll(io.LimitReader(f, 130))
	token := strings.TrimSuffix(string(data), "\n")
	if err != nil || !secret.MatchString(token) {
		return "", invalid
	}
	return token, nil
}

func readCPU() (counters, error) {
	data, err := os.ReadFile("/proc/stat")
	if err != nil {
		return counters{}, err
	}
	return parseCPU(data)
}

// Only this Linux adapter touches the machine. Unit tests inject a fake sampler.
func sampleLinux(ctx context.Context) (m metrics, err error) {
	start, err := readCPU()
	if err != nil {
		return m, err
	}
	if !wait(ctx, time.Second) {
		return m, ctx.Err()
	}
	end, err := readCPU()
	if err != nil {
		return m, err
	}
	m.CPU, err = cpuUsage(start, end)
	if err != nil {
		return m, err
	}
	mem, err := os.ReadFile("/proc/meminfo")
	if err != nil {
		return m, err
	}
	m.Memory, err = memoryUsage(mem)
	if err != nil {
		return m, err
	}
	var fs syscall.Statfs_t
	if err = syscall.Statfs("/", &fs); err != nil {
		return m, err
	}
	m.Disk, err = diskUsage(fs.Blocks, fs.Bfree, fs.Bavail)
	return m, err
}

func main() {
	log.SetFlags(0)
	host := os.Getenv("OPSPILOT_HOST")
	if os.Getenv("OPSPILOT_COLLECTOR_LAB") != "1" || os.Getuid() == 0 || os.Geteuid() == 0 || !alias.MatchString(host) {
		log.Print("lab enrollment required")
		os.Exit(2)
	}
	token, err := readToken(os.Getenv("OPSPILOT_SECRET_FILE"))
	if err != nil {
		log.Print("invalid enrollment file")
		os.Exit(2)
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	a := agent{host, token, localClient(), sampleLinux, wait}
	if !a.run(ctx) {
		os.Exit(2)
	}
}
