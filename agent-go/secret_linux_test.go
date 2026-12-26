package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestPrivateCredential(t *testing.T) {
	path := filepath.Join(t.TempDir(), "fixture")
	token := strings.Repeat("x", 32)
	if err := os.WriteFile(path, []byte(token+"\n"), 0600); err != nil {
		t.Fatal(err)
	}
	if got, e := readToken(path); e != nil || got != token {
		t.Fatal("private file")
	}
	if err := os.Symlink(path, path+".link"); err != nil {
		t.Fatal(err)
	}
	if _, e := readToken(path + ".link"); e == nil {
		t.Fatal("followed symlink")
	}
	if err := os.Chmod(path, 0644); err != nil {
		t.Fatal(err)
	}
	if _, e := readToken(path); e == nil {
		t.Fatal("accepted public file")
	}
}
