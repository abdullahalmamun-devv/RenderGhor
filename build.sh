#!/usr/bin/env bash
# Builds the Windows and the Mac download into dist/. Needs Go. On a Mac the app is signed ad hoc with codesign, elsewhere with rcodesign if it is installed.
set -euo pipefail
cd "$(dirname "$0")"; ROOT=$PWD; D=$ROOT/dist; mkdir -p "$D/windows/RenderGhor" "$D/mac/RenderGhor/RenderGhor.app/Contents/MacOS" "$D/mac/RenderGhor/RenderGhor.app/Contents/Resources"
cd "$ROOT/app"
GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -trimpath -ldflags "-s -w -H windowsgui" -o "$D/windows/RenderGhor/RenderGhor.exe" .
A=$D/mac/RenderGhor/RenderGhor.app
GOOS=darwin GOARCH=arm64 CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o "$A/Contents/MacOS/RenderGhor" .
cp icon.icns "$A/Contents/Resources/"; cp "$ROOT/packaging/mac/Info.plist" "$A/Contents/"
if command -v codesign >/dev/null; then codesign --force --deep -s - "$A"; elif command -v rcodesign >/dev/null; then rcodesign sign "$A"; else echo "not signed: macOS will refuse this build"; fi
cp "$ROOT/packaging/README-windows.txt" "$D/windows/RenderGhor/README.txt"; cp "$ROOT/packaging/README-mac.txt" "$D/mac/RenderGhor/README.txt"
cd "$D/windows" && zip -qr "$D/RenderGhor-Windows.zip" RenderGhor; cd "$D/mac" && zip -qry "$D/RenderGhor-Mac.zip" RenderGhor
ls -l "$D"/*.zip
