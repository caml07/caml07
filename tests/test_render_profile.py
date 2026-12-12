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
            "recent_prs": [{"title": "Void Linux support", "repo": "snowarch/iNiR", "number": 283,
                            "url": "https://github.com/snowarch/iNiR/pull/283", "state": "merged"}],
            "atlas": {"episodes": [1, 2, 3], "entities": 5, "connections": [[3, 1]]},
            "calendar": {"2026-12-06": 2, "2026-12-07": 4},
            "languages": {"Rust": 400, "Python": 600},
            "repos": [{"name": "wayvibes-tui", "url": "https://github.com/caml07/wayvibes-tui",
                       "fork": False, "language": "Rust"}],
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
        for text in ("355", "pull requests", "10", "forks", "OSF-Atlas", "6af183c",
                     "3 episodes", "5 entities", "1 confirmed connections", "merged",
                     "Contribution history", "Languages", "All public repositories"):
            self.assertIn(text, result)
        self.assertIn("camfetch.png", result)
        self.assertIn("assets/osf-links.png", result)
        self.assertIn("assets/wayvibes-demo.png", result)
        self.assertLess(result.index("Obsidian Soundfields Atlas"), result.index("WayVibes TUI"))
        self.assertLess(result.index("WayVibes TUI"), result.index("ls ~/academics"))
        self.assertNotIn(".svg", result)
        self.assertNotIn("{{", result)
        self.assertEqual(result.count("```"), 4)

    def test_atlas_image_uses_confirmed_connections(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = pathlib.Path(tmp) / "a.png"
            b = pathlib.Path(tmp) / "b.png"
            mod.render_atlas(self.snapshot["atlas"], a)
            mod.render_atlas({**self.snapshot["atlas"], "connections": []}, b)
            self.assertNotEqual(a.read_bytes(), b.read_bytes())
            with Image.open(a) as image:
                self.assertEqual(image.size, (960, 270))

    def test_calendar_is_anchored_to_sunday(self):
        chart = mod.render_calendar(self.snapshot["calendar"])
        self.assertIn("Sun  ▒", chart)
        self.assertIn("     █", chart)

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
