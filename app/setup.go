package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

const RuntimeVersion = 1 // raise it when the packages below change: the engine is then prepared again

var steps = []string{"সহায়ক প্রোগ্রাম", "Python", "Blender ও অন্যান্য", "ছবি আঁকার ব্রাউজার", "গ্রাফিক্স কার্ড পরীক্ষা"}

func (a *App) env() []string {
	r := a.root
	bin, tmp := filepath.Join(r, "bin"), filepath.Join(r, "tmp") // the system's own may lie in a folder with Bangla letters
	_ = os.MkdirAll(tmp, 0o755)
	over := map[string]string{
		"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1", "PYTHONNOUSERSITE": "1", "PCM_JSON": "1", "NO_COLOR": "1",
		"TMP": tmp, "TEMP": tmp, "TMPDIR": tmp,
		"UV_CACHE_DIR": filepath.Join(r, "cache"), "UV_PYTHON_INSTALL_DIR": filepath.Join(r, "python"), "UV_PYTHON_PREFERENCE": "only-managed", "UV_NO_CONFIG": "1", "UV_LINK_MODE": "copy", "UV_NATIVE_TLS": "1", "UV_SYSTEM_CERTS": "1", // virus scanners that look into the connection bring their own certificate

		"PLAYWRIGHT_BROWSERS_PATH": filepath.Join(r, "browser"), "BLENDER_USER_RESOURCES": filepath.Join(r, "blender"),
		"PATH": bin + string(os.PathListSeparator) + os.Getenv("PATH"),
	}
	drop := map[string]bool{"PYTHONPATH": true, "PYTHONHOME": true, "VIRTUAL_ENV": true, "PCM_DEVICE": true, "PCM_QUALITY": true, "NODE_OPTIONS": true}
	if p := os.Getenv("RENDERGHOR_PYTHON"); p != "" { // tests only
		delete(over, "UV_PYTHON_PREFERENCE")
		delete(over, "PLAYWRIGHT_BROWSERS_PATH")
	}
	if b := readText(filepath.Join(bin, "browser.txt")); b != "" {
		over["PCM_CHROME"] = b
	}
	var o []string
	for _, e := range os.Environ() {
		k := strings.ToUpper(strings.SplitN(e, "=", 2)[0])
		if _, ok := over[k]; !ok && !drop[k] {
			o = append(o, e)
		}
	}
	for k, v := range over {
		o = append(o, k+"="+v)
	}
	return o
}
func (a *App) python() string {
	if p := os.Getenv("RENDERGHOR_PYTHON"); p != "" {
		return p
	}
	return filepath.Join(a.root, "engine", pyRel)
}
func (a *App) startSetup(onlyTest bool) error {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.setup.Running {
		return nil
	}
	if a.busy != "" {
		return errors.New("আগে রেন্ডারটা শেষ হোক")
	}
	if onlyTest && !a.setup.Ready {
		return errors.New("আগে ইঞ্জিন তৈরি করুন")
	}
	a.setup.Running, a.setup.Error, a.setup.Text, a.stopping = true, "", "", false
	a.setup.Step = 0
	if onlyTest {
		a.setup.Step = 4
	}
	go func() {
		err := a.install(onlyTest)
		a.mu.Lock()
		a.setup.Running, a.cmd = false, nil
		if err != nil {
			a.setup.Error = err.Error()
			if a.stopping {
				a.setup.Error = "থামানো হয়েছে। আবার চাপলে যেটুকু নামানো হয়েছে সেখান থেকে চলবে।"
			}
		} else {
			a.setup.Ready, a.setup.Runtime = true, RuntimeVersion
		}
		s := a.setup
		a.mu.Unlock()
		save(filepath.Join(a.root, "setup.json"), s)
	}()
	return nil
}
func (a *App) step(n int, t string) {
	a.mu.Lock()
	a.setup.Step, a.setup.Text = n, t
	a.mu.Unlock()
	a.say("== %s %s", steps[n], t)
}
func (a *App) run(dir string, name string, arg ...string) error {
	c := exec.Command(name, arg...)
	c.Dir, c.Env = dir, append(a.env(), "NODE_USE_SYSTEM_CA=1") // for downloads only
	return a.pipe(c, nil)
}
func (a *App) install(onlyTest bool) error {
	net := func(what string, err error) error {
		return fmt.Errorf("%s নামানো গেল না। ইন্টারনেট দেখে আবার চাপুন (%v)", what, err)
	}
	if !onlyTest {
		if n, err := freeBytes(a.root); err == nil && n < 6<<30 {
			return fmt.Errorf("জায়গা কম: %.1f GB খালি আছে, অন্তত ৬ GB লাগবে", float64(n)/1e9)
		}
		bin := filepath.Join(a.root, "bin")
		if err := os.MkdirAll(bin, 0o755); err != nil {
			return err
		}
		uv := filepath.Join(bin, "uv"+exe)
		a.step(0, "")
		if h, err := fileSum(uv); err != nil || h != readText(uv+".sha256") {
			if err := a.getUV(uv); err != nil {
				return net("সহায়ক প্রোগ্রাম", err)
			}
		}
		venv := filepath.Join(a.root, "engine")
		if a.python() == filepath.Join(venv, pyRel) {
			a.step(1, "")
			if _, err := os.Stat(a.python()); err != nil {
				os.RemoveAll(venv)
				if err := a.run(a.root, uv, "venv", "--python", "3.13", "--seed", venv); err != nil {
					return net("Python", err)
				}
			}
			a.step(2, "প্রায় "+packSize+" MB, একবারই লাগে")
			lf := filepath.Join(a.root, "packages.txt")
			if err := os.WriteFile(lf, lockText, 0o644); err != nil {
				return err
			}
			in := []string{"pip", "install", "--python", a.python(), "--reinstall", "--require-hashes", "--only-binary", ":all:", "-r", lf}
			if err := a.run(a.root, uv, in...); err != nil {
				a.mu.Lock()
				stop := a.stopping
				a.mu.Unlock()
				if stop {
					return err
				}
				// PyPI keeps only recent Blender versions, blender.org keeps all of them
				if err := a.run(a.root, uv, append(in, "--extra-index-url", "https://download.blender.org/pypi/", "--index-strategy", "unsafe-best-match")...); err != nil {
					return net("Blender", err)
				}
			}
			if err := a.afterInstall(); err != nil {
				return err
			}
			a.step(3, "")
			if err := a.run(a.root, a.python(), "-m", "playwright", "install", "--only-shell", "chromium"); err != nil {
				// the Edge or Chrome of this computer draws the same pictures
				b := ""
				for _, x := range browsers() {
					if _, e := os.Stat(x); e == nil {
						b = x
						break
					}
				}
				if b == "" || os.WriteFile(filepath.Join(bin, "browser.txt"), []byte(b), 0o644) != nil {
					return net("ব্রাউজার", err)
				}
				a.say("own browser not loaded, using %s", b)
			} else {
				os.Remove(filepath.Join(bin, "browser.txt"))
			}
			if err := a.run(a.root, a.python(), "-c", "import imageio_ffmpeg,shutil,sys;shutil.copy(imageio_ffmpeg.get_ffmpeg_exe(),sys.argv[1])", filepath.Join(bin, "ffmpeg"+exe)); err != nil {
				return fmt.Errorf("ffmpeg তৈরি হয়নি (%v)", err)
			}
			_ = os.Chmod(filepath.Join(bin, "ffmpeg"+exe), 0o755)
			os.RemoveAll(filepath.Join(a.root, "cache"))
		}
	}
	return a.testDevice()
}

// testDevice traces one small picture on every way to the graphics card until one gives a real picture
func (a *App) testDevice() error {
	t := filepath.Join(a.root, "selftest")
	os.RemoveAll(t)
	if err := os.CopyFS(t, engineFS()); err != nil {
		return err
	}
	old := ""
	for _, k := range tryDevices {
		note := deviceHint
		if k == "CPU" {
			note = ""
		}
		a.step(4, note)
		var d *Device
		c := exec.Command(a.python(), filepath.Join("engine", "scripts", "run.py"), "--test", "--device", k)
		c.Dir, c.Env = t, a.env()
		slow := time.AfterFunc(15*time.Minute, func() { a.say("the test hangs, stopped"); killTree(c) })
		err := a.pipe(c, func(n map[string]any) {
			if n["stage"] == "device" {
				d = &Device{Sec: num(n["sec"])}
				d.Kind, _ = n["kind"].(string)
				d.OK, _ = n["ok"].(bool)
				d.System, _ = n["system"].(string)
				if l, ok := n["old"].([]any); ok && len(l) > 0 {
					old = fmt.Sprint(l[0])
				}
				if l, ok := n["names"].([]any); ok {
					for _, x := range l {
						d.Names = append(d.Names, fmt.Sprint(x))
					}
				}
			}
		})
		slow.Stop()
		a.mu.Lock()
		stop := a.stopping
		a.mu.Unlock()
		if stop {
			return errors.New("stopped")
		}
		if d != nil && d.Kind == "CPU" && k != "CPU" && !d.OK { // it looked for this kind of card and found none
			continue
		}
		if err == nil && d != nil && d.OK {
			if d.Kind == "CPU" {
				d.Note = noGPU
				if old != "" {
					d.Note = old + "-এর ড্রাইভার পুরোনো, তাই এখন প্রসেসর দিয়ে চলবে (ধীর)। " + newDriver
				}
			}
			a.mu.Lock()
			a.setup.Device = d
			a.mu.Unlock()
			return nil
		}
		a.say("device %s did not work: %v", k, err)
	}
	a.mu.Lock()
	a.setup.Ready = false // not even the processor made a picture: the engine is damaged and is installed afresh
	a.mu.Unlock()
	return errors.New("পরীক্ষার ছবিটা তৈরি হয়নি। আবার চাপলে ইঞ্জিন নতুন করে বসবে। তাতেও না হলে 'সমস্যার তথ্য কপি' চেপে পাঠান")
}
func (a *App) getUV(to string) error {
	a.say("downloading %s", uvURL)
	c := http.Client{Timeout: 10 * time.Minute}
	r, err := c.Get(uvURL)
	if err != nil {
		return err
	}
	defer r.Body.Close()
	d, err := io.ReadAll(io.LimitReader(r.Body, 200<<20))
	if err != nil {
		return err
	}
	if h := sha256.Sum256(d); r.StatusCode != 200 || hex.EncodeToString(h[:]) != uvSum {
		return fmt.Errorf("answer %d, file not as expected", r.StatusCode)
	}
	z, err := zip.NewReader(bytes.NewReader(d), int64(len(d)))
	if err != nil {
		return err
	}
	for _, f := range z.File {
		if path.Base(f.Name) == "uv"+exe {
			i, err := f.Open()
			if err != nil {
				return err
			}
			b, err := io.ReadAll(i)
			i.Close()
			if err != nil {
				return err
			}
			if err := os.WriteFile(to, b, 0o755); err != nil {
				return err
			}
			h := sha256.Sum256(b)
			return os.WriteFile(to+".sha256", []byte(hex.EncodeToString(h[:])), 0o644)
		}
	}
	return errors.New("uv not found in the package")
}
func fileSum(p string) (string, error) {
	d, err := os.ReadFile(p)
	if err != nil {
		return "", err
	}
	h := sha256.Sum256(d)
	return hex.EncodeToString(h[:]), nil
}
func readText(p string) string { d, _ := os.ReadFile(p); return strings.TrimSpace(string(d)) }

var ascii = regexp.MustCompile(`^[\x20-\x7e]+$`)
