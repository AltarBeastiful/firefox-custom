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
