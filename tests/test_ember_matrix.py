import os
from pathlib import Path
import shutil
import tempfile
import tarfile
import unittest
from unittest.mock import patch

import install_engine as engine
from tools import capture_v201_dialogs as capture


class Matrix(unittest.TestCase):
    def test_comparable_samples(self):
        from tools.benchmark_ember import compare
        sample = dict(paint_ms=100, peak_kib=200, idle_kib=150, cpu_pct=0)
        rows = [sample] * 5
        self.assertEqual(compare(rows, [dict(sample, paint_ms=110)] * 5)['delta']['paint_ms'], 10)
        with self.assertRaises(ValueError):
            compare(rows, rows[:-1])

    @unittest.skipUnless(all(map(shutil.which, ('bsdtar','zstd','mksquashfs'))), 'fixture tools required')
    def test_all_format_routes(self):
        expected = {'.AppImage':'appimage','.flatpak':'flatpak','.flatpakref':'flatpakref',
                    '.flatpakrepo':'flatpakrepo','.deb':'deb','.rpm':'rpm',
                    '.pkg.tar.zst':'arch-package','.pkg.tar.xz':'arch-package'}
        expected.update(dict.fromkeys(('.tar.gz','.tar.xz','.tar.bz2','.tar.zst','.zip'),'portable-archive'))
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, HOME=tmp,
                XDG_DATA_HOME=tmp+'/data', XDG_CACHE_HOME=tmp+'/cache', XDG_STATE_HOME=tmp+'/state'):
            rows = capture.fixtures(Path(tmp))
            self.assertEqual(set(rows), set(expected))
            for ext, path in rows.items():
                with self.subTest(ext=ext):
                    self.assertEqual(engine.detect(path)['kind'], expected[ext])
                    import subprocess
                    detected = subprocess.check_output(['bash',str(capture.ROOT/'appinstall'),'--detect',str(path)],text=True)
                    self.assertEqual(detected.strip(),expected[ext])
                    with patch.object(engine,'_staged_package_copy') as mutate:
                        with self.assertRaises(engine.InstallationCancelled):
                            engine.install_file(path, confirmer=lambda plan: False)
                        mutate.assert_not_called()
                    if expected[ext] == 'portable-archive':
                        native_open = tarfile.open
                        def legacy_open(*args, **kwargs):
                            if args and str(args[0]).endswith('.zst'):
                                raise tarfile.ReadError('No stdlib zstd support')
                            return native_open(*args, **kwargs)
                        with patch.object(tarfile,'open',side_effect=legacy_open):
                            out = engine.install_file(path, confirmer=lambda _:True,
                                                      install_dir=Path(tmp)/('apps'+ext))
                        self.assertTrue(Path(out['desktop']).is_file())
                        self.assertTrue(Path(out['executable']).is_file())
