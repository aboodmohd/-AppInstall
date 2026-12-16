import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import install_engine as engine


class Dispatch(unittest.TestCase):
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
