// RenderGhor: a small window that renders project ZIPs of the product-commercial-motion skill on this machine's own graphics card.
// The app itself only opens the window, prepares the engine once, checks the ZIP and starts engine/scripts/run.py from it.
package main

import (
	"bytes"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
)

const Version = "1.0"

func main() {
	root := appDir()
	if err := os.MkdirAll(root, 0o755); err != nil {
		fatal("অ্যাপের ফোল্ডার বানানো গেল না: " + err.Error())
	}
	var arg string
	for _, a := range os.Args[1:] {
		if !strings.HasPrefix(a, "-") {
			arg, _ = filepath.Abs(a)
		}
	}
	if handOver(root, arg) {
		return
	}
	if detach(root, arg) {
		return
	}
	for i := 0; !alone(root); i++ { // another copy is just starting
		if time.Sleep(700 * time.Millisecond); handOver(root, arg) {
			return
		}
		if i > 15 {
			fatal("RenderGhor আগে থেকেই চলছে, কিন্তু সাড়া দিচ্ছে না। কম্পিউটার রিস্টার্ট করে আবার খুলুন।")
		}
	}
	b := make([]byte, 16)
	_, _ = rand.Read(b)
	a := NewApp(root, hex.EncodeToString(b))
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		fatal("উইন্ডো খোলা গেল না: " + err.Error())
	}
	a.host = l.Addr().String()
	_ = os.WriteFile(filepath.Join(root, "running.json"), []byte(fmt.Sprintf(`{"host":%q,"key":%q}`, a.host, a.key)), 0o600)
	defer os.Remove(filepath.Join(root, "running.json"))
	srv := &http.Server{Handler: a.routes(), ReadHeaderTimeout: 10 * time.Second}
	go func() { _ = srv.Serve(l) }()
	if arg != "" {
		go a.openPath(arg)
	}
	a.touch()
	if !has("--no-window") {
		openWindow(a.url(), filepath.Join(root, "window"))
	} else {
		fmt.Println(a.url())
	}
	a.waitUntilClosed(has("--no-window"))
}
func has(f string) bool {
	for _, a := range os.Args[1:] {
		if a == f {
			return true
		}
	}
	return false
}

// handOver: a second start shows the window that is already there
func handOver(root, arg string) bool {
	d, err := os.ReadFile(filepath.Join(root, "running.json"))
	if err != nil {
		return false
	}
	var r struct{ Host, Key string }
	if json.Unmarshal(d, &r) != nil || !strings.HasPrefix(r.Host, "127.0.0.1:") {
		return false
	}
	body, _ := json.Marshal(map[string]string{"path": arg})
	q, _ := http.NewRequest("POST", "http://"+r.Host+"/api/show", bytes.NewReader(body))
	q.Header.Set("X-Key", r.Key)
	c := http.Client{Timeout: 2 * time.Second}
	s, err := c.Do(q)
	if err != nil {
		return false
	}
	s.Body.Close()
	return s.StatusCode == 200
}

func after(sec int) <-chan time.Time { return time.After(time.Duration(sec) * time.Second) }
