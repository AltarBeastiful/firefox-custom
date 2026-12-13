"""The record module: apply, remove and inspect one profile."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from firefox_custom import record, system

PREF = 'user_pref("ui.key.menuAccessKeyFocuses", false);'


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
        record.remove(self.profile, self.firefox(), shared=True)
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
        record.remove(self.profile, self.firefox(), shared=True)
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
            record.remove(self.profile, self.firefox(), shared=True, clean_prefs=False)
        self.assertEqual(copied, self.read("prefs.js"))
        self.assertFalse(record.is_customized(self.profile))
        self.assertIsNone(self.read("user.js"))
        record.remove(self.profile, self.firefox(), shared=True)
        self.assertEqual("", self.read("prefs.js").strip())
        self.assertIsNone(record.inspect(self.profile))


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


if __name__ == "__main__":
    unittest.main()
