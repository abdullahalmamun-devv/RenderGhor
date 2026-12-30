package main

import (
	_ "embed"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
)

//go:embed lock/mac.txt
var lockText []byte

const (
	osName     = "mac"
	packSize   = "৪৫০"
	uvURL      = "https://files.pythonhosted.org/packages/4f/b6/53273f03693939d28b735d44d37dadd578187efefab8f91e1b3fdfb5dbfe/uv-0.14.0-py3-none-macosx_11_0_arm64.whl"
	uvSum      = "facb765f1064d5831935155ff350e181a691aeb57671edac3df03e4fc19c43ee"
	deviceHint = "প্রথমবার Mac কয়েক মিনিট সময় নেয়, অপেক্ষা করুন"
	noGPU      = "Mac-এর গ্রাফিক্স চিপ কাজে লাগানো যায়নি, তাই প্রসেসর দিয়ে চলবে (ধীর)। macOS 13 বা নতুন লাগে।"
	newDriver  = ""
)

var tryDevices = []string{"METAL", "CPU"}

// detach: macOS starts an app only once. A second double click would do nothing while a render runs without a window.
// So the app hands over to a copy of itself in the background and ends, and every double click starts afresh.
func detach(root, arg string) bool {
	if has("--serve") || has("--no-window") {
		return false
	}
	me, err := os.Executable()
	if err != nil {
		return false
	}
	d, err := os.ReadFile(me)
	to := filepath.Join(root, "bin", "RenderGhor-"+Version)
	if err != nil || os.MkdirAll(filepath.Dir(to), 0o755) != nil {
		return false
	}
	os.Remove(to)
	if os.WriteFile(to, d, 0o755) != nil {
		return false
	}
	c := exec.Command(to, "--serve")
	if arg != "" {
		c.Args = append(c.Args, arg)
	}
	c.SysProcAttr = &syscall.SysProcAttr{Setsid: true}
	return c.Start() == nil
}
func home() string   { h, _ := os.UserHomeDir(); return h }
func appDir() string { return filepath.Join(home(), "Library", "Application Support", "RenderGhor") }
func outDir() string { return filepath.Join(home(), "Movies", "RenderGhor") }
func keepAwake() func() {
	c := exec.Command("caffeinate", "-i", "-w", strconv.Itoa(os.Getpid()))
	if c.Start() != nil {
		return func() {}
	}
	return func() { _ = c.Process.Kill(); _ = c.Wait() }
}
func openWindow(url, profile string) {
	for _, b := range []string{"/Applications/Google Chrome.app", "/Applications/Microsoft Edge.app", "/Applications/Brave Browser.app"} {
		if _, err := os.Stat(b); err == nil {
			if exec.Command("open", "-na", b, "--args", "--app="+url, "--user-data-dir="+profile, "--window-size=1120,780", "--no-first-run", "--no-default-browser-check").Run() == nil {
				return
			}
		}
	}
	_ = exec.Command("open", url).Run()
}
func reveal(f string) error { return exec.Command("open", "-R", f).Run() }

// pickFolder: Safari unpacks a downloaded ZIP by itself, then only a folder is left
func pickFolder() string {
	o, err := exec.Command("osascript", "-e", "activate", "-e", `POSIX path of (choose folder with prompt "RenderGhor: প্রজেক্টের ফোল্ডার বাছুন")`).Output()
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(o))
}
func fatal(m string) {
	_ = exec.Command("osascript", "-e", `display alert "RenderGhor" message `+strconv.Quote(m)).Run()
	os.Exit(1)
}

func browsers() []string {
	return []string{"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"}
}
