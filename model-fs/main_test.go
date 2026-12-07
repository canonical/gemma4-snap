package main

import (
	"context"
	"os"
	"path/filepath"
	"syscall"
	"testing"
)

func TestReads(t *testing.T) {
	const boundary = 1 << 32
	root := t.TempDir()
	m := manifest{Files: []weights{{Name: "weights.bin", Size: boundary + 3, Chunks: []chunk{
		{Component: "one", Path: "chunk", Size: boundary},
		{Component: "two", Path: "chunk", Size: 3},
	}}}}
	for i, p := range m.Files[0].Chunks {
		dir := filepath.Join(root, p.Component)
		if err := os.Mkdir(dir, 0700); err != nil {
			t.Fatal(err)
		}
		path := filepath.Join(dir, p.Path)
		if err := os.WriteFile(path, []byte("abc"), 0600); err != nil {
			t.Fatal(err)
		}
		if i == 0 {
			if err := os.Truncate(path, boundary); err != nil {
				t.Fatal(err)
			}
		}
	}
	defer m.close()
	if err := m.open(root); err != nil {
		t.Fatal(err)
	}
	n := &node{w: &m.Files[0]}
	ctx := context.Background()
	if _, _, err := n.Open(ctx, syscall.O_WRONLY); err != syscall.EROFS {
		t.Fatal("accepted write")
	}
	if _, _, err := n.Open(ctx, syscall.O_RDONLY); err != 0 {
		t.Fatal(err)
	}
	for _, tt := range []struct {
		off  int64
		want string
	}{{0, "abc"}, {boundary - 2, "\x00\x00a"}, {boundary, "abc"}, {boundary + 2, "c"}, {boundary + 3, ""}} {
		res, errno := n.Read(ctx, nil, make([]byte, 3), tt.off)
		if errno != 0 {
			t.Fatal(errno)
		}
		data, _ := res.Bytes(nil)
		if string(data) != tt.want {
			t.Errorf("at %d: got %q want %q", tt.off, data, tt.want)
		}
	}
	path := filepath.Join(root, "two", "chunk")
	if err := os.Truncate(path, 1); err != nil {
		t.Fatal(err)
	}
	if _, errno := n.Read(ctx, nil, make([]byte, 3), boundary); errno != syscall.EIO {
		t.Fatal("short backing read accepted")
	}
	m.close()
	if err := m.open(root); err == nil {
		t.Fatal("truncated chunk accepted")
	}
	if err := os.Remove(path); err != nil {
		t.Fatal(err)
	}
	m.close()
	if err := m.open(root); err == nil {
		t.Fatal("missing chunk accepted")
	}
}
