import re
import subprocess
import tomllib
from pathlib import Path

from tests.harness import ROOT, CliTestCase, GOLDEN

VISUAL = '''id = "demo-visual"
title = "Demo visual"
description = "A visual demo."
category = "tabs"
platforms = ["linux", "macos"]
root = true
tested_versions = ["160.0", "161.0"]
requires = []
conflicts = []
layout = "azerty"
assets = ["srgb-gamma22-firefox.icc"]

[options.width]
type = "enum"
description = "How wide."
choices = ["default", "large"]

[options.size]
type = "number"
description = "How big."
min = 1
max = 9
advanced = true
'''

PREFS = '''id = "demo-prefs"
title = "Demo prefs"
description = "A pref-only demo."
category = "startup"
platforms = ["linux", "windows", "macos"]
root = false
tested_versions = ["161.0"]
requires = []
conflicts = []
'''


class DocsTests(CliTestCase):
    def build(self, features=None):
        features = features or self.sandbox.root / "features"
        out = self.sandbox.root / "out"
        result = self.sandbox.run("docs", "--features-dir", str(features), "--output", str(out))
        self.assertEqual(0, result.returncode, result.stderr)
        return out

    def make_demo(self):
        self.sandbox.write("features/demo-visual/manifest.toml", VISUAL)
        self.sandbox.write("features/demo-visual/chrome.css", "a {}")
        self.sandbox.write("features/demo-visual/autoconfig.js", "")
        self.sandbox.write("features/demo-prefs/manifest.toml", PREFS)
        self.sandbox.write("features/demo-prefs/prefs.js", "")

    def test_pages_and_index_match_golden_files(self):
        self.make_demo()
        out = self.build()
        self.assertEqual(["demo-prefs.md", "demo-visual.md", "index.md"],
                         sorted(p.name for p in out.iterdir()))
        for name in ("index.md", "demo-visual.md", "demo-prefs.md"):
            self.assert_golden(out / name, f"docs/{name}")

    def test_enabled_by_default_comes_from_the_shipped_preset(self):
        out = self.build(ROOT / "firefox_custom" / "features")
        self.assertIn("- Enabled by default: yes", (out / "alt-no-menu.md").read_text(encoding="utf-8"))
        self.assertIn("- Enabled by default: no", (out / "azerty-tab-shortcuts.md").read_text(encoding="utf-8"))

    def test_generation_is_deterministic(self):
        self.make_demo()
        first = {p.name: p.read_text() for p in self.build().iterdir()}
        second = {p.name: p.read_text() for p in self.build().iterdir()}
        self.assertEqual(first, second)

    def test_adding_a_feature_folder_adds_it_to_the_catalogue(self):
        self.make_demo()
        self.build()
        self.sandbox.write("features/extra/manifest.toml", PREFS.replace("demo-prefs", "extra"))
        out = self.build()
        self.assertTrue((out / "extra.md").exists())
        self.assertIn("(extra.md)", (out / "index.md").read_text())

    def test_removed_feature_page_disappears(self):
        self.make_demo()
        self.build()
        (self.sandbox.root / "features/demo-prefs/manifest.toml").unlink()
        (self.sandbox.root / "features/demo-prefs/prefs.js").unlink()
        (self.sandbox.root / "features/demo-prefs").rmdir()
        out = self.build()
        self.assertFalse((out / "demo-prefs.md").exists())

    def test_shipped_catalogue_covers_every_feature(self):
        out = self.sandbox.root / "shipped"
        result = self.sandbox.run("docs", "--output", str(out))
        self.assertEqual(0, result.returncode, result.stderr)
        ids = sorted(p.name for p in (ROOT / "firefox_custom" / "features").iterdir())
        self.assertEqual(sorted([f"{i}.md" for i in ids] + ["index.md"]), sorted(p.name for p in out.iterdir()))

    def test_committed_catalogue_is_up_to_date(self):
        out = self.sandbox.root / "shipped"
        self.assertEqual(0, self.sandbox.run("docs", "--output", str(out)).returncode)
        committed = ROOT / "docs" / "features"
        for page in out.iterdir():
            self.assertEqual(page.read_text(), (committed / page.name).read_text(),
                             f"{page.name} is stale: run python3 -m firefox_custom docs")


EXTENSIONS = '''[[extension]]
id = "demo-block"
name = "Demo Block"
description = "Blocks demos."
firefox_url = "https://addons.mozilla.org/firefox/addon/demo-block/"
chrome_equivalent = "Demo Block Lite"
chrome_url = "https://chromewebstore.google.com/detail/demo-block-lite/aaaa"

[[extension]]
id = "demo-mask"
name = "Demo Mask"
description = "Pretends to be something else."
firefox_url = "https://addons.mozilla.org/firefox/addon/demo-mask/"
chrome_equivalent = "None needed on Chrome"
optional = true
note = "Privacy: it changes your identity."
'''

TEMPLATE = "# Guide\n\nHand-written intro.\n\n{{extensions}}\n\nHand-written outro.\n"


class GuideTests(CliTestCase):
    def build_guide(self):
        self.sandbox.write("exts.toml", EXTENSIONS)
        self.sandbox.write("guide.tpl.md", TEMPLATE)
        out = self.sandbox.root / "guide.md"
        result = self.sandbox.run("docs", "--output", str(self.sandbox.root / "pages"),
                                  "--extensions", str(self.sandbox.root / "exts.toml"),
                                  "--guide-template", str(self.sandbox.root / "guide.tpl.md"),
                                  "--guide-output", str(out))
        self.assertEqual(0, result.returncode, result.stderr)
        return out

    def test_guide_renders_extensions_into_template_matching_golden(self):
        self.assert_golden(self.build_guide(), "docs/guide.md")

    def test_shipped_guide_is_up_to_date_and_lists_every_wizard_extension(self):
        out = self.sandbox.root / "shipped-guide.md"
        result = self.sandbox.run("docs", "--output", str(self.sandbox.root / "pages"),
                                  "--guide-output", str(out))
        self.assertEqual(0, result.returncode, result.stderr)
        guide = out.read_text(encoding="utf-8")
        self.assertEqual(guide, (ROOT / "docs" / "switching-from-chrome.md").read_text(encoding="utf-8"),
                         "guide is stale: run python3 -m firefox_custom docs")
        for ext in tomllib.loads((ROOT / "firefox_custom" / "data" / "extensions.toml").read_text(encoding="utf-8"))["extension"]:
            self.assertIn(ext["name"], guide)
            self.assertIn(ext["firefox_url"], guide)
        for text in ("Ctrl+Shift+O", "Import", "passwords", "Chrome Mask", "optional",
                     "screenshot", "https://addons.mozilla.org/firefox/addon/ublock-origin/"):
            self.assertIn(text, guide)


class RepoBasicsTests(CliTestCase):
    def test_readme_and_license_exist(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("Chrome", readme)
        self.assertIn("docs/switching-from-chrome.md", readme)
        licence = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", licence)
        self.assertIn("Copyright (c) 2026 Rémi Benoit", licence)

    def test_manifest_format_is_documented(self):
        text = (ROOT / "docs" / "writing-features.md").read_text(encoding="utf-8")
        for word in ("assets", "{{asset:name}}", "layout", "options", "tested_versions"):
            self.assertIn(word, text)

    def test_no_french_accents_in_tracked_files(self):
        files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split()
        # keys.json holds real AZERTY key names, the tab test checks for them, LICENSE names the author.
        skip = {"LICENSE", "firefox_custom/features/azerty-tab-shortcuts/keys.json", "tests/test_tab_behaviour.py",
                "tests/test_docs.py"}
        bad = []
        for name in files:
            if name in skip or name.startswith("docs/agents/") or not (ROOT / name).is_file():
                continue
            try:
                text = (ROOT / name).read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            if re.search("[àâçéèêëîïôùûœÀÉÈÇ]", text):
                bad.append(name)
        self.assertEqual([], bad)
