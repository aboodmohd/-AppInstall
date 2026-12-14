#!/usr/bin/env python3
"""Verify GitHub artifact attestations against the exact approved build identity."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys

REPOSITORY = 'aboodmohd/-AppInstall'
WORKFLOW = 'aboodmohd/-AppInstall/.github/workflows/release-candidate.yml'
SOURCE_REF = 'refs/heads/main'
SHA = re.compile(r'[0-9a-f]{40}')


def verify_artifact(artifact, source_digest, source_ref=SOURCE_REF, runner=subprocess.run):
    path = Path(artifact)
    if path.is_symlink() or not path.is_file():
        raise ValueError('Attestation subject is not a regular file: ' + str(path))
    if not SHA.fullmatch(source_digest):
        raise ValueError('Source digest must be a 40-character commit SHA.')
    if not source_ref.startswith('refs/'):
        raise ValueError('Source ref must be a fully qualified Git ref.')
    gh = shutil.which('gh')
    if not gh:
        raise ValueError('GitHub CLI is required for attestation verification.')
    command = [
        gh, 'attestation', 'verify', str(path.resolve()),
        '--repo', REPOSITORY,
        '--signer-workflow', WORKFLOW,
        '--source-digest', source_digest,
        '--source-ref', source_ref,
    ]
    result = runner(command, capture_output=True, text=True)
    if result.returncode:
        raise ValueError('Attestation refused for ' + path.name + ': ' +
                         (result.stderr or result.stdout).strip()[-1000:])
    return command


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--artifact', action='append', required=True)
    parser.add_argument('--source-digest', required=True)
    parser.add_argument('--source-ref', default=SOURCE_REF)
    options = parser.parse_args(argv)
    try:
        for artifact in options.artifact:
            verify_artifact(artifact, options.source_digest, options.source_ref)
    except ValueError as error:
        print('Attestation gate: ' + str(error), file=sys.stderr)
        return 1
    print('Attestation gate: verified ' + str(len(options.artifact)) + ' artifact(s).')
    return 0


if __name__ == '__main__':
    sys.exit(main())
