import tomllib

from tests.harness import PROFILES_INI, CliTestCase

ENTER = "\n"
FEATURES, OPTIONS, ROOT, PROFILE = 0, 1, 2, 3


class WizardCase(CliTestCase):
    def setUp(self):
        super().setUp()
        self.ff = self.sandbox.root / "ffconfig"
        self.default = self.ff / "Profiles" / "abc.default-release"
        self.work = self.ff / "Profiles" / "work.profile"
        for p in (self.default, self.work):
            p.mkdir(parents=True)
        (self.ff / "profiles.ini").write_text(PROFILES_INI, encoding="utf-8")
        self.cfg_dir = self.sandbox.root / "cfg"
        self.sandbox.env["FIREFOX_CUSTOM_CONFIG_DIR"] = str(self.cfg_dir)
        self.config_path = self.cfg_dir / "config.toml"

    def wizard(self, *answers, extra=()):
        """Run install with no config; `answers` are the stdin lines, in prompt order."""
        stdin = "".join(a + "\n" for a in answers)
        return self.sandbox.run("install", "--firefox-dir", str(self.ff),
                                "--install-dir", str(self.sandbox.install_dir), *extra, stdin=stdin)

    def written(self):
        return tomllib.loads(self.config_path.read_text(encoding="utf-8"))

    def cfg_file(self):
        return self.sandbox.install_dir / "defaults" / "pref" / "autoconfig.js"


class WizardTests(WizardCase):
    def test_accepting_every_default_installs_chrome_parity_and_writes_config(self):
        r = self.wizard("", "", "", "")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assert_golden(self.default / "user.js", "chrome-parity.user.js")
        self.assertFalse((self.work / "user.js").exists())
        config = self.written()
        self.assertEqual("default", config["profile"])
        self.assertTrue(config["features"]["context-menus"])
        self.assertFalse(config["features"]["azerty-tab-shortcuts"])
        self.assertEqual("larger", config["options"]["pinned-tab-width"]["width"])

    def test_features_are_grouped_by_category_with_descriptions(self):
        r = self.wizard("", "", "", "")
        out = r.stdout
        self.assertIn("tabs", out)
        self.assertIn("address bar", out)
        self.assertIn("Narrower pinned tabs with a centred icon", out)
        self.assertLess(out.index("address-bar-favicon"), out.index("pinned-tab-width"))
        self.assertRegex(out, r"\[x\][^\n]*alt-no-menu")
        self.assertRegex(out, r"\[ \][^\n]*azerty-tab-shortcuts")

    def test_rerunning_the_written_config_reproduces_the_result(self):
        self.assertEqual(0, self.wizard("", "", "", "").returncode)
        first = (self.default / "user.js").read_text(encoding="utf-8")
        r = self.sandbox.run("install", "--config", str(self.config_path), "--firefox-dir", str(self.ff),
                             "--install-dir", str(self.sandbox.install_dir), "--profile", str(self.work))
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(first, (self.work / "user.js").read_text(encoding="utf-8"))

    def test_toggling_features_by_id_or_number(self):
        r = self.wizard("azerty-tab-shortcuts alt-no-menu", "", "", "")
        self.assertEqual(0, r.returncode, r.stderr)
        features = self.written()["features"]
        self.assertTrue(features["azerty-tab-shortcuts"])
        self.assertFalse(features["alt-no-menu"])
        self.assertTrue((self.default / "customKeys.json").exists())
        self.assertNotIn("alt-no-menu", (self.default / "user.js").read_text(encoding="utf-8"))

    def test_unknown_feature_to_toggle_fails_without_changes(self):
        r = self.wizard("nope", "", "", "")
        self.assertNotEqual(0, r.returncode)
        self.assertIn("nope", r.stderr)
        self.assertFalse((self.default / "user.js").exists())
        self.assertFalse(self.config_path.exists())

    def test_options_are_shown_and_can_be_changed(self):
        r = self.wizard("", "large", "", "")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("width", r.stdout)
        self.assertIn("default, large, larger", r.stdout)
        self.assertEqual("large", self.written()["options"]["pinned-tab-width"]["width"])
        self.assertIn("// option: width = large", (self.default / "user.js").read_text(encoding="utf-8"))

    def test_options_are_explained_and_advanced_ones_are_not_asked(self):
        r = self.wizard("", "", "", "", "")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("Pinned tab width:", r.stdout)
        self.assertNotIn("min_visits", r.stdout)
        self.assertNotIn("learned-top-result", self.written()["options"])

    def user_feature(self, options):
        self.sandbox.write("cfg/features/mine/manifest.toml",
                           'id = "mine"\ntitle = "T"\ndescription = "D"\ncategory = "tabs"\n'
                           'platforms = ["linux", "windows", "macos"]\nroot = false\n'
                           'tested_versions = ["161.0"]\nrequires = []\nconflicts = []\n' + options)

    NUMBER = '[options.n]\ntype = "number"\ndescription = "Some number."\nmin = 1\nmax = 9\n'

    def test_a_number_outside_its_range_is_refused(self):
        self.user_feature(self.NUMBER)
        for answer in ("10", "inf", "nan"):
            r = self.wizard("mine", answer)
            self.assertNotEqual(0, r.returncode)
            self.assertIn(f"option 'n': must be a number from 1 to 9, not {answer}", r.stderr)

    def test_an_option_outside_the_preset_has_no_value_until_answered(self):
        self.user_feature(self.NUMBER)
        r = self.wizard("mine", "", "", "", "")
        self.assertIn("[not set]", r.stdout)
        self.assertNotEqual(0, r.returncode)
        self.assertIn("feature mine, option 'n' is not set", r.stderr)

    def test_invalid_option_value_fails(self):
        r = self.wizard("", "huge", "", "")
        self.assertNotEqual(0, r.returncode)
        self.assertIn("huge", r.stderr)
        self.assertFalse((self.default / "user.js").exists())

    def test_root_is_explained_and_applied_by_default(self):
        r = self.wizard("", "", "", "")
        self.assertIn("root", r.stdout)
        self.assertRegex(r.stdout, r"(?i)autoconfig")
        self.assertTrue(self.written()["autoconfig"])
        self.assertTrue(self.cfg_file().exists())

    def test_declining_root_gives_a_profile_only_install(self):
        r = self.wizard("", "", "n", "")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertFalse(self.written()["autoconfig"])
        self.assertFalse(self.cfg_file().exists())
        self.assertTrue((self.default / "user.js").exists())

    def test_profile_list_is_offered_and_a_choice_is_honoured(self):
        r = self.wizard("", "", "", "3")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("Firefox profiles:", r.stdout)
        self.assertTrue((self.work / "user.js").exists())
        self.assertFalse((self.default / "user.js").exists())
        self.assertEqual("work", self.written()["profile"])

    def test_profile_option_skips_the_profile_question(self):
        r = self.wizard("", "", "", extra=("--profile", str(self.work)))
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertNotIn("Firefox profiles:", r.stdout)
        self.assertTrue((self.work / "user.js").exists())

    def test_config_can_be_written_to_a_chosen_path(self):
        target = self.sandbox.root / "mine" / "my.toml"
        r = self.wizard("", "", "", "", extra=("--write-config", str(target)))
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertTrue(target.exists())
        self.assertFalse(self.config_path.exists())

    def test_platform_specific_features_are_not_offered_elsewhere(self):
        linux = self.wizard("", "", "", "")
        self.assertIn("gamma22-colors", linux.stdout.split("Toggle")[0])
        self.sandbox.env["FIREFOX_CUSTOM_PLATFORM"] = "windows"
        windows = self.wizard("", "", "", "", extra=("--no-autoconfig",))
        self.assertNotIn("gamma22-colors", windows.stdout.split("Toggle")[0])
        self.assertNotIn("gamma22-colors", self.written()["features"])

    def test_extension_recommendations_come_with_links_and_chrome_mask_note(self):
        out = self.wizard("", "", "", "").stdout
        self.assertIn("https://addons.mozilla.org/firefox/addon/ublock-origin/", out)
        self.assertIn("Chrome equivalent", out)
        self.assertIn("Chrome Mask", out)
        self.assertRegex(out, r"(?i)optional")
        self.assertRegex(out, r"(?i)privacy")


class CheckBeforeAskingTests(WizardCase):
    def assert_stopped_before_asking(self, r):
        self.assertNotEqual(0, r.returncode)
        self.assertNotIn("Features", r.stdout)
        self.assertNotIn("Toggle", r.stdout)
        self.assertFalse(self.config_path.exists())
        self.assertFalse((self.default / "user.js").exists())

    def test_with_firefox_running_the_wizard_stops_before_its_first_question(self):
        self.sandbox.set_running("firefox")
        r = self.wizard("", "", "", "")
        self.assert_stopped_before_asking(r)
        self.assertIn("Firefox is running", r.stderr)

    def test_with_no_profile_found_the_wizard_stops_before_its_first_question(self):
        (self.ff / "profiles.ini").unlink()
        r = self.wizard("", "", "", "")
        self.assert_stopped_before_asking(r)
        self.assertIn("no profiles.ini", r.stderr)

    def test_with_an_unknown_profile_option_the_wizard_stops_before_its_first_question(self):
        r = self.wizard("", "", "", extra=("--profile", "nope"))
        self.assert_stopped_before_asking(r)
        self.assertIn("no profile named or located at 'nope'", r.stderr)

    def test_with_no_profile_folder_all_profiles_stops_before_the_first_question(self):
        for p in (self.default, self.work):
            p.rmdir()
        r = self.wizard("", "", "", extra=("--all-profiles",))
        self.assert_stopped_before_asking(r)
        self.assertIn("no profile folders found", r.stderr)

    def test_with_the_default_profile_folder_missing_the_wizard_stops_before_its_first_question(self):
        self.default.rmdir()
        r = self.wizard("", "", "", "")
        self.assert_stopped_before_asking(r)
        self.assertIn("does not exist", r.stderr)

    def test_firefox_started_during_the_questions_still_stops_the_install(self):
        # The wizard writes its config over the fake process list; a feature with id "firefox"
        # puts "firefox = true" in it, so Firefox "runs" once the questions are answered.
        self.sandbox.write("cfg/features/firefox/manifest.toml",
                           'id = "firefox"\ntitle = "T"\ndescription = "D"\ncategory = "tabs"\n'
                           'platforms = ["linux"]\nroot = false\ntested_versions = ["161.0"]\n'
                           'requires = []\nconflicts = []\n')
        r = self.wizard("firefox", "", "", "", extra=("--write-config", str(self.sandbox.processes)))
        self.assertNotEqual(0, r.returncode)
        self.assertIn("Firefox is running", r.stderr)
        self.assertFalse((self.default / "user.js").exists())
