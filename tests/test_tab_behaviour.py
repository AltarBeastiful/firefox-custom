import json
import shutil
import subprocess

from tests.harness import CliTestCase


class TabBehaviourCase(CliTestCase):
    def install(self, body, *extra):
        cfg = self.sandbox.write("config.toml", body)
        return self.sandbox.run(
            "install", "--config", str(cfg), "--profile", str(self.sandbox.profile),
            "--install-dir", str(self.sandbox.install_dir), *extra)

    def feature_on(self, fid, on=True):
        return self.install(f"[features]\n{fid} = {str(on).lower()}\n")

    @property
    def css(self):
        p = self.sandbox.profile / "chrome" / "userChrome.css"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    @property
    def cfg(self):
        p = self.sandbox.install_dir / "mozilla.cfg"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    @property
    def keys(self):
        p = self.sandbox.profile / "customKeys.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


class SoundIndicatorTests(TabBehaviourCase):
    def test_enabling_installs_sound_indicator_css_and_disabling_removes_it(self):
        self.assertEqual(0, self.feature_on("tab-sound-indicator").returncode)
        self.assertIn(".tab-audio-button", self.css)
        self.assertIn("/* feature: tab-sound-indicator */", self.css)
        self.assertEqual(0, self.feature_on("tab-sound-indicator", False).returncode)
        self.assertNotIn(".tab-audio-button", self.css)

    def test_works_alongside_tab_width(self):
        r = self.install("[features]\ntab-sound-indicator = true\npinned-tab-width = true\n[options.pinned-tab-width]\nwidth = \"large\"\n")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(1, self.css.count("/* feature: tab-sound-indicator */"))
        self.assertEqual(1, self.css.count("/* feature: pinned-tab-width */"))

    def test_no_french_left(self):
        self.feature_on("tab-sound-indicator")
        self.assertFalse([c for c in self.css if c in "éèàçêù"])


class HideAutoplayIconTests(TabBehaviourCase):
    def test_enabling_installs_css_hiding_only_the_blocked_state_and_disabling_removes_it(self):
        self.assertEqual(0, self.feature_on("hide-autoplay-icon").returncode)
        self.assertIn("/* feature: hide-autoplay-icon */", self.css)
        self.assertIn("[activemedia-blocked]:not([soundplaying], [muted])", self.css)
        self.assertEqual(0, self.feature_on("hide-autoplay-icon", False).returncode)
        self.assertNotIn("activemedia-blocked", self.css)

    def test_works_alongside_sound_indicator_and_tab_width(self):
        r = self.install("[features]\nhide-autoplay-icon = true\ntab-sound-indicator = true\npinned-tab-width = true\n[options.pinned-tab-width]\nwidth = \"large\"\n")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(1, self.css.count("/* feature: hide-autoplay-icon */"))
        self.assertEqual(1, self.css.count("/* feature: tab-sound-indicator */"))


class PinnedCloseTests(TabBehaviourCase):
    def test_enabling_installs_script_and_uninstall_removes_it(self):
        self.assertEqual(0, self.feature_on("pinned-tab-close").returncode)
        self.assertIn("Press Ctrl+W again to close the pinned tab", self.cfg)
        self.assertIn("feature: pinned-tab-close", self.cfg)
        self.assertEqual(0, self.sandbox.run("uninstall", "--profile", str(self.sandbox.profile),
                                             "--install-dir", str(self.sandbox.install_dir)).returncode)
        self.assertFalse((self.sandbox.install_dir / "mozilla.cfg").exists())

    def test_works_alongside_tab_width(self):
        r = self.install("[features]\npinned-tab-close = true\npinned-tab-width = true\n[options.pinned-tab-width]\nwidth = \"large\"\n")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("pinned-tab-close-toast", self.cfg)
        self.assertIn("/* feature: pinned-tab-width */", self.css)

    def test_generated_script_passes_node_syntax_check(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        self.feature_on("pinned-tab-close")
        js = self.sandbox.write("check/mozilla.js", self.cfg)
        check = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
        self.assertEqual(0, check.returncode, check.stderr)


class AzertyTabKeysTests(TabBehaviourCase):
    FEATURE = "azerty-tab-shortcuts"

    def test_installs_ctrl_1_to_9_without_shift_and_removes_on_disable(self):
        self.assertEqual(0, self.feature_on(self.FEATURE).returncode)
        for n in range(1, 9):
            self.assertEqual("accel", self.keys[f"key_selectTab{n}"]["modifiers"])
        self.assertEqual("accel", self.keys["key_selectLastTab"]["modifiers"])
        self.assertEqual("&", self.keys["key_selectTab1"]["key"])
        self.assertEqual("Ç", self.keys["key_selectLastTab"]["key"])
        self.assertEqual(0, self.feature_on(self.FEATURE, False).returncode)
        self.assertEqual({}, self.keys)

    def test_not_part_of_chrome_parity_preset(self):
        r = self.install('extends = "chrome-parity"\n')
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual({}, self.keys)

    def test_is_marked_layout_specific_in_the_manifest(self):
        import tomllib
        from tests.harness import ROOT
        data = tomllib.loads((ROOT / "firefox_custom" / "features" / self.FEATURE / "manifest.toml").read_text())
        self.assertEqual("azerty", data["layout"])
        preset = tomllib.loads((ROOT / "firefox_custom" / "presets" / "chrome-parity.toml").read_text())
        self.assertNotIn(self.FEATURE, preset["features"])

    def test_invalid_layout_value_is_rejected(self):
        self.sandbox.write("feats/x/manifest.toml", """id = "x"
title = "T"
description = "D"
category = "keyboard"
platforms = ["linux"]
root = false
layout = 5
tested_versions = ["161.0"]
requires = []
conflicts = []
""")
        cfg = self.sandbox.write("config.toml", "[features]\nx = true\n")
        r = self.sandbox.run("install", "--config", str(cfg), "--profile", str(self.sandbox.profile),
                             "--install-dir", str(self.sandbox.install_dir),
                             "--features-dir", str(self.sandbox.root / "feats"))
        self.assertNotEqual(0, r.returncode)
        self.assertIn("layout", r.stderr)

    def test_layout_specific_feature_note_on_install(self):
        r = self.feature_on(self.FEATURE)
        self.assertIn("azerty", r.stdout.lower())


class ChromeParityIncludesTests(TabBehaviourCase):
    def test_sound_indicator_and_pinned_close_are_in_preset(self):
        r = self.install('extends = "chrome-parity"\n')
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn(".tab-audio-button", self.css)
        self.assertIn("pinned-tab-close-toast", self.cfg)
