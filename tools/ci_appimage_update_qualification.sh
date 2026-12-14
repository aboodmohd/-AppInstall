#!/usr/bin/env bash
# Genuine AppImage update qualification with upstream tools.
#
# Hosted-runner / disposable-machine only: it downloads AppImage tooling,
# builds throwaway AppImages and runs a local update server. Never run it on a
# live desktop. Usage: ci_appimage_update_qualification.sh <work-directory>
set -euo pipefail
if [[ "${GITHUB_ACTIONS:-}" != true && "${APPINSTALL_DISPOSABLE:-}" != 1 ]]; then
  echo 'Refusing to run outside a hosted runner or APPINSTALL_DISPOSABLE=1.' >&2
  exit 2
fi
work="${1:?usage: ci_appimage_update_qualification.sh <work-directory>}"
mkdir -p -- "$work"
cd -- "$work"
download() { [[ -s "$2" ]] || curl -fsSL --retry 3 -o "$2" "$1"; }
download https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage appimagetool
download https://github.com/AppImage/AppImageUpdate/releases/download/continuous/appimageupdatetool-x86_64.AppImage updatetool
download https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64 runtime-x86_64
echo '617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46  runtime-x86_64' | sha256sum -c -
chmod +x appimagetool updatetool

mode=()
if ! ./updatetool --appimage-extract-and-run --help >/dev/null 2>&1 && ! ./updatetool --help >/dev/null 2>&1; then
  echo 'FAIL: the upstream AppImage update tool cannot run here.' >&2
  exit 1
fi
# Prefer mounted execution; fall back explicitly to extraction when FUSE is absent.
if [[ ! -e /dev/fuse ]] || ! command -v fusermount >/dev/null; then
  mode=(--appimage-extract-and-run)
  echo 'NOTE: FUSE is unavailable; using the upstream extracted fallback.'
else
  echo 'FUSE is available; using mounted AppImage execution.'
fi

make_appdir() { # directory payload
  rm -rf "$1"; mkdir -p "$1"
  printf '#!/bin/sh\nprintf "%%s\\n" %s\n' "'$2'" > "$1/AppRun"
  chmod +x "$1/AppRun"
  printf '[Desktop Entry]\nType=Application\nName=UpdateFixture\nExec=AppRun\nIcon=fixture\nCategories=Utility;\n' > "$1/fixture.desktop"
  printf 'PNG' > "$1/fixture.png"
}
build_release() { # appdir output-directory
  rm -rf out; mkdir out
  ARCH=x86_64 ./appimagetool "${mode[@]}" --runtime-file runtime-x86_64 \
    -u 'zsync|http://127.0.0.1:8000/UpdateFixture.AppImage.zsync' "$1" out/UpdateFixture.AppImage >/dev/null 2>&1
  mv -f out/UpdateFixture.AppImage UpdateFixture.AppImage.zsync "$2/"
}
run_image() { rm -rf /tmp/appimage_extracted_*; "$@" "${mode[@]}"; }
update() { ./updatetool "${mode[@]}" -O "$@" 2>&1 | tail -4; }

rm -rf repo; mkdir repo
make_appdir AppDir-v1 v1
build_release AppDir-v1 repo
cp repo/UpdateFixture.AppImage v1.AppImage
cp v1.AppImage old.AppImage
chmod +x v1.AppImage old.AppImage
make_appdir AppDir-v2 v2
build_release AppDir-v2 repo

cat > serve.py <<'PY'
import http.server, os, re, time
class Handler(http.server.BaseHTTPRequestHandler):
    delay = float(os.environ.get('THROTTLE', '0'))
    def do_GET(self):
        path = os.path.join(os.getcwd(), self.path.lstrip('/'))
        if not os.path.isfile(path):
            self.send_error(404); return
        with open(path, 'rb') as stream:
            data = stream.read()
        start, end = 0, len(data) - 1
        match = re.match(r'bytes=(\d+)-(\d*)', self.headers.get('Range') or '')
        if match:
            start = int(match.group(1))
            end = int(match.group(2) or end)
            self.send_response(206)
            self.send_header('Content-Range', f'bytes {start}-{end}/{len(data)}')
        else:
            self.send_response(200)
        body = data[start:end + 1]
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Accept-Ranges', 'bytes')
        self.end_headers()
        for offset in range(0, len(body), 4096):
            self.wfile.write(body[offset:offset + 4096])
            self.wfile.flush()
            time.sleep(self.delay)
    def log_message(self, *args):
        pass
http.server.HTTPServer(('127.0.0.1', 8000), Handler).serve_forever()
PY
server=0
start_server() { # throttle
  (cd repo && exec env THROTTLE="$1" python3 ../serve.py) >/tmp/appinstall-zsync-server.log 2>&1 &
  server=$!
  for _ in $(seq 1 20); do
    if (exec 3<>/dev/tcp/127.0.0.1/8000) 2>/dev/null; then return 0; fi
    sleep 0.25
  done
  echo 'FAIL: local update server did not start' >&2
  exit 1
}
stop_server() {
  [[ "$server" -gt 0 ]] || return 0
  kill "$server" 2>/dev/null || true
  wait "$server" 2>/dev/null || true
  server=0
  for _ in $(seq 1 20); do
    if ! (exec 3<>/dev/tcp/127.0.0.1/8000) 2>/dev/null; then return 0; fi
    sleep 0.25
  done
  echo 'FAIL: local update server did not stop' >&2
  exit 1
}
trap stop_server EXIT
start_server 0

printf 'fresh v1: '; run_image ./old.AppImage
update old.AppImage
printf 'after standard update: '; run_image ./old.AppImage
grep -q '^v2$' <(run_image ./old.AppImage) && echo 'PASS: standard AppImage update applied'

rm -f old.AppImage
cp v1.AppImage old.AppImage
echo 'FAILED-UPDATE: stopping the local server'
stop_server
status=0
update old.AppImage || status=$?
printf 'after failed update: '; run_image ./old.AppImage
test "$status" -ne 0
grep -q '^v1$' <(run_image ./old.AppImage) && echo 'PASS: failed update left the original AppImage intact'

echo 'INTERRUPTED-UPDATE: throttled local server'
start_server 0.5
./updatetool "${mode[@]}" -O old.AppImage >/tmp/appinstall-interrupted-update.log 2>&1 &
updater=$!
sleep 2
kill "$updater" 2>/dev/null || true
wait "$updater" 2>/dev/null || true
printf 'after interruption: '; run_image ./old.AppImage
grep -q '^v1$' <(run_image ./old.AppImage) && echo 'PASS: interrupted update left the original AppImage intact'
update old.AppImage
printf 'after retry: '; run_image ./old.AppImage
grep -q '^v2$' <(run_image ./old.AppImage) && echo 'PASS: retry completed after interruption'
