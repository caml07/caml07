import datetime as dt
import importlib.util
import pathlib
import tempfile
import unittest

from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("render_profile", ROOT / "scripts/render_profile.py")
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


class ProfileRenderTests(unittest.TestCase):
    def setUp(self):
        self.now = dt.datetime(2026, 12, 11, tzinfo=dt.timezone.utc)
        self.snapshot = {
            "public_commits": 355, "public_prs": 10, "public_repos": 12,
            "forks": 4, "stars": 6, "generated_at": "2026-12-11",
            "recent_commits": [{"sha": "6af183c", "url": "https://github.com/caml07/FixIt/commit/6af183c",
                                "repo": "FixIt", "message": "docs: AWS cleanup"}],
        }

    def test_rotation_stable_within_slot_and_changes_next_slot(self):
        first = mod.select_portrait(self.now)
        self.assertEqual(first, mod.select_portrait(self.now + dt.timedelta(hours=5, minutes=59)))
        self.assertNotEqual(first, mod.select_portrait(self.now + dt.timedelta(hours=6)))

    def test_full_rotation_has_no_repeats(self):
        pool = list(mod.PORTRAITS.glob("*.txt"))
        self.assertGreater(len(pool), 1)
        selected = {mod.select_portrait(self.now + dt.timedelta(hours=6 * i))
                    for i in range(len(pool))}
        self.assertEqual(len(selected), len(pool))

    def test_portraits_are_ascii_and_uniform(self):
        portraits = list(mod.PORTRAITS.glob("*.txt"))
        self.assertTrue(portraits)
        contents = set()
        for portrait in portraits:
            art = portrait.read_text(encoding="ascii")
            self.assertEqual(len(art.splitlines()), 22)
            self.assertTrue(all(len(row) <= 44 for row in art.splitlines()))
            rgb = portrait.with_suffix(".rgb").read_text(encoding="ascii").splitlines()
            self.assertEqual(len(rgb), 22)
            self.assertTrue(all(len(row) == 44 * 6 for row in rgb))
            self.assertTrue(all(c in "0123456789abcdef" for row in rgb for c in row))
            contents.add(art)
        self.assertEqual(len(contents), len(portraits))

    def test_readme_uses_public_metrics_and_no_svg(self):
        result = mod.render_readme(self.snapshot, mod.select_portrait(self.now))
        for text in ("355", "pull reqs", "10", "forks", "OSF-Atlas", "6af183c"):
            self.assertIn(text, result)
        self.assertIn("camfetch.png", result)
        self.assertIn("Plain text / ASCII", result)
        self.assertNotIn(".svg", result)
        self.assertNotIn("{{", result)
        self.assertEqual(result.count("```"), 2)

    def test_color_renderer_changes_with_portrait(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = pathlib.Path(tmp) / "first.png"
            second = pathlib.Path(tmp) / "second.png"
            mod.render_color(self.snapshot, mod.select_portrait(self.now), first)
            mod.render_color(self.snapshot, mod.select_portrait(self.now + dt.timedelta(hours=6)), second)
            self.assertNotEqual(first.read_bytes(), second.read_bytes())
            with Image.open(first) as image:
                self.assertEqual(image.format, "PNG")
                self.assertGreater(len(image.getcolors(1_000_000)), 100)


if __name__ == "__main__":
    unittest.main()
