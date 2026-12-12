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
            "public_commits": 355, "public_prs": 10, "merged_prs": 7, "public_repos": 12,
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

    def test_static_visual_assets_are_valid(self):
        for name in ("header.jpg", "osf-014.jpg", "rei-ascii.png",
                     "inir-desktop.jpg", "wayvibes-demo.png"):
            with Image.open(ROOT / "assets" / name) as image:
                self.assertGreater(image.width, 100)
                image.verify()

    def test_readme_uses_public_metrics_and_no_svg(self):
        result = mod.render_readme(self.snapshot)
        for text in ("355", "pull requests", "10", "forks", "OSF-Atlas", "6af183c",
                     "3 episodes", "5 entities", "1 confirmed connections", "merged",
                     "Contribution history", "Languages", "All public repositories"):
            self.assertIn(text, result)
        self.assertNotIn("camfetch.png", result)
        self.assertNotIn("rotate", result)
        for name in ("header.jpg", "rei-ascii.png", "osf-014.jpg", "inir-desktop.jpg"):
            self.assertIn("assets/" + name, result)
        self.assertIn("assets/osf-links.png", result)
        self.assertIn("assets/github-stats.png", result)
        self.assertIn("7 merged prs", result)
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

    def test_stats_card_uses_metrics_and_calendar(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = pathlib.Path(tmp) / "a.png"
            b = pathlib.Path(tmp) / "b.png"
            c = pathlib.Path(tmp) / "c.png"
            mod.render_stats(self.snapshot, a)
            mod.render_stats({**self.snapshot, "merged_prs": 8}, b)
            mod.render_stats({**self.snapshot, "calendar": {}}, c)
            self.assertNotEqual(a.read_bytes(), b.read_bytes())
            self.assertNotEqual(a.read_bytes(), c.read_bytes())
            with Image.open(a) as image:
                self.assertEqual(image.size, (960, 324))
                image.verify()

    def test_calendar_is_anchored_to_sunday(self):
        chart = mod.render_calendar(self.snapshot["calendar"])
        self.assertIn("Sun  ▒", chart)
        self.assertIn("     █", chart)

if __name__ == "__main__":
    unittest.main()
