from tests.harness import CliTestCase

PIP_PREF = "media.videocontrols.picture-in-picture.enable-when-switching-tabs.enabled"


class AutoPipTests(CliTestCase):
    def install(self, body, *extra):
        cfg = self.sandbox.write("config.toml", body)
        return self.sandbox.run(
            "install", "--config", str(cfg), "--profile", str(self.sandbox.profile),
            "--install-dir", str(self.sandbox.install_dir), *extra)

    def enable(self, shortcut=None, on=True):
        body = f"[features]\nauto-pip = {str(on).lower()}\n"
        if shortcut is not None:
            body += f'[options.auto-pip]\nshortcut = "{shortcut}"\n'
        return self.install(body)

    @property
    def user_js(self):
        p = self.sandbox.profile / "user.js"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    @property
    def cfg(self):
        p = self.sandbox.install_dir / "mozilla.cfg"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def test_enabling_writes_switch_pref_and_script(self):
        r = self.enable("Alt+Shift+P")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn(f'user_pref("{PIP_PREF}", true);', self.user_js)
        self.assertIn('user_pref("firefox-custom.auto-pip.enabled", true);', self.user_js)
        self.assertIn('user_pref("firefox-custom.auto-pip.shortcut", "Alt+Shift+P");', self.user_js)
        self.assertIn("firefox-custom-auto-pip", self.cfg)

    def test_disabling_removes_script_and_pref(self):
        self.enable("Alt+Shift+P")
        self.assertEqual(0, self.enable(on=False).returncode)
        self.assertNotIn(PIP_PREF, self.user_js)
        self.assertIn('user_pref("firefox-custom.auto-pip.enabled", false);', self.user_js)

    def test_disabling_puts_back_the_previous_setting(self):
        prefs = self.sandbox.profile / "prefs.js"
        prefs.write_text(f'user_pref("{PIP_PREF}", false);\n', encoding="utf-8")
        self.enable("Alt+Shift+P")
        self.assertEqual(0, self.sandbox.run(
            "uninstall", "--profile", str(self.sandbox.profile),
            "--install-dir", str(self.sandbox.install_dir)).returncode)
        self.assertIn(f'user_pref("{PIP_PREF}", false);', prefs.read_text(encoding="utf-8"))
        self.assertNotIn(f'"{PIP_PREF}", true', prefs.read_text(encoding="utf-8"))

    def test_preset_includes_it_with_the_default_shortcut(self):
        r = self.install('extends = "chrome-parity"\n')
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn('user_pref("firefox-custom.auto-pip.shortcut", "Alt+Shift+P");', self.user_js)

    def test_shortcut_accepts_combinations_and_empty(self):
        for good in ("Ctrl+Shift+Y", "Cmd+Option+Shift+P", "Alt+1", ""):
            r = self.enable(good)
            self.assertEqual(0, r.returncode, f"{good!r}: {r.stderr}")
            self.assertIn(f'"firefox-custom.auto-pip.shortcut", "{good}"', self.user_js)

    def test_shortcut_rejects_junk(self):
        for bad in ("P", "Alt+", "Alt+Shift+PP", "Hyper+P", "Alt Shift P"):
            r = self.enable(bad)
            self.assertNotEqual(0, r.returncode, bad)
            self.assertIn("shortcut", r.stderr)

    def test_a_missing_shortcut_is_reported(self):
        r = self.enable()
        self.assertNotEqual(0, r.returncode)
        self.assertIn("shortcut", r.stderr)
