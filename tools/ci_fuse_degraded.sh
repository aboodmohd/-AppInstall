#!/usr/bin/env bash
# Genuine FUSE-unavailable acceptance in a disposable container (hosted CI only).
# Builds a trusted type-2 fixture on the runner, then delegates the degraded
# matrix to tools/ci_fuse_degraded_container.sh inside an isolated container.
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
chmod 777 "$work"

mkdir -p "$work/appdir"
printf '[Desktop Entry]\nType=Application\nName=FuseMatrix\nExec=AppRun --flag\n' \
  > "$work/appdir/fixture.desktop"
cat > "$work/appdir/AppRun" <<'SH'
#!/bin/sh
printf 'PASS|%s|%s|%s\n' "$*" "${APPDIR:-}" "${APPIMAGE:-}" >> "$MARK_LOG"
SH
chmod +x "$work/appdir/AppRun"
mksquashfs "$work/appdir" "$work/payload.squashfs" -no-progress -all-time 0 -mkfs-time 0 >/dev/null
curl -fsSL --retry 3 -o "$work/runtime" \
  https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64
echo '617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46  '"$work/runtime" | sha256sum -c -
cat "$work/runtime" "$work/payload.squashfs" > "$work/FuseMatrix.AppImage"
chmod +x "$work/FuseMatrix.AppImage"

docker run --rm --privileged --device /dev/fuse \
  -v "$root:/repo:ro" -v "$work:/work" ubuntu:24.04 \
  bash /repo/tools/ci_fuse_degraded_container.sh
