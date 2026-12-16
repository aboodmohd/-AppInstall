import unittest
from pathlib import Path
import confirm


class Review(unittest.TestCase):
    def test_literal_metadata(self):
        desc = '<img src="https://invalid.example/x">' + '文' * 500
        for kind in confirm.FORMAT_LABELS:
            data = confirm.review_data(Path(__file__), kind, {}, 'Test', desc, '', 'facts')
            self.assertEqual(data['description'], desc)
            self.assertIn('sources you trust', data['warning'])
            if kind in ('deb', 'rpm'):
                self.assertIn('containers are not security sandboxes', data['warning'])
            self.assertEqual(data['primaryLabel'], 'Add repository' if kind == 'flatpakrepo' else 'Install')
            self.assertIn('facts', data['technical'])
