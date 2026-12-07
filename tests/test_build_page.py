import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from build_page import (
    MARKERS,
    App,
    Description,
    build,
    fill,
    join_names,
    parse_description,
    parse_metadata,
    render_card,
    render_jsonld,
    render_pill,
)

APPS_ROOT = Path(__file__).resolve().parent.parent.parent

LAUNCHER_META = (
    "Categories:\n  - System\nLicense: GPL-3.0-or-later\nAuthorName: terminalis\n"
    "WebSite: https://machtvapps.github.io/\nSourceCode: https://github.com/machtvapps/mach-launcher\n"
)


class ParseTest(unittest.TestCase):
    def test_parse_metadata(self):
        self.assertEqual(parse_metadata(LAUNCHER_META), ("machtvapps/mach-launcher", "System", "GPL-3.0-or-later"))

    def test_parse_metadata_missing_key(self):
        with self.assertRaisesRegex(ValueError, "SourceCode"):
            parse_metadata("License: MIT\n")

    def test_features_and_summary(self):
        d = parse_description("Mach X is a thing: it does stuff.\n\nDock: up to six apps.\n\nApps grid: every app.")
        self.assertEqual(d.summary, "Mach X is a thing: it does stuff.")
        self.assertEqual(d.features, [("Dock", "Up to six apps."), ("Apps grid", "Every app.")])
        self.assertEqual(d.notes, [])

    def test_colon_after_long_head_is_not_a_label(self):
        d = parse_description("S.\n\nHome shows what you were listening to, and Library: what you saved.")
        self.assertEqual(d.features, [])
        self.assertEqual(d.notes, ["Home shows what you were listening to, and Library: what you saved."])

    def test_requirement_sentence_moves_to_header(self):
        d = parse_description("S.\n\nRequires Android TV 7.0 or later. Music needs a server of your own.")
        self.assertEqual(d.min_tv, "7.0")
        self.assertEqual(d.notes, ["Music needs a server of your own."])

    def test_requirement_alone_leaves_no_note(self):
        d = parse_description("S.\n\nRequires Android TV 7.0 or later.")
        self.assertEqual((d.min_tv, d.notes), ("7.0", []))

    def test_no_requirement(self):
        self.assertIsNone(parse_description("S.").min_tv)

    def test_join_names(self):
        self.assertEqual(join_names(["A"]), "A")
        self.assertEqual(join_names(["A", "B"]), "A and B")
        self.assertEqual(join_names(["A", "B", "C"]), "A, B and C")

    def test_real_descriptions(self):
        def load(repo):
            path = APPS_ROOT / repo / "fastlane/metadata/android/en-US/full_description.txt"
            if not path.exists():
                self.skipTest(f"{repo} is not checked out beside this repository")
            return parse_description(path.read_text(encoding="utf-8"))

        launcher, tv, tunes = load("mach-launcher"), load("mach-tv"), load("mach-tunes")
        for d in (launcher, tv, tunes):
            self.assertEqual(d.min_tv, "7.0")
        self.assertEqual((len(launcher.features), launcher.features[0][0], launcher.notes), (8, "Dock", []))
        self.assertEqual((len(tv.features), tv.features[0][0], tv.notes), (7, "Home, Movies and Series", []))
        self.assertEqual((len(tunes.features), len(tunes.notes)), (5, 2))
        self.assertTrue(tunes.notes[1].startswith("Music and Audiobookshelf need"))


APP = App(
    appid="io.x",
    owner_repo="machtvapps/mach-x",
    name="Mach X",
    short="Short.",
    description=Description("Sum.", ["Needs a server."], [("Dock", 'A "+" tile & <more>')], "7.0"),
    category="Multimedia",
    license="MIT",
    version="1.2.0",
    first_release="2026-11-08T00:00:00Z",
    shots=4,
)


class RenderTest(unittest.TestCase):
    def test_card_escapes_text(self):
        card = render_card(APP)
        self.assertIn("A &quot;+&quot; tile &amp; &lt;more&gt;", card)
        self.assertNotIn("<more>", card)

    def test_card_parts(self):
        card = render_card(APP)
        self.assertIn('id="mach-x"', card)
        self.assertIn("Android TV 7.0+", card)
        self.assertIn('<p class="req">Needs a server.</p>', card)
        self.assertEqual(card.count('class="thumb"'), 4)
        self.assertIn('alt="Mach X screenshot 3"', card)
        self.assertIn('href="https://github.com/machtvapps/mach-x/releases/latest/download/mach-x-universal-release.apk"', card)
        self.assertIn('data-copy="io.x"', card)

    def test_card_without_screenshots_or_features(self):
        card = render_card(replace(APP, shots=0, description=replace(APP.description, features=[])))
        self.assertNotIn("thumbs", card)
        self.assertNotIn("<details", card)

    def test_pill(self):
        pill = render_pill(APP)
        self.assertIn('href="#mach-x"', pill)
        self.assertIn('src="img/mach-x-icon.png"', pill)
        self.assertIn("Mach X", pill)

    def test_jsonld_cannot_close_script(self):
        text = "x</script><b><!--<script>"
        data = render_jsonld([replace(APP, short=text)])
        self.assertNotIn("<", data)
        self.assertEqual(json.loads(data)["itemListElement"][0]["item"]["description"], text)

    def test_template_has_every_marker(self):
        template = (Path(__file__).resolve().parent.parent / "site/index.html").read_text(encoding="utf-8")
        for key, expected in MARKERS.items():
            self.assertEqual(template.count(key), expected, key)

    def test_jsonld_fields(self):
        item = json.loads(render_jsonld([APP]))["itemListElement"][0]["item"]
        self.assertEqual(item["operatingSystem"], "Android TV 7.0 or later")
        self.assertEqual(item["applicationCategory"], "MultimediaApplication")
        self.assertEqual(item["license"], "https://spdx.org/licenses/MIT")
        self.assertEqual(item["screenshot"], "https://machtvapps.github.io/img/mach-x-1.jpg")

    def test_fill_rejects_wrong_marker_count(self):
        with self.assertRaisesRegex(ValueError, "REPO_FINGERPRINT: expected 2, found 1"):
            fill("REPO_FINGERPRINT", {"REPO_FINGERPRINT": "F"}, {"REPO_FINGERPRINT": 2})

    def test_fill_replaces(self):
        self.assertEqual(fill("a M b M", {"M": "x"}, {"M": 2}), "a x b x")

    def test_fill_leaves_marker_names_inside_values(self):
        self.assertEqual(fill("A B", {"A": "B", "B": "x"}, {"A": 1, "B": 1}), "B x")


DATES = {"machtvapps/mach-a": "2026-11-08T00:00:00Z", "machtvapps/mach-b": "2026-11-22T00:00:00Z"}


def fake_release(owner_repo):
    return "1.0.0", DATES[owner_repo]


class BuildTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.meta, self.apps, self.site = root / "metadata", root / "apps", root / "site"
        for d in (self.meta, self.apps, self.site):
            d.mkdir()
        for appid, repo, title, shots in (("io.b", "mach-b", "Mach B", 4), ("io.a", "mach-a", "Mach A", 2)):
            (self.meta / f"{appid}.yml").write_text(
                f"Categories:\n  - Multimedia\nLicense: MIT\nSourceCode: https://github.com/machtvapps/{repo}\n"
            )
            en = self.apps / appid / "fastlane/metadata/android/en-US"
            (en / "images/tvScreenshots").mkdir(parents=True)
            (en / "title.txt").write_text(title + "\n")
            (en / "short_description.txt").write_text("Short.\n")
            (en / "full_description.txt").write_text("Sum.\n\nRequires Android TV 7.0 or later.\n")
            (en / "images/icon.png").write_bytes(b"png")
            for n in range(1, shots + 1):
                (en / f"images/tvScreenshots/{n}.jpg").write_bytes(b"jpg")
        (self.site / "index.html").write_text(" ".join(k for k, n in MARKERS.items() for _ in range(n)))

    def test_order_by_first_release(self):
        build(self.meta, self.apps, self.site, "FP", release=fake_release)
        html = (self.site / "index.html").read_text()
        self.assertLess(html.index('id="mach-a"'), html.index('id="mach-b"'))
        self.assertEqual(html.count("Mach A and Mach B"), 3)
        self.assertEqual(html.count("FP"), 2)

    def test_images_copied(self):
        build(self.meta, self.apps, self.site, "FP", release=fake_release)
        self.assertEqual(
            sorted(p.name for p in (self.site / "img").iterdir()),
            ["mach-a-1.jpg", "mach-a-2.jpg", "mach-a-icon.png",
             "mach-b-1.jpg", "mach-b-2.jpg", "mach-b-3.jpg", "mach-b-4.jpg", "mach-b-icon.png"],
        )

    def test_same_date_orders_by_name(self):
        build(self.meta, self.apps, self.site, "FP", release=lambda r: ("1.0.0", "2026-11-08T00:00:00Z"))
        html = (self.site / "index.html").read_text()
        self.assertLess(html.index('id="mach-a"'), html.index('id="mach-b"'))


if __name__ == "__main__":
    unittest.main()
