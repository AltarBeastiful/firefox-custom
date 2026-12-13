import os
import time
import tomllib

from tests.harness import PROFILES_INI, CliTestCase

ON = '[features]\nalt-no-menu = true\n'


class ProfileCase(CliTestCase):
    def setUp(self):
        super().setUp()
        self.ff = self.sandbox.root / "ffconfig"
        self.default = self.ff / "Profiles" / "abc.default-release"
        self.work = self.ff / "Profiles" / "work.profile"
        for p in (self.default, self.work):
            p.mkdir(parents=True)
        (self.ff / "profiles.ini").write_text(PROFILES_INI, encoding="utf-8")

    def install(self, *extra, config=ON, stdin=None):
        cfg = self.sandbox.write("config.toml", config)
        return self.sandbox.run("install", "--config", str(cfg),
                                "--firefox-dir", str(self.ff), *extra, stdin=stdin)

    def customized(self, profile):
        return (profile / "user.js").exists()


class SelectionTests(ProfileCase):
    def test_default_resolves_to_install_default_profile(self):
        r = self.install("--profile", "default")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertTrue(self.customized(self.default))
        self.assertFalse(self.customized(self.work))

    def test_no_profile_option_means_default(self):
        self.assertEqual(0, self.install().returncode)
        self.assertTrue(self.customized(self.default))
        self.assertFalse(self.customized(self.work))

    def test_default_falls_back_to_default_flag_without_install_section(self):
        ini = PROFILES_INI.replace("Default=Profiles/abc.default-release", "Default=Profiles/work.profile")
        (self.ff / "profiles.ini").write_text(ini, encoding="utf-8")
        self.install()
        self.assertTrue(self.customized(self.work))
        self.assertFalse(self.customized(self.default))

    def test_default_from_profile_flag_only(self):
        ini = PROFILES_INI.split("[Profile1]")[1]
        (self.ff / "profiles.ini").write_text("[Profile1]" + ini, encoding="utf-8")
        self.install()
        self.assertTrue(self.customized(self.default))

    def test_default_from_installs_ini(self):
        (self.ff / "profiles.ini").write_text(PROFILES_INI.split("[Install")[0]
                                              + PROFILES_INI.split("Locked=1\n")[1], encoding="utf-8")
        self.sandbox.write("ffconfig/installs.ini",
                           "[4F96D1932A9F858E]\nDefault=Profiles/work.profile\nLocked=1\n")
        self.install()
        self.assertTrue(self.customized(self.work))

    def test_profile_by_name(self):
        self.assertEqual(0, self.install("--profile", "work").returncode)
        self.assertTrue(self.customized(self.work))
        self.assertFalse(self.customized(self.default))

    def test_profile_by_path(self):
        other = self.sandbox.root / "elsewhere"
        other.mkdir()
        self.assertEqual(0, self.install("--profile", str(other)).returncode)
        self.assertTrue(self.customized(other))

    def test_config_profile_key(self):
        self.install(config='profile = "work"\n' + ON)
        self.assertTrue(self.customized(self.work))
        self.assertFalse(self.customized(self.default))

    def test_cli_overrides_config_profile_with_a_note(self):
        for flag in (("--profile", "default"), ("--all-profiles",)):
            r = self.install(*flag, config='profile = "work"\n' + ON)
            self.assertEqual(0, r.returncode, r.stderr)
            self.assertIn('ignored profile = "work"', r.stdout)
        self.assertTrue(self.customized(self.default))

    def test_all_profiles(self):
        self.assertEqual(0, self.install("--all-profiles").returncode)
        self.assertTrue(self.customized(self.default))
        self.assertTrue(self.customized(self.work))

    def test_unknown_profile_fails_and_creates_nothing(self):
        r = self.install("--profile", "ghost")
        self.assertNotEqual(0, r.returncode)
        self.assertIn("ghost", r.stderr)
        self.assertEqual(["Profiles"], sorted(p.name for p in self.ff.iterdir() if p.is_dir()))
        self.assertEqual(["abc.default-release", "work.profile"],
                         sorted(p.name for p in (self.ff / "Profiles").iterdir()))

    def test_missing_profile_directory_is_not_created(self):
        self.work.rmdir()
        r = self.install("--profile", "work")
        self.assertNotEqual(0, r.returncode)
        self.assertFalse(self.work.exists())

    def test_no_profiles_listing_fails_without_creating_anything(self):
        (self.ff / "profiles.ini").unlink()
        r = self.install()
        self.assertNotEqual(0, r.returncode)
        self.assertIn("profiles.ini", r.stderr)

    def test_status_and_uninstall_accept_profile_names(self):
        self.install("--profile", "work")
        s = self.sandbox.run("status", "--firefox-dir", str(self.ff), "--profile", "work")
        self.assertIn("alt-no-menu", s.stdout)
        self.sandbox.run("uninstall", "--firefox-dir", str(self.ff), "--all-profiles")
        self.assertFalse(self.customized(self.work))


class SavedCopyTests(ProfileCase):
    def setUp(self):
        super().setUp()
        self.saved = self.sandbox.root / "config" / "profiles"  # the harness's user config dir

    def saved_config(self, folder):
        return tomllib.loads((self.saved / f"{folder}.toml").read_text(encoding="utf-8"))

    def test_config_is_saved_as_each_named_profiles_config(self):
        config = ('extends = "chrome-parity"\nautoconfig = false\n[features]\ngamma22-colors = false\n'
                  '[options.pinned-tab-width]\nwidth = "large"\n'
                  '[prefs]\n"browser.tabs.warnOnClose" = false\n"my.name" = "\\u00ff \\"q\\""\n"my.n" = 3\n')
        r = self.install("--all-profiles", config=config)
        self.assertEqual(0, r.returncode, r.stderr)
        for folder in ("abc.default-release", "work.profile"):
            self.assertEqual(tomllib.loads(config), self.saved_config(folder))

    def test_saved_copy_has_no_profile_key(self):
        r = self.install(config='profile = "work"\n' + ON)
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertNotIn("profile", self.saved_config("work.profile"))
        self.assertFalse((self.saved / "abc.default-release.toml").exists())

    def test_relative_feature_dirs_become_absolute_and_find_the_same_folders(self):
        self.sandbox.write("conf/mine/hello/manifest.toml",
                           'id = "hello"\ntitle = "T"\ndescription = "D"\ncategory = "tabs"\n'
                           'platforms = ["linux"]\nroot = false\ntested_versions = ["161.0"]\n'
                           'requires = []\nconflicts = []\n')
        self.sandbox.write("conf/mine/hello/prefs.js", 'user_pref("hello", true);\n')
        cfg = self.sandbox.write("conf/my.toml", 'feature_dirs = ["mine"]\n[features]\nhello = true\n')
        r = self.sandbox.run("install", "--config", str(cfg), "--firefox-dir", str(self.ff), "--profile", "work")
        self.assertEqual(0, r.returncode, r.stderr)
        dirs = self.saved_config("work.profile")["feature_dirs"]
        self.assertEqual([str(self.sandbox.root / "conf" / "mine")], dirs)
        self.sandbox.run("uninstall", "--firefox-dir", str(self.ff), "--profile", "work")
        self.assertFalse(self.customized(self.work))
        r = self.sandbox.run("install", "--firefox-dir", str(self.ff))
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn('user_pref("hello", true);', (self.work / "user.js").read_text(encoding="utf-8"))


class InteractiveListTests(ProfileCase):
    def test_list_shows_columns_and_default_first(self):
        self.install("--profile", "work")
        old = time.mktime((2024, 3, 5, 12, 0, 0, 0, 0, -1))
        os.utime(self.default, (old, old))
        (self.default / "prefs.js").write_text("", encoding="utf-8")
        os.utime(self.default / "prefs.js", (old, old))
        r = self.install("--interactive", stdin="\n")
        self.assertEqual(0, r.returncode, r.stderr)
        lines = r.stdout.splitlines()
        rows = [l for l in lines if l.lstrip().startswith(("1", "2", "3"))]
        self.assertEqual(3, len(rows), r.stdout)
        self.assertIn("default", rows[0])
        self.assertIn("default-release", rows[0])
        default_row = next(l for l in rows[1:] if "default-release" in l)
        self.assertIn("abc.default-release", default_row)
        self.assertIn("(default)", default_row)
        self.assertIn("2024-03-05", default_row)
        self.assertIn("not customized", default_row)
        work_row = next(l for l in rows if l.split()[1:2] == ["work"])
        self.assertIn("customized", work_row)
        self.assertNotIn("not customized", work_row)

    def test_enter_accepts_preselected_default(self):
        self.install("--interactive", stdin="\n")
        self.assertTrue(self.customized(self.default))
        self.assertFalse(self.customized(self.work))

    def test_choose_by_number(self):
        r = self.install("--interactive", stdin="3\n")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertTrue(self.customized(self.work))
        self.assertFalse(self.customized(self.default))

    def test_invalid_choice_fails_without_changes(self):
        r = self.install("--interactive", stdin="9\n")
        self.assertNotEqual(0, r.returncode)
        self.assertFalse(self.customized(self.default))
        self.assertFalse(self.customized(self.work))


class SharedLayerScopeTests(ProfileCase):
    BOTH = "[features]\ngamma22-colors = true\ncontext-menus = true\n"

    def setUp(self):
        super().setUp()
        self.install_dir = self.sandbox.install_dir
        self.icc = self.sandbox.data_dir / "icc" / "srgb-gamma22-firefox.icc"

    def put(self, profile):
        r = self.install("--profile", str(profile), "--install-dir", str(self.install_dir),
                         config=self.BOTH)
        self.assertEqual(0, r.returncode, r.stderr)

    def remove(self, profile):
        return self.sandbox.run("uninstall", "--firefox-dir", str(self.ff), "--profile", str(profile),
                                "--install-dir", str(self.install_dir))

    def test_other_customized_profile_keeps_shared_layer(self):
        self.put(self.default)
        self.put(self.work)
        r = self.remove(self.work)
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertTrue(self.icc.exists())
        self.assertTrue((self.install_dir / "mozilla.cfg").exists())
        self.assertIn("kept", r.stdout.lower())
        self.assertIn("default-release", r.stdout)
        self.assertFalse(self.customized(self.work))

    def test_last_customized_profile_removes_shared_layer(self):
        self.put(self.default)
        self.put(self.work)
        self.remove(self.work)
        r = self.remove(self.default)
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertFalse(self.icc.exists())
        self.assertFalse((self.install_dir / "mozilla.cfg").exists())

    def test_single_profile_removes_shared_layer(self):
        self.put(self.default)
        self.remove(self.default)
        self.assertFalse(self.icc.exists())
        self.assertFalse((self.install_dir / "mozilla.cfg").exists())

    def test_all_profiles_removes_shared_layer(self):
        self.put(self.default)
        self.put(self.work)
        r = self.sandbox.run("uninstall", "--firefox-dir", str(self.ff), "--all-profiles",
                             "--install-dir", str(self.install_dir))
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertFalse(self.icc.exists())
        self.assertFalse((self.install_dir / "mozilla.cfg").exists())

    def test_profile_outside_profiles_ini_removes_shared_layer(self):
        elsewhere = self.sandbox.root / "elsewhere"
        elsewhere.mkdir()
        self.put(elsewhere)
        self.sandbox.run("uninstall", "--profile", str(elsewhere), "--install-dir", str(self.install_dir))
        self.assertFalse(self.icc.exists())


class SharedFilesKeepOthersTests(ProfileCase):
    FULL = "[features]\ngamma22-colors = true\ncontext-menus = true\n"
    SMALL = "[features]\nalt-no-menu = true\n"

    def setUp(self):
        super().setUp()
        self.install_dir = self.sandbox.install_dir
        self.cfg = self.install_dir / "mozilla.cfg"
        self.icc = self.sandbox.data_dir / "icc" / "srgb-gamma22-firefox.icc"

    def put(self, profile, config, install_dir=None):
        r = self.install("--profile", str(profile), "--install-dir", str(install_dir or self.install_dir),
                         config=config)
        self.assertEqual(0, r.returncode, r.stderr)

    def remove(self, profile):
        r = self.sandbox.run("uninstall", "--firefox-dir", str(self.ff), "--profile", str(profile),
                             "--install-dir", str(self.install_dir))
        self.assertEqual(0, r.returncode, r.stderr)
        return r

    def test_a_small_config_on_b_keeps_a_s_scripts_and_color_profile(self):
        self.put(self.default, self.FULL)
        self.put(self.work, self.SMALL)
        self.assertIn("feature: context-menus", self.cfg.read_text(encoding="utf-8"))
        self.assertTrue(self.icc.exists())

    def test_the_color_profile_goes_once_no_record_wants_it(self):
        self.put(self.default, self.FULL)
        self.put(self.work, self.FULL)
        self.put(self.default, self.SMALL)
        self.assertTrue(self.icc.exists())
        self.remove(self.work)
        self.assertFalse(self.icc.exists())
        self.assertTrue(self.cfg.exists())
        self.remove(self.default)
        self.assertFalse(self.cfg.exists())
        self.assertFalse((self.install_dir / "defaults" / "pref" / "autoconfig.js").exists())

    def test_with_two_firefox_installs_each_profile_s_scripts_go_to_its_own(self):
        other_dir = self.sandbox.root / "firefox-beta"
        other_dir.mkdir()
        for profile, firefox in ((self.default, self.install_dir), (self.work, other_dir)):
            (profile / "compatibility.ini").write_text(
                f"[Compatibility]\nLastPlatformDir={firefox}\n", encoding="utf-8")
        both = "[features]\ncontext-menus = true\naddress-bar-favicon = true\n"
        for profile, config in ((self.default, self.FULL), (self.work, both)):
            r = self.install("--profile", str(profile), config=config)
            self.assertEqual(0, r.returncode, r.stderr)
        mine, beta = self.cfg.read_text(encoding="utf-8"), (other_dir / "mozilla.cfg").read_text(encoding="utf-8")
        self.assertNotIn("feature: address-bar-favicon", mine)
        self.assertIn("feature: address-bar-favicon", beta)
        self.assertIn("feature: context-menus", mine)
        for profile in (self.work, self.default):
            r = self.sandbox.run("uninstall", "--firefox-dir", str(self.ff), "--profile", str(profile))
            self.assertEqual(0, r.returncode, r.stderr)
        self.assertFalse(self.cfg.exists())
        self.assertFalse((other_dir / "mozilla.cfg").exists())
