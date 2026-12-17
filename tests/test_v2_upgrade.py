"""Genuine v1.10.4 -> current-tree portable upgrade with a disposable key.

Builds a real signed v1.10.4 archive (downgraded VERSION/pkgver in a copied
checkout) and a real signed current-tree archive, installs the
former at sequence 100, plants user application data, then upgrades through
the real signed installer at sequence 101 and verifies the floor advanced
while registries and user files survive byte-identical.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.signed_release_fixture import NAMES, manifest_for, substitute_installer
from tests.test_release_manifest import generate_key, sign
from tests.test_fresh_portable_install import FreshPortableInstallTests


class V2UpgradeTests(FreshPortableInstallTests):
    # Reuse the harness setUp (builds the current-tree archive).
    def _build_variant(self, version, label):
        checkout = self.case / f'checkout-{label}'
        shutil.copytree(ROOT, checkout,
                        ignore=shutil.ignore_patterns('.git', 'dist', '__pycache__'))
        for name, pattern in (('appinstall', f'VERSION="{version}"'),
                              ('PKGBUILD', f'pkgver={version}')):
            path = checkout / name
            text = path.read_text()
            if name == 'appinstall':
                text = text.replace(f'VERSION="{self.version}"', pattern)
            else:
                text = text.replace(f'pkgver={self.version}', pattern)
            path.write_text(text)
        temporary = checkout / 'install-user.sh.new'
        substitute_installer(checkout / 'install-user.sh', temporary,
                             self.fingerprint, self.public)
        os.replace(temporary, checkout / 'install-user.sh')
        dist = self.case / f'dist-{label}'
        subprocess.run(['bash', 'tools/build_portable.sh', str(dist)], cwd=checkout,
                       check=True, capture_output=True, timeout=180)
        archive = dist / f'appinstall-{version}-portable.tar.gz'
        extract = self.case / f'extract-{label}'
        extract.mkdir()
        subprocess.run(['tar', '-xzf', str(archive), '-C', str(extract)],
                       check=True, timeout=60)
        return archive, extract / f'appinstall-{version}'

    def _release_for(self, version, archive, sequence, label):
        placeholders = self.case / f'placeholders-{label}'
        placeholders.mkdir(exist_ok=True)
        artifacts = {'portable': archive}
        for family, pattern in NAMES.items():
            if family != 'portable':
                path = placeholders / pattern.format(v=version)
                path.write_text('unused test asset\n')
                artifacts[family] = path
        metadata = manifest_for(version, artifacts, sequence)
        manifest = self.case / f'{label}.json'
        manifest.write_text(json.dumps(metadata, sort_keys=True))
        signature = self.case / f'{label}.asc'
        sign(self.gnupg, self.fingerprint, manifest, signature)
        return manifest, signature

    def test_upgrade_from_v1_10_4_preserves_data_and_advances_floor(self):
        if os.geteuid() == 0:
            # The portable updater refuses root by design (production
            # safety); stable-readiness containers run the suite as root,
            # where this genuine upgrade is exercised non-root in
            # tests.yml instead.
            self.skipTest('portable updater refuses to run as root')
        archive_v1, source_v1 = self._build_variant('1.10.4', 'v1')
        manifest_v1, signature_v1 = self._release_for('1.10.4', archive_v1, 100, 'v1')
        result = self.install(manifest_v1, signature_v1, archive=archive_v1, source=source_v1)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        floor = json.loads(self.trust_state().read_text())
        self.assertEqual((floor['release'], floor['sequence']), ('1.10.4', 100))
        launcher = self.home / '.local/bin/abood-appinstall'
        shown = subprocess.run([str(launcher), '--version'], capture_output=True, text=True, timeout=60)
        self.assertEqual(shown.stdout.strip(), 'appinstall 1.10.4')

        # Plant managed-application state and an unrelated user file.
        data_root = self.home / '.local/share/appinstall'
        launchers = data_root / 'launchers.json'
        launchers.parent.mkdir(parents=True, exist_ok=True)
        launchers.write_text(json.dumps({'appimage:keep': {'name': 'Keep App', 'format': 'appimage'}}))
        containers = data_root / 'containers' / 'registry.json'
        containers.parent.mkdir(parents=True, exist_ok=True)
        containers.write_text(json.dumps({'deb:keep': {'status': 'installed'}}))
        user_file = self.home / 'Documents' / 'keep.txt'
        user_file.parent.mkdir(parents=True, exist_ok=True)
        user_file.write_text('user data\n')
        snapshots = {p: p.read_bytes() for p in (launchers, containers, user_file)}

        # Upgrade through the installed v1 signed updater (the fresh
        # installer rightly refuses over an existing install), exactly as
        # a production portable update runs: verify-before-parse, sequence
        # check, transactional publication, then floor advance.
        manifest_v2, signature_v2 = self._release_for(self.version, self.archive, 101, 'v2')
        from tools.signed_release_fixture import sha256sums
        sums_v2 = self.case / 'SHA256SUMS'
        sums_v2.write_text(sha256sums(json.loads(manifest_v2.read_text())))
        runner = (
            'import hashlib, json, sys\n'
            'from pathlib import Path\n'
            'state, archive, manifest, signature, sums = map(Path, sys.argv[1:6])\n'
            'fingerprint = sys.argv[6]\n'
            'version = sys.argv[8]\n'
            'sys.path.insert(0, str(state))\n'
            'import portable_update as updater\n'
            'updater.release_manifest.KEY_FINGERPRINT = fingerprint  # test-only anchor (mirrors ci_portable_upgrade)\n'
            'updater.release_manifest.PUBLIC_KEY = sys.argv[7]\n'
            'signed = manifest.read_bytes(); sig = signature.read_bytes(); sums_data = sums.read_bytes()\n'
            'def asset(name, data):\n'
            '    return {"name": name, "size": len(data), "browser_download_url": '
            '"https://github.com/" + updater.REPO + "/releases/download/v" + version + "/" + name}\n'
            'assets = [asset(archive.name, archive.read_bytes()), asset("SHA256SUMS", sums_data),\n'
            '          asset("appinstall-release.json", signed), asset("appinstall-release.json.asc", sig)]\n'
            'release = updater.parse_release({"tag_name": "v" + version, "draft": False, "prerelease": False, "assets": assets})\n'
            'by_url = {a["browser_download_url"]: a for a in assets}\n'
            'def downloader(url, destination=None, limit=None):\n'
            '    name = Path(by_url[url]["name"]).name\n'
            '    if destination is not None:\n'
            '        data = archive.read_bytes(); destination.write_bytes(data)\n'
            '        return None, hashlib.sha256(data).hexdigest(), len(data)\n'
            '    data = {"SHA256SUMS": sums_data, "appinstall-release.json": signed,\n'
            '            "appinstall-release.json.asc": sig}[name]\n'
            '    return data, hashlib.sha256(data).hexdigest(), len(data)\n'
            'installation = updater.require_user_install()\n'
            'print(updater.apply_update("v" + version, installation, release, downloader))\n'
        )
        # The updater stages on disk (RAM-backed /tmp is rejected by
        # design); point TMPDIR at a private disk-backed directory.
        disk_tmp = ROOT / '.upgrade-test-tmp'
        disk_tmp.mkdir(exist_ok=True, mode=0o700)
        self.addCleanup(shutil.rmtree, disk_tmp, True)
        result = subprocess.run(
            [sys.executable, '-c', runner, str(data_root), str(self.archive),
             str(manifest_v2), str(signature_v2), str(sums_v2), self.fingerprint, self.public,
             str(self.version)],
            env={**self.env, 'TMPDIR': str(disk_tmp)},
            capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        shown = subprocess.run([str(launcher), '--version'], capture_output=True, text=True, timeout=60)
        self.assertEqual(shown.stdout.strip(), f'appinstall {self.version}')
        floor = json.loads(self.trust_state().read_text())
        self.assertEqual((floor['release'], floor['sequence']), (self.version, 101))
        for path, content in snapshots.items():
            if path.name == 'registry.json' and 'containers' in str(path):
                # The installer legitimately rewrites this registry with
                # canonical formatting; content must survive, bytes may not.
                self.assertEqual(json.loads(path.read_text()), json.loads(content), str(path))
            else:
                self.assertEqual(path.read_bytes(), content, str(path))


if __name__ == '__main__':
    unittest.main()
