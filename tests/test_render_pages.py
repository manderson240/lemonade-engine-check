"""Golden test: the committed report pages are exactly what the code renders from their inputs."""

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("render_pages", ROOT / "scripts" / "render_pages.py")
rp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rp)


class GoldenPages(unittest.TestCase):
    def test_committed_pages_match_a_fresh_render(self):
        built = rp.pages()
        self.assertEqual(len(built), 4)
        for path, text in built.items():
            with self.subTest(page=str(path.relative_to(ROOT))):
                self.assertTrue(path.exists())
                self.assertEqual(path.read_text(encoding="utf-8"), text)


if __name__ == "__main__":
    unittest.main()
