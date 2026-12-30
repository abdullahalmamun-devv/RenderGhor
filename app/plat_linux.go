package main

import (
	_ "embed"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
)

//go:embed lock/linux.txt
var lockText []byte

const (
	osName     = "linux"
	packSize   = "৬০০"
	uvURL      = "https://files.pythonhosted.org/packages/82/2e/71128f4d8235d7d82560f0c9ab305f26880a2122e4402f464dff7aae14f1/uv-0.14.0-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl"
	uvSum      = "db600d1278ae358b79cad74f956e1e147a9d234303dbf67c2749bb9f0446bb66"
	deviceHint = ""
	noGPU      = "গ্রাফিক্স কার্ড পাওয়া যায়নি, তাই প্রসেসর দিয়ে চলবে (ধীর)।"
	newDriver  = ""
)

var tryDevices = []string{"auto", "CPU"}

func appDir() string {
	if d := os.Getenv("RENDERGHOR_DIR"); d != "" {
		return d
	}
	h, _ := os.UserHomeDir()
	return filepath.Join(h, ".local", "share", "RenderGhor")
}
func outDir() string                 { h, _ := os.UserHomeDir(); return filepath.Join(h, "Videos", "RenderGhor") }
func keepAwake() func()              { return func() {} }
func openWindow(url, profile string) { _ = exec.Command("xdg-open", url).Start() }
func reveal(f string) error          { return exec.Command("xdg-open", filepath.Dir(f)).Start() }
func pickFolder() string             { return "" }
func fatal(m string)                 { fmt.Fprintln(os.Stderr, m); os.Exit(1) }

func detach(root, arg string) bool { return false }

func browsers() []string { return []string{"/usr/bin/google-chrome", "/usr/bin/chromium"} }
