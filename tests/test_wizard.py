import tomllib

from tests.harness import PROFILES_INI, CliTestCase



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
        self.saved = self.cfg_dir / "profiles"
        self.config_path = self.saved / "abc.default-release.toml"

    def wizard(self, *answers, extra=(), profile="", command="install"):
        """Run the wizard; `answers` are the stdin lines after the profile question, in prompt order."""
        if not {"--profile", "--all-profiles"} & set(extra):
            answers = (profile, *answers)
        stdin = "".join(a + "\n" for a in answers)
        return self.sandbox.run(command, "--firefox-dir", str(self.ff),
                                "--install-dir", str(self.sandbox.install_dir), *extra, stdin=stdin)

    def written(self, folder="abc.default-release"):
        return tomllib.loads((self.saved / f"{folder}.toml").read_text(encoding="utf-8"))

    def cfg_file(self):
        return self.sandbox.install_dir / "defaults" / "pref" / "autoconfig.js"


class WizardTests(WizardCase):
    def test_accepting_every_default_installs_chrome_parity_and_writes_only_the_preset(self):
        r = self.wizard("", "", "", "")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assert_golden(self.default / "user.js", "chrome-parity.user.js")
        self.assertFalse((self.work / "user.js").exists())
        self.assertEqual({"extends": "chrome-parity"}, self.written())

    def test_the_written_config_lists_only_differences_from_its_preset(self):
        r = self.wizard("azerty-tab-shortcuts alt-no-menu", "large", "n", "")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual({"extends": "chrome-parity", "autoconfig": False,
                          "features": {"azerty-tab-shortcuts": True, "alt-no-menu": False},
                          "options": {"pinned-tab-width": {"width": "large"}}}, self.written())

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
        self.assertNotIn("options", self.written())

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
        self.assertNotIn("autoconfig", self.written())
        self.assertTrue(self.cfg_file().exists())

    def test_a_stylesheet_only_feature_does_not_ask_for_root(self):
        self.sandbox.write("cfg/presets/mine.toml", "[features]\ntab-sound-indicator = true\n")
        self.sandbox.write("cfg/profiles/abc.default-release.toml", 'extends = "mine"\n')
        r = self.wizard("", "", "", extra=("--profile", "default"), command="configure")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertRegex(r.stdout, r"\[x\] tab-sound-indicator\n")
        self.assertNotIn("Apply the autoconfig steps", r.stdout)

    def test_declining_root_gives_a_profile_only_install(self):
        r = self.wizard("", "", "n", "")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertFalse(self.written()["autoconfig"])
        self.assertFalse(self.cfg_file().exists())
        self.assertTrue((self.default / "user.js").exists())

    def test_the_profile_is_asked_first_and_a_choice_is_honoured(self):
        r = self.wizard("", "", "", profile="3")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertLess(r.stdout.index("Firefox profiles:"), r.stdout.index("Features"))
        self.assertTrue((self.work / "user.js").exists())
        self.assertFalse((self.default / "user.js").exists())
        self.assertNotIn("profile", self.written("work.profile"))
        self.assertFalse(self.config_path.exists())

    def test_profile_option_skips_the_profile_question(self):
        r = self.wizard("", "", "", extra=("--profile", str(self.work)))
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertNotIn("Firefox profiles:", r.stdout)
        self.assertTrue((self.work / "user.js").exists())

    def test_platform_specific_features_are_not_offered_elsewhere(self):
        linux = self.wizard("", "", "", "")
        self.assertIn("gamma22-colors", linux.stdout.split("Toggle")[0])
        self.sandbox.env["FIREFOX_CUSTOM_PLATFORM"] = "windows"
        windows = self.wizard("", "", "", extra=("--no-autoconfig",), command="configure")
        self.assertNotIn("gamma22-colors", windows.stdout.split("Toggle")[0])
        self.assertNotIn("features", self.written())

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
        self.assertFalse(self.saved.exists())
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

    def test_choosing_a_profile_whose_folder_is_missing_stops_before_the_feature_questions(self):
        self.default.rmdir()
        r = self.wizard("", "", "")
        self.assert_stopped_before_asking(r)
        self.assertIn("does not exist", r.stderr)

    def test_firefox_started_during_the_questions_still_stops_the_install(self):
        # The fake process list is the profile's config file: the wizard saves it before installing,
        # and a feature with id "firefox" puts "firefox = true" in it, so Firefox "runs" by then.
        self.sandbox.processes = self.sandbox.write("cfg/profiles/abc.default-release.toml", "")
        self.sandbox.write("cfg/features/firefox/manifest.toml",
                           'id = "firefox"\ntitle = "T"\ndescription = "D"\ncategory = "tabs"\n'
                           'platforms = ["linux"]\nroot = false\ntested_versions = ["161.0"]\n'
                           'requires = []\nconflicts = []\n')
        r = self.wizard("firefox", "", "", extra=("--profile", "default"), command="configure")
        self.assertNotEqual(0, r.returncode)
        self.assertIn("Firefox is running", r.stderr)
        self.assertFalse((self.default / "user.js").exists())


class PerProfileConfigTests(WizardCase):
    def configure_both(self):
        """The default profile with the preset, the work profile with azerty-tab-shortcuts too."""
        self.assertEqual(0, self.wizard("", "", "", "").returncode)
        r = self.wizard("azerty-tab-shortcuts", "", "", profile="3", command="configure")
        self.assertEqual(0, r.returncode, r.stderr)

    def uninstall_all(self):
        r = self.sandbox.run("uninstall", "--all-profiles", "--firefox-dir", str(self.ff),
                             "--install-dir", str(self.sandbox.install_dir))
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertFalse((self.default / "user.js").exists())

    def bare_install(self, *extra):
        return self.sandbox.run("install", "--firefox-dir", str(self.ff),
                                "--install-dir", str(self.sandbox.install_dir), *extra)

    def test_configure_asks_the_profile_first(self):
        self.assertEqual(0, self.wizard("", "", "", "").returncode)
        r = self.wizard("", "", "", profile="3", command="configure")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertLess(r.stdout.index("Firefox profiles:"), r.stdout.index("Features"))

    def test_configuring_a_second_profile_leaves_the_first_ones_config_alone(self):
        self.assertEqual(0, self.wizard("", "", "", "").returncode)
        first = self.config_path.read_text(encoding="utf-8")
        r = self.wizard("azerty-tab-shortcuts", "", "", profile="3", command="configure")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(first, self.config_path.read_text(encoding="utf-8"))
        self.assertTrue(self.written("work.profile")["features"]["azerty-tab-shortcuts"])
        self.assertTrue((self.work / "customKeys.json").exists())
        self.assertFalse((self.default / "customKeys.json").exists())

    def test_a_second_bare_install_asks_nothing_and_applies_every_configured_profile(self):
        self.configure_both()
        self.uninstall_all()
        r = self.bare_install()
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertNotIn("Firefox profiles:", r.stdout)
        self.assertNotIn("Toggle", r.stdout)
        self.assertTrue((self.default / "user.js").exists())
        self.assertFalse((self.default / "customKeys.json").exists())
        self.assertTrue((self.work / "customKeys.json").exists())

    def test_profile_limits_a_bare_install_to_that_profile(self):
        self.configure_both()
        self.uninstall_all()
        r = self.bare_install("--profile", "work")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertTrue((self.work / "customKeys.json").exists())
        self.assertFalse((self.default / "user.js").exists())

    def test_a_config_for_a_profile_not_in_profiles_ini_is_skipped_with_a_note(self):
        self.configure_both()
        self.uninstall_all()
        self.sandbox.write("cfg/profiles/gone.toml", "[features]\n")
        r = self.bare_install()
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("skipped", r.stdout)
        self.assertIn("gone", r.stdout)
        self.assertTrue((self.work / "customKeys.json").exists())

    def test_configs_that_match_no_profile_stop_a_bare_install_without_the_wizard(self):
        self.sandbox.write("cfg/profiles/gone.toml", "[features]\n")
        r = self.bare_install()
        self.assertNotEqual(0, r.returncode)
        self.assertIn("no configured profile is in profiles.ini", r.stderr)
        self.assertNotIn("Toggle", r.stdout)
        self.assertFalse((self.default / "user.js").exists())
        self.assertFalse(self.config_path.exists())


class KeepsChoicesTests(WizardCase):
    MINE = ('id = "mine"\ntitle = "T"\ndescription = "D"\ncategory = "tabs"\n'
            'platforms = ["linux", "windows", "macos"]\nroot = false\n'
            'tested_versions = ["161.0"]\nrequires = []\nconflicts = []\n')

    def setUp(self):
        super().setUp()
        self.sandbox.write("mine-features/mine/manifest.toml", self.MINE)
        self.sandbox.write("mine-features/mine/prefs.js", 'user_pref("mine.on", true);\n')

    def save(self, text):
        self.sandbox.write("cfg/profiles/abc.default-release.toml", text)

    HAND_WRITTEN = (f'extends = "chrome-parity"\nfeature_dirs = ["{{dirs}}"]\n\n'
                    '[features]\nmine = true\nalt-no-menu = false\n\n'
                    '[options.learned-top-result]\nmin_visits = 20\n\n'
                    '[prefs]\n"browser.startup.page" = 3\n')

    def configure_with_enter(self):
        return self.wizard(*[""] * 10, extra=("--profile", "default"), command="configure")

    def installed(self):
        files = [self.default / "user.js", self.default / "chrome" / "userChrome.css", self.cfg_file()]
        return {f: f.read_text(encoding="utf-8") if f.exists() else None for f in files}

    def test_enter_on_every_question_changes_nothing_installed_and_keeps_the_config(self):
        self.save(self.HAND_WRITTEN.replace("{dirs}", str(self.sandbox.root / "mine-features")))
        r = self.sandbox.run("install", "--firefox-dir", str(self.ff),
                             "--install-dir", str(self.sandbox.install_dir))
        self.assertEqual(0, r.returncode, r.stderr)
        before = self.installed()
        self.assertIn("mine.on", before[self.default / "user.js"])
        r = self.configure_with_enter()
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(before, self.installed())
        config = self.written()
        self.assertEqual("chrome-parity", config["extends"])
        self.assertEqual([str(self.sandbox.root / "mine-features")], config["feature_dirs"])
        self.assertEqual({"mine": True, "alt-no-menu": False}, config["features"])
        self.assertEqual({"learned-top-result": {"min_visits": 20}}, config["options"])
        self.assertEqual({"browser.startup.page": 3}, config["prefs"])
        self.assertNotIn("autoconfig", config)
        bak = self.saved / "abc.default-release.toml.bak"
        self.assertIn("alt-no-menu = false", bak.read_text(encoding="utf-8"))

    def test_relative_feature_dirs_are_kept_working(self):
        self.save(self.HAND_WRITTEN.replace("{dirs}", "../../mine-features"))
        r = self.configure_with_enter()
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertRegex(r.stdout, r"\[x\][^\n]*mine")
        self.assertIn("mine.on", (self.default / "user.js").read_text(encoding="utf-8"))
        self.assertEqual([str(self.sandbox.root / "mine-features")], self.written()["feature_dirs"])

    def test_enter_keeps_an_earlier_no_to_the_autoconfig_steps(self):
        self.assertEqual(0, self.wizard("", "", "n", "").returncode)
        r = self.configure_with_enter()
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("[y/N]", r.stdout)
        self.assertFalse(self.written()["autoconfig"])
        self.assertFalse(self.cfg_file().exists())


class PresetUpgradeTests(WizardCase):
    def preset(self, *features):
        self.sandbox.write("cfg/presets/mine.toml",
                           "[features]\n" + "".join(f"{f} = true\n" for f in features))

    def install(self):
        return self.sandbox.run("install", "--firefox-dir", str(self.ff),
                                "--install-dir", str(self.sandbox.install_dir))

    def test_install_lists_features_the_preset_newly_turns_on_marking_root_ones(self):
        self.preset("clean-new-tab")
        self.sandbox.write("cfg/profiles/abc.default-release.toml",
                           'extends = "mine"\n[features]\nweb-apps = true\n')
        first = self.install()
        self.assertEqual(0, first.returncode, first.stderr)
        self.assertNotIn("newly", first.stdout)
        self.preset("clean-new-tab", "alt-no-menu", "site-shortcuts")
        r = self.install()
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("preset mine newly turns on:", r.stdout)
        self.assertRegex(r.stdout, r"\n  alt-no-menu\n")
        self.assertRegex(r.stdout, r"\n  site-shortcuts \(needs root\)\n")
        self.assertNotRegex(r.stdout, r"\n  (clean-new-tab|web-apps)")
        self.assertIn("site-shortcuts", (self.sandbox.install_dir / "mozilla.cfg").read_text(encoding="utf-8"))

    def test_a_preset_feature_that_conflicts_with_one_the_config_enables_is_left_off(self):
        self.sandbox.write("cfg/features/mine/manifest.toml",
                           'id = "mine"\ntitle = "T"\ndescription = "D"\ncategory = "tabs"\n'
                           'platforms = ["linux"]\nroot = false\ntested_versions = ["161.0"]\n'
                           'requires = []\nconflicts = ["alt-no-menu"]\n')
        self.sandbox.write("cfg/features/mine/prefs.js", 'user_pref("mine.on", true);\n')
        self.sandbox.write("cfg/profiles/abc.default-release.toml",
                           'extends = "chrome-parity"\n[features]\nmine = true\n')
        r = self.install()
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("left off alt-no-menu from preset chrome-parity: it conflicts with mine, "
                      "which your config turns on", r.stdout)
        user_js = (self.default / "user.js").read_text(encoding="utf-8")
        self.assertIn("mine.on", user_js)
        self.assertNotIn("feature: alt-no-menu", user_js)

    def test_features_the_config_itself_enables_still_must_not_conflict(self):
        self.sandbox.write("cfg/features/mine/manifest.toml",
                           'id = "mine"\ntitle = "T"\ndescription = "D"\ncategory = "tabs"\n'
                           'platforms = ["linux"]\nroot = false\ntested_versions = ["161.0"]\n'
                           'requires = []\nconflicts = ["alt-no-menu"]\n')
        self.sandbox.write("cfg/profiles/abc.default-release.toml",
                           '[features]\nmine = true\nalt-no-menu = true\n')
        r = self.install()
        self.assertNotEqual(0, r.returncode)
        self.assertIn("conflicts with alt-no-menu", r.stderr)

    def test_a_feature_table_that_is_not_a_table_is_a_config_error(self):
        self.sandbox.write("cfg/profiles/abc.default-release.toml", 'extends = "chrome-parity"\nfeatures = 1\n')
        r = self.wizard("", "", "", extra=("--profile", "default"), command="configure")
        self.assertEqual(1, r.returncode)
        self.assertIn("'features' in", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
