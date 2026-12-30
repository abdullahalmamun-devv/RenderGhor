package main

import (
	"bufio"
	"embed"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"
)

//go:embed ui
var ui embed.FS

type Shot struct {
	Name   string `json:"name"`
	Mode   string `json:"mode"`
	Traced int    `json:"traced"`
	Frames int    `json:"frames"`
}
type Manifest struct {
	Format   int               `json:"format"`
	Kind     string            `json:"kind"`
	Title    string            `json:"title"`
	Brand    string            `json:"brand"`
	Size     [2]int            `json:"size"`
	Fps      int               `json:"fps"`
	Duration float64           `json:"duration"`
	Frames   int               `json:"frames"`
	Shots    []Shot            `json:"shots"`
	Files    map[string]string `json:"files,omitempty"`
}

// Run is one quality of one project
type Run struct {
	Status   string         `json:"status"` // "", running, stopped, failed, done
	Stage    string         `json:"stage"`
	Shot     string         `json:"shot"`
	Traced   map[string]int `json:"traced"`
	Drawn    map[int]int    `json:"drawn"`
	Pct      float64        `json:"pct"`
	Eta      int            `json:"eta"` // seconds, -1 unknown
	Sec      int            `json:"sec"`
	Error    string         `json:"error"`
	Problems []string       `json:"problems"`
	File     string         `json:"file"`
	Device   string         `json:"device"`
	started  time.Time
	before   int
	avg      float64
	drawT0   time.Time
	drawN0   int
}
type Job struct {
	ID    string          `json:"id"`
	M     Manifest        `json:"m"`
	Added int64           `json:"added"`
	Runs  map[string]*Run `json:"runs"`
}
type Device struct {
	Kind   string   `json:"kind"`
	Names  []string `json:"names"`
	OK     bool     `json:"ok"`
	Sec    float64  `json:"sec"`
	System string   `json:"system"`
	Note   string   `json:"note"`
}
type Setup struct {
	Ready   bool    `json:"ready"`
	Running bool    `json:"running"`
	Step    int     `json:"step"`
	Text    string  `json:"text"`
	Error   string  `json:"error"`
	Runtime int     `json:"runtime"`
	Device  *Device `json:"device"`
}
type App struct {
	mu        sync.Mutex
	root, key string
	host      string
	setup     Setup
	jobs      map[string]*Job
	busy      string // id/quality that renders now
	cmd       *exec.Cmd
	stopping  bool
	opening   string
	openErr   string
	current   string
	seen      time.Time
	quit      bool
	log       []string
	logf      *os.File
}

func NewApp(root, key string) *App {
	a := &App{root: root, key: key, jobs: map[string]*Job{}}
	a.load("setup.json", &a.setup)
	a.setup.Running, a.setup.Error = false, ""
	if a.setup.Runtime != RuntimeVersion {
		a.setup.Ready = false
	}
	if _, err := os.Stat(a.python()); err != nil {
		a.setup.Ready = false
	}
	fs, _ := filepath.Glob(filepath.Join(root, "jobs", "*", "job.json"))
	for _, f := range fs {
		var j Job
		if d, err := os.ReadFile(f); err == nil && json.Unmarshal(d, &j) == nil && j.ID != "" {
			for _, r := range j.Runs {
				if r.Status == "running" {
					r.Status = "stopped"
				}
			}
			a.jobs[j.ID] = &j
		}
	}
	a.logf, _ = os.OpenFile(filepath.Join(root, "log.txt"), os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o644)
	return a
}
func (a *App) load(n string, v any) {
	if d, err := os.ReadFile(filepath.Join(a.root, n)); err == nil {
		_ = json.Unmarshal(d, v)
	}
}

// move: on Windows a virus scanner often holds a new file for a moment
func move(a, b string) error {
	var err error
	for i := 0; i < 25; i++ {
		if err = os.Rename(a, b); err == nil {
			return nil
		}
		time.Sleep(200 * time.Millisecond)
	}
	return err
}
func save(p string, v any) {
	d, _ := json.MarshalIndent(v, "", " ")
	if os.WriteFile(p+".part", d, 0o644) == nil {
		_ = move(p+".part", p)
	}
}
func (a *App) saveJob(j *Job) {
	a.mu.Lock()
	defer a.mu.Unlock()
	save(filepath.Join(a.root, "jobs", j.ID, "job.json"), j)
}
func (a *App) url() string { return "http://" + a.host + "/?k=" + a.key }
func (a *App) touch()      { a.mu.Lock(); a.seen = time.Now(); a.mu.Unlock() }
func (a *App) say(f string, v ...any) {
	s := fmt.Sprintf(f, v...)
	a.mu.Lock()
	defer a.mu.Unlock()
	a.log = append(a.log, s)
	if len(a.log) > 400 {
		a.log = a.log[len(a.log)-300:]
	}
	if a.logf != nil {
		_, _ = a.logf.WriteString(time.Now().Format("15:04:05 ") + s + "\n")
	}
}

// waitUntilClosed: the window asks for news all the time. When it is gone and nothing renders, the app goes too.
func (a *App) waitUntilClosed(stay bool) {
	quiet, last := 0, time.Time{}
	for {
		time.Sleep(time.Second)
		a.mu.Lock()
		if quiet++; a.seen != last { // counted, not timed: a computer that slept would look like a closed window
			quiet, last = 0, a.seen
		}
		gone := quiet > 90 && a.busy == "" && !a.setup.Running && a.opening == ""
		q := a.quit
		a.mu.Unlock()
		if q || (gone && !stay) {
			return
		}
	}
}

// ---------------------------------------------------------------- the window's questions
func (a *App) routes() http.Handler {
	m := http.NewServeMux()
	m.HandleFunc("GET /{$}", func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Query().Get("k") != a.key {
			http.Error(w, "RenderGhor", 403)
			return
		}
		d, _ := ui.ReadFile("ui/index.html")
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.Header().Set("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
		_, _ = w.Write([]byte(strings.ReplaceAll(string(d), "%KEY%", a.key)))
	})
	m.HandleFunc("GET /f/{n}", func(w http.ResponseWriter, r *http.Request) {
		d, err := ui.ReadFile("ui/" + filepath.Base(r.PathValue("n")))
		if err != nil {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Cache-Control", "max-age=86400")
		_, _ = w.Write(d)
	})
	api := func(p string, f func(map[string]string) error) {
		m.HandleFunc("POST /api/"+p, func(w http.ResponseWriter, r *http.Request) {
			b := map[string]string{}
			_ = json.NewDecoder(io.LimitReader(r.Body, 1<<16)).Decode(&b)
			if err := f(b); err != nil {
				reply(w, 400, map[string]string{"error": err.Error()})
				return
			}
			reply(w, 200, map[string]bool{"ok": true})
		})
	}
	m.HandleFunc("GET /api/state", func(w http.ResponseWriter, r *http.Request) { a.touch(); reply(w, 200, a.state()) })
	m.HandleFunc("GET /api/live", func(w http.ResponseWriter, r *http.Request) { a.serve(w, r, "work/live.jpg") })
	m.HandleFunc("GET /api/poster", func(w http.ResponseWriter, r *http.Request) {
		if id := r.URL.Query().Get("id"); idRe.MatchString(id) {
			http.ServeFile(w, r, filepath.Join(a.root, "jobs", id, "source", "poster.jpg"))
			return
		}
		http.NotFound(w, r)
	})
	m.HandleFunc("GET /api/video", func(w http.ResponseWriter, r *http.Request) { a.serve(w, r, "out/film.mp4") })
	m.HandleFunc("POST /api/upload", a.upload)
	api("setup", func(b map[string]string) error { return a.startSetup(b["test"] == "1") })
	api("render", func(b map[string]string) error { return a.render(b["id"], b["q"], b["device"]) })
	api("stop", func(map[string]string) error { a.stop(); return nil })
	api("remove", func(b map[string]string) error { return a.remove(b["id"]) })
	api("reveal", func(b map[string]string) error {
		_, r, err := a.find(b["id"], b["q"])
		if err != nil {
			return err
		}
		if _, err := os.Stat(r.File); err != nil {
			return errors.New("ভিডিওর ফাইলটা আর ওই জায়গায় নেই")
		}
		return reveal(r.File)
	})
	api("folder", func(map[string]string) error {
		go func() {
			if p := pickFolder(); p != "" {
				a.openPath(p)
			}
		}()
		return nil
	})
	api("show", func(b map[string]string) error {
		if b["path"] != "" {
			go a.openPath(b["path"])
		}
		a.mu.Lock()
		old := time.Since(a.seen) > 4*time.Second
		a.mu.Unlock()
		if old || b["path"] == "" {
			go openWindow(a.url(), filepath.Join(a.root, "window"))
		}
		return nil
	})
	return a.guard(m)
}

// guard: other web pages in the browser must not be able to talk to this app
func (a *App) guard(h http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Host != a.host {
			http.Error(w, "wrong host", 403)
			return
		}
		if o := r.Header.Get("Origin"); o != "" && o != "http://"+a.host {
			http.Error(w, "wrong origin", 403)
			return
		}
		if strings.HasPrefix(r.URL.Path, "/api/") && r.Header.Get("X-Key") != a.key && !(r.Method == "GET" && r.URL.Query().Get("k") == a.key) {
			http.Error(w, "no key", 403)
			return
		}
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("Referrer-Policy", "no-referrer")
		h.ServeHTTP(w, r)
	})
}
func reply(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}
func (a *App) state() any {
	free, _ := freeBytes(a.root)
	a.mu.Lock()
	defer a.mu.Unlock()
	js := make([]*Job, 0, len(a.jobs))
	for _, j := range a.jobs {
		js = append(js, j)
	}
	sort.Slice(js, func(i, k int) bool { return js[i].Added > js[k].Added })
	n := len(a.log)
	// encoded while the lock is held: a render changes these numbers at any moment
	d, _ := json.Marshal(map[string]any{"version": Version, "os": osName, "setup": a.setup, "jobs": js, "busy": a.busy, "current": a.current, "opening": a.opening, "openErr": a.openErr, "freeGB": float64(free) / 1e9, "log": a.log[max(0, n-60):], "out": outDir()})
	return json.RawMessage(d)
}
func (a *App) dir(id, q string) string { return filepath.Join(a.root, "jobs", id, q) }

var idRe = regexp.MustCompile(`^[0-9a-f]{12}$`)
var qRe = regexp.MustCompile(`^(preview|full|best)$`)

func (a *App) find(id, q string) (*Job, *Run, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	j := a.jobs[id]
	if j == nil || !idRe.MatchString(id) || !qRe.MatchString(q) {
		return nil, nil, errors.New("প্রজেক্টটা পাওয়া গেল না")
	}
	r := j.Runs[q]
	if r == nil {
		r = &Run{Eta: -1}
		j.Runs[q] = r
	}
	return j, r, nil
}
func (a *App) serve(w http.ResponseWriter, r *http.Request, f string) {
	id, q := r.URL.Query().Get("id"), r.URL.Query().Get("q")
	if _, _, err := a.find(id, q); err != nil {
		http.NotFound(w, r)
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	http.ServeFile(w, r, filepath.Join(a.dir(id, q), filepath.FromSlash(f)))
}
func (a *App) upload(w http.ResponseWriter, r *http.Request) {
	name, _ := url.QueryUnescape(r.Header.Get("X-Name"))
	t := filepath.Join(a.root, "incoming.zip")
	f, err := os.Create(t)
	if err == nil {
		_, err = io.Copy(f, r.Body)
		f.Close()
	}
	if err != nil {
		reply(w, 500, map[string]string{"error": "ZIP কপি করা গেল না: " + err.Error()})
		return
	}
	a.say("opened %s", name)
	id, err := a.openZip(t)
	os.Remove(t)
	if err != nil {
		reply(w, 400, map[string]string{"error": err.Error()})
		return
	}
	reply(w, 200, map[string]string{"id": id})
}
func (a *App) openPath(p string) {
	a.mu.Lock()
	a.opening, a.openErr = filepath.Base(p), ""
	a.mu.Unlock()
	id, err := a.openZip(p)
	a.mu.Lock()
	a.opening = ""
	if err != nil {
		a.openErr = err.Error()
	} else {
		a.current = id
	}
	a.mu.Unlock()
}
func (a *App) remove(id string) error {
	if err := a.forget(id); err != nil {
		return err
	}
	go func() { // the player may still hold the film for a moment
		for i := 0; i < 40; i++ {
			a.mu.Lock()
			back := a.jobs[id] != nil // opened again in the meantime
			a.mu.Unlock()
			if back || os.RemoveAll(filepath.Join(a.root, "jobs", id)) == nil {
				return
			}
			time.Sleep(500 * time.Millisecond)
		}
	}()
	return nil
}
func (a *App) forget(id string) error {
	a.mu.Lock()
	defer a.mu.Unlock()
	if !idRe.MatchString(id) || a.jobs[id] == nil {
		return errors.New("প্রজেক্টটা পাওয়া গেল না")
	}
	if strings.HasPrefix(a.busy, id) {
		return errors.New("এটা এখন রেন্ডার হচ্ছে। আগে থামান")
	}
	delete(a.jobs, id)
	if a.current == id {
		a.current = ""
	}
	_ = os.Remove(filepath.Join(a.root, "jobs", id, "job.json"))
	return nil
}

// ---------------------------------------------------------------- rendering
func (a *App) render(id, q, device string) error {
	j, r, err := a.find(id, q)
	if err != nil {
		return err
	}
	a.mu.Lock()
	if a.busy != "" {
		a.mu.Unlock()
		return errors.New("আরেকটা রেন্ডার চলছে। ওটা শেষ হোক বা থামান")
	}
	if a.setup.Running {
		a.mu.Unlock()
		return errors.New("গ্রাফিক্স কার্ডের পরীক্ষাটা আগে শেষ হোক")
	}
	if !a.setup.Ready {
		a.mu.Unlock()
		return errors.New("আগে ইঞ্জিন তৈরি করুন")
	}
	n := 0
	for _, s := range j.M.Shots {
		n += s.Traced
	}
	need := uint64(n)*map[string]uint64{"preview": 5 << 20, "full": 15 << 20, "best": 32 << 20}[q] + 1<<30
	if f, err := freeBytes(a.root); err == nil && f < need {
		a.mu.Unlock()
		return fmt.Errorf("জায়গা কম: %.0f GB খালি আছে, এই কোয়ালিটিতে প্রায় %.0f GB লাগবে", float64(f)/1e9, float64(need)/1e9)
	}
	dev := "auto"
	if d := a.setup.Device; d != nil {
		dev = d.Kind
	}
	if device == "CPU" {
		dev = "CPU"
	}
	if r.Device != "" && r.Device != dev && r.Status != "done" {
		r.Traced = map[string]int{}
	}
	a.busy, a.stopping = id+"/"+q, false
	past := 0 // the whole time of a film that was stopped and continued
	if r.Status == "stopped" || r.Status == "failed" {
		past = r.Sec
	}
	*r = Run{before: past, Status: "running", Stage: "start", Traced: r.Traced, Drawn: map[int]int{}, Eta: -1, Device: dev, started: time.Now()}
	if r.Traced == nil {
		r.Traced = map[string]int{}
	}
	a.mu.Unlock()
	go func() {
		err := a.work(j, r, q, dev)
		a.mu.Lock()
		a.busy, a.cmd = "", nil
		switch {
		case a.stopping:
			r.Status = "stopped"
		case err != nil:
			r.Status, r.Error = "failed", err.Error()
		default:
			r.Status, r.Pct, r.Eta = "done", 1, 0
		}
		r.Sec = r.before + int(time.Since(r.started).Seconds())
		away := time.Since(a.seen) > 8*time.Second && !a.stopping
		a.mu.Unlock()
		a.saveJob(j)
		if away {
			openWindow(a.url(), filepath.Join(a.root, "window"))
		}
	}()
	return nil
}
func (a *App) work(j *Job, r *Run, q, dev string) error {
	src, dst := filepath.Join(a.root, "jobs", j.ID, "source"), a.dir(j.ID, q)
	if _, err := os.Stat(filepath.Join(dst, "render.json")); err != nil {
		os.RemoveAll(dst)
		os.RemoveAll(dst + ".part")
		err := os.CopyFS(dst+".part", os.DirFS(src))
		if err == nil {
			err = move(dst+".part", dst)
		}
		if err != nil {
			os.RemoveAll(dst + ".part")
			return errors.New("প্রজেক্ট কপি করা গেল না: " + err.Error())
		}
	}
	os.Remove(filepath.Join(dst, "work", "live.jpg"))
	awake := keepAwake()
	defer awake()
	a.say("render %s, quality %s, device %s", j.M.Title, q, dev)
	c := exec.Command(a.python(), filepath.Join("engine", "scripts", "run.py"), "--quality", q, "--device", dev)
	c.Dir, c.Env = dst, a.env()
	if err := a.pipe(c, func(n map[string]any) { a.progress(j, r, n) }); err != nil {
		return errors.New("রেন্ডার মাঝপথে থেমে গেছে (" + err.Error() + ")। আবার Render চাপলে যেখানে থেমেছে সেখান থেকে চলবে। আবারও হলে 'সমস্যার তথ্য কপি' চেপে পাঠান।")
	}
	o, err := deliver(filepath.Join(dst, "out", "film.mp4"), j.M.Title, map[string]string{"preview": "Preview", "full": "Full HD", "best": "Best"}[q])
	if err != nil { // a protected or full video folder must not hide a finished film
		o = filepath.Join(dst, "out", "film.mp4")
		a.say("not copied to the video folder: %v", err)
	}
	a.mu.Lock()
	r.File = o
	a.mu.Unlock()
	return nil
}
func num(v any) float64 { f, _ := v.(float64); return f }
func (a *App) progress(j *Job, r *Run, n map[string]any) {
	a.mu.Lock()
	defer a.mu.Unlock()
	s, _ := n["stage"].(string)
	switch s {
	case "trace":
		r.Stage = "trace"
		r.Shot, _ = n["shot"].(string)
		r.Traced[r.Shot] = int(num(n["i"]))
		if v := num(n["sec"]); v > 0 {
			if r.avg == 0 {
				r.avg = v
			}
			r.avg = r.avg*.85 + v*.15
		}
	case "between":
		r.Stage = "between"
	case "draw":
		if r.Stage != "draw" {
			r.drawT0, r.Stage = time.Now(), "draw"
			for _, q := range j.M.Shots {
				r.Traced[q.Name] = q.Traced
			}
		}
		r.Drawn[int(num(n["piece"]))] = int(num(n["i"]))
	case "join", "check":
		r.Stage = s
	case "checked":
		if l, ok := n["problems"].([]any); ok {
			for _, p := range l {
				r.Problems = append(r.Problems, fmt.Sprint(p))
			}
		}
	case "failed":
		a.log = append(a.log, fmt.Sprintf("step failed: %v", n["step"]))
	}
	all, done, drawn := 0, 0, 0
	for _, q := range j.M.Shots {
		all += q.Traced
		done += min(q.Traced, r.Traced[q.Name])
	}
	for _, v := range r.Drawn {
		drawn += v
	}
	per := .12
	if drawn > 20 {
		per = time.Since(r.drawT0).Seconds() / float64(drawn)
	}
	avg := r.avg
	if avg == 0 {
		avg = 2
	}
	total := float64(all)*avg + float64(j.M.Frames)*per + 3
	left := float64(all-done)*avg + float64(j.M.Frames-drawn)*per + 3
	if s == "join" || s == "check" || s == "checked" || s == "done" {
		left = 2
	}
	r.Pct = max(r.Pct, min(.995, 1-left/total))
	if r.avg > 0 || r.Stage != "trace" {
		r.Eta = int(left)
	}
}

// pipe runs a program, keeps its words for the log and hands every @@{...} line to f
func (a *App) pipe(c *exec.Cmd, f func(map[string]any)) error {
	hide(c)
	o, err := c.StdoutPipe()
	if err != nil {
		return err
	}
	c.Stderr = c.Stdout
	if err := c.Start(); err != nil {
		return err
	}
	defer together(c)()
	a.mu.Lock()
	a.cmd = c
	stop := a.stopping
	a.mu.Unlock()
	if stop {
		killTree(c)
	}
	s := bufio.NewScanner(o)
	s.Buffer(make([]byte, 1<<16), 1<<22)
	s.Split(lines)
	for s.Scan() {
		t := strings.TrimSpace(s.Text())
		if strings.HasPrefix(t, "@@") {
			n := map[string]any{}
			if json.Unmarshal([]byte(t[2:]), &n) == nil {
				if f != nil {
					f(n)
				}
				continue
			}
		}
		if t != "" {
			a.say("%s", t)
		}
	}
	return c.Wait()
}

// lines ends at \n or \r: progress bars overwrite their line
func lines(d []byte, eof bool) (int, []byte, error) {
	for i, b := range d {
		if b == '\n' || b == '\r' {
			return i + 1, d[:i], nil
		}
	}
	if eof && len(d) > 0 {
		return len(d), d, nil
	}
	return 0, nil, nil
}
func (a *App) stop() {
	a.mu.Lock()
	a.stopping = true
	c := a.cmd
	a.mu.Unlock()
	if c != nil {
		killTree(c)
	}
}

var badChars = regexp.MustCompile(`[<>:"/\\|?*\x00-\x1f]+`)

func deliver(f, title, q string) (string, error) {
	d := outDir()
	if err := os.MkdirAll(d, 0o755); err != nil {
		return "", err
	}
	t := strings.Trim(badChars.ReplaceAllString(title, " "), " .")
	if r := []rune(t); len(r) > 80 {
		t = strings.TrimSpace(string(r[:80]))
	}
	if t == "" {
		t = "Video"
	}
	o := filepath.Join(d, t+" - "+q+".mp4")
	for i := 2; ; i++ {
		if _, err := os.Stat(o); err != nil {
			break
		}
		o = filepath.Join(d, fmt.Sprintf("%s - %s (%d).mp4", t, q, i))
	}
	i, err := os.Open(f)
	if err != nil {
		return "", err
	}
	defer i.Close()
	w, err := os.Create(o + ".part")
	if err != nil {
		return "", err
	}
	_, err = io.Copy(w, i)
	if e := w.Close(); err == nil {
		err = e
	}
	if err != nil {
		return "", err
	}
	return o, move(o+".part", o)
}
