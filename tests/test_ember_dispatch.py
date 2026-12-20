import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import install_engine as engine


class Dispatch(unittest.TestCase):
    def test_debian_requires_installed_status(self):
        info = dict(kind='deb', _plan_backend='native-deb', package_id='deb:example', version='1')
        with patch.object(engine.subprocess,'run') as run:
            run.return_value.returncode = 0
            run.return_value.stdout = '1'
            with self.assertRaises(engine.VerificationError):
                engine._verify(info, {})
            run.return_value.stdout = 'installed\t1'
            self.assertEqual(engine._verify(info, {}), {})

    def test_native_consumes_approved_bytes(self):
        for kind in ('deb','rpm'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)/('example.'+kind)
                path.write_bytes(b'approved')
                info = dict(kind=kind, name='example', version='1', file=str(path), size=8,
                            sha256=hashlib.sha256(b'approved').hexdigest())
                planned = dict(inspection=info,backend='native-'+kind,mutating_supported=True)
                def install(data):
                    path.write_bytes(b'other')
                    self.assertEqual(Path(data['file']).read_bytes(),b'approved')
                    raise StopIteration
                with patch.object(engine,'plan',return_value=planned), patch('native_backend.install',side_effect=install):
                    with self.assertRaises(StopIteration):
                        engine.install_file(path,confirmer=lambda _: True)

    def test_flatpak_consumes_approved_bytes(self):
        for kind in ('flatpak','flatpakref','flatpakrepo'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)/('example.'+kind)
                data = {'flatpakref':b'[Flatpak Ref]\nName=org.example.App\n',
                        'flatpakrepo':b'[Flatpak Repo]\nTitle=Example\nUrl=https://example.org/\n'}.get(kind,b'bundle')
                path.write_bytes(data)
                def run(args):
                    if args[0] in ('remote-add','install'):
                        path.write_bytes(b'other')
                        self.assertEqual(Path(args[-1]).read_bytes(), data)
                        raise StopIteration
                    return engine.subprocess.CompletedProcess(args,0,stdout='x86_64\n')
                with patch.object(engine.shutil,'which',return_value='/bin/flatpak'), \
                     patch.object(engine,'_run_flatpak',side_effect=run), \
                     patch.object(engine,'_flatpak_bundle_ref',return_value='app/org.example.App/x86_64/stable'), \
                     patch.object(engine.subprocess,'run') as probe:
                    probe.return_value.returncode = 1
                    with self.assertRaises(StopIteration):
                        engine.install_file(path,confirmer=lambda _:True)

    def test_missing_user_export_is_partial_success(self):
        info = dict(kind='flatpakref', file='file.flatpakref', package_id='org.example.App',
                    architecture='x86_64', branch='beta')
        with patch.object(engine.subprocess, 'run') as probe, \
             patch.object(engine, '_run_flatpak') as run, \
             patch('launch_monitor.native_flatpak_export', return_value=None):
            probe.return_value.returncode = 0
            run.return_value.stdout = 'app/org.example.App/x86_64/beta\n'
            result = engine._install_flatpak_inner(info, info['kind'])
            self.assertTrue(result['already_installed'])
            self.assertTrue(result.get('warnings'))

    def test_unreadable_bundle_stops_before_mutation(self):
        with patch.object(engine, '_flatpak_bundle_ref', return_value=''), \
             patch.object(engine, '_run_flatpak') as run:
            with self.assertRaises(engine.VerificationError):
                engine._install_flatpak_inner(dict(kind='flatpak',file='bad.flatpak'), 'flatpak')
            run.assert_not_called()

    def test_replaced_after_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'app.flatpakref'
            path.write_text('[Flatpak Ref]\nName=org.example.App\n')
            def approve(plan):
                path.write_bytes(b'other')
                return True
            with patch.object(engine.shutil,'which',return_value='/bin/flatpak'), \
                 patch.object(engine,'_install_flatpak_inner') as install:
                with self.assertRaisesRegex(RuntimeError, 'changed'):
                    engine.install_file(path, confirmer=approve)
                install.assert_not_called()

    def test_declined_extract(self):
        import install_ui_flow as flow
        with patch('fuse_probe.assess', return_value={'strategy':'extract','reason':'missing'}):
            with self.assertRaises(engine.InstallationCancelled):
                flow.extraction_choice(Path('example'), lambda question: False)

    def test_dispatch_once(self):
        import install_ui_flow as flow
        for kind in ('portable-archive', 'appimage'):
            record = dict(kind=kind, sha256='0'*64, backend=kind)
            with patch.object(engine, 'install_file', return_value={}) as install:
                flow.consume(Path('example'), kind, Path('apps'), record, False)
                install.assert_called_once()
                self.assertEqual(install.call_args.kwargs['install_dir'],
                                 Path('apps') if kind=='appimage' else None)
                with self.assertRaises(engine.VerificationError):
                    install.call_args.kwargs['confirmer'](dict(backend=kind,
                        inspection=dict(kind=kind, sha256='1'*64)))
    def test_replaced_after_confirmer(self):
        for kind, target in [('appimage', 'appimage_backend.install'),
                             ('portable-archive', 'install_engine._install_portable'),
                             ('deb', 'container_backend.inspect_package')]:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'Photo.AppImage'
                path.write_bytes(b'approved')
                info = dict(kind=kind, file=str(path), size=8,
                            sha256=hashlib.sha256(b'approved').hexdigest())
                plan = dict(inspection=info, backend='container-deb' if kind == 'deb' else kind,
                            mutating_supported=True)
                confirmed = []
                def consume(value, *args, **kwargs):
                    self.assertEqual(confirmed, [True])
                    path.write_bytes(b'replaced')
                    consumed = Path(value['file'] if isinstance(value, dict) else value)
                    self.assertEqual(consumed.read_bytes(), b'approved')
                    self.assertEqual(consumed.name, path.name)
                    raise StopIteration
                with patch.object(engine, 'plan', return_value=plan), patch(target, side_effect=consume):
                    with self.assertRaises(StopIteration):
                        engine.install_file(path, confirmer=lambda _: confirmed.append(True) or True,
                                            chooser=lambda _: None)

    def test_flatpak_identity_required(self):
        with self.assertRaises(engine.VerificationError):
            engine._verify({'kind':'flatpak'}, {})
        info = dict(kind='flatpakref', package_id='org.example.App', architecture='x86_64', branch='beta')
        with patch.object(engine, '_run_flatpak') as run:
            run.return_value.stdout = 'org.example.App\napp/org.example.App/aarch64/stable\n'
            with self.assertRaises(engine.VerificationError):
                engine._verify(info, dict(application_id='org.example.App'))
            self.assertIn('--user', run.call_args.args[0])

    def test_remote_readback(self):
        with patch.object(engine, '_run_flatpak') as run:
            run.return_value.stdout = 'source\thttps://wrong.example/\n'
            with self.assertRaises(engine.VerificationError):
                engine._verify({'kind':'flatpakrepo','url':'https://example.org/'}, {'remote':'source'})
