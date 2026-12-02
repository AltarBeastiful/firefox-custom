from tests.harness import CliTestCase


class InstallTests(CliTestCase):
    def install(self, config_text, *extra):
        cfg = self.sandbox.write("config.toml", config_text)
        return self.sandbox.run(
            "install", "--config", str(cfg),
            "--profile", str(self.sandbox.profile),
            "--install-dir", str(self.sandbox.install_dir), *extra,
        )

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
