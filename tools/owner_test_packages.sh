#!/usr/bin/env bash
# Build tiny, inert AppInstall test packages. Installs nothing.
# Only writes inside the given output directory (default under /tmp).
set -euo pipefail
if [[ $EUID -eq 0 && "${GITHUB_ACTIONS:-}" != true ]]; then
  echo 'Run as your regular desktop user, not root.' >&2; exit 2
fi
out="${1:-/tmp/appinstall-owner-test}"
mkdir -p -- "$out"
out="$(realpath -- "$out")"
case "$out" in
  /tmp/*|"$HOME"/*) ;;
  *) echo 'Refusing to write outside /tmp or your home directory.' >&2; exit 2 ;;
esac
name=appinstall-owner-probe
version=1.0
icon="$out/probe.png"
printf '%s' 'iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAFklEQVR42mPQnXmGJMQwqmFUw/DVAAAYGZIQKxM24wAAAABJRU5ErkJggg==' | base64 -d > "$icon"

# Decode the fixture independently (PNG chunks, CRCs and the IDAT stream)
# before handing it to AppInstall. A fallback icon must never hide a bad fixture.
validate_png() { # file
  python3 - "$1" <<'VALIDATE'
import struct, sys, zlib
from pathlib import Path
data = Path(sys.argv[1]).read_bytes()
if data[:8] != b'\x89PNG\r\n\x1a\n':
    raise SystemExit('fixture PNG has an invalid signature')
position, chunks = 8, {}
while position < len(data):
    length = struct.unpack('>I', data[position:position + 4])[0]
    kind = data[position + 4:position + 8]
    payload = data[position + 8:position + 8 + length]
    crc = struct.unpack('>I', data[position + 8 + length:position + 12 + length])[0]
    if zlib.crc32(kind + payload) & 0xffffffff != crc:
        raise SystemExit('fixture PNG has a bad CRC in ' + kind.decode())
    chunks[kind] = chunks.get(kind, b'') + payload
    position += 12 + length
header = chunks.get(b'IHDR', b'')
if len(header) != 13:
    raise SystemExit('fixture PNG has no valid IHDR')
width, height, depth, color = struct.unpack('>IIBB', header[:10])
if (width, height, depth, color) != (16, 16, 8, 2):
    raise SystemExit('fixture PNG has unexpected dimensions or color type')
raw = zlib.decompress(chunks.get(b'IDAT', b''))
if len(raw) != height * (width * 3 + 1):
    raise SystemExit('fixture PNG IDAT does not decode to the declared image')
print('fixture PNG decoded:', width, 'x', height)
VALIDATE
}
validate_png "$icon"
report=()

# --- AppImage ---------------------------------------------------------------
if command -v mksquashfs >/dev/null && command -v curl >/dev/null; then
  appdir="$out/AppDir"; rm -rf -- "$appdir"; mkdir -p -- "$appdir"
  printf '#!/bin/sh\nprintf "AppInstall owner probe: %%s\\n" "$*"\n' > "$appdir/AppRun"
  chmod +x "$appdir/AppRun"
  cp -- "$icon" "$appdir/probe.png"
  printf '[Desktop Entry]\nType=Application\nName=AppInstall Owner Probe\nExec=AppRun\nIcon=probe\nCategories=Utility;\n' > "$appdir/$name.desktop"
  runtime="$out/runtime-x86_64"
  if [[ ! -s "$runtime" ]]; then
    curl -fsSL --retry 3 -o "$runtime" https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64
  fi
  expected=617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46
  actual="$(sha256sum "$runtime" | cut -d' ' -f1)"
  if [[ "$actual" == "$expected" ]]; then
    mksquashfs "$appdir" "$out/payload.squashfs" -noappend -no-progress >/dev/null
    cat "$runtime" "$out/payload.squashfs" > "$out/$name-$version-x86_64.AppImage"
    chmod +x "$out/$name-$version-x86_64.AppImage"
    report+=("AppImage: PASS ($out/$name-$version-x86_64.AppImage)")
  else
    report+=("AppImage: NOT TESTED (runtime checksum mismatch)")
  fi
else
  report+=("AppImage: NOT TESTED (mksquashfs or curl missing)")
fi

# --- DEB --------------------------------------------------------------------
if command -v dpkg-deb >/dev/null; then
  root="$out/deb-root"; rm -rf -- "$root"; mkdir -p -- "$root/DEBIAN" "$root/usr/bin" \
    "$root/usr/share/applications" "$root/usr/share/icons/hicolor/16x16/apps"
  printf 'Package: %s\nVersion: %s\nArchitecture: all\nMaintainer: Owner <owner@localhost>\nDescription: Inert AppInstall owner acceptance probe\n' "$name" "$version" > "$root/DEBIAN/control"
  printf '#!/bin/sh\nprintf "AppInstall owner probe: %%s\\n" "$*"\n' > "$root/usr/bin/$name"
  chmod +x "$root/usr/bin/$name"
  cp -- "$icon" "$root/usr/share/icons/hicolor/16x16/apps/$name.png"
  printf '[Desktop Entry]\nType=Application\nName=AppInstall Owner Probe\nExec=%s\nIcon=%s\nCategories=Utility;\n' "$name" "$name" > "$root/usr/share/applications/$name.desktop"
  dpkg-deb --root-owner-group -b "$root" "$out/${name}_${version}_all.deb" >/dev/null
  report+=("DEB: PASS ($out/${name}_${version}_all.deb)")
else
  report+=("DEB: NOT TESTED (dpkg-deb missing)")
fi

# --- RPM --------------------------------------------------------------------
if command -v rpmbuild >/dev/null; then
  top="$out/rpmbuild"; rm -rf -- "$top"
  mkdir -p -- "$top"/{BUILD,BUILDROOT,RPMS,SOURCES,SPECS,SRPMS}
  cat > "$top/SPECS/$name.spec" <<SPEC
Name: $name
Version: $version
Release: 1
Summary: Inert AppInstall owner acceptance probe
License: MIT
BuildArch: noarch
%description
Inert probe used only for owner acceptance testing.
%install
mkdir -p %{buildroot}/usr/bin %{buildroot}/usr/share/applications
printf '#!/bin/sh\nprintf "AppInstall owner probe: %%s\\\\n" "\$*"\n' > %{buildroot}/usr/bin/$name
chmod +x %{buildroot}/usr/bin/$name
printf '[Desktop Entry]\nType=Application\nName=AppInstall Owner Probe\nExec=$name\nIcon=$name\nCategories=Utility;\n' > %{buildroot}/usr/share/applications/$name.desktop
%files
/usr/bin/$name
/usr/share/applications/$name.desktop
SPEC
  rpmbuild --quiet -bb --define "_topdir $top" "$top/SPECS/$name.spec"
  report+=("RPM: PASS ($(find "$top/RPMS" -name '*.rpm' -print -quit))")
else
  report+=("RPM: NOT TESTED (rpmbuild missing)")
fi

# --- Flatpak ----------------------------------------------------------------
printf 'Flatpak preview placeholder for AppInstall owner acceptance.\n' > "$out/$name.flatpak"
report+=("Flatpak: preview placeholder only ($out/$name.flatpak); real install NOT TESTED (runtime is too large for this disk)")

printf '\n%s\n' "${report[@]}"
echo "Test packages are in $out. Nothing was installed."
