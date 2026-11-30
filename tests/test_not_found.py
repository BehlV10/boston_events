import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import not_found  # noqa: E402


class NotFoundPage(unittest.TestCase):
    def test_lists_page_folders_and_sends_stacked_paths_to_the_last_page(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("comedy", "film", ".git", "empty"):
                os.makedirs(os.path.join(d, name))
            for name in ("comedy", "film"):
                open(os.path.join(d, name, "index.html"), "w").close()
            self.assertEqual(not_found.page_slugs(d), ["comedy", "film"])
            html = open(not_found.write(d, "Test Site", [("/film/", "Film")])).read()
        self.assertIn('var pages = ["comedy", "film"];', html)
        self.assertIn('<meta name="robots" content="noindex">', html)
        self.assertIn('href="/"', html)            # root-absolute, so nothing stacks from here
        self.assertIn('<a href="/film/">Film</a>', html)


if __name__ == "__main__":
    unittest.main()
