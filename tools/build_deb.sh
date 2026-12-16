#!/usr/bin/env bash
set -euo pipefail

srcdir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="${1:-.}"
mkdir -p -- "$output_dir"
output_dir="$(realpath -- "$output_dir")"
pkgdir="$(mktemp -d)"
trap 'rm -rf -- "$pkgdir"' EXIT

# Reuse the system package payload and version from the Arch recipe.
source "$srcdir/PKGBUILD"
package

install -m0644 "$srcdir/LICENSE" "$pkgdir/usr/share/doc/abood-appinstall/copyright"
rm -r -- "$pkgdir/usr/share/licenses"

install -d "$pkgdir/DEBIAN"
cat > "$pkgdir/DEBIAN/control" <<CONTROL
Package: $pkgname
Version: $pkgver-$pkgrel
Architecture: all
Section: utils
Priority: optional
Maintainer: Abood <abood@localhost>
Depends: bash, coreutils, curl, python3, xdg-utils, python3-pyside6.qtwidgets | python3-pyqt6, python3-pyside6.qtquick | python3-pyqt6.qtquick, python3-pyside6.qtquickwidgets | python3-pyqt6.qtquick, python3-pyside6.qtqml | python3-pyqt6.qtqml, qml6-module-qtquick, qml6-module-qtquick-controls, qml6-module-qtquick-layouts, qml6-module-qtquick-templates, qml6-module-qtquick-window, qml6-module-qtqml-workerscript
Recommends: desktop-file-utils, shared-mime-info, libarchive-tools, zenity | kdialog
Suggests: pkexec, flatpak, python3-gi, gir1.2-flatpak-1.0, podman, distrobox, squashfs-tools, binutils, libfuse2t64, libnotify-bin
Homepage: $url
Description: $pkgdesc
 Review and install Linux application packages from the desktop.
CONTROL

cat > "$pkgdir/DEBIAN/prerm" <<'PRERM'
#!/bin/sh
if [ "$1" = remove ] || [ "$1" = purge ]; then
  [ -x /usr/lib/abood-appinstall/detach-native-launchers.sh ] &&
    /usr/lib/abood-appinstall/detach-native-launchers.sh || true
fi
PRERM
chmod 0755 "$pkgdir/DEBIAN/prerm"
dpkg-deb --root-owner-group --build "$pkgdir" "$output_dir/${pkgname}_${pkgver}-${pkgrel}_all.deb"
