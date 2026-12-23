import re
import unittest

from _module_loader import ROOT_DIR, load_script_module

gallery = load_script_module("gallery.py", "gallery_script")


class TestGallery(unittest.TestCase):
    def test_images_and_readme_match_kept_styles(self) -> None:
        expected = {gallery.PLAIN, *gallery.kept_styles("lonlat")}
        images = {p.stem for p in (ROOT_DIR / "docs" / "gallery").glob("*.png")}
        readme = (ROOT_DIR / "README.md").read_text(encoding="utf-8")
        shown = re.findall(r'<img src="docs/gallery/([\w-]+)\.png"', readme)
        self.assertEqual(images, expected)
        self.assertEqual(sorted(shown), sorted(expected))


if __name__ == "__main__":
    unittest.main()
