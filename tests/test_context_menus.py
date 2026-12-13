import shutil
import subprocess

from tests.harness import CliTestCase


class ContextMenuTests(CliTestCase):
    def install(self, enabled=True):
        cfg = self.sandbox.write(
            "config.toml", f"[features]\ncontext-menus = {str(enabled).lower()}\n")
        return self.sandbox.run(
            "install", "--config", str(cfg), "--profile", str(self.sandbox.profile),
            "--install-dir", str(self.sandbox.install_dir))

    @property
    def css(self):
        return self.sandbox.profile / "chrome" / "userChrome.css"

    @property
    def cfg(self):
        return self.sandbox.install_dir / "mozilla.cfg"

    def test_enabling_installs_menu_css_and_translate_script_together(self):
        result = self.install()
        self.assertEqual(0, result.returncode, result.stderr)
        css = self.css.read_text(encoding="utf-8")
        self.assertIn("#contentAreaContextMenu", css)
        self.assertIn('content: "Ctrl+C"', css)
        cfg = self.cfg.read_text(encoding="utf-8")
        self.assertIn("context-translate-page", cfg)
        self.assertIn("feature: context-menus", cfg)
        self.assertIn('toolkit.legacyUserProfileCustomizations.stylesheets',
                      (self.sandbox.profile / "user.js").read_text(encoding="utf-8"))

    def test_disabling_removes_the_menu_css_and_uninstall_removes_the_script(self):
        self.install()
        result = self.install(enabled=False)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("context-translate-page", self.cfg.read_text(encoding="utf-8"))
        self.assertFalse(self.css.exists() and "#contentAreaContextMenu" in self.css.read_text(encoding="utf-8"))
        self.sandbox.run("uninstall", "--profile", str(self.sandbox.profile),
                         "--install-dir", str(self.sandbox.install_dir))
        self.assertFalse(self.cfg.exists())

    def test_feature_is_in_chrome_parity_preset(self):
        cfg = self.sandbox.write("config.toml", 'extends = "chrome-parity"\n')
        result = self.sandbox.run(
            "install", "--config", str(cfg), "--profile", str(self.sandbox.profile),
            "--install-dir", str(self.sandbox.install_dir))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("context-translate-page", self.cfg.read_text(encoding="utf-8"))

    def test_tested_version_mismatch_warns_for_the_feature(self):
        cfg = self.sandbox.write("config.toml", "[features]\ncontext-menus = true\n")
        result = self.sandbox.run(
            "install", "--config", str(cfg), "--profile", str(self.sandbox.profile),
            "--install-dir", str(self.sandbox.install_dir), "--firefox-version", "99.0")
        self.assertIn("feature context-menus was tested on Firefox 161-162", result.stderr)

    def test_generated_autoconfig_passes_node_syntax_check(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        self.install()
        js = self.sandbox.write("check/mozilla.js", self.cfg.read_text(encoding="utf-8"))
        check = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
        self.assertEqual(0, check.returncode, check.stderr)
