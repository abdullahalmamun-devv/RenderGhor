package main

import (
	"archive/zip"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"strings"
	"time"
)

const Format = 1 // newest render.json this app understands

// openZip checks a project ZIP (or the folder that a browser has already unpacked it to) and keeps a copy. Nothing in it is run here.
func (a *App) openZip(p string) (string, error) {
	st, err := os.Stat(p)
	if err != nil {
		return "", errors.New("ফাইলটা খোলা গেল না")
	}
	var src fs.FS
	h := sha256.New()
	if st.IsDir() {
		src = os.DirFS(p)
		if _, err := os.ReadDir(p); err != nil {
			return "", errors.New("ফোল্ডারটা পড়ার অনুমতি নেই। System Settings-এর Privacy থেকে অনুমতি দিন, বা ফোল্ডারটা অন্য জায়গায় সরান")
		}
		if _, err := fs.Stat(src, "render.json"); err != nil { // some systems put one more folder around it
			if e, _ := os.ReadDir(p); len(e) > 0 {
				for _, x := range e {
					if _, err := os.Stat(filepath.Join(p, x.Name(), "render.json")); x.IsDir() && err == nil {
						src = os.DirFS(filepath.Join(p, x.Name()))
					}
				}
			}
		}
	} else {
		z, err := zip.OpenReader(p)
		if err != nil {
			return "", errors.New("এটা ZIP ফাইল না, বা ডাউনলোড পুরো হয়নি। আবার ডাউনলোড করে দেখুন")
		}
		defer z.Close()
		var sum uint64
		for _, f := range z.File {
			sum += f.UncompressedSize64
			if f.Mode()&(fs.ModeSymlink|fs.ModeDevice|fs.ModeNamedPipe|fs.ModeSocket) != 0 {
				return "", errors.New("ZIP-এ এমন ফাইল আছে যা থাকার কথা না। খোলা হয়নি")
			}
		}
		if len(z.File) > 50000 || sum > 20<<30 {
			return "", errors.New("ZIP অস্বাভাবিক বড়। খোলা হয়নি")
		}
		src = &z.Reader
	}
	d, err := fs.ReadFile(src, "render.json")
	if err != nil {
		if _, e := fs.Stat(src, "SKILL.md"); e == nil {
			return "", errors.New("এটা স্কিলের ZIP, ভিডিও প্রজেক্টের না। 'render' লেখা প্রজেক্ট ZIP-টা দিন")
		}
		if m, _ := fs.Glob(src, "*/SKILL.md"); len(m) > 0 {
			return "", errors.New("এটা স্কিলের ZIP, ভিডিও প্রজেক্টের না। 'render' লেখা প্রজেক্ট ZIP-টা দিন")
		}
		return "", errors.New("এই ZIP-এ রেন্ডারের প্রজেক্ট নেই (render.json পাওয়া যায়নি)")
	}
	var m Manifest
	if json.Unmarshal(d, &m) != nil || m.Kind != "product-commercial-motion" || len(m.Files) == 0 || m.Frames < 1 || m.Fps < 1 {
		return "", errors.New("render.json ঠিক নেই। প্রজেক্টটা আবার এক্সপোর্ট করতে হবে")
	}
	if m.Format > Format {
		return "", errors.New("এই ZIP নতুন ধরনের। RenderGhor-এর নতুন ভার্সন লাগবে")
	}
	_, _ = h.Write(d)
	id := hex.EncodeToString(h.Sum(nil))[:12]
	a.mu.Lock()
	old := a.jobs[id]
	a.mu.Unlock()
	if old != nil {
		a.mu.Lock()
		old.Added, a.current = time.Now().Unix(), id
		a.mu.Unlock()
		a.saveJob(old)
		return id, nil
	}
	base := filepath.Join(a.root, "jobs", id)
	tmp := filepath.Join(base, "source.part")
	os.RemoveAll(base)
	bad := func(e error) (string, error) { os.RemoveAll(base); return "", e }
	var missing []string
	for n, want := range m.Files {
		if !safeName(n) || !fs.ValidPath(n) {
			return bad(fmt.Errorf("ফাইলের নাম ঠিক নেই: %q। খোলা হয়নি", n))
		}
		if err := take(src, n, filepath.Join(tmp, filepath.FromSlash(n)), want); err != nil {
			if errors.Is(err, fs.ErrNotExist) {
				missing = append(missing, n)
				continue
			}
			return bad(fmt.Errorf("%s: %w", n, err))
		}
	}
	if len(missing) > 0 {
		return bad(fmt.Errorf("ZIP-এ %d টা ফাইল নেই: %s", len(missing), strings.Join(missing[:min(4, len(missing))], ", ")))
	}
	for _, n := range []string{"engine/scripts/run.py", "brief.json", "audio/mix.wav", "web/film.js"} {
		if m.Files[n] == "" {
			return bad(errors.New("ZIP-এ দরকারি ফাইল নেই: " + n))
		}
	}
	if err := os.WriteFile(filepath.Join(tmp, "render.json"), d, 0o644); err != nil {
		return bad(err)
	}
	if err := move(tmp, filepath.Join(base, "source")); err != nil {
		return bad(err)
	}
	m.Files = nil
	j := &Job{ID: id, M: m, Added: time.Now().Unix(), Runs: map[string]*Run{}}
	a.saveJob(j)
	a.mu.Lock()
	a.jobs[id], a.current = j, id
	a.mu.Unlock()
	return id, nil
}

// take copies one file and checks that it is exactly the one that was packed
func take(src fs.FS, n, to, want string) error {
	i, err := src.Open(n)
	if err != nil {
		return fs.ErrNotExist
	}
	defer i.Close()
	if s, err := i.Stat(); err != nil || !s.Mode().IsRegular() {
		return errors.New("সাধারণ ফাইল না")
	}
	if err := os.MkdirAll(filepath.Dir(to), 0o755); err != nil {
		return err
	}
	o, err := os.Create(to)
	if err != nil {
		return err
	}
	h := sha256.New()
	_, err = io.Copy(io.MultiWriter(o, h), i)
	if e := o.Close(); err == nil {
		err = e
	}
	if err != nil {
		return err
	}
	if hex.EncodeToString(h.Sum(nil)) != want {
		return errors.New("ফাইলটা বদলে গেছে বা নষ্ট। ZIP আবার ডাউনলোড করুন")
	}
	return nil
}
func safeName(n string) bool {
	if n == "" || len(n) > 180 || strings.ContainsAny(n, `\:*?"<>|`) || path.Clean(n) != n || strings.HasPrefix(n, "/") || strings.HasPrefix(n, "..") {
		return false
	}
	for _, r := range n {
		if r < 32 || r > 126 {
			return false
		}
	}
	for _, p := range strings.Split(n, "/") {
		b := strings.ToUpper(strings.SplitN(p, ".", 2)[0])
		if strings.HasSuffix(p, ".") || strings.HasSuffix(p, " ") || b == "CON" || b == "NUL" || b == "PRN" || b == "AUX" || (len(b) == 4 && (strings.HasPrefix(b, "COM") || strings.HasPrefix(b, "LPT")) && b[3] >= '0' && b[3] <= '9') {
			return false
		}
	}
	return true
}
