from tests.harness import CliTestCase

MANIFEST = '''id = "{id}"
title = "T"
description = "D"
category = "tabs"
platforms = ["linux", "windows", "macos"]
root = false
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

    def test_option_set_nowhere_stops_install_and_names_it(self):
        result = self.install('[features]\npinned-tab-width = true\n')
        self.assertNotEqual(0, result.returncode)
        self.assertIn("feature pinned-tab-width, option 'width' is not set", result.stderr)
        self.assertEqual("", self.user_js())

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

    OPTS = ('[options.px]\ntype = "number"\ndescription = "Margin."\nmin = 1\nmax = 20\n'
            '[options.color]\ntype = "string"\ndescription = "Colour."\n')
    CSS = "a { margin: {{px}}px; color: {{color}}; }\n"

    def run_sub(self, values='px = 5\ncolor = "red"\n'):
        return self.install(f'[features]\nsub = true\n[options.sub]\n{values}', features_dir=True)

    def test_configured_number_and_string_are_substituted(self):
        self.feature(self.OPTS, self.CSS)
        result = self.run_sub('px = 12\ncolor = "#fff"\n')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("a { margin: 12px; color: #fff; }", self.css())

    def test_the_bounds_are_allowed(self):
        self.feature(self.OPTS, self.CSS)
        for px in (1, 20):
            result = self.run_sub(f'px = {px}\ncolor = "red"\n')
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertIn(f"margin: {px}px", self.css())

    def test_values_outside_the_range_are_refused_with_the_range(self):
        self.feature(self.OPTS, self.CSS)
        for px in ("0", "21", "-3", "inf", "-inf", "nan"):
            result = self.run_sub(f'px = {px}\ncolor = "red"\n')
            self.assertNotEqual(0, result.returncode, px)
            self.assertIn(f"option 'px': must be a number from 1 to 20, not {px}", result.stderr)
            self.assertEqual("", self.css())

    def test_a_boolean_is_not_a_number_and_is_shown_as_written(self):
        self.feature(self.OPTS, self.CSS)
        result = self.run_sub('px = true\ncolor = "red"\n')
        self.assertNotEqual(0, result.returncode)
        self.assertIn("option 'px': must be a number from 1 to 20, not true", result.stderr)

    def test_wrong_type_fails_clearly(self):
        self.feature(self.OPTS, self.CSS)
        result = self.run_sub('px = "wide"\ncolor = "red"\n')
        self.assertNotEqual(0, result.returncode)
        self.assertIn("px", result.stderr)
        self.assertIn("number", result.stderr)


class DeclarationTests(OptionCase):
    def rejected(self, option, expected):
        self.sandbox.write("feats/sub/manifest.toml", MANIFEST.format(id="sub", options="[options.o]\n" + option))
        result = self.install('[features]\nsub = true\n', features_dir=True)
        self.assertNotEqual(0, result.returncode, option)
        self.assertIn("sub: option 'o'", result.stderr)
        self.assertIn(expected, result.stderr)

    def test_an_option_needs_a_description(self):
        for description in ("", 'description = " "\n', "description = 3\n"):
            self.rejected('type = "string"\n' + description, "description")

    def test_a_number_needs_finite_ordered_bounds(self):
        head = 'type = "number"\ndescription = "d"\n'
        for bounds in ("", "min = 1\n", "max = 1\n", "min = 2\nmax = 1\n", "min = 0\nmax = inf\n",
                       "min = nan\nmax = 1\n", 'min = "0"\nmax = 1\n', "min = false\nmax = 1\n"):
            self.rejected(head + bounds, "'min' and 'max'")

    def test_advanced_is_a_boolean(self):
        self.rejected('type = "string"\ndescription = "d"\nadvanced = "yes"\n', "advanced")
