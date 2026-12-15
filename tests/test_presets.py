from tests.harness import CliTestCase

MANIFEST = '''id = "{id}"
title = "T {id}"
description = "d"
category = "tabs"
platforms = ["linux", "windows", "macos"]
root = false
tested_versions = ["161.0"]
requires = {requires}
conflicts = {conflicts}
'''


class PresetCase(CliTestCase):
    def install(self, config_text, *extra):
        cfg = self.sandbox.write("config.toml", config_text)
        return self.sandbox.run(
            "install", "--config", str(cfg), "--profile", str(self.sandbox.profile),
            "--install-dir", str(self.sandbox.install_dir), *extra)

    def feature(self, base, fid, prefs=None, requires="[]", conflicts="[]"):
        self.sandbox.write(f"{base}/{fid}/manifest.toml",
                           MANIFEST.format(id=fid, requires=requires, conflicts=conflicts))
        if prefs:
            self.sandbox.write(f"{base}/{fid}/prefs.js", prefs)

    def user_js(self):
        p = self.sandbox.profile / "user.js"
        return p.read_text(encoding="utf-8") if p.exists() else ""


class PresetTests(PresetCase):
    def test_extending_chrome_parity_installs_its_features(self):
        result = self.install('extends = "chrome-parity"\n')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assert_golden(self.sandbox.profile / "user.js", "chrome-parity.user.js")

    def test_config_overrides_a_preset_feature(self):
        result = self.install('extends = "chrome-parity"\n[features]\nalt-no-menu = false\npinned-tab-width = false\nrestore-session = false\nweb-apps = false\nclean-new-tab = false\ncontext-menus = false\naddress-bar-favicon = false\nlatest-favicon = false\nurlbar-tweaks = false\ntab-sound-indicator = false\nhide-autoplay-icon = false\npinned-tab-close = false\nsite-shortcuts = false\nlearned-top-result = false\nauto-pip = false\ngamma22-colors = false\ntoolbar-separator = false\nurlbar-results-style = false\n')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("", self.user_js())

    def test_unknown_preset_fails_clearly(self):
        result = self.install('extends = "nope"\n')
        self.assertNotEqual(0, result.returncode)
        self.assertIn("preset 'nope'", result.stderr)

    def test_user_dir_preset_can_extend_another_preset(self):
        self.sandbox.env["FIREFOX_CUSTOM_CONFIG_DIR"] = str(self.sandbox.root / "cfg")
        self.sandbox.write("cfg/presets/mine.toml", 'extends = "chrome-parity"\n[features]\nalt-no-menu = false\npinned-tab-width = false\nrestore-session = false\nweb-apps = false\nclean-new-tab = false\ncontext-menus = false\naddress-bar-favicon = false\nlatest-favicon = false\nurlbar-tweaks = false\ntab-sound-indicator = false\nhide-autoplay-icon = false\npinned-tab-close = false\nsite-shortcuts = false\nlearned-top-result = false\nauto-pip = false\ngamma22-colors = false\ntoolbar-separator = false\nurlbar-results-style = false\n')
        result = self.install('extends = "mine"\n')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("", self.user_js())

    def test_preset_cycle_fails(self):
        self.sandbox.env["FIREFOX_CUSTOM_CONFIG_DIR"] = str(self.sandbox.root / "cfg")
        self.sandbox.write("cfg/presets/a.toml", 'extends = "b"\n')
        self.sandbox.write("cfg/presets/b.toml", 'extends = "a"\n')
        result = self.install('extends = "a"\n')
        self.assertNotEqual(0, result.returncode)
        self.assertIn("cycle", result.stderr)


class ExtensionTests(PresetCase):
    def test_feature_dirs_features_install_like_core(self):
        self.feature("ext", "mine", prefs='user_pref("my.pref", 1);\n')
        result = self.install('feature_dirs = ["ext"]\n[features]\nmine = true\n')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("// feature: mine\nuser_pref(\"my.pref\", 1);", self.user_js())

    def test_user_config_dir_features_are_found(self):
        self.sandbox.env["FIREFOX_CUSTOM_CONFIG_DIR"] = str(self.sandbox.root / "cfg")
        self.feature("cfg/features", "private", prefs='user_pref("p", 2);\n')
        result = self.install('[features]\nprivate = true\n')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('user_pref("p", 2);', self.user_js())

    def test_inline_prefs_are_written_into_the_managed_block(self):
        result = self.install('[prefs]\n"intl.accept_languages" = "fr,en"\n"my.num" = 3\n"my.flag" = true\n')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            '// BEGIN firefox-custom (managed block, do not edit)\n'
            '// personal prefs\n'
            'user_pref("intl.accept_languages", "fr,en");\n'
            'user_pref("my.num", 3);\n'
            'user_pref("my.flag", true);\n'
            '// END firefox-custom\n', self.user_js())

    def test_inline_prefs_removed_on_uninstall(self):
        self.install('[prefs]\n"my.num" = 3\n')
        self.sandbox.run("uninstall", "--profile", str(self.sandbox.profile))
        self.assertEqual("", self.user_js())


class RelationTests(PresetCase):
    def setUp(self):
        super().setUp()
        self.feature("ext", "base")
        self.feature("ext", "needs-base", requires='["base"]')
        self.feature("ext", "clash-a", conflicts='["clash-b"]')
        self.feature("ext", "clash-b")

    def run_with(self, *features):
        body = "".join(f"{f} = true\n" for f in features)
        return self.install(f'feature_dirs = ["ext"]\n[features]\n{body}')

    def test_missing_requirement_fails(self):
        result = self.run_with("needs-base")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("needs-base requires base", result.stderr)
        self.assertEqual("", self.user_js())

    def test_satisfied_requirement_installs(self):
        self.assertEqual(0, self.run_with("needs-base", "base").returncode)

    def test_conflicting_features_fail(self):
        result = self.run_with("clash-a", "clash-b")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("clash-a conflicts with clash-b", result.stderr)
        self.assertEqual("", self.user_js())
