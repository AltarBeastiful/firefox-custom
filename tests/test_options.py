from tests.harness import CliTestCase

MANIFEST = '''id = "{id}"
title = "T"
description = "D"
category = "tabs"
platforms = ["linux", "windows", "macos"]
root = false
default = true
tested_versions = ["161.0"]
requires = []
conflicts = []

{options}
'''


class OptionCase(CliTestCase):
    def install(self, config_text, *extra, features_dir=False):
        cfg = self.sandbox.write("config.toml", config_text)
        args = ["--features-dir", str(self.sandbox.root / "feats")] if features_dir else []
        return self.sandbox.run(
            "install", "--config", str(cfg), "--profile", str(self.sandbox.profile),
            "--install-dir", str(self.sandbox.install_dir), *args, *extra)

    def css(self):
        p = self.sandbox.profile / "chrome" / "userChrome.css"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def user_js(self):
        p = self.sandbox.profile / "user.js"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def width(self, choice):
        return self.install('[features]\npinned-tab-width = true\n'
                            f'[options.pinned-tab-width]\nwidth = "{choice}"\n')


class PinnedTabWidthTests(OptionCase):
    def test_larger_is_chrome_like_40px(self):
        result = self.width("larger")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("width: 40px !important;", self.css())
        self.assertIn("tabMinWidth", self.user_js())

    def test_large_is_38px(self):
        self.assertEqual(0, self.width("large").returncode)
        self.assertIn("width: 38px !important;", self.css())
        self.assertNotIn("40px", self.css())

    def test_default_changes_nothing_visible(self):
        self.assertEqual(0, self.width("default").returncode)
        self.assertNotIn("pinned", self.css())
        self.assertNotIn("tabMinWidth", self.user_js())

    def test_switching_choice_leaves_no_residue(self):
        self.width("larger")
        self.width("large")
        self.assertNotIn("40px", self.css())
        self.assertEqual(1, self.css().count("/* feature: pinned-tab-width */"))
        self.width("default")
        self.assertNotIn("pinned", self.css())
        self.assertNotIn("tabMinWidth", self.user_js())

    def test_unset_option_uses_manifest_default(self):
        result = self.install('[features]\npinned-tab-width = true\n')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertNotIn("pinned", self.css())

    def test_chrome_parity_preset_picks_larger(self):
        result = self.install('extends = "chrome-parity"\n')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("width: 40px !important;", self.css())

    def test_config_overrides_preset_option(self):
        result = self.install('extends = "chrome-parity"\n[options.pinned-tab-width]\nwidth = "large"\n')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("width: 38px !important;", self.css())

    def test_invalid_value_fails_clearly(self):
        result = self.width("huge")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("pinned-tab-width", result.stderr)
        self.assertIn("width", result.stderr)
        self.assertIn("huge", result.stderr)
        self.assertIn("default, large, larger", result.stderr)
        self.assertEqual("", self.css())

    def test_unknown_option_fails_clearly(self):
        result = self.install('[features]\npinned-tab-width = true\n[options.pinned-tab-width]\nnope = 1\n')
        self.assertNotEqual(0, result.returncode)
        self.assertIn("nope", result.stderr)

    def test_status_reports_option_value(self):
        self.width("large")
        result = self.sandbox.run("status", "--profile", str(self.sandbox.profile),
                                  "--install-dir", str(self.sandbox.install_dir))
        self.assertIn("pinned-tab-width", result.stdout)
        self.assertIn("width = large", result.stdout)


class SubstitutionTests(OptionCase):
    def feature(self, options, css):
        self.sandbox.write("feats/sub/manifest.toml", MANIFEST.format(id="sub", options=options))
        self.sandbox.write("feats/sub/chrome.css", css)

    OPTS = ('[options.px]\ntype = "number"\ndefault = 5\n'
            '[options.color]\ntype = "string"\ndefault = "red"\n')
    CSS = "a { margin: {{px}}px; color: {{color}}; }\n"

    def run_sub(self, extra=""):
        return self.install(f'[features]\nsub = true\n{extra}', features_dir=True)

    def test_defaults_are_substituted(self):
        self.feature(self.OPTS, self.CSS)
        self.assertEqual(0, self.run_sub().returncode)
        self.assertIn("a { margin: 5px; color: red; }", self.css())

    def test_configured_number_and_string_are_substituted(self):
        self.feature(self.OPTS, self.CSS)
        result = self.run_sub('[options.sub]\npx = 12\ncolor = "#fff"\n')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("a { margin: 12px; color: #fff; }", self.css())

    def test_wrong_type_fails_clearly(self):
        self.feature(self.OPTS, self.CSS)
        result = self.run_sub('[options.sub]\npx = "wide"\n')
        self.assertNotEqual(0, result.returncode)
        self.assertIn("px", result.stderr)
        self.assertIn("number", result.stderr)
