"""Regression tests for failed DEB/RPM validation and its error wording.

Avoid creating another QApplication in the full unittest discovery process:
PySide6 may crash during interpreter shutdown when Qt object lifetimes overlap.
The manual KDE/Wayland screenshot test verifies actual rendered contrast.
"""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    import container_ui
except ImportError:
    container_ui = None


@unittest.skipIf(container_ui is None, "PySide6 is optional")
class FailureContextTests(unittest.TestCase):
    def test_corrupt_deb_rpm_are_validation_failures(self):
        for filename in ("corrupt-preview-test.deb", "corrupt-preview-test.rpm"):
            with self.subTest(filename=filename):
                name, headline = container_ui.failure_context(
                    ["/tmp/" + filename], None
                )
                self.assertEqual(name, filename)
                self.assertEqual(headline, "Package validation failed")

    def test_other_operations_keep_original_failure_context(self):
        self.assertEqual(
            container_ui.failure_context(["/tmp/hello.rpm"], {"name": "hello"}),
            ("hello", None),
        )
        self.assertEqual(
            container_ui.failure_context(["--remove", "rpm:hello"], None),
            ("Container operation", None),
        )

    def test_info_lookup_failure_is_never_an_installation_failure(self):
        """Owner-physical-test regression (finding 3): a failed
        --container-info lookup must be described as a lookup failure,
        never as 'Installation failed'."""
        name, headline = container_ui.failure_context(["--info", "deb:example"], None)
        self.assertEqual(name, "deb:example")
        self.assertIsNotNone(headline)
        self.assertNotIn("nstall", headline)
        self.assertEqual(headline, "Could not show package details")
        # A loaded record still supplies the display name.
        self.assertEqual(
            container_ui.failure_context(["--info", "deb:example"], {"name": "Example"}),
            ("Example", None),
        )
        # Malformed --info without an ID falls back, never crashes.
        name, headline = container_ui.failure_context(["--info"], None)
        self.assertEqual(name, "Package")
        self.assertEqual(headline, "Could not show package details")

    def test_failure_dialog_uses_readable_category_palette(self):
        # Intent (v2.0.1 redesign): the category stays readable window-text
        # on both themes; palette(mid) must never carry information text.
        code = (ROOT / "result_ui.py").read_text(encoding="utf-8")
        self.assertIn("palette(window-text)", code)
        self.assertIn('"Problem type: " + m.category', (ROOT / 'install_ui/EmberSplit.qml').read_text())
        self.assertNotIn("palette(mid)", code)

    def test_failure_dialog_preserves_title_and_copyable_details(self):
        # Intent: headline/category/details contract of FailureDialog.
        code = (ROOT / "result_ui.py").read_text(encoding="utf-8")
        self.assertIn("headline=headline or name + ' could not be installed'", code)
        self.assertIn("self.details =", code)
        self.assertIn("category", code)
        self.assertIn("technical", code)


if __name__ == "__main__":
    unittest.main()
