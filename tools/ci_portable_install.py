#!/usr/bin/env python3
"""Prepare a signed portable candidate in a disposable source copy for CI.

The checkout is copied, a disposable GPG key is substituted into the copy's
install-user.sh trust anchor (test-only), the portable archive is built from
that copy, a genuine signed manifest is generated and the archive is extracted.
Prints the paths the workflow needs as one JSON object.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.signed_release_fixture import (  # noqa: E402
    NAMES, create_fixture, generate_key, substitute_installer)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        raise SystemExit("Usage: ci_portable_install.py <checkout> <workspace>")
    checkout, workspace = Path(argv[0]).resolve(), Path(argv[1]).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    source = workspace / 'source'
    if source.exists():
        shutil.rmtree(source)
    shutil.copytree(checkout, source, ignore=shutil.ignore_patterns('.git', 'dist'))
    home = workspace / 'gnupg'
    fingerprint, public = generate_key(home)
    temporary = source / 'install-user.sh.new'
    substitute_installer(source / 'install-user.sh', temporary, fingerprint, public)
    os.replace(temporary, source / 'install-user.sh')
    dist = workspace / 'dist'
    subprocess.run(['bash', 'tools/build_portable.sh', str(dist)],
                   cwd=source, check=True, timeout=120)
    archive = next(dist.glob('appinstall-*-portable.tar.gz'))
    version = archive.name.split('-')[1]
    unused = workspace / 'unused'
    unused.mkdir(exist_ok=True)
    artifacts = {'portable': archive}
    for family, pattern in NAMES.items():
        if family != 'portable':
            path = unused / pattern.format(v=version)
            path.write_text('unused test asset\n')
            artifacts[family] = path
    fixture = workspace / 'fixture'
    create_fixture(fixture, version, artifacts)
    extracted = workspace / 'extracted'
    extracted.mkdir(exist_ok=True)
    subprocess.run(['tar', '-xzf', str(archive), '-C', str(extracted)],
                   check=True, timeout=60)
    print(json.dumps({
        'archive': str(archive), 'version': version,
        'manifest': str(fixture / 'appinstall-release.json'),
        'signature': str(fixture / 'appinstall-release.json.asc'),
        'folder': str(extracted / ('appinstall-' + version)),
    }))
    return 0


if __name__ == '__main__':
    sys.exit(main())
