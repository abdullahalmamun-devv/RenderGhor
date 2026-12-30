# RenderGhor

ভিডিও প্রজেক্টের ZIP টেনে ছাড়ুন, **Render** চাপুন। ভিডিও তৈরি হবে আপনার নিজের গ্রাফিক্স কার্ডে। Windows ও Mac।

*A small Windows and Mac app: drop in a project ZIP, press Render, and the film is made on your own graphics card. [English below](#english).*

![রেন্ডার চলছে](docs/rendering.png)

## ডাউনলোড

[Releases](../../releases/latest) পেজ থেকে নিন:

| | ফাইল | যা লাগবে |
|---|---|---|
| Windows | `RenderGhor-Windows.zip` | Windows 10 বা 11, NVIDIA ড্রাইভার 580 বা নতুন |
| Mac | `RenderGhor-Mac.zip` | M1 বা নতুন চিপ, macOS 13 বা নতুন |
| পরীক্ষার প্রজেক্ট | `Khataghor-render-test.zip` | এটা Extract করবেন না, টুলে ছেড়ে দিন |

প্রথমবার টুলটা নিজের ইঞ্জিন নামিয়ে নেয় (প্রায় ৭০০ MB)। ১০ GB খালি জায়গা রাখুন।

**প্রথমবার খোলা:** অ্যাপটা কোনো কোম্পানির সাইন করা না। Windows-এ *More info > Run anyway*, Mac-এ *System Settings > Privacy & Security > Open Anyway*।

**সাবধান:** প্রজেক্ট ZIP-এর ভেতরে প্রোগ্রাম থাকে, যা আপনার কম্পিউটারে চলে। শুধু নিজের বা বিশ্বস্ত কারও ZIP খুলুন।

## English

- Finds the graphics card by itself: OptiX or CUDA on Windows, Metal on a Mac, otherwise the processor.
- Three qualities, live picture, time left. Stop at any time and continue later.
- Everything it installs stays in one folder: `%LOCALAPPDATA%\RenderGhor` or `~/Library/Application Support/RenderGhor`. Delete it to remove everything.
- **Project ZIPs contain programs that run on your computer.** Open only ZIPs you made yourself or trust.

### State of testing

Every change is tried on real Windows and macOS machines of GitHub: the engine is prepared, the sample project is rendered, stopped, continued and finished ([results](../../actions)). Those machines have no graphics card, so this proves everything except the graphics card itself. **RTX cards and Apple graphics are not confirmed yet.** Reports are welcome in the issues.

### What a project ZIP is

`render.json` lists the shots, the size and length of the film, and the SHA-256 of every file. The app copies only listed files with matching sums, then runs `engine/scripts/run.py` from the ZIP, which ray traces the 3D shots with Blender's Cycles, draws the titles and joins the finished sound. Progress comes back as `@@{...}` lines.

### Build

Needs Go. `./build.sh` writes both downloads to `dist/`. Signing the Mac app needs `codesign` on a Mac or [`rcodesign`](https://github.com/indygreg/apple-platform-rs) elsewhere.

| Folder | |
|---|---|
| `app/` | the app: window, setup, ZIP check, rendering. `plat_*.go` holds what differs between systems |
| `app/ui/` | the window, one HTML file |
| `app/lock/` | exact versions and hashes of everything the setup installs |
| `samples/` | an invented project to try the app with |
| `test/drive.py` | uses the real app like a person would, also in the automatic tests |

The typeface Anek Bangla is under the SIL Open Font License (`app/ui/FONT-LICENSE.txt`).
