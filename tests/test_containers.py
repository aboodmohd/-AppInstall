import base64
import importlib.util
import hashlib
import io
import json
import os
from pathlib import Path
import signal
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('containers', ROOT / 'container_backend.py')
c=importlib.util.module_from_spec(spec); spec.loader.exec_module(c)

def tar(files):
    buf=io.BytesIO()
    with tarfile.open(fileobj=buf,mode='w:gz') as output:
        for name,data in files.items():
            entry=tarfile.TarInfo(name); entry.size=len(data); output.addfile(entry,io.BytesIO(data))
    return buf.getvalue()

def deb(arch='amd64',files=None):
    fields=f'Package: example\nVersion: 1.0\nArchitecture: {arch}\nDescription: Example app\nDepends: libc6\nMaintainer: Example\n'.encode()
    result=b'!<arch>\n'
    for name,data in [('debian-binary',b'2.0\n'),('control.tar.gz',tar({'./control':fields})),('data.tar.gz',tar(files or {'./usr/share/applications/example.desktop':b'[Desktop Entry]'}))]:
        header=f'{name+"/":<16}{0:<12}{0:<6}{0:<6}{100644:<8}{len(data):<10}`\n'.encode()
        result+=header+data+(b'\n' if len(data)%2 else b'')
    return result

def rpm():
    def header(fields):
        content=b''; index=b''
        for key,value in fields.items():
            index+=struct.pack('>IIII',key,6,len(content),1); content+=value.encode()+b'\0'
        return b'\x8e\xad\xe8\x01'+b'\0'*4+struct.pack('>II',len(fields),len(content))+index+content
    signature=header({}); signature+=b'\0'*((-len(signature))%8)
    return b'\xed\xab\xee\xdb'+b'\0'*92+signature+header({1000:'example',1001:'1',1002:'2',1022:'x86_64',1004:'Example',1005:'Description',1015:'Maintainer',1049:'libc'})

class ContainerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.env=patch.dict(os.environ,{'XDG_DATA_HOME':str(self.root/'data'),'XDG_STATE_HOME':str(self.root/'state')}); self.env.start()
        self.arch=patch.object(c.platform,'machine',return_value='x86_64'); self.arch.start()
    def tearDown(self):
        self.arch.stop(); self.env.stop(); self.tmp.cleanup()
    def inspect(self,data,name='file with spaces; $.deb'):
        path=self.root/name; path.write_bytes(data); return c.inspect_package(path)
    def engine(self):
        with patch.object(c.os,'geteuid',return_value=1000):
            engine=c.Engine(); self.addCleanup(engine.close); return engine
    def _rpm_info(self):
        info = dict(name='opencode', kind='rpm', container='fedora-apps',
                    image='fedora:44', sha256='a'*64,
                    file=str(self.root/'opencode.rpm'), version='2.4.3-1',
                    architecture='x86_64', description='', dependencies='',
                    maintainer='')
        Path(info['file']).write_bytes(b'pkg')
        return info

    def test_retry_skips_package_install_when_already_installed(self):
        engine = self.engine()
        info = dict(name='opencode', kind='rpm', container='fedora-apps',
                    image='fedora:44', sha256='a'*64,
                    file=str(self.root/'opencode.rpm'), version='2.4.3-1',
                    architecture='x86_64', description='', dependencies='',
                    maintainer='')
        Path(info['file']).write_bytes(b'pkg')
        info['sha256'] = hashlib.sha256(b'pkg').hexdigest()
        key = engine.key(info)
        engine.registry[key] = dict(info, status='needs-repair', exports=[], icons=[])
        calls = []
        def enter(_info, args, **kwargs):
            calls.append(args)
            if args[:1] == ['rpm'] and '-q' in args:
                return b'2.4.3-1\n'
            if args[:1] == ['rpm'] and '-ql' in args:
                return b'/usr/share/applications/ai.opencode.desktop\n'
            return b''
        engine.enter = enter
        record = engine.install(info, lambda entries: None)
        self.assertEqual(record['status'], 'installed')
        self.assertFalse(any('dnf' in args or 'install' in args for args in calls))

    # --- E-F2 regression: streamed container commands must reap their child on
    # reporter/I/O failure and must not hang forever. ---

    def _run_progress(self, args, reporter, timeout=None):
        created = []
        real_popen = c.subprocess.Popen
        def spy(*a, **k):
            proc = real_popen(*a, **k)
            created.append(proc)
            return proc
        token = c.PROGRESS.set(reporter)
        try:
            with patch.object(c.subprocess, 'Popen', side_effect=spy):
                kwargs = {} if timeout is None else {'timeout': timeout}
                return c.command(args, **kwargs), created
        finally:
            c.PROGRESS.reset(token)

    def test_progress_reporter_exception_terminates_process(self):
        created = []
        real_popen = c.subprocess.Popen
        def spy(*a, **k):
            proc = real_popen(*a, **k)
            created.append(proc)
            return proc
        def reporter(line):
            raise RuntimeError('reporter boom')
        token = c.PROGRESS.set(reporter)
        try:
            with patch.object(c.subprocess, 'Popen', side_effect=spy):
                with self.assertRaises(RuntimeError):
                    c.command(['/bin/sh', '-c', 'echo start; sleep 30'])
        finally:
            c.PROGRESS.reset(token)
        self.assertEqual(len(created), 1)
        self.assertIsNotNone(created[0].poll(), 'child must be reaped, not orphaned')

    def test_progress_path_enforces_timeout(self):
        seen = []
        def reporter(line):
            seen.append(line)
        with self.assertRaises(RuntimeError) as caught:
            self._run_progress(
                ['/bin/sh', '-c', 'while :; do echo tick; sleep 0.05; done'],
                reporter, timeout=1)
        self.assertIn('time limit', str(caught.exception))

    def test_progress_path_enforces_timeout_on_silent_hang(self):
        # Recheck 2: a child that produces NO output and hangs must still be
        # killed at the deadline. The old between-line deadline check could
        # never fire here because readline blocks; the watchdog can.
        created = []
        real_popen = c.subprocess.Popen
        def spy(*a, **k):
            proc = real_popen(*a, **k)
            created.append(proc)
            return proc
        token = c.PROGRESS.set(lambda line: None)
        try:
            with patch.object(c.subprocess, 'Popen', side_effect=spy):
                with self.assertRaises(RuntimeError) as caught:
                    c.command(['/bin/sh', '-c', 'sleep 30'], timeout=1)
        finally:
            c.PROGRESS.reset(token)
        self.assertIn('time limit', str(caught.exception))
        self.assertEqual(len(created), 1)
        # The child was killed and reaped, not orphaned.
        self.assertIsNotNone(created[0].poll())

    # --- GUI-F4 regression: a held operation lock surfaces as a clear busy
    # error, and a read-only open never rewrites interrupted statuses. ---

    def test_concurrent_engine_raises_busy(self):
        first = self.engine()  # holds operation.lock
        with patch.object(c.os, 'geteuid', return_value=1000):
            with self.assertRaises(c.ContainerBusyError):
                c.Engine()
        first.close()

    def test_read_only_open_preserves_interrupted_status(self):
        writer = self.engine()
        writer.registry['deb:x'] = {'status': 'installing', 'kind': 'deb', 'name': 'x'}
        writer.save()
        writer.close()
        with patch.object(c.os, 'geteuid', return_value=1000):
            reader = c.Engine(repair_interrupted=False)
            try:
                self.assertEqual(reader.registry['deb:x']['status'], 'installing')
            finally:
                reader.close()
            repair = c.Engine()
            try:
                self.assertEqual(repair.registry['deb:x']['status'], 'needs-repair')
            finally:
                repair.close()

    # --- E-F6 / E-F7 regression: bounded package cache + bounded inspect ---

    def test_prune_package_cache_removes_unreferenced_old_entries(self):
        packages = c.state_dir()/'packages'
        packages.mkdir(parents=True, exist_ok=True)
        orphan_old = packages/('a'*64 + '.deb')
        orphan_old.write_bytes(b'x')
        os.utime(orphan_old, (0, 0))  # far outside any grace window
        orphan_recent = packages/('b'*64 + '.deb')
        orphan_recent.write_bytes(b'y')
        referenced = packages/('c'*64 + '.rpm')
        referenced.write_bytes(b'z')
        registry = {'deb:app': {'sha256': 'c'*64}}
        removed = c.prune_package_cache(grace_seconds=3600, now=time.time(),
                                        registry=registry)
        self.assertIn(orphan_old.name, removed)
        self.assertNotIn(orphan_recent.name, removed)  # within grace window
        self.assertFalse(orphan_old.exists())
        self.assertTrue(orphan_recent.exists())
        self.assertTrue(referenced.exists())  # referenced entries are never pruned

    def test_inspect_package_refuses_oversized_file(self):
        big = self.root/'huge.rpm'
        with big.open('wb') as stream:
            stream.truncate(4096)  # sparse: a real size without real bytes
        with patch.object(c, 'MAX_PACKAGE_BYTES', 1024):
            with self.assertRaises(ValueError) as caught:
                c.inspect_package(big)
        self.assertIn('too large', str(caught.exception))

    def _payload_temp_leftovers(self):
        tmp = Path(os.environ.get('TMPDIR', tempfile.gettempdir()))
        return list(tmp.glob('.appinstall-*-payload-*'))

    def test_inspect_package_cleans_payload_temp_on_success(self):
        # E-F7: the streamed payload temp file is removed after inspection.
        before = set(self._payload_temp_leftovers())
        self.inspect(deb(files={'./usr/share/applications/example.desktop':
                                b'[Desktop Entry]\nName=Example\nExec=example\n'}))
        after = set(self._payload_temp_leftovers())
        self.assertEqual(after - before, set(), 'payload temp file leaked')

    def test_inspect_package_cleans_payload_temp_on_failure(self):
        # E-F7: a post-stream validation failure (blocked system path) still
        # removes the streamed payload temp file.
        before = set(self._payload_temp_leftovers())
        with self.assertRaises(ValueError):
            self.inspect(deb(files={'./lib/modules/example.ko': b'module',
                                    './usr/share/applications/example.desktop':
                                    b'[Desktop Entry]\nName=Example\n'}))
        after = set(self._payload_temp_leftovers())
        self.assertEqual(after - before, set(), 'payload temp file leaked on failure')

    def test_inspect_package_leaks_no_payload_temp_on_malformed_inputs(self):
        # E-F7 (independent-review fix): EVERY failure path must unlink the
        # streamed payload temp file. These adversarial packages each fail AFTER
        # the payload temp file was created; none may leave one behind (a
        # repeatable disk-exhaustion vector on untrusted input).
        def ar(name, data, declared=None):
            size = len(data) if declared is None else declared
            return (f'{name+"/":<16}{0:<12}{0:<6}{0:<6}{100644:<8}{size:<10}`\n'.encode()
                    + data + (b'\n' if len(data) % 2 else b''))
        fields = (b'Package: example\nVersion: 1.0\nArchitecture: amd64\n'
                  b'Description: Example\nDepends: libc6\nMaintainer: Example\n')
        control = tar({'./control': fields})
        good = tar({'./usr/share/applications/example.desktop':
                    b'[Desktop Entry]\nName=Example\nExec=example\n'})
        head = b'!<arch>\n' + ar('debian-binary', b'2.0\n') + ar('control.tar.gz', control)
        cases = {
            # payload streams fine, then bsdtar cannot list it
            'garbage.deb': head + ar('data.tar.gz', b'not a valid archive, just bytes'),
            # duplicate payload member refused after the first temp file exists
            'duplicate.deb': head + ar('data.tar.gz', good) + ar('data.tar.gz', good),
            # a corrupt member header encountered after the payload streamed
            'corrupt_after.deb': head + ar('data.tar.gz', good) + b'X' * 60,
        }
        # truncated payload member: header declares more bytes than are present
        cases['truncated.deb'] = (head
            + f'{"data.tar.gz/":<16}{0:<12}{0:<6}{0:<6}{100644:<8}{9999:<10}`\n'.encode()
            + b'few')
        for name, data in cases.items():
            with self.subTest(case=name):
                before = set(self._payload_temp_leftovers())
                with self.assertRaises((ValueError, RuntimeError)):
                    self.inspect(data, name)
                after = set(self._payload_temp_leftovers())
                self.assertEqual(after - before, set(),
                                 f'{name} leaked a payload temp file')

    def test_inspect_package_streams_large_payload_within_memory_bound(self):
        # E-F7 / recheck: a large incompressible payload is inspected without
        # loading it into RAM. Inspect in a child process and compare peak RSS
        # against an import-only baseline; the delta must stay far below the
        # payload size if streaming is genuine.
        payload = os.urandom(20 * 1024 * 1024)  # incompressible ~20 MiB
        package = self.root / 'big.deb'
        package.write_bytes(deb(files={'./usr/share/applications/example.desktop':
                                       b'[Desktop Entry]\nName=Example\nExec=example\n',
                                       './usr/share/doc/big/blob.bin': payload}))
        script = (
            'import resource, sys\n'
            f'sys.path.insert(0, {str(ROOT)!r})\n'
            'import container_backend as c\n'
            'if len(sys.argv) > 1 and sys.argv[1] == "inspect":\n'
            f'    c.inspect_package({str(package)!r})\n'
            'print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)\n'
        )
        env = dict(os.environ, XDG_DATA_HOME=str(self.root/'data'),
                   XDG_STATE_HOME=str(self.root/'state'))
        baseline = int(subprocess.run([sys.executable, '-c', script], env=env,
                                      capture_output=True, text=True,
                                      timeout=120).stdout.strip().splitlines()[-1])
        measured = int(subprocess.run([sys.executable, '-c', script, 'inspect'],
                                      env=env, capture_output=True, text=True,
                                      timeout=180).stdout.strip().splitlines()[-1])
        # ru_maxrss is KiB on Linux. A whole-package load would add ~20 MiB on
        # top of the import baseline; streaming keeps the delta small. Allow a
        # generous 8 MiB of headroom for the bounded chunk/control buffers.
        delta_kib = measured - baseline
        self.assertLess(delta_kib, 8 * 1024,
                        f'peak RSS grew by {delta_kib} KiB inspecting a 20 MiB payload')

    def test_fresh_install_proceeds_when_package_query_fails(self):
        engine = self.engine()
        info = self._rpm_info()
        info['sha256'] = hashlib.sha256(b'pkg').hexdigest()
        calls = []
        def enter(_info, args, **kwargs):
            calls.append(args)
            if args[:1] == ['rpm'] and '-q' in args:
                if any('dnf' in argv for argv in calls):
                    return b'2.4.3-1\n'
                raise RuntimeError('package opencode is not installed')
            if args[:1] == ['rpm'] and '-ql' in args:
                return b'/usr/share/applications/ai.opencode.desktop\n'
            return b''
        engine.enter = enter
        record = engine.install(info, lambda entries: None)
        self.assertEqual(record['status'], 'installed')
        self.assertTrue(any('dnf' in args for args in calls))

    def test_hostile_installed_version_is_rejected(self):
        engine = self.engine()
        info = self._rpm_info()
        engine.enter = lambda *_a, **_k: b'EVIL VERSION WITH SPACES\n'
        self.assertEqual(engine._installed_version(info), '')

    def test_debian_installed_version_accepts_held_package(self):
        engine = self.engine()
        info = {'kind': 'deb', 'name': 'xterm'}
        for status, expected in (
                ('install ok installed', '398-1'),
                ('hold ok installed', '398-1'),
                ('deinstall ok config-files', ''),
                ('install reinstreq installed', '')):
            with self.subTest(status=status):
                response = f'Package: xterm\nStatus: {status}\nVersion: 398-1\n'.encode()
                with patch.object(engine, 'enter', return_value=response) as enter:
                    self.assertEqual(engine._installed_version(info), expected)
                enter.assert_called_once_with(info, ['dpkg-query', '-s', '--', 'xterm'])

    def test_debian_installed_version_uses_dpkg_status(self):
        engine = self.engine()
        with patch.object(engine, 'enter', return_value=(
                b'Package: xterm\nStatus: install ok installed\nVersion: 398-1\n')) as enter:
            self.assertEqual(engine._installed_version({'kind': 'deb', 'name': 'xterm'}), '398-1')
        enter.assert_called_once_with({'kind': 'deb', 'name': 'xterm'},
                                     ['dpkg-query', '-s', '--', 'xterm'])

    def test_deb_metadata_and_spaces(self):
        payload=deb(); info=self.inspect(payload); self.assertEqual(info['name'],'example'); self.assertEqual(info['dependencies'],'libc6')
        self.assertEqual(Path(info['file']).read_bytes(),payload); self.assertIn('spaces',info['source'])
    def test_deb_icon(self):
        info=self.inspect(deb(files={'./usr/share/pixmaps/example.png':base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAFklEQVR42mPQnXmGJMQwqmFUw/DVAAAYGZIQKxM24wAAAABJRU5ErkJggg==')})); self.assertEqual(Path(info['icon']).read_bytes(),base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAFklEQVR42mPQnXmGJMQwqmFUw/DVAAAYGZIQKxM24wAAAABJRU5ErkJggg=='))
    def test_deb_icon_cache_reuses_cached_preview(self):
        payload=deb(files={'./usr/share/pixmaps/example.png':base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAFklEQVR42mPQnXmGJMQwqmFUw/DVAAAYGZIQKxM24wAAAABJRU5ErkJggg==')})
        first=self.inspect(payload,'cached.deb')
        self.assertEqual(Path(first['icon']).read_bytes(),base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAFklEQVR42mPQnXmGJMQwqmFUw/DVAAAYGZIQKxM24wAAAABJRU5ErkJggg=='))
        second=self.inspect(payload,'cached.deb')
        self.assertEqual(second['icon'],first['icon'])

    def test_rpm_metadata(self):
        with patch.object(c,'archive',return_value=b'./usr/share/applications/example.desktop\n'):
            info=self.inspect(rpm(),'example.rpm')
        self.assertEqual(info['version'],'1-2'); self.assertEqual(info['maintainer'],'Maintainer')

    def test_stream_rpm_payload_offset_is_exact(self):
        # E-F7 regression: the streamed payload must begin at the END of the
        # main header — not its start, and with no lead/header bytes prepended.
        # The mocked-archive metadata test above cannot catch an offset error,
        # so assert the temp file byte-for-byte against a known payload.
        payload=b'PAYLOAD-BYTES-0123456789'*200
        pkg=rpm()+payload
        path=self.root/'offset.rpm'; path.write_bytes(pkg)
        _sha,size,_tags,payload_path=c._stream_rpm(path,c.MAX_PACKAGE_BYTES)
        try:
            self.assertEqual(Path(payload_path).read_bytes(),payload)
            self.assertEqual(size,len(pkg))  # every byte hashed exactly once
        finally:
            os.unlink(payload_path)
    def test_invalid(self):
        for payload in (b'',b'!<arch>\ninvalid',deb()[:-50]):
            with self.assertRaises((ValueError,RuntimeError,StopIteration)): self.inspect(payload)
    def test_invalid_rpm(self):
        with self.assertRaises(ValueError): self.inspect(b'invalid','example.rpm')
    def test_architecture(self):
        with self.assertRaisesRegex(ValueError,'architecture'): self.inspect(deb('arm64'))
    def test_arm64_host_accepts_only_arm64_packages(self):
        self.arch.stop()
        self.arch = patch.object(c.platform,'machine',return_value='aarch64'); self.arch.start()
        self.assertEqual(self.inspect(deb('arm64'))['name'],'example')
        self.assertEqual(self.inspect(deb('all'))['name'],'example')
        with self.assertRaisesRegex(ValueError,'architecture'): self.inspect(deb('amd64'))

    def test_services_rejected(self):
        with self.assertRaisesRegex(ValueError,'System packages'):
            self.inspect(deb(files={'./usr/lib/systemd/system/example.service':b'service'}))
    def test_engine_load_skips_malformed_records(self):
        with patch.object(c.os,'geteuid',return_value=1000):
            engine=c.Engine(); engine.close()
        engine.file.write_text(json.dumps({'deb:bad':'not a mapping'}))
        with patch.object(c.os,'geteuid',return_value=1000):
            recovered=c.Engine(); recovered.close()
        self.assertEqual(recovered.registry['deb:bad'],'not a mapping')

    def test_apt_sources_reject_signature_bypass(self):
        for source in (
            'deb [trusted=yes] http://deb.debian.org/debian trixie main\n',
            'deb [signed-by=/etc/apt/keyrings/vendor.gpg Trusted=Yes] https://vendor.example/repo stable main\n',
            'deb [trusted=1] http://deb.debian.org/debian trixie main\n',
            'Types: deb\nURIs: http://deb.debian.org/debian\nTrusted: on\n',
            'Types: deb\nURIs: http://deb.debian.org/debian\nCheck-Date: 0\n',
            'Types: deb\nURIs: http://deb.debian.org/debian\nCheck-Valid-Until: off\n',
            'Types: deb\nURIs: http://deb.debian.org/debian\nAllow-Insecure: true\n',
        ):
            with self.subTest(source=source), self.assertRaises(RuntimeError):
                c.validate_apt_sources(source)

    def test_commented_repository_not_enabled(self):
        c.validate_apt_sources('# http://snapshot.debian.org/archive/example\nURIs: http://deb.debian.org/debian')
        c.validate_apt_sources('Types: deb\nURIs: https://deb.debian.org\nSuites: stable\nComponents: main\n')
        with self.assertRaises(RuntimeError):
            c.validate_apt_sources('URIs: https://untrusted.example/repo')

    def test_apt_transaction_uses_scoped_source_tree(self):
        engine = self.engine()
        info = self.inspect(deb())
        options = ['-o', 'Dir::Etc::sourceparts=/tmp/trusted',
                   '-o', 'Dir::Etc::sourcelist=-',
                   '-o', 'DPkg::Lock::Timeout=30']
        with patch.object(engine, 'ensure'), \
             patch.object(engine, 'enter', return_value=b''), \
             patch.object(engine, 'apt_sources', return_value=(options, '/tmp/trusted')), \
             patch.object(engine, 'apt', side_effect=[b'', b'preview']) as apt:
            self.assertEqual(engine.transaction(info), 'preview')
            self.assertEqual(apt.call_args_list[1].args[1], options)

    def test_signed_vendor_source_kept_unsigned_fragment_dropped(self):
        engine = self.engine()
        info = self.inspect(deb())
        signed = ('Types: deb\nURIs: https://vendor.example/repo\nSuites: stable\n'
                  'Components: main\nSigned-By: /usr/share/keyrings/vendor.gpg\n')
        unsigned = 'Types: deb\nURIs: http://unknown.example/repo\nSuites: stable\nComponents: main\n'
        with patch.object(engine, 'enter', return_value=b''):
            self.assertIn('vendor.example', engine.safe_apt_source(info, signed))
            self.assertEqual(engine.safe_apt_source(info, unsigned), '')
            prefix = 'URIs: http://deb.debian.org/debian.attacker.example\nSuites: stable\nComponents: main\n'
            self.assertEqual(engine.safe_apt_source(info, prefix), '')
            commented = '# Signed-By: /usr/share/keyrings/vendor.gpg\nURIs: https://vendor.example/repo\n'
            self.assertEqual(engine.safe_apt_source(info, commented), '')
            trusted_fragment = 'URIs: http://deb.debian.org/debian\nTrusted: yes\nSuites: stable\n'
            self.assertEqual(engine.safe_apt_source(info, trusted_fragment), '')
            multi = ('URIs: http://deb.debian.org/debian https://evil.example/repo\n'
                     'Suites: stable\nComponents: main\n')
            self.assertEqual(engine.safe_apt_source(info, multi), '')
    def test_theme_icon_metadata(self):
        info=self.inspect(deb(files={'./usr/share/applications/example.desktop':b'[Desktop Entry]\nName=Example\nIcon=accessories-character-map\n'}))
        self.assertEqual(info['icon_name'],'accessories-character-map')
    def test_private_home_and_readonly_staging(self):
        engine=self.engine(); info=self.inspect(deb())
        from subprocess import CompletedProcess
        with patch.object(c.shutil,'which',return_value='/usr/bin/tool'),patch.object(c,'command',side_effect=[b'true',b'']) as command,patch.object(c.subprocess,'run',return_value=CompletedProcess([],1)),patch.object(engine,'enter',return_value=b''):
            engine.ensure(info)
        create=command.call_args_list[1].args[0]
        self.assertIn('--home',create)
        self.assertTrue(create[create.index('--volume')+1].endswith(':ro'))
    def test_fedora_repolist_headers_do_not_mask_unknown_ids(self):
        engine = self.engine()
        info = self._rpm_info()
        repos = (b'repo id               repo name\n'
                 b'fedora                Fedora 44 - aarch64\n'
                 b'fedora-cisco-openh264 Fedora 44 openh264 (From Cisco) - aarch64\n'
                 b'updates               Fedora 44 - aarch64 - Updates\n')
        with patch.object(c, 'require_backend_tools'), \
             patch.object(c, 'command', return_value=b'true'), \
             patch.object(c.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1)), \
             patch.object(engine, 'enter', return_value=repos) as enter:
            engine.ensure(info)
            enter.return_value = repos.replace(b'repo id', b'Repo-id')
            engine.ensure(info)
            for name in (b'repo', b'third-party'):
                with self.subTest(name=name), self.assertRaisesRegex(RuntimeError, 'unrecognized'):
                    enter.return_value = repos + name + b' Other repository\n'
                    engine.ensure(info)

    def test_hidden_helper_launchers_are_excluded(self):
        engine=self.engine(); info=self.inspect(deb())
        visible='/usr/share/applications/visible.desktop'
        hidden='/usr/share/applications/helper.desktop'
        deleted='/usr/share/applications/deleted.desktop'
        def read(info,args):
            flag = 'NoDisplay=true\n' if args[1]==hidden else ('Hidden=true\n' if args[1]==deleted else '')
            return ('[Desktop Entry]\nType=Application\nName=Example\nExec=example\n'+flag).encode()
        with patch.object(engine,'enter',side_effect=read):
            self.assertEqual(engine.visible_entries(info,[hidden,visible,deleted]),[visible])
    def test_uninstall_skips_malformed_registry_records(self):
        engine = self.engine(); info = self.inspect(deb())
        engine.registry['deb:example'] = dict(info, status='installed', exports=[], icons=[])
        engine.registry['bad'] = 'not a mapping'
        with patch.object(engine, 'enter', return_value=b''):
            engine.uninstall('deb:example', cleanup=())
        self.assertEqual(engine.registry['bad'], 'not a mapping')

    def test_export_failure_records_repair_status(self):
        engine=self.engine(); info=self.inspect(deb())
        engine.registry['deb:example']=dict(info,status='installed',exports=[])
        with patch.object(engine,'_export',side_effect=RuntimeError('collision')),self.assertRaises(RuntimeError):
            engine.export(info,'/usr/share/applications/example.desktop')
        self.assertEqual(engine.registry['deb:example']['status'],'needs-repair')
    def test_non_http_repositories_are_not_silently_trusted(self):
        for source in ('deb file:/tmp/repo stable main','URIs: /tmp/local-repo','URIs: http://deb.debian.org/debian\n file:/tmp/repo'):
            with self.assertRaises(RuntimeError):c.validate_apt_sources(source)
    def test_selection(self):
        self.assertEqual(c.SPECS['deb'][0],'debian-apps'); self.assertEqual(c.SPECS['rpm'][0],'fedora-apps')
    def test_root_rejected(self):
        with patch.object(c.os,'geteuid',return_value=0),self.assertRaises(RuntimeError): c.Engine()
    def test_install_and_duplicate(self):
        engine=self.engine(); info=self.inspect(deb())
        def enter(info,args):
            if args[0]=='mktemp':
                return b'/tmp/appinstall-apt-sources.test'
            if args[0]=='cat' and args[1].endswith('debian.sources'):
                return b'URIs: http://deb.debian.org/debian\n'
            if args[:2] == ['dpkg-query', '-s'] and installed:
                return b'Status: install ok installed\nVersion: 1.0\n'
            if 'install' in args:
                installed.append(True)
            if args[0]=='dpkg-query': return b'/usr/share/applications/example.desktop\n'
            return b''
        installed = []
        with patch.object(engine,'enter',side_effect=enter), \
             patch.object(engine,'write_container_file'), \
             patch.object(engine,'export',return_value=[{'path':'example.desktop','sha256':'hash'}]):
            engine.install(info,lambda items:items[0]); engine.install(info,lambda items:items[0])
        self.assertEqual(len(engine.registry),1); self.assertEqual(engine.registry['deb:example']['status'],'installed')
    def test_failure_and_interruption(self):
        for error in (RuntimeError('failure'),KeyboardInterrupt()):
            engine=self.engine(); info=self.inspect(deb())
            with patch.object(engine,'enter',side_effect=error),self.assertRaises(type(error)):
                engine.install(info,lambda items:None)
            self.assertEqual(json.loads(engine.file.read_text())['deb:example']['status'],'needs-repair')
            engine.close()
    def test_changed_file(self):
        engine=self.engine(); info=self.inspect(deb()); Path(info['file']).write_bytes(b'changed')
        with self.assertRaisesRegex(RuntimeError,'changed'): engine.install(info,lambda _:None)

    def test_replaced_after_container_confirmation(self):
        engine = self.engine()
        info = self._rpm_info()
        info['sha256'] = hashlib.sha256(b'pkg').hexdigest()
        consumed = []
        def enter(_info, args):
            if 'dnf' in args:
                Path(info['file']).write_bytes(b'other')
                consumed.append(Path(args[-1]).read_bytes())
            return b''
        with patch.object(engine, 'enter', side_effect=enter), \
             patch.object(engine, '_installed_version', side_effect=['', info['version']]):
            engine.install(info, lambda _: None)
        self.assertEqual(consumed, [b'pkg'])
    def test_uninstall_only_owned(self):
        engine=self.engine(); info=self.inspect(deb()); apps=self.root/'data/applications'; apps.mkdir(); owned=apps/'owned.desktop'; owned.write_bytes(b'owned')
        other=self.root/'other.desktop'; other.write_bytes(b'changed')
        import hashlib
        engine.registry['deb:example']=dict(info,exports=[dict(path=str(owned),sha256=hashlib.sha256(b'owned').hexdigest()),dict(path=str(other),sha256='old-hash')])
        with patch.object(engine,'enter',return_value=b''): engine.uninstall('deb:example')
        self.assertFalse(owned.exists()); self.assertTrue(other.exists()); self.assertFalse(engine.registry)
    def test_uninstall_removes_the_managed_desktop_shortcut(self):
        import desktop_shortcuts
        engine=self.engine(); info=self.inspect(deb())
        engine.registry['deb:example']=dict(info,exports=[])
        launcher=self.root/'demo-launcher.sh'; launcher.write_text('#!/bin/sh\nexit 0\n'); launcher.chmod(0o755)
        record={'key':'deb:example','name':'Example','description':'d','icon':'','icon_name':'example','raw':{'standalone_launcher':str(launcher)}}
        desktop=self.root/'Desktop'; desktop.mkdir()
        shortcut=desktop_shortcuts.add_shortcut(record,desktop=desktop)
        with patch.object(engine,'enter',return_value=b''): engine.uninstall('deb:example')
        self.assertFalse(shortcut.exists()); self.assertFalse(engine.registry)
    def test_uninstall_keeps_a_customized_desktop_shortcut(self):
        import desktop_shortcuts
        engine=self.engine(); info=self.inspect(deb())
        engine.registry['deb:example']=dict(info,exports=[])
        launcher=self.root/'demo-launcher.sh'; launcher.write_text('#!/bin/sh\nexit 0\n'); launcher.chmod(0o755)
        record={'key':'deb:example','name':'Example','description':'d','icon':'','icon_name':'example','raw':{'standalone_launcher':str(launcher)}}
        desktop=self.root/'Desktop'; desktop.mkdir()
        shortcut=desktop_shortcuts.add_shortcut(record,desktop=desktop)
        shortcut.write_text('[Desktop Entry]\nName=Customized\n')
        with patch.object(engine,'enter',return_value=b''): engine.uninstall('deb:example')
        self.assertTrue(shortcut.exists())
    def test_interrupted_registry_recovery(self):
        engine=self.engine(); info=self.inspect(deb())
        engine.registry['deb:example']=dict(info,status='installing'); engine.save(); engine.close()
        recovered=self.engine()
        self.assertEqual(recovered.registry['deb:example']['status'],'needs-repair')

    def test_transaction_uses_container_only(self):
        engine=self.engine(); info=self.inspect(deb())
        def enter(info, args):
            if args[0] == 'mktemp':
                return b'/tmp/appinstall-apt-sources.test'
            if args[0] == 'cat':
                return b'URIs: http://deb.debian.org/debian\n'
            return b'Package transaction'
        with patch.object(engine,'ensure'), \
             patch.object(engine,'enter',side_effect=enter) as mocked, \
             patch.object(engine,'write_container_file'):
            engine.transaction(info)
        apt_calls = [call.args[1] for call in mocked.call_args_list
                     if call.args[1] and call.args[1][0] == 'sudo']
        self.assertTrue(any('--simulate' in args and args[-1] == info['file']
                            for args in apt_calls))


def _wait_for_pids(path, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            parts = Path(path).read_text().split()
            if len(parts) >= 2:
                return [int(part) for part in parts[:2]]
        except (OSError, ValueError):
            pass
        time.sleep(0.01)
    raise AssertionError('child pids were not written')


def _process_is_dead(pid, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            state = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[0]
        except (OSError, IndexError):
            return True
        if state == 'Z':
            return True
        time.sleep(0.01)
    return False


class ContainerCancellationTests(unittest.TestCase):
    """Catalog-shutdown fix: a cancellable container command aborts in tens of
    milliseconds and kills its whole process group, including background
    descendants that keep the output pipe open after the leader exits."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.pids = self.root / 'pids.txt'
        self.addCleanup(self._kill_leftovers)

    def _kill_leftovers(self):
        try:
            pids = [int(part) for part in self.pids.read_text().split()]
        except (OSError, ValueError):
            return
        for pid in pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    def _script(self, name, body):
        path = self.root / name
        path.write_text('#!/bin/sh\n' + body)
        path.chmod(0o755)
        return path

    def _blocking_script(self, leader_exits=False):
        if leader_exits:
            return self._script('block-leader-exit', (
                'sleep 60 &\n'
                'echo "$$ $!" > ' + repr(str(self.pids)) + '\n'
                'exit 0\n'))
        return self._script('block', (
            'sleep 60 &\n'
            'child=$!\n'
            'echo "$$ $child" > ' + repr(str(self.pids)) + '\n'
            'wait "$child"\n'))

    def _cancel_once_started(self, cancelled):
        def trigger():
            _wait_for_pids(self.pids)
            cancelled.set()
        thread = threading.Thread(target=trigger, daemon=True)
        thread.start()
        return thread

    def test_cancellable_command_kills_child_and_descendants(self):
        script = self._blocking_script()
        cancelled = threading.Event()
        trigger = self._cancel_once_started(cancelled)
        start = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, r'^Container command cancelled\.$'):
            c.command([str(script)], timeout=30, cancelled=cancelled.is_set)
        elapsed = time.monotonic() - start
        trigger.join(2)
        self.assertLess(elapsed, 5)
        pids = _wait_for_pids(self.pids)
        self.assertEqual(len(pids), 2)
        for pid in pids:
            self.assertTrue(_process_is_dead(pid),
                            f'descendant pid {pid} survived cancellation')

    def test_cancellable_command_kills_descendant_after_leader_exits(self):
        script = self._blocking_script(leader_exits=True)
        cancelled = threading.Event()
        trigger = self._cancel_once_started(cancelled)
        start = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, r'^Container command cancelled\.$'):
            c.command([str(script)], timeout=30, cancelled=cancelled.is_set)
        elapsed = time.monotonic() - start
        trigger.join(2)
        self.assertLess(elapsed, 5)
        pids = _wait_for_pids(self.pids)
        self.assertTrue(_process_is_dead(pids[1]),
                        'background descendant holding the pipe survived')

    def test_cancellable_command_timeout_raises_timeout_expired(self):
        script = self._blocking_script()
        start = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            c.command([str(script)], timeout=0.5, cancelled=lambda: False)
        elapsed = time.monotonic() - start
        self.assertLess(elapsed, 5)
        pids = _wait_for_pids(self.pids)
        for pid in pids:
            self.assertTrue(_process_is_dead(pid),
                            f'descendant pid {pid} survived timeout')

    def test_cancellable_command_returns_output_and_preserves_failure(self):
        ok = self._script('ok', 'echo hello\n')
        self.assertEqual(c.command([str(ok)], cancelled=lambda: False), b'hello\n')
        bad = self._script('bad', 'echo denied >&2\nexit 3\n')
        with self.assertRaises(RuntimeError) as caught:
            c.command([str(bad)], cancelled=lambda: False)
        self.assertIn('denied', str(caught.exception))

    def test_engine_enter_forwards_cancellation_predicate(self):
        def cancelled():
            return False

        with patch.object(c, 'command', return_value=b'') as run:
            c.Engine.enter(object(), {'container': 'debian-apps'}, ['true'],
                           cancelled=cancelled)
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0],
                         ['distrobox', 'enter', '--name', 'debian-apps',
                          '--no-tty', '--', 'true'])
        self.assertIs(run.call_args.kwargs['cancelled'], cancelled)
