package main

import (
	_ "embed"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"syscall"
	"unsafe"

	"golang.org/x/sys/windows"
)

//go:embed lock/win.txt
var lockText []byte

const (
	osName     = "windows"
	exe        = ".exe"
	packSize   = "৫৫০"
	uvURL      = "https://files.pythonhosted.org/packages/bf/58/06a44d31faa6c149eb8ff52b5f8788a1a7ab49a99600d648c49c96d0f53d/uv-0.14.0-py3-none-win_amd64.whl"
	uvSum      = "bf2aa77b0798ddc74520593c4a89f37deca603761eec08a792587a934f42ecb3"
	deviceHint = "এক মিনিটের মতো লাগতে পারে"
	noGPU      = "গ্রাফিক্স কার্ড কাজে লাগানো যায়নি, তাই প্রসেসর দিয়ে চলবে (ধীর)। NVIDIA-র কার্ড থাকলে ড্রাইভার 580 বা নতুন লাগবে। আপডেট করে আবার পরীক্ষা করুন।"
	newDriver  = "NVIDIA ড্রাইভার 580 বা নতুন ভার্সনে আপডেট করে আবার পরীক্ষা করুন।"
)

var pyRel = filepath.Join("Scripts", "python.exe")
var tryDevices = []string{"OPTIX", "CUDA", "auto", "CPU"}
var (
	k32     = syscall.NewLazyDLL("kernel32.dll")
	u32     = syscall.NewLazyDLL("user32.dll")
	shell32 = syscall.NewLazyDLL("shell32.dll")
)

func appDir() string {
	d := filepath.Join(os.Getenv("LOCALAPPDATA"), "RenderGhor")
	// some of the libraries cannot read folders with Bangla letters in their name
	if os.Getenv("LOCALAPPDATA") == "" || !ascii.MatchString(d) || len(d) > 70 {
		s := os.Getenv("SystemDrive")
		if s == "" {
			s = "C:"
		}
		d = s + `\RenderGhor`
	}
	return d
}
func outDir() string {
	if v, err := windows.KnownFolderPath(windows.FOLDERID_Videos, 0); err == nil && v != "" {
		return filepath.Join(v, "RenderGhor")
	}
	h, _ := os.UserHomeDir()
	return filepath.Join(h, "Videos", "RenderGhor")
}
func hide(c *exec.Cmd) {
	c.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
}
func killTree(c *exec.Cmd) {
	if c.Process == nil {
		return
	}
	k := exec.Command("taskkill", "/T", "/F", "/PID", strconv.Itoa(c.Process.Pid))
	hide(k)
	if k.Run() != nil {
		_ = c.Process.Kill()
	}
}
func keepAwake() func() {
	// ES_CONTINUOUS | ES_SYSTEM_REQUIRED belongs to one thread, so it is repeated from a loop
	stop := make(chan bool)
	f := k32.NewProc("SetThreadExecutionState")
	go func() {
		for {
			_, _, _ = f.Call(0x00000001)
			select {
			case <-stop:
				return
			case <-after(30):
			}
		}
	}()
	return func() { close(stop) }
}
func freeBytes(p string) (uint64, error) {
	s, err := syscall.UTF16PtrFromString(p)
	if err != nil {
		return 0, err
	}
	var free, total, all uint64
	r, _, e := k32.NewProc("GetDiskFreeSpaceExW").Call(uintptr(unsafe.Pointer(s)), uintptr(unsafe.Pointer(&free)), uintptr(unsafe.Pointer(&total)), uintptr(unsafe.Pointer(&all)))
	if r == 0 {
		return 0, e
	}
	return free, nil
}
func openWindow(url, profile string) {
	for _, b := range browsers() {
		if _, err := os.Stat(b); err == nil {
			if exec.Command(b, "--app="+url, "--user-data-dir="+profile, "--window-size=1120,780", "--no-first-run", "--no-default-browser-check").Start() == nil {
				return
			}
		}
	}
	o, _ := syscall.UTF16PtrFromString("open")
	u, _ := syscall.UTF16PtrFromString(url)
	_, _, _ = shell32.NewProc("ShellExecuteW").Call(0, uintptr(unsafe.Pointer(o)), uintptr(unsafe.Pointer(u)), 0, 0, 1)
}
func reveal(f string) error {
	c := exec.Command("explorer.exe")
	c.SysProcAttr = &syscall.SysProcAttr{CmdLine: `explorer.exe /select,"` + f + `"`}
	return c.Start()
}
func pickFolder() string { return "" }
func fatal(m string) {
	t, _ := syscall.UTF16PtrFromString("RenderGhor")
	s, _ := syscall.UTF16PtrFromString(m)
	_, _, _ = u32.NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(s)), uintptr(unsafe.Pointer(t)), 0x10)
	os.Exit(1)
}

func detach(root, arg string) bool { return false }

func browsers() []string {
	return []string{os.Getenv("ProgramFiles(x86)") + `\Microsoft\Edge\Application\msedge.exe`, os.Getenv("ProgramFiles") + `\Microsoft\Edge\Application\msedge.exe`, os.Getenv("ProgramFiles") + `\Google\Chrome\Application\chrome.exe`, os.Getenv("ProgramFiles(x86)") + `\Google\Chrome\Application\chrome.exe`, os.Getenv("LOCALAPPDATA") + `\Google\Chrome\Application\chrome.exe`}
}

// together: everything the program starts belongs to one job. Closing it ends all of them, also when this app is killed.
func together(c *exec.Cmd) func() {
	none := func() {}
	j, err := windows.CreateJobObject(nil, nil)
	if err != nil {
		return none
	}
	i := windows.JOBOBJECT_EXTENDED_LIMIT_INFORMATION{BasicLimitInformation: windows.JOBOBJECT_BASIC_LIMIT_INFORMATION{LimitFlags: windows.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE}}
	_, _ = windows.SetInformationJobObject(j, windows.JobObjectExtendedLimitInformation, uintptr(unsafe.Pointer(&i)), uint32(unsafe.Sizeof(i)))
	p, err := windows.OpenProcess(windows.PROCESS_SET_QUOTA|windows.PROCESS_TERMINATE, false, uint32(c.Process.Pid))
	if err == nil {
		_ = windows.AssignProcessToJobObject(j, p)
		_ = windows.CloseHandle(p)
	}
	return func() { _ = windows.CloseHandle(j) }
}

// alone: true for the first copy of the app only. The lock ends with the process.
func alone(root string) bool {
	n, _ := windows.UTF16PtrFromString(`Local\RenderGhor`)
	h, err := windows.CreateMutex(nil, false, n)
	if err == windows.ERROR_ALREADY_EXISTS {
		_ = windows.CloseHandle(h) // or this copy itself would keep it alive
		return false
	}
	return true
}

// afterInstall: a clean Windows has no Visual C++ libraries. They came along as a package and are put beside the private Python.
func (a *App) afterInstall() error {
	if _, err := os.Stat(filepath.Join(os.Getenv("SystemRoot"), "System32", "msvcp140_2.dll")); err == nil {
		return nil
	}
	return a.run(a.root, a.python(), "-c", "import sys,os,glob,shutil\nfor f in glob.glob(os.path.join(sys.prefix,'**','*140*.dll'),recursive=True):\n  if 'site-packages' not in f:\n    t=os.path.join(sys.base_prefix,os.path.basename(f))\n    os.path.exists(t) or shutil.copy(f,t)")
}
