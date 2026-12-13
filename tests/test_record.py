"""The record module: apply, remove and inspect one profile."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from firefox_custom import record, system

PREF = 'user_pref("ui.key.menuAccessKeyFocuses", false);'


def behind_switch(fid, js):
    """A script as mozilla.cfg holds it: run only where the feature switch is true."""
    return f'if (Services.prefs.getBoolPref("firefox-custom.{fid}.enabled", false)) {{\n{js}\n}}\n'


class RecordCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.profile = self.root / "profile"
        self.profile.mkdir()
        self.install_dir = self.root / "firefox"
        self.install_dir.mkdir()
        self.sudo_log = self.root / "sudo.log"
        sudo = self.root / "sudo.sh"
        sudo.write_text(f'#!/bin/sh\necho "$@" >> "{self.sudo_log}"\nexit 1\n', encoding="utf-8")
        sudo.chmod(0o755)
        env = mock.patch.dict(os.environ, {
            "FIREFOX_CUSTOM_DATA_DIR": str(self.root / "data"),
            "FIREFOX_CUSTOM_INSTALL_DIRS": str(self.root / "no-default-firefox"),
            "FIREFOX_CUSTOM_SUDO": str(sudo),
            "FIREFOX_CUSTOM_PLATFORM": "linux",
        })
        env.start()
        self.addCleanup(env.stop)

    def firefox(self, path=None):
        return system.detect_install(path or self.install_dir, "linux")

    def plan(self, **features):
        plan = record.Plan()
        for fid, options in features.items():
            plan.features[fid] = options
            plan.pref_lines += [f"// feature: {fid}", PREF]
        return plan

    def apply(self, plan, **kw):
        kw.setdefault("firefox", self.firefox())
        return record.apply(self.profile, plan, **kw)

    def read(self, name):
        path = self.profile / name
        return path.read_text(encoding="utf-8") if path.exists() else None


class InspectTests(RecordCase):
    def test_a_profile_never_installed_has_no_record(self):
        self.assertIsNone(record.inspect(self.profile))

    def test_apply_records_features_options_and_firefox(self):
        self.apply(self.plan(**{"alt-no-menu": {}, "pinned-tab-width": {"width": "large"}}))
        found = record.inspect(self.profile)
        self.assertEqual({"alt-no-menu": {}, "pinned-tab-width": {"width": "large"}}, found.features)
        self.assertEqual(self.install_dir, found.firefox.path)
        self.assertTrue(found.scripts_in_cfg)
        data = json.loads(self.read("firefox-custom.json"))
        self.assertEqual(1, data["format"])
        self.assertIn("version", data)


class ApplyTests(RecordCase):
    def snapshot(self):
        return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(self.root.rglob("*")) if p.is_file()}

    def test_reapplying_the_same_plan_changes_nothing(self):
        plan = self.plan(**{"alt-no-menu": {}})
        plan.css = ["#a {}"]
        plan.keys = {"key_a": {"modifiers": "accel"}}
        self.apply(plan)
        before = self.snapshot()
        self.apply(plan)
        self.assertEqual(before, self.snapshot())

    def test_a_step_that_crashes_still_leaves_a_record_so_a_rerun_finishes(self):
        plan = self.plan(**{"alt-no-menu": {}})
        with mock.patch("firefox_custom.assets.apply", side_effect=OSError("disk full")), \
                self.assertRaises(OSError):
            self.apply(plan)
        self.assertEqual([], record.old_installs([self.profile], []))
        self.assertFalse(record.inspect(self.profile).scripts_in_cfg)
        self.assertTrue(self.apply(plan).scripts_in_cfg)

    def test_no_temporary_file_is_left_behind(self):
        self.apply(self.plan(**{"alt-no-menu": {}}))
        self.assertEqual([], [p.name for p in self.profile.rglob("*tmp*")])


class RemoveTests(RecordCase):
    USER = 'user_pref("my.own", 1);\n'

    def test_remove_restores_replaced_files_exactly_and_forgets_the_profile(self):
        (self.profile / "user.js").write_text(self.USER, encoding="utf-8")
        (self.profile / "chrome").mkdir()
        (self.profile / "chrome" / "userChrome.css").write_text("#mine {}", encoding="utf-8")
        plan = self.plan(**{"alt-no-menu": {}})
        plan.css = ["#a {}"]
        self.apply(plan)
        record.remove(self.profile, self.firefox())
        self.assertEqual(self.USER, self.read("user.js"))
        self.assertEqual("#mine {}", self.read("chrome/userChrome.css"))
        self.assertIsNone(record.inspect(self.profile))

    def test_remove_takes_our_pref_names_out_of_prefs_js(self):
        prefs = ('user_pref("my.own", 1);\n'
                 'user_pref("ui.key.menuAccessKeyFocuses", true);\n')
        (self.profile / "prefs.js").write_text(prefs, encoding="utf-8")
        plan = self.plan(**{"alt-no-menu": {}})
        plan.pref_lines.append('user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);')
        self.apply(plan)
        # Firefox copies user.js values into prefs.js at its next start.
        (self.profile / "prefs.js").write_text(
            'user_pref("my.own", 1);\n'
            'user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);\n'
            'user_pref("ui.key.menuAccessKeyFocuses", false);\n', encoding="utf-8")
        record.remove(self.profile, self.firefox())
        text = self.read("prefs.js")
        self.assertNotIn("toolkit.legacyUserProfileCustomizations", text)
        self.assertIn('user_pref("my.own", 1);', text)
        self.assertIn('user_pref("ui.key.menuAccessKeyFocuses", true);', text)
        self.assertNotIn('user_pref("ui.key.menuAccessKeyFocuses", false);', text)

    def test_prefs_js_is_left_alone_while_firefox_runs(self):
        self.apply(self.plan(**{"alt-no-menu": {}}))
        copied = 'user_pref("ui.key.menuAccessKeyFocuses", false);\n'
        (self.profile / "prefs.js").write_text(copied, encoding="utf-8")
        with mock.patch("sys.stderr"):
            record.remove(self.profile, self.firefox(), clean_prefs=False)
        self.assertEqual(copied, self.read("prefs.js"))
        self.assertFalse(record.is_customized(self.profile))
        self.assertIsNone(self.read("user.js"))
        record.remove(self.profile, self.firefox())
        self.assertEqual("", self.read("prefs.js").strip())
        self.assertIsNone(record.inspect(self.profile))


class SharedFilesTests(RecordCase):
    def scripted(self, **scripts):
        plan = self.plan(**{fid: {} for fid in scripts})
        plan.scripts = list(scripts.items())
        return plan

    def cfg(self):
        return self.firefox().cfg.read_text(encoding="utf-8")

    def test_a_script_of_a_feature_this_install_does_not_have_is_left_unchanged(self):
        other = self.root / "other"
        other.mkdir()
        record.apply(other, self.scripted(mine="// from my own feature_dirs\n"), self.firefox())
        self.apply(self.scripted(a="// a\n"))
        self.assertIn("// ===== feature: mine =====\n" + behind_switch("mine", "// from my own feature_dirs"), self.cfg())
        self.assertIn("// ===== feature: a =====\n" + behind_switch("a", "// a"), self.cfg())

    def test_a_script_of_a_feature_this_install_has_is_replaced_with_this_version(self):
        self.apply(self.scripted(a="// old a\n", b="// b\n"))
        self.apply(self.scripted(a="// new a\n"))
        self.assertEqual(system.CFG_MARK + "\n" + system.CFG_FORMAT_LINE + "\n"
                         "// ===== feature: a =====\n" + behind_switch("a", "// new a") +
                         "// ===== feature: b =====\n" + behind_switch("b", "// b"), self.cfg())

    def test_each_script_runs_only_where_its_feature_switch_is_true(self):
        plan = self.scripted(a="// a\n")
        plan.features["a"] = {"size": 2.5, "word": "hi"}
        self.apply(plan)
        self.assertIn(behind_switch("a", "// a"), self.cfg())
        self.assertIn('// feature switches and option values\n'
                      'user_pref("firefox-custom.a.enabled", true);\n'
                      'user_pref("firefox-custom.a.size", "2.5");\n'
                      'user_pref("firefox-custom.a.word", "hi");\n', self.read("user.js"))

    def test_a_switch_turned_on_before_is_false_once_its_feature_is_gone(self):
        self.apply(self.scripted(a="// a\n", b="// b\n"))
        self.apply(self.scripted(a="// a\n"))
        self.assertIn('user_pref("firefox-custom.a.enabled", true);\n'
                      'user_pref("firefox-custom.b.enabled", false);\n', self.read("user.js"))

    def test_a_switch_turned_on_before_is_still_turned_off_after_a_failed_write(self):
        self.apply(self.scripted(a="// a\n", b="// b\n"))
        user_js = self.profile / "user.js"
        text = user_js.read_text(encoding="utf-8")
        user_js.unlink()
        user_js.mkdir()  # user.js cannot be read or written; the record still can
        with self.assertRaises(OSError):
            self.apply(self.scripted(a="// a\n"))
        user_js.rmdir()
        user_js.write_text(text, encoding="utf-8")
        self.apply(self.scripted(a="// a\n"))
        self.assertIn('user_pref("firefox-custom.b.enabled", false);\n', self.read("user.js"))

    def test_without_autoconfig_every_switch_is_false(self):
        self.apply(self.scripted(a="// a\n"))
        self.apply(self.scripted(a="// a\n"), autoconfig=False)
        self.assertIn('user_pref("firefox-custom.a.enabled", false);\n', self.read("user.js"))
        self.assertNotIn("firefox-custom.a.enabled\", true", self.read("user.js"))

    def test_uninstall_takes_the_switches_out_of_prefs_js(self):
        self.apply(self.scripted(a="// a\n"))
        (self.profile / "prefs.js").write_text('user_pref("firefox-custom.a.enabled", true);\n'
                                               'user_pref("other", 1);\n', encoding="utf-8")
        record.remove(self.profile, self.firefox())
        self.assertEqual('user_pref("other", 1);\n', self.read("prefs.js"))

    def test_shared_files_stay_while_another_profile_is_customized(self):
        other = self.root / "other"
        other.mkdir()
        plan = self.scripted(a="// a\n")
        plan.assets = ["srgb-gamma22-firefox.icc"]
        record.apply(other, plan, self.firefox())
        self.apply(plan, others=[other])
        record.remove(self.profile, self.firefox(), others=[other])
        self.assertTrue(self.firefox().cfg.exists())
        self.assertTrue((self.root / "data" / "icc" / "srgb-gamma22-firefox.icc").exists())
        record.remove(other, self.firefox(), others=[self.profile])
        self.assertFalse(self.firefox().cfg.exists())
        self.assertFalse(self.firefox().loader.exists())
        self.assertFalse((self.root / "data" / "icc" / "srgb-gamma22-firefox.icc").exists())


    def test_the_color_profile_stays_while_another_profile_s_record_cannot_be_read(self):
        other = self.root / "other"
        other.mkdir()
        plan = self.plan(**{"gamma22-colors": {}})
        plan.assets = ["srgb-gamma22-firefox.icc"]
        record.apply(other, plan, self.firefox())
        (other / "firefox-custom.json").write_text('{"format": 99}', encoding="utf-8")
        self.apply(self.plan(**{"alt-no-menu": {}}), others=[other])
        self.assertTrue((self.root / "data" / "icc" / "srgb-gamma22-firefox.icc").exists())

class FirefoxInstallTests(RecordCase):
    def compatibility(self, platform_dir):
        (self.profile / "compatibility.ini").write_text(
            f"[Compatibility]\nLastVersion=162.0_20261201000000/20261201000000\n"
            f"LastOSABI=Linux_x86_64-gcc3\nLastPlatformDir={platform_dir}\n"
            f"LastAppDir={platform_dir}/browser\n", encoding="utf-8")

    def test_comes_from_the_profiles_compatibility_ini(self):
        elsewhere = self.root / "opt" / "firefox"
        elsewhere.mkdir(parents=True)
        self.compatibility(elsewhere)
        self.assertEqual(elsewhere, record.firefox_install(self.profile).path)

    def test_install_dir_overrides_it(self):
        self.compatibility(self.root)
        self.assertEqual(self.install_dir, record.firefox_install(self.profile, self.install_dir).path)

    def test_a_profile_never_started_falls_back_to_the_usual_places(self):
        os.environ["FIREFOX_CUSTOM_INSTALL_DIRS"] = str(self.install_dir)
        self.assertEqual(self.install_dir, record.firefox_install(self.profile).path)

    def test_a_snap_path_is_snap(self):
        self.compatibility("/snap/firefox/7000/usr/lib/firefox")
        self.assertEqual("snap", record.firefox_install(self.profile).kind)

    def test_a_usr_lib64_path_is_rpm_and_runs_scripts(self):
        rpm = self.root / "usr" / "lib64" / "firefox"
        rpm.mkdir(parents=True)
        self.compatibility(rpm)
        found = record.firefox_install(self.profile)
        self.assertEqual("rpm", found.kind)
        self.assertTrue(found.supports_autoconfig)

    def test_the_flatpak_s_app_path_is_flatpak_and_runs_no_scripts(self):
        self.compatibility("/app/lib/firefox")
        found = record.firefox_install(self.profile)
        self.assertEqual("flatpak", found.kind)
        self.assertFalse(found.supports_autoconfig)


class RefusalTests(RecordCase):
    def test_a_record_with_a_newer_format_is_refused(self):
        (self.profile / "firefox-custom.json").write_text('{"format": 2}', encoding="utf-8")
        with self.assertRaisesRegex(record.RecordError, "upgrade firefox-custom"):
            record.inspect(self.profile)
        with self.assertRaises(record.RecordError):
            self.apply(self.plan(**{"alt-no-menu": {}}))
        self.assertIsNone(self.read("user.js"))

    def test_a_managed_block_without_a_record_is_a_v030_install(self):
        (self.profile / "user.js").write_text(
            "// BEGIN firefox-custom (managed block, do not edit)\n// END firefox-custom\n",
            encoding="utf-8")
        found = record.old_installs([self.profile], [])
        self.assertEqual(1, len(found))
        self.assertIn(str(self.profile), found[0])

    def test_a_mozilla_cfg_without_the_format_line_is_a_v030_install(self):
        self.firefox().cfg.write_text(system.CFG_MARK + "\n// ===== feature: a =====\n", encoding="utf-8")
        found = record.old_installs([], [self.firefox()])
        self.assertEqual([f"{self.firefox().cfg}: no format line"], found)

    def test_our_own_installs_are_not_v030(self):
        plan = self.plan(**{"a": {}})
        plan.scripts = [("a", "// a\n")]
        self.apply(plan)
        self.assertEqual([], record.old_installs([self.profile], [self.firefox()]))


class FailedSudoTests(RecordCase):
    def setUp(self):
        super().setUp()
        if os.geteuid() == 0:
            self.skipTest("running as root")
        self.install_dir.chmod(0o555)
        self.addCleanup(self.install_dir.chmod, 0o755)
        self.scripted = self.plan(**{"a": {}})
        self.scripted.scripts = [("a", "// a\n")]

    def test_the_profile_part_stays_and_the_record_says_the_scripts_are_missing(self):
        with mock.patch("sys.stdout"), self.assertRaises(system.PrivilegedCommandError):
            self.apply(self.scripted)
        self.assertIn("menuAccessKeyFocuses", self.read("user.js"))
        self.assertFalse(record.inspect(self.profile).scripts_in_cfg)
        self.install_dir.chmod(0o755)
        self.assertTrue(self.apply(self.scripted).scripts_in_cfg)
        self.assertTrue(self.firefox().cfg.exists())

    def test_without_sudo_it_says_to_use_an_administrator_terminal(self):
        os.environ["FIREFOX_CUSTOM_SUDO"] = str(self.root / "no-sudo-here")
        with mock.patch("sys.stdout"), \
                self.assertRaisesRegex(system.PrivilegedCommandError, "administrator terminal"):
            self.apply(self.scripted)


class CheckTests(RecordCase):
    """check: the record compared with the files on disk."""
    SCRIPTS = {"a": "// a\n"}

    def install(self, **kw):
        plan = self.plan(a={}, p={})
        plan.scripts = list(self.SCRIPTS.items())
        plan.css = ["#p {}"]
        return self.apply(plan, **kw)

    def check(self, firefox="default", scripts=None):
        firefox = self.firefox() if firefox == "default" else firefox
        return record.check(self.profile, firefox, self.SCRIPTS if scripts is None else scripts)

    def test_a_healthy_install_has_no_problem_and_its_root_features_run(self):
        self.install()
        found = self.check()
        self.assertEqual([], found.problems)
        self.assertEqual(["a"], found.running)

    def assert_one_problem(self, found, *words):
        self.assertEqual(1, len(found.problems), found.problems)
        for word in words:
            self.assertIn(word, found.problems[0].what)
        self.assertIn("firefox-custom install", found.problems[0].fix)

    def test_a_missing_mozilla_cfg_stops_the_root_features(self):
        self.install()
        self.firefox().cfg.unlink()   # a Firefox update removes it
        found = self.check()
        self.assert_one_problem(found, "mozilla.cfg", "missing")
        self.assertEqual([], found.running)

    def test_a_missing_loader_stops_the_root_features(self):
        self.install()
        self.firefox().loader.unlink()
        found = self.check()
        self.assert_one_problem(found, "autoconfig.js", "missing")
        self.assertEqual([], found.running)

    def test_scripts_that_did_not_reach_mozilla_cfg_are_reported(self):
        if os.geteuid() == 0:
            self.skipTest("running as root")
        self.install_dir.chmod(0o555)   # the sudo step fails
        self.addCleanup(self.install_dir.chmod, 0o755)
        with mock.patch("sys.stdout"), self.assertRaises(system.PrivilegedCommandError):
            self.install()
        found = self.check()
        self.assert_one_problem(found, "did not reach", "mozilla.cfg")
        self.assertEqual([], found.running)

    def test_without_autoconfig_root_features_do_not_run_and_that_is_no_problem(self):
        self.install(autoconfig=False)
        found = self.check()
        self.assertEqual([], found.problems)
        self.assertEqual([], found.running)
        self.assertEqual(["a"], found.switched_off)

    def test_on_snap_firefox_root_features_do_not_run(self):
        snap = self.firefox(Path("/snap/firefox/1234/usr/lib/firefox"))
        self.install(firefox=snap)
        found = record.check(self.profile, snap, self.SCRIPTS)
        self.assertEqual([], found.running)
        self.assertEqual(1, len(found.problems))
        self.assertIn("snap", found.problems[0].what)

    def test_a_mozilla_cfg_that_is_not_ours_is_reported(self):
        self.install()
        self.firefox().cfg.write_text("// someone else's\n", encoding="utf-8")
        found = self.check()
        self.assertEqual([], found.running)
        self.assertEqual(1, len(found.problems))
        self.assertIn("not written by firefox-custom", found.problems[0].what)

    def test_a_script_from_another_version_is_reported_and_still_runs(self):
        self.install()
        found = self.check(scripts={"a": "// a, as this version has it\n"})
        self.assert_one_problem(found, "a", "differs from this version")
        self.assertEqual(["a"], found.running)

    def test_a_script_missing_from_mozilla_cfg_is_reported(self):
        self.install()
        self.firefox().cfg.write_text(system.render_cfg([]), encoding="utf-8")
        found = self.check()
        self.assert_one_problem(found, "a", "not in")
        self.assertEqual([], found.running)

    def edit(self, name, old, new):
        path = self.profile / name
        path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")

    def test_a_managed_block_removed_by_hand_is_reported(self):
        self.install()
        (self.profile / "user.js").write_text('user_pref("mine", 1);\n', encoding="utf-8")
        found = self.check()
        self.assert_one_problem(found, "user.js", "removed")
        self.assertEqual([], found.running)   # its feature switches went with it

    def test_a_managed_block_edited_by_hand_is_reported(self):
        self.install()
        self.edit("chrome/userChrome.css", "#p {}", "#p { color: red; }")
        self.assert_one_problem(self.check(), "userChrome.css", "edited")

    def test_lines_added_outside_the_managed_block_are_no_problem(self):
        self.install()
        with (self.profile / "user.js").open("a", encoding="utf-8") as f:
            f.write('user_pref("mine", 1);\n')
        self.assertEqual([], self.check().problems)

    def test_a_missing_mozilla_cfg_is_reported_even_with_the_switches_removed_by_hand(self):
        self.install()
        (self.profile / "user.js").unlink()
        self.firefox().cfg.unlink()
        whats = " ".join(p.what for p in self.check().problems)
        self.assertIn("user.js was removed", whats)
        self.assertIn("mozilla.cfg is missing", whats)

    def test_a_block_a_failed_install_could_not_write_is_not_reported_as_edited(self):
        self.install()
        css = self.profile / "chrome" / "userChrome.css"
        css.unlink()
        css.mkdir()   # userChrome.css cannot be written
        plan = self.plan(a={}, p={})
        plan.pref_lines.append('user_pref("new", 1);')
        plan.css = ["#p {}"]
        with self.assertRaises(OSError):
            self.apply(plan)
        css.rmdir()
        self.assertEqual([], [p for p in self.check().problems if "edited" in p.what])


if __name__ == "__main__":
    unittest.main()
