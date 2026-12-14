#!/usr/bin/env bash
# Disposable GitHub Actions container only. Never run on a desktop host.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${CI:-}" == true && -f /.dockerenv && $EUID == 0 ]]
[[ ! -e /usr/bin/pkexec ]]
repo="$PWD"
fixture="$(mktemp -d)"
chmod 755 "$fixture"
trap 'rm -rf -- "$fixture"' EXIT
mkdir -p "$fixture"/{source,feed,bin}
cp -a "$repo"/. "$fixture/source/"
cd "$fixture/source"
useradd --create-home --shell /bin/bash appinstall-ci
chown -R appinstall-ci:appinstall-ci "$fixture/source"

build_package() {
    local version="$1"
    sed -i "s/^pkgver=.*/pkgver=$version/" PKGBUILD
    sed -i "s/^VERSION=.*/VERSION=\"$version\"/" appinstall
    printf '# AppInstall %s\n\nDesktop updater CI fixture.\n' "$version" > RELEASE_NOTES.md
    if [[ "$FAMILY" == arch ]]; then
        runuser -u appinstall-ci -- bash -c 'makepkg --noconfirm --skipinteg'
        mv "abood-appinstall-$version-1-any.pkg.tar.zst" "$fixture/feed/"
    else
        bash tools/build_deb.sh "$fixture/feed"
    fi
}

build_package 1.2.2
build_package 1.2.3
cd "$fixture/feed"
if [[ "$FAMILY" == arch ]]; then
    pacman -U --noconfirm ./abood-appinstall-1.2.2-1-any.pkg.tar.zst
    old='abood-appinstall-1.2.2-1-any.pkg.tar.zst'
    new='abood-appinstall-1.2.3-1-any.pkg.tar.zst'
    installer=/usr/lib/abood-appinstall/appinstall-installer
else
    apt-get install -y --no-install-recommends ./abood-appinstall_1.2.2-1_all.deb
    old='abood-appinstall_1.2.2-1_all.deb'
    new='abood-appinstall_1.2.3-1_all.deb'
    installer=/usr/lib/abood-appinstall/appinstall-installer
fi
rm -- "$old"
PYTHONPATH="$fixture/source" python3 - "$FAMILY" "$new" "$installer" <<'PY'
import json
import sys
from pathlib import Path

from tools.signed_release_fixture import NAMES, create_fixture

family, package, installer = sys.argv[1:]
version = "1.2.3"
assets = {family: Path(package)}
for other, name in NAMES.items():
    if other != family:
        path = Path(name.format(v=version))
        path.write_text(f"Unused {other} test asset\n")
        assets[other] = path
create_fixture("signed", version, assets, installer=installer)
prefix = f"https://github.com/aboodmohd/-AppInstall/releases/download/v{version}/"
Path("release.json").write_text(json.dumps({
    "tag_name": "v" + version, "draft": False, "prerelease": False,
    "assets": [{"name": name, "browser_download_url": prefix + name}
               for name in (package, "SHA256SUMS", "appinstall-release.json",
                            "appinstall-release.json.asc")],
}))
PY
cp signed/SHA256SUMS signed/correct-sums

# Redirect only the updater's expected HTTPS URLs to known local files.
cat > "$fixture/bin/curl" <<'SHIM'
#!/usr/bin/env bash
set -euo pipefail
output=
args=("$@")
for ((i=0; i < ${#args[@]} - 1; i++)); do
    if [[ "${args[i]}" == -o ]]; then output="${args[i+1]}"; fi
done
case "${args[-1]}" in
    https://api.github.com/repos/aboodmohd/-AppInstall/releases/latest)
        cat "$APPINSTALL_FIXTURE/release.json" ;;
    https://github.com/aboodmohd/-AppInstall/releases/download/v1.2.3/*)
        name="${args[-1]##*/}"
        case "$name" in
            SHA256SUMS|appinstall-release.json|appinstall-release.json.asc)
                cp "$APPINSTALL_FIXTURE/signed/$name" "$output" ;;
            abood-appinstall-1.2.3-1-any.pkg.tar.zst|abood-appinstall_1.2.3-1_all.deb)
                cp "$APPINSTALL_FIXTURE/$name" "$output" ;;
            *) exit 22 ;;
        esac ;;
    *) exit 22 ;;
esac
SHIM
chmod 755 "$fixture/bin/curl"

# Replace the authorization prompt only inside the test container.
cat > /usr/bin/pkexec <<'SHIM'
#!/usr/bin/env bash
set -euo pipefail
[[ "$1" == --disable-internal-agent ]]
shift
[[ "$1" == /usr/bin/pacman || "$1" == /usr/bin/apt-get ]]
case "$APPINSTALL_AUTHORIZATION" in
    allow) exec sudo -n -- "$@" ;;
    interrupt)
        sudo -n -- "$@"
        kill -KILL "$PPID"
        ;;
    *) exit 126 ;;
esac
SHIM
chmod 755 /usr/bin/pkexec
printf '%s\n' 'appinstall-ci ALL=(root) NOPASSWD: /usr/bin/pacman, /usr/bin/apt-get' > /etc/sudoers.d/appinstall-ci
chmod 440 /etc/sudoers.d/appinstall-ci

run_update() {
    local decision="$1"
    shift
    runuser -u appinstall-ci -- env PATH="$fixture/bin:$PATH" \
        APPINSTALL_FIXTURE="$fixture/feed" APPINSTALL_AUTHORIZATION="$decision" \
        bash "$fixture/feed/signed/install-trust-test.sh" "$@"
}

run_update deny --desktop-check | grep -Fx 'APPINSTALL_UPDATE=v1.2.3'
status=0
run_update allow --desktop-update v1.2.3 > missing-evidence.log 2>&1 || status=$?
if [[ "$status" -eq 0 ]] || ! grep -F 'Legacy native registry evidence' missing-evidence.log; then
    cat missing-evidence.log >&2
    exit 1
fi
test "$(abood-appinstall --version)" = 'appinstall 1.2.2'
runuser -u appinstall-ci -- bash -c \
    'mkdir -p "$HOME/.local/share/appinstall"; printf "{}\n" > "$HOME/.local/share/appinstall/launchers.json"'

status=0
run_update deny --desktop-update v1.2.3 > denied.log 2>&1 || status=$?
if [[ "$status" -eq 0 ]] || ! grep -F 'Signed release manifest verified.' denied.log; then
    cat denied.log >&2
    exit 1
fi
test "$(abood-appinstall --version)" = 'appinstall 1.2.2'

sed -E "s/^[0-9a-f]{64}(  $new)$/$(printf '%064d' 0)\1/" signed/correct-sums > signed/SHA256SUMS
status=0
run_update allow --desktop-update v1.2.3 > tampered.log 2>&1 || status=$?
if [[ "$status" -ne 3 ]] || ! grep -F 'SHA256SUMS does not match the signed manifest' tampered.log; then
    cat tampered.log >&2
    exit 1
fi
test "$(abood-appinstall --version)" = 'appinstall 1.2.2'
mv signed/correct-sums signed/SHA256SUMS

status=0
run_update interrupt --desktop-update v1.2.3 > interrupted.log 2>&1 || status=$?
test "$status" -ne 0
test "$(abood-appinstall --version)" = 'appinstall 1.2.3'
trust=/home/appinstall-ci/.local/state/appinstall
test -s "$trust/native-update-pending/appinstall-release.json.asc"
python3 - "$trust" <<'PY'
import json
from pathlib import Path
import sys

floor = json.loads((Path(sys.argv[1]) / "trust-state.json").read_text())
assert floor["sequence"] == 0 and floor["authenticated"] is False
PY
mv release.json offline-release.json
status=0
run_update deny --desktop-check > recovery-check.log 2>&1 || status=$?
test "$status" -eq 6
grep -F 'APPINSTALL_UPDATE_ERROR=recovery-required:' recovery-check.log
output="$(run_update deny --desktop-update v1.2.3)" || { printf "%s\n" "$output"; exit 1; }
printf "%s\n" "$output" | grep -Fx 'APPINSTALL_UPDATED=v1.2.3'
test ! -e "$trust/native-update-pending"
mv offline-release.json release.json
test "$(abood-appinstall --version)" = 'appinstall 1.2.3'
grep -Fx '# AppInstall 1.2.3' /usr/share/abood-appinstall/RELEASE_NOTES.md
python3 - <<'PY'
import json
from pathlib import Path

root = Path("/home/appinstall-ci/.local/state/appinstall")
evidence = root / "legacy-migration-evidence.json"
metadata = json.loads(evidence.read_text())
assert evidence.stat().st_mode & 0o777 == 0o600
assert metadata["installed_version"] == "1.2.2"
assert metadata["transaction_context"] == "native-migration"
assert metadata["authenticated"] is False
assert json.loads((root / "trust-state.json").read_text())["release"] == "1.2.3"
PY
output="$(runuser -u appinstall-ci -- env PATH="$fixture/bin:$PATH" \
    APPINSTALL_FIXTURE="$fixture/feed" "$installer" --desktop-check)"
! grep -q '^APPINSTALL_UPDATE=' <<<"$output"
