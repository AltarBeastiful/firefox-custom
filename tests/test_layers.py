import json

from tests.harness import CliTestCase

MANIFEST = """id = "{id}"
title = "T"
description = "D"
category = "tabs"
platforms = {platforms}
root = {root}
default = true
tested_versions = ["161.0"]
requires = []
conflicts = []
"""


class LayerCase(CliTestCase):
    def feature(self, fid, files=None, platforms='["linux", "windows", "macos"]', root="false"):
        self.sandbox.write(f"feats/{fid}/manifest.toml",
                           MANIFEST.format(id=fid, platforms=platforms, root=root))
        for name, text in (files or {}).items():
            self.sandbox.write(f"feats/{fid}/{name}", text)

    def install(self, features, *extra, config_extra=""):
        body = "".join(f"{f} = true\n" for f in features)
        cfg = self.sandbox.write("config.toml", f"{config_extra}[features]\n{body}")
        return self.sandbox.run(
            "install", "--config", str(cfg), "--profile", str(self.sandbox.profile),
            "--install-dir", str(self.sandbox.install_dir),
            "--features-dir", str(self.sandbox.root / "feats"), *extra)

    def cmd(self, name, *extra):
        return self.sandbox.run(name, "--profile", str(self.sandbox.profile),
                                "--install-dir", str(self.sandbox.install_dir), *extra)

    @property
    def css(self):
        return self.sandbox.profile / "chrome" / "userChrome.css"

    @property
    def keys(self):
        return self.sandbox.profile / "customKeys.json"

    @property
    def cfg(self):
        return self.sandbox.install_dir / "mozilla.cfg"

    @property
    def loader(self):
        return self.sandbox.install_dir / "defaults" / "pref" / "autoconfig.js"

    def backups(self, name):
        root = self.sandbox.profile / "firefox-custom-backups"
        return sorted(root.glob(f"*/{name}")) if root.exists() else []


class InterfaceCssTests(LayerCase):
    def test_css_fragment_goes_into_managed_block_and_enables_stylesheets_pref(self):
        self.feature("a", {"chrome.css": "#a { color: red; }\n"})
        result = self.install(["a"])
        self.assertEqual(0, result.returncode, result.stderr)
        text = self.css.read_text(encoding="utf-8")
        self.assertIn("#a { color: red; }", text)
        self.assertIn("/* BEGIN firefox-custom", text)
        user_js = (self.sandbox.profile / "user.js").read_text(encoding="utf-8")
        self.assertIn('user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);', user_js)

    def test_css_only_feature_is_recorded_in_status(self):
        self.feature("a", {"chrome.css": "#a {}\n"})
        self.install(["a"])
        self.assertIn("a", self.cmd("status").stdout.split())

    def test_user_css_survives_and_uninstall_restores_it(self):
        self.feature("a", {"chrome.css": "#a {}\n"})
        self.css.parent.mkdir()
        self.css.write_text("#mine {}\n", encoding="utf-8")
        self.install(["a"])
        self.assertTrue(self.css.read_text(encoding="utf-8").startswith("#mine {}\n"))
        self.assertEqual(1, len(self.backups("userChrome.css")))
        self.cmd("uninstall")
        self.assertEqual("#mine {}\n", self.css.read_text(encoding="utf-8"))

    def test_uninstall_removes_css_file_we_created(self):
        self.feature("a", {"chrome.css": "#a {}\n"})
        self.install(["a"])
        self.cmd("uninstall")
        self.assertFalse(self.css.exists())

    def test_rerun_is_idempotent_and_dropping_feature_removes_its_css(self):
        self.feature("a", {"chrome.css": "#a {}\n"})
        self.feature("b", {"chrome.css": "#b {}\n"})
        self.install(["a", "b"])
        first = self.css.read_text(encoding="utf-8")
        self.install(["a", "b"])
        self.assertEqual(first, self.css.read_text(encoding="utf-8"))
        self.install(["a"])
        self.assertNotIn("#b {}", self.css.read_text(encoding="utf-8"))


class CustomKeysTests(LayerCase):
    def test_keys_merged_and_uninstall_restores_user_keys(self):
        self.feature("a", {"keys.json": '{"key_a": {"key": "1"}}'})
        self.feature("b", {"keys.json": '{"key_b": {"key": "2"}}'})
        self.keys.write_text('{"key_mine": {"key": "9"}, "key_a": {"key": "0"}}', encoding="utf-8")
        self.assertEqual(0, self.install(["a", "b"]).returncode)
        data = json.loads(self.keys.read_text(encoding="utf-8"))
        self.assertEqual({"key_mine": {"key": "9"}, "key_a": {"key": "1"}, "key_b": {"key": "2"}}, data)
        self.assertEqual(1, len(self.backups("customKeys.json")))
        self.assertIn("a", self.cmd("status").stdout.split())
        self.cmd("uninstall")
        self.assertEqual({"key_mine": {"key": "9"}, "key_a": {"key": "0"}},
                         json.loads(self.keys.read_text(encoding="utf-8")))

    def test_uninstall_removes_keys_file_we_created(self):
        self.feature("a", {"keys.json": '{"key_a": {"key": "1"}}'})
        self.install(["a"])
        self.assertTrue(self.keys.exists())
        self.cmd("uninstall")
        self.assertFalse(self.keys.exists())

    def test_rerun_is_idempotent(self):
        self.feature("a", {"keys.json": '{"key_a": {"key": "1"}}'})
        self.install(["a"])
        first = self.keys.read_text(encoding="utf-8")
        self.install(["a"])
        self.assertEqual(first, self.keys.read_text(encoding="utf-8"))


JS = "try { Services.console.logStringMessage('hi'); } catch (e) {}\n"


class AutoconfigTests(LayerCase):
    def use_dir(self, *parts):
        d = self.sandbox.root.joinpath(*parts)
        d.mkdir(parents=True, exist_ok=True)
        self.sandbox.install_dir = d
        return d

    def setUp(self):
        super().setUp()
        self.feature("a", {"autoconfig.js": JS}, root="true")

    def test_generated_cfg_starts_with_comment_and_loader_points_to_it(self):
        result = self.install(["a"])
        self.assertEqual(0, result.returncode, result.stderr)
        text = self.cfg.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("//"))
        self.assertIn(JS, text)
        loader = self.loader.read_text(encoding="utf-8")
        self.assertIn('pref("general.config.filename", "mozilla.cfg");', loader)
        self.assertIn('pref("general.config.sandbox_enabled", false);', loader)

    def test_deb_tarball_flatpak_and_windows_use_install_dir_root(self):
        for parts, platform in ((("usr", "lib", "firefox"), "linux"),
                                (("opt", "firefox"), "linux"),
                                (("var", "lib", "flatpak", "app", "org.mozilla.firefox", "current",
                                  "active", "files", "lib", "firefox"), "linux"),
                                (("Program Files", "Mozilla Firefox"), "windows")):
            with self.subTest(parts=parts):
                d = self.use_dir(*parts)
                self.sandbox.env["FIREFOX_CUSTOM_PLATFORM"] = platform
                result = self.install(["a"])
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertTrue((d / "mozilla.cfg").exists())
                self.assertTrue((d / "defaults" / "pref" / "autoconfig.js").exists())

    def test_macos_bundle_uses_contents_resources(self):
        d = self.use_dir("Applications", "Firefox.app")
        self.sandbox.env["FIREFOX_CUSTOM_PLATFORM"] = "macos"
        result = self.install(["a"])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue((d / "Contents" / "Resources" / "mozilla.cfg").exists())
        self.assertTrue((d / "Contents" / "Resources" / "defaults" / "pref" / "autoconfig.js").exists())

    def test_snap_warns_skips_autoconfig_but_applies_profile_layer(self):
        d = self.use_dir("snap", "firefox", "current", "usr", "lib", "firefox")
        self.feature("p", {"chrome.css": "#p {}\n"})
        result = self.install(["a", "p"])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("snap", result.stderr.lower())
        self.assertFalse((d / "mozilla.cfg").exists())
        self.assertIn("#p {}", self.css.read_text(encoding="utf-8"))

    def test_opt_out_flag_skips_autoconfig(self):
        self.assertEqual(0, self.install(["a"], "--no-autoconfig").returncode)
        self.assertFalse(self.cfg.exists())

    def test_opt_out_config_key_skips_autoconfig(self):
        self.assertEqual(0, self.install(["a"], config_extra="autoconfig = false\n").returncode)
        self.assertFalse(self.cfg.exists())

    def test_uninstall_removes_our_files_and_status_reports_them(self):
        self.install(["a"])
        status = self.cmd("status").stdout
        self.assertIn("autoconfig", status)
        self.assertEqual(0, self.cmd("uninstall").returncode)
        self.assertFalse(self.cfg.exists())
        self.assertFalse(self.loader.exists())
        self.assertEqual(1, len(self.backups("mozilla.cfg")))

    def test_foreign_autoconfig_is_never_touched(self):
        self.cfg.write_text("// someone else's\n", encoding="utf-8")
        result = self.install(["a"])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("mozilla.cfg", result.stderr)
        self.assertEqual("// someone else's\n", self.cfg.read_text(encoding="utf-8"))
        self.cmd("uninstall")
        self.assertEqual("// someone else's\n", self.cfg.read_text(encoding="utf-8"))

    def test_rerun_is_idempotent_and_dropping_feature_removes_cfg(self):
        self.install(["a"])
        first = self.cfg.read_text(encoding="utf-8")
        self.install(["a"])
        self.assertEqual(first, self.cfg.read_text(encoding="utf-8"))
        self.assertEqual([], self.backups("mozilla.cfg"))
        self.feature("p", {"chrome.css": "#p {}\n"})
        self.install(["p"])
        self.assertFalse(self.cfg.exists())
        self.assertEqual(1, len(self.backups("mozilla.cfg")))

    def test_generated_js_passes_node_syntax_check(self):
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        self.install(["a"])
        js = self.sandbox.write("check/mozilla.js", self.cfg.read_text(encoding="utf-8"))
        check = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
        self.assertEqual(0, check.returncode, check.stderr)

    def test_root_only_for_unwritable_install_dir(self):
        import os
        import stat
        if os.geteuid() == 0:
            self.skipTest("running as root")
        log = self.sandbox.root / "sudo.log"
        fake = self.sandbox.write(
            "fake-sudo.sh",
            f'#!/bin/sh\necho "$@" >> {log}\nchmod -R u+w {self.sandbox.install_dir}\nexec "$@"\n')
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        self.sandbox.env["FIREFOX_CUSTOM_SUDO"] = str(fake)
        self.sandbox.install_dir.chmod(0o555)
        self.addCleanup(self.sandbox.install_dir.chmod, 0o755)
        result = self.install(["a"])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(self.cfg.exists())
        self.assertIn("mozilla.cfg", log.read_text(encoding="utf-8"))
        self.assertIn("sudo", result.stdout + result.stderr)

    def test_profile_only_install_never_calls_sudo(self):
        log = self.sandbox.root / "sudo.log"
        self.sandbox.env["FIREFOX_CUSTOM_SUDO"] = str(self.sandbox.write("s.sh", f"#!/bin/sh\necho x >> {log}\n"))
        self.feature("p", {"chrome.css": "#p {}\n"})
        self.assertEqual(0, self.install(["p"]).returncode)
        self.assertFalse(log.exists())


class PlatformTests(LayerCase):
    def test_unsupported_platform_feature_is_skipped_with_note(self):
        self.feature("w", {"chrome.css": "#w {}\n"}, platforms='["windows"]')
        self.feature("p", {"chrome.css": "#p {}\n"})
        result = self.install(["w", "p"])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("w", result.stdout.split())
        self.assertIn("skipped", result.stdout.lower())
        text = self.css.read_text(encoding="utf-8")
        self.assertIn("#p {}", text)
        self.assertNotIn("#w {}", text)
        self.assertNotIn("w", self.cmd("status").stdout.split())


class RunningFirefoxTests(LayerCase):
    def setUp(self):
        super().setUp()
        self.feature("p", {"chrome.css": "#p {}\n"})

    def test_install_refuses_while_firefox_runs(self):
        self.sandbox.set_running("bash", "firefox")
        result = self.install(["p"])
        self.assertNotEqual(0, result.returncode)
        self.assertIn("running", result.stderr.lower())
        self.assertFalse(self.css.exists())

    def test_uninstall_refuses_while_firefox_runs(self):
        self.install(["p"])
        self.sandbox.set_running("firefox-bin")
        self.assertNotEqual(0, self.cmd("uninstall").returncode)
        self.assertTrue(self.css.exists())

    def test_allow_running_downgrades_to_warning(self):
        self.sandbox.set_running("firefox")
        result = self.install(["p"], "--allow-running")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("running", result.stderr.lower())
        self.assertTrue(self.css.exists())

    def test_unrelated_processes_do_not_block(self):
        self.sandbox.set_running("bash", "firefox-custom-editor")
        self.assertEqual(0, self.install(["p"]).returncode)


class VersionTests(LayerCase):
    def setUp(self):
        super().setUp()
        self.feature("p", {"chrome.css": "#p {}\n"})

    def ini(self, version):
        self.sandbox.write("firefox/application.ini", f"[App]\nVendor=Mozilla\nVersion={version}\n")

    def test_out_of_range_version_warns_but_installs(self):
        self.ini("170.0.1")
        result = self.install(["p"])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("warning", result.stderr.lower())
        self.assertIn("170.0.1", result.stderr)
        self.assertIn("p", result.stderr)
        self.assertTrue(self.css.exists())

    def test_tested_version_is_silent(self):
        self.ini("161.0.2")
        result = self.install(["p"])
        self.assertEqual("", result.stderr)

    def test_version_option_overrides_detection(self):
        result = self.install(["p"], "--firefox-version", "99.0")
        self.assertIn("99.0", result.stderr)
