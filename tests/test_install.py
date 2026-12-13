import os

from tests.harness import CliTestCase


class InstallCase(CliTestCase):
    def install(self, config_text, *extra):
        cfg = self.sandbox.write("config.toml", config_text)
        return self.sandbox.run(
            "install", "--config", str(cfg),
            "--profile", str(self.sandbox.profile),
            "--install-dir", str(self.sandbox.install_dir), *extra,
        )


class InstallTests(InstallCase):
    def test_enabled_pref_feature_lands_in_profile_user_js(self):
        result = self.install('[features]\nalt-no-menu = true\n')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assert_golden(self.sandbox.profile / "user.js", "alt-no-menu.user.js")

    def test_disabled_feature_writes_no_prefs(self):
        result = self.install('[features]\nalt-no-menu = false\n')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse((self.sandbox.profile / "user.js").exists())

    def test_invalid_manifest_fails_with_clear_message(self):
        self.sandbox.write("feats/broken/manifest.toml", 'id = "broken"\ntitle = "Broken"\n')
        result = self.install('[features]\nbroken = true\n',
                              "--features-dir", str(self.sandbox.root / "feats"))
        self.assertNotEqual(0, result.returncode)
        self.assertIn("broken", result.stderr)
        self.assertIn("description", result.stderr)
        self.assertFalse((self.sandbox.profile / "user.js").exists())

    def test_unknown_feature_fails(self):
        result = self.install('[features]\nnope = true\n')
        self.assertNotEqual(0, result.returncode)
        self.assertIn("nope", result.stderr)


class LifecycleTests(InstallCase):
    USER = 'user_pref("my.own", 1);\n'
    ON = '[features]\nalt-no-menu = true\n'

    def cmd(self, name, *extra):
        return self.sandbox.run(name, "--profile", str(self.sandbox.profile), *extra)

    def user_js(self):
        return self.sandbox.profile / "user.js"

    def backups(self):
        root = self.sandbox.profile / "firefox-custom-backups"
        return sorted(root.glob("*/user.js")) if root.exists() else []

    def test_user_prefs_survive_install_and_sit_outside_block(self):
        self.user_js().write_text(self.USER, encoding="utf-8")
        self.assertEqual(0, self.install(self.ON).returncode)
        text = self.user_js().read_text(encoding="utf-8")
        self.assertTrue(text.startswith(self.USER))
        self.assertIn("ui.key.menuAccessKeyFocuses", text)

    def test_backup_in_timestamped_folder(self):
        self.user_js().write_text(self.USER, encoding="utf-8")
        self.install(self.ON)
        backups = self.backups()
        self.assertEqual(1, len(backups))
        self.assertEqual(self.USER, backups[0].read_text(encoding="utf-8"))
        self.assertRegex(backups[0].parent.name, r"^\d{8}-\d{6}")

    def test_rerun_same_config_is_idempotent(self):
        self.user_js().write_text(self.USER, encoding="utf-8")
        self.install(self.ON)
        first = self.user_js().read_text(encoding="utf-8")
        result = self.install(self.ON)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(first, self.user_js().read_text(encoding="utf-8"))
        self.assertEqual(1, len(self.backups()))

    def test_user_edits_outside_block_survive_reinstall(self):
        self.install(self.ON)
        with self.user_js().open("a", encoding="utf-8") as f:
            f.write(self.USER)
        self.install(self.ON)
        self.assertEqual(1, self.user_js().read_text(encoding="utf-8").count("my.own"))

    def test_uninstall_round_trip_restores_original(self):
        self.user_js().write_text(self.USER, encoding="utf-8")
        self.install(self.ON)
        result = self.cmd("uninstall")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(self.USER, self.user_js().read_text(encoding="utf-8"))

    def test_uninstall_removes_file_we_created(self):
        self.install(self.ON)
        self.cmd("uninstall")
        self.assertFalse(self.user_js().exists())

    def test_uninstall_keeps_user_prefs_added_after_install(self):
        self.install(self.ON)
        with self.user_js().open("a", encoding="utf-8") as f:
            f.write(self.USER)
        self.cmd("uninstall")
        self.assertEqual(self.USER, self.user_js().read_text(encoding="utf-8"))

    def test_status_lists_installed_features(self):
        self.install(self.ON)
        result = self.cmd("status")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("alt-no-menu", result.stdout)

    def test_status_after_uninstall_reports_nothing_installed(self):
        self.install(self.ON)
        self.cmd("uninstall")
        result = self.cmd("status")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertNotIn("alt-no-menu", result.stdout)
        self.assertIn("no features", result.stdout.lower())


class RecordCliTests(InstallCase):
    ON = '[features]\nalt-no-menu = true\n'
    BLOCK = "// BEGIN firefox-custom (managed block, do not edit)\n// END firefox-custom\n"

    def cmd(self, name, *extra):
        return self.sandbox.run(name, "--profile", str(self.sandbox.profile),
                                "--install-dir", str(self.sandbox.install_dir), *extra)

    def files(self):
        self.sandbox.write("config.toml", self.ON)
        return sorted(p.relative_to(self.sandbox.root) for p in self.sandbox.root.rglob("*") if p.is_file())

    def test_install_writes_the_record(self):
        self.assertEqual(0, self.install(self.ON).returncode)
        self.assertTrue((self.sandbox.profile / "firefox-custom.json").exists())

    def test_running_as_root_is_refused_before_anything_is_written(self):
        self.sandbox.env["FIREFOX_CUSTOM_EUID"] = "0"
        before = self.files()
        for result in (self.install(self.ON), self.cmd("uninstall")):
            self.assertNotEqual(0, result.returncode)
            self.assertIn("root", result.stderr)
        self.assertEqual(before, self.files())

    def test_a_v030_profile_is_refused_with_the_command_to_remove_it(self):
        (self.sandbox.profile / "user.js").write_text(self.BLOCK, encoding="utf-8")
        before = self.files()
        for result in (self.install(self.ON), self.cmd("uninstall")):
            self.assertNotEqual(0, result.returncode)
            self.assertIn(str(self.sandbox.profile), result.stderr)
            self.assertIn("uvx firefox-custom@0.3.0 uninstall --all-profiles", result.stderr)
        self.assertEqual(before, self.files())

    def test_a_v030_mozilla_cfg_is_refused(self):
        cfg = self.sandbox.install_dir / "mozilla.cfg"
        cfg.write_text("// firefox-custom autoconfig (generated, do not edit)\n", encoding="utf-8")
        result = self.install(self.ON)
        self.assertNotEqual(0, result.returncode)
        self.assertIn(f"{cfg}: no format line", result.stderr)
        self.assertFalse((self.sandbox.profile / "user.js").exists())

    def test_a_newer_record_is_refused(self):
        (self.sandbox.profile / "firefox-custom.json").write_text('{"format": 99}', encoding="utf-8")
        result = self.install(self.ON)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("upgrade firefox-custom", result.stderr)
        self.assertFalse((self.sandbox.profile / "user.js").exists())

    def test_uninstall_under_allow_running_warns_that_prefs_js_keeps_our_prefs(self):
        self.install(self.ON)
        prefs = 'user_pref("ui.key.menuAccessKeyFocuses", false);\n'
        (self.sandbox.profile / "prefs.js").write_text(prefs, encoding="utf-8")
        self.sandbox.set_running("firefox")
        result = self.cmd("uninstall", "--allow-running")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("prefs.js", result.stderr)
        self.assertEqual(prefs, (self.sandbox.profile / "prefs.js").read_text(encoding="utf-8"))

    def test_uninstall_leaves_no_pref_of_ours_in_prefs_js(self):
        self.install(self.ON)
        (self.sandbox.profile / "prefs.js").write_text(
            'user_pref("my.own", 1);\nuser_pref("ui.key.menuAccessKeyFocuses", false);\n', encoding="utf-8")
        self.assertEqual(0, self.cmd("uninstall").returncode)
        self.assertEqual('user_pref("my.own", 1);\n',
                         (self.sandbox.profile / "prefs.js").read_text(encoding="utf-8"))


class FailedSudoCliTests(InstallCase):
    def setUp(self):
        super().setUp()
        if os.geteuid() == 0:
            self.skipTest("running as root")
        self.sandbox.write("feats/a/manifest.toml", 'id = "a"\ntitle = "T"\ndescription = "D"\n'
                           'category = "tabs"\nplatforms = ["linux"]\nroot = true\ntested_versions = []\n'
                           'requires = []\nconflicts = []\n')
        self.sandbox.write("feats/a/autoconfig.js", "// a\n")
        self.sandbox.install_dir.chmod(0o555)
        self.addCleanup(self.sandbox.install_dir.chmod, 0o755)
        failing = self.sandbox.write("failing-sudo.sh", "#!/bin/sh\nexit 1\n")
        failing.chmod(0o755)
        self.sandbox.env["FIREFOX_CUSTOM_SUDO"] = str(failing)

    def run_install(self):
        return self.install('[features]\na = true\n', "--features-dir", str(self.sandbox.root / "feats"))

    def test_a_failed_sudo_step_exits_non_zero_and_a_rerun_finishes(self):
        result = self.run_install()
        self.assertNotEqual(0, result.returncode)
        self.assertIn("install again", result.stderr)
        self.assertTrue((self.sandbox.profile / "firefox-custom.json").exists())
        self.sandbox.install_dir.chmod(0o755)
        self.assertEqual(0, self.run_install().returncode)
        self.assertTrue((self.sandbox.install_dir / "mozilla.cfg").exists())

    def test_without_sudo_it_says_to_use_an_administrator_terminal(self):
        self.sandbox.env["FIREFOX_CUSTOM_SUDO"] = str(self.sandbox.root / "no-sudo-here")
        result = self.run_install()
        self.assertNotEqual(0, result.returncode)
        self.assertIn("administrator terminal", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
