// model-fs serves one OVMS lifetime per socket activation.
package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"syscall"

	"github.com/hanwen/go-fuse/v2/fs"
	"github.com/hanwen/go-fuse/v2/fuse"
)

const model = "gemma4-12b-ov"

type chunk struct {
	Component, Path string
	Size            int64
	file            *os.File
}

type weights struct {
	Name   string
	Size   int64
	Chunks []chunk
}

type manifest struct {
	Files []weights
}

var safeName = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9._-]*$`)

func (m *manifest) open(root string) error {
	names, pieces := map[string]bool{}, map[string]bool{}
	if len(m.Files) == 0 {
		return errors.New("empty split manifest")
	}
	for i := range m.Files {
		w := &m.Files[i]
		if !safeName.MatchString(w.Name) || names[w.Name] || w.Size <= 0 {
			return fmt.Errorf("invalid virtual file %q", w.Name)
		}
		names[w.Name] = true
		var total int64
		for j := range w.Chunks {
			p := &w.Chunks[j]
			if !safeName.MatchString(p.Component) || !safeName.MatchString(p.Path) || p.Size <= 0 || p.Size > w.Size-total {
				return fmt.Errorf("invalid chunk %d of %s", j, w.Name)
			}
			path := filepath.Join(root, p.Component, p.Path)
			if pieces[path] {
				return fmt.Errorf("duplicate chunk %s", path)
			}
			pieces[path] = true
			f, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
			if err != nil {
				return err
			}
			p.file = f
			st, err := f.Stat()
			if err != nil {
				return err
			}
			if !st.Mode().IsRegular() || st.Size() != p.Size {
				return fmt.Errorf("%s: expected regular file of %d bytes", path, p.Size)
			}
			total += p.Size
		}
		if total != w.Size {
			return fmt.Errorf("%s: %d bytes in chunks, expected %d", w.Name, total, w.Size)
		}
	}
	return nil
}

func (m *manifest) close() {
	for _, w := range m.Files {
		for _, p := range w.Chunks {
			if p.file != nil {
				p.file.Close()
			}
		}
	}
}

type node struct {
	fs.Inode
	w *weights
}

func (n *node) Getattr(_ context.Context, _ fs.FileHandle, out *fuse.AttrOut) syscall.Errno {
	out.Mode = syscall.S_IFREG | 0444
	out.Size = uint64(n.w.Size)
	return 0
}

func (n *node) Open(_ context.Context, flags uint32) (fs.FileHandle, uint32, syscall.Errno) {
	if flags&(syscall.O_ACCMODE|syscall.O_TRUNC|syscall.O_APPEND) != syscall.O_RDONLY {
		return nil, 0, syscall.EROFS
	}
	return nil, fuse.FOPEN_KEEP_CACHE, 0
}

func (n *node) Read(_ context.Context, _ fs.FileHandle, dest []byte, off int64) (fuse.ReadResult, syscall.Errno) {
	if off < 0 {
		return nil, syscall.EINVAL
	}
	got := 0
	for _, p := range n.w.Chunks {
		if off >= p.Size {
			off -= p.Size
			continue
		}
		size := min(len(dest)-got, int(p.Size-off))
		nr, err := p.file.ReadAt(dest[got:got+size], off)
		if err != nil || nr != size {
			log.Printf("read %s at %d: %d/%d bytes, %v", p.file.Name(), off, nr, size, err)
			return nil, syscall.EIO
		}
		got += nr
		if got == len(dest) {
			break
		}
		off = 0
	}
	return fuse.ReadResultData(dest[:got]), 0
}

func serve(c net.Conn) error {
	snap, data := os.Getenv("SNAP"), os.Getenv("SNAP_DATA")
	raw, err := os.ReadFile(filepath.Join(snap, "split-models", model+".json"))
	if err != nil {
		return err
	}
	var m manifest
	if err := json.Unmarshal(raw, &m); err != nil {
		return err
	}
	defer m.close()
	if err := m.open(os.Getenv("SNAP_COMPONENTS")); err != nil {
		return err
	}
	dir := filepath.Join(data, "model-views", model)
	// A killed FUSE server can leave a disconnected mount in snapd's namespace.
	if _, err := os.Stat(dir); errors.Is(err, syscall.ENOTCONN) {
		if err := syscall.Unmount(dir, syscall.MNT_DETACH); err != nil {
			return fmt.Errorf("detach stale mount %s: %w", dir, err)
		}
	}
	if err := os.MkdirAll(dir, 0700); err != nil {
		return err
	}
	root := &fs.Inode{}
	server, err := fs.Mount(dir, root, &fs.Options{
		MountOptions: fuse.MountOptions{Name: "gemma4", DirectMountStrict: true,
			DirectMountFlags: syscall.MS_RDONLY | syscall.MS_NODEV | syscall.MS_NOSUID},
		OnAdd: func(ctx context.Context) {
			for i := range m.Files {
				w := &m.Files[i]
				root.AddChild(w.Name, root.NewPersistentInode(ctx, &node{w: w}, fs.StableAttr{Mode: syscall.S_IFREG}), false)
			}
		},
	})
	if err != nil {
		return fmt.Errorf("mount %s: %w; check sudo snap connect %s:fuse-support", dir, err, os.Getenv("SNAP_INSTANCE_NAME"))
	}
	leaseDone, mountGone := make(chan struct{}), make(chan struct{})
	go func() { server.Wait(); close(mountGone) }()
	go func() { io.Copy(io.Discard, c); close(leaseDone) }()
	if _, err = io.WriteString(c, "ready\n"); err == nil {
		select {
		case <-leaseDone:
		case <-mountGone:
			return errors.New("model filesystem disappeared")
		}
	}
	return server.Unmount()
}

func run() error {
	fd := os.NewFile(3, "activation socket")
	l, err := net.FileListener(fd)
	fd.Close()
	if err != nil {
		return err
	}
	defer l.Close()
	c, err := l.Accept()
	if err != nil {
		return err
	}
	defer c.Close()
	for _, plug := range []string{"fuse-support", "model-view-unmount"} {
		if err := exec.Command("snapctl", "is-connected", plug).Run(); err != nil {
			err := fmt.Errorf("run sudo snap connect %s:%s (%w)", os.Getenv("SNAP_INSTANCE_NAME"), plug, err)
			fmt.Fprintln(c, err)
			return err
		}
	}
	if err := serve(c); err != nil {
		fmt.Fprintln(c, err)
		return err
	}
	return nil
}

func main() {
	log.SetPrefix(fmt.Sprintf("%s revision %s: ", model, os.Getenv("SNAP_REVISION")))
	if err := run(); err != nil {
		log.Fatal(err)
	}
}
