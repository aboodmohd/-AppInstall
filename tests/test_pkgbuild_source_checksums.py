"""Keep PKGBUILD local-source checksums aligned with checked-in files."""
import ast
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PackageIntegrityTests(unittest.TestCase):
    def test_local_source_b2sums(self):
        script = (ROOT / "PKGBUILD").read_text()
        sources_match = re.search(r"source=\(([\s\S]*?)\)\s*b2sums=", script)
        sums_match = re.search(r"b2sums=\(([\s\S]*?)\)\s*package\(\)", script)
        self.assertIsNotNone(sources_match)
        self.assertIsNotNone(sums_match)
        filenames = re.findall(r"'([^']+)'", sources_match.group(1))
        digests = re.findall(r"'([0-9a-f]{128})'", sums_match.group(1))
        self.assertTrue(filenames)
        self.assertEqual(len(filenames), len(digests))
        for filename, expected in zip(filenames, digests):
            with self.subTest(source=filename):
                path = ROOT / filename
                self.assertTrue(path.is_file(), f"Missing source: {filename}")
                self.assertEqual(hashlib.blake2b(path.read_bytes()).hexdigest(), expected)


class PackagePayloadTests(unittest.TestCase):
    """PKG-1: every module the packaged helpers hard-import must actually be
    installed by package(); a source= entry that package() drops ships a
    broken helper (portable_update.py imports release_manifest/source_transaction).
    """

    def _installed_py(self):
        script = (ROOT / "PKGBUILD").read_text()
        body = script.split("package() {", 1)[1]
        installed = set()
        # The bulk helper loop: `for helper in a.py b.py ...; do`.
        for match in re.finditer(r"for helper in ([^;]+); do", body):
            installed.update(match.group(1).split())
        # Individual installs: `install ... "$srcdir/<name>"`.
        installed.update(re.findall(r'"?\$srcdir/([A-Za-z0-9_.-]+\.py)"?', body))
        return {name for name in installed if name.endswith(".py")}

    def test_packaged_helpers_import_closure_is_installed(self):
        installed = self._installed_py()
        required = {"release_manifest.py", "source_transaction.py",
                    "integration.py", "portable_update.py", "staging.py"}
        self.assertTrue(required.issubset(installed),
                        f"package() omits required modules: {sorted(required - installed)}")

    def test_portable_update_module_imports_are_installed(self):
        installed = self._installed_py()
        tree = ast.parse((ROOT / "portable_update.py").read_text())
        local = {path.stem + ".py" for path in ROOT.glob("*.py")}
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] + ".py" for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0] + ".py")
        missing = {name for name in imported & local if name not in installed}
        self.assertEqual(missing, set(),
                         f"portable_update.py imports modules package() drops: {sorted(missing)}")

    def test_staged_package_payload_is_importable(self):
        # PKG-1 / recheck: actually run package() into a staging pkgdir and
        # import the shipped helper from there, isolated from the source
        # checkout. A payload that lists a module but fails to import it (the
        # original PKG-1 defect) is caught here, not just by static parity.
        with tempfile.TemporaryDirectory() as tmp:
            pkgdir = Path(tmp) / "pkgdir"
            pkgdir.mkdir()
            stage = subprocess.run(
                ["bash", "-c",
                 f'set -euo pipefail; srcdir="{ROOT}"; pkgdir="{pkgdir}"; '
                 f'source "{ROOT / "PKGBUILD"}"; package'],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(stage.returncode, 0, stage.stderr)
            staged_lib = pkgdir / "usr/lib" / "abood-appinstall"
            for module in ("portable_update.py", "release_manifest.py",
                           "source_transaction.py", "staging.py", "integration.py"):
                self.assertTrue((staged_lib / module).is_file(),
                                f"package() did not stage {module}")
            # Import from the staged payload only. cwd is a neutral directory
            # and PYTHONPATH points solely at the staged lib, so the source
            # checkout cannot satisfy the import.
            neutral = Path(tmp) / "neutral"
            neutral.mkdir()
            env = {"PYTHONPATH": str(staged_lib), "PATH": os.environ.get("PATH", ""),
                   "HOME": str(neutral)}
            proc = subprocess.run(
                [sys.executable, "-c",
                 "import portable_update, release_manifest, source_transaction, staging"],
                cwd=str(neutral), env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0,
                             f"staged payload failed to import: {proc.stderr}")


if __name__ == "__main__":
    unittest.main()
