from tests.harness import CliTestCase

CASES = {
    "hidden-bookmarks-bar": ['user_pref("browser.toolbars.bookmarks.visibility", "never");'],
    "restore-session": ['user_pref("browser.startup.page", 3);'],
    "web-apps": ['user_pref("browser.taskbarTabs.enabled", true);'],
    "clean-new-tab": [
        'user_pref("browser.newtabpage.activity-stream.feeds.topsites", false);',
        'user_pref("browser.newtabpage.activity-stream.feeds.section.topstories", false);',
        'user_pref("browser.newtabpage.activity-stream.widgets.weather.enabled", false);',
        'user_pref("browser.newtabpage.activity-stream.widgets.sportsWidget.enabled", false);',
    ],
}


class SimplePrefTests(CliTestCase):
    def install(self, **features):
        body = "".join(f"{f} = {str(v).lower()}\n" for f, v in features.items())
        cfg = self.sandbox.write("config.toml", f"[features]\n{body}")
        return self.sandbox.run(
            "install", "--config", str(cfg), "--profile", str(self.sandbox.profile),
            "--install-dir", str(self.sandbox.install_dir))

    def user_js(self):
        p = self.sandbox.profile / "user.js"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def test_each_feature_toggles_independently_and_produces_its_prefs(self):
        for fid, prefs in CASES.items():
            with self.subTest(fid):
                result = self.install(**{fid: True})
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual(
                    "// BEGIN firefox-custom (managed block, do not edit)\n"
                    f"// feature: {fid}\n" + "".join(p + "\n" for p in prefs) +
                    "// END firefox-custom\n", self.user_js())

    def test_disabling_a_feature_removes_its_prefs_on_rerun(self):
        self.install(**{f: True for f in CASES})
        self.install(**{f: False for f in CASES})
        self.assertEqual("", self.user_js())
