import json
import stat

from tests.harness import CliTestCase

MANIFEST = """id = "{id}"
title = "T"
description = "D"
category = "tabs"
platforms = {platforms}
root = {root}
tested_versions = {tested}
requires = []
conflicts = []
"""


class LayerCase(CliTestCase):
    def feature(self, fid, files=None, platforms='["linux", "windows", "macos"]', root="false",
                tested='["161.0"]', manifest_extra=""):
        self.sandbox.write(f"feats/{fid}/manifest.toml",
                           MANIFEST.format(id=fid, platforms=platforms, root=root, tested=tested) + manifest_extra)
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

    def test_deb_tarball_and_windows_use_install_dir_root(self):
        for parts, platform in ((("usr", "lib", "firefox"), "linux"),
                                (("opt", "firefox"), "linux"),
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

    def test_snap_and_flatpak_warn_skip_autoconfig_but_apply_profile_layer(self):
        self.feature("p", {"chrome.css": "#p {}\n"})
        for kind, parts in (("snap", ("snap", "firefox", "current", "usr", "lib", "firefox")),
                            ("flatpak", ("var", "lib", "flatpak", "app", "org.mozilla.firefox", "current",
                                         "active", "files", "lib", "firefox"))):
            with self.subTest(kind=kind):
                d = self.use_dir(*parts)
                result = self.install(["a", "p"])
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertIn(f"{kind} Firefox gets the profile features only", result.stderr)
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

    def test_rerun_is_idempotent_and_dropping_feature_keeps_its_script(self):
        self.install(["a"])
        first = self.cfg.read_text(encoding="utf-8")
        self.install(["a"])
        self.assertEqual(first, self.cfg.read_text(encoding="utf-8"))
        self.assertEqual([], self.backups("mozilla.cfg"))
        self.feature("p", {"chrome.css": "#p {}\n"})
        self.install(["p"])
        # mozilla.cfg is shared with other profiles; it goes with the last uninstall.
        self.assertEqual(first, self.cfg.read_text(encoding="utf-8"))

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


class FeatureSwitchTests(LayerCase):
    """Each root feature's script runs only in the profiles whose switch is true."""

    def setUp(self):
        super().setUp()
        self.feature("a", {"autoconfig.js": JS}, root="true")
        self.feature("b", {"autoconfig.js": "b();\n"}, root="true")
        self.feature("p", {"chrome.css": "#p {}\n"})

    @property
    def user_js(self):
        return (self.sandbox.profile / "user.js").read_text(encoding="utf-8")

    def test_an_enabled_root_feature_is_switched_on_and_its_script_runs_behind_it(self):
        result = self.install(["a", "p"])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('user_pref("firefox-custom.a.enabled", true);', self.user_js)
        self.assertIn('if (Services.prefs.getBoolPref("firefox-custom.a.enabled", false)) {\n' + JS + "}\n",
                      self.cfg.read_text(encoding="utf-8"))

    def test_a_root_feature_turned_off_is_switched_off_explicitly(self):
        self.install(["a", "b"])
        result = self.install(["a", "p"])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('user_pref("firefox-custom.a.enabled", true);', self.user_js)
        self.assertIn('user_pref("firefox-custom.b.enabled", false);', self.user_js)
        self.assertNotIn("firefox-custom.p.enabled", self.user_js)
        self.assertIn("b();", self.cfg.read_text(encoding="utf-8"))  # other profiles may use it

    def test_option_values_of_a_switched_on_feature_are_prefs(self):
        self.feature("o", {"autoconfig.js": "o();\n"}, root="true", manifest_extra=OPTIONS)
        result = self.install(["o"], config_extra="[options.o]\nsize = 2.5\nword = \"hi\"\n")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('user_pref("firefox-custom.o.size", "2.5");', self.user_js)
        self.assertIn('user_pref("firefox-custom.o.word", "hi");', self.user_js)

    def test_autoconfig_false_switches_every_root_feature_off(self):
        self.install(["a"])
        result = self.install(["a"], config_extra="autoconfig = false\n")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('user_pref("firefox-custom.a.enabled", false);', self.user_js)
        self.assertNotIn('user_pref("firefox-custom.a.enabled", true);', self.user_js)

    def test_a_script_using_option_substitution_is_refused(self):
        self.feature("o", {"autoconfig.js": "o({{size}});\n"}, root="true", manifest_extra=OPTIONS)
        result = self.install(["o"], config_extra="[options.o]\nsize = 2\nword = \"hi\"\n")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("firefox-custom.o.size", result.stderr)


OPTIONS = """
[options.size]
type = "number"
description = "Size."
min = 1
max = 10

[options.word]
type = "string"
description = "Word."
"""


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

    def test_install_goes_ahead_while_firefox_runs_and_asks_for_a_restart(self):
        self.sandbox.set_running("bash", "firefox")
        result = self.install(["p"])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(self.css.exists())
        self.assertIn("restart it to apply", result.stdout)
        self.assertNotIn("Keyboard shortcuts", result.stdout)

    def test_shortcuts_installed_under_a_running_firefox_are_flagged(self):
        self.feature("k", {"keys.json": '{"key_netmonitor": {"modifiers": "accel,shift", "key": "N"}}'})
        self.sandbox.set_running("firefox")
        result = self.install(["k"])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("do not change shortcuts", result.stdout)

    def test_no_restart_is_asked_for_when_firefox_is_closed(self):
        self.assertNotIn("restart", self.install(["p"]).stdout)

    def test_uninstall_refuses_while_firefox_runs(self):
        self.install(["p"])
        self.sandbox.set_running("firefox-bin")
        self.assertNotEqual(0, self.cmd("uninstall").returncode)
        self.assertTrue(self.css.exists())

    def test_allow_running_is_still_accepted_by_install(self):
        self.sandbox.set_running("firefox")
        self.assertEqual(0, self.install(["p"], "--allow-running").returncode)

    def test_allow_running_downgrades_uninstall_to_a_warning(self):
        self.install(["p"])
        self.sandbox.set_running("firefox")
        result = self.cmd("uninstall", "--allow-running")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("running", result.stderr.lower())
        self.assertFalse(self.css.exists())

    def test_unrelated_processes_do_not_block(self):
        self.install(["p"])
        self.sandbox.set_running("bash", "firefox-custom-editor")
        self.assertEqual(0, self.cmd("uninstall").returncode)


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


class VersionRangeTests(LayerCase):
    def run_with(self, tested, version):
        self.feature("p", {"chrome.css": "#p {}\n"}, tested=tested)
        return self.install(["p"], "--firefox-version", version)

    def test_plain_major_matches_any_minor(self):
        self.assertEqual("", self.run_with('["161"]', "161.3.1").stderr)
        self.assertIn("warning", self.run_with('["161"]', "162.0").stderr)

    def test_range_is_inclusive_on_major_versions(self):
        for version in ("160.0", "163.2", "165.0.1"):
            self.assertEqual("", self.run_with('["160-165"]', version).stderr, version)
        for version in ("159.9", "166.0"):
            self.assertIn("warning", self.run_with('["160-165"]', version).stderr, version)

    def test_range_mixed_with_plain_entries(self):
        self.assertEqual("", self.run_with('["150.0", "160-165"]', "150.4").stderr)
        self.assertEqual("", self.run_with('["150.0", "160-165"]', "163.0").stderr)
        self.assertIn("warning", self.run_with('["150.0", "160-165"]', "155.0").stderr)

    def test_malformed_entry_is_rejected(self):
        result = self.run_with('["latest"]', "161.0")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("tested_versions", result.stderr)

    def test_unknown_version_prints_a_note(self):
        self.feature("p", {"chrome.css": "#p {}\n"})
        result = self.install(["p"])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("could not determine", (result.stdout + result.stderr).lower())

    def test_known_version_prints_no_note(self):
        result = self.run_with('["161"]', "161.0")
        self.assertNotIn("could not determine", (result.stdout + result.stderr).lower())


class DefaultInstallLocationTests(LayerCase):
    def status(self, platform, **env):
        self.sandbox.env.update(FIREFOX_CUSTOM_PLATFORM=platform, **env)
        return self.sandbox.run("status", "--profile", str(self.sandbox.profile))

    def test_windows_program_files_is_detected(self):
        (self.sandbox.root / "pf" / "Mozilla Firefox").mkdir(parents=True)
        out = self.status("windows", ProgramFiles=str(self.sandbox.root / "pf")).stdout
        self.assertIn("(windows)", out)

    def test_windows_x86_program_files_is_detected(self):
        (self.sandbox.root / "pf86" / "Mozilla Firefox").mkdir(parents=True)
        out = self.status("windows", ProgramFiles=str(self.sandbox.root / "none"),
                          **{"ProgramFiles(x86)": str(self.sandbox.root / "pf86")}).stdout
        self.assertIn("(windows)", out)

    def test_macos_applications_is_detected(self):
        (self.sandbox.root / "apps" / "Firefox.app" / "Contents" / "Resources").mkdir(parents=True)
        out = self.status("macos", FIREFOX_CUSTOM_APPLICATIONS=str(self.sandbox.root / "apps")).stdout
        self.assertIn("(macos)", out)

    def test_nothing_found_prints_no_autoconfig_line(self):
        out = self.status("windows", ProgramFiles=str(self.sandbox.root / "none"),
                          **{"ProgramFiles(x86)": str(self.sandbox.root / "none")}).stdout
        self.assertNotIn("autoconfig", out)


class RestoreTests(LayerCase):
    def round_trip(self, files, feature_files, extra_check=None):
        self.feature("a", feature_files)
        for path, data in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.assertEqual(0, self.install(["a"]).returncode)
        self.assertEqual(0, self.cmd("uninstall").returncode)
        for path, data in files.items():
            self.assertTrue(path.exists(), path)
            self.assertEqual(data, path.read_bytes(), path)

    @property
    def user_js(self):
        return self.sandbox.profile / "user.js"

    def test_empty_user_js_comes_back_empty(self):
        self.round_trip({self.user_js: b""}, {"chrome.css": "#a {}\n"})

    def test_empty_css_comes_back_empty(self):
        self.round_trip({self.css: b""}, {"chrome.css": "#a {}\n"})

    def test_css_without_trailing_newline_comes_back_exact(self):
        self.round_trip({self.css: b"#mine {}"}, {"chrome.css": "#a {}\n"})

    def test_keys_file_comes_back_byte_exact(self):
        self.round_trip({self.keys: b'{"key_mine":{"key":"9"}}'}, {"keys.json": '{"key_a": {"key": "1"}}'})

    def test_empty_keys_object_comes_back(self):
        self.round_trip({self.keys: b"{}"}, {"keys.json": '{"key_a": {"key": "1"}}'})

    def test_absent_files_stay_absent(self):
        self.feature("a", {"chrome.css": "#a {}\n", "keys.json": '{"k": {"key": "1"}}'})
        self.install(["a"])
        self.cmd("uninstall")
        self.assertFalse(self.user_js.exists() or self.css.exists() or self.keys.exists())

    def test_user_edit_after_install_wins_over_backup(self):
        self.feature("a", {"chrome.css": "#a {}\n"})
        self.user_js.write_text("", encoding="utf-8")
        self.install(["a"])
        with self.user_js.open("a", encoding="utf-8") as f:
            f.write('user_pref("later", 1);\n')
        self.cmd("uninstall")
        self.assertEqual('user_pref("later", 1);\n', self.user_js.read_text(encoding="utf-8"))

    def test_reinstall_keeps_the_first_original(self):
        self.feature("a", {"chrome.css": "#a {}\n"})
        self.user_js.write_text("", encoding="utf-8")
        self.install(["a"])
        self.install(["a"])
        self.cmd("uninstall")
        self.assertEqual(b"", self.user_js.read_bytes())

    def test_uninstall_leaves_no_bookkeeping_behind(self):
        self.feature("a", {"chrome.css": "#a {}\n"})
        self.user_js.write_text("", encoding="utf-8")
        self.install(["a"])
        self.cmd("uninstall")
        self.assertEqual(["firefox-custom-backups", "user.js"], sorted(p.name for p in self.sandbox.profile.iterdir()))


MODE_OPTION = '[options.mode]\ntype = "enum"\nchoices = ["x"]\ndescription = "d"\n'


class RootFlagTests(LayerCase):
    def rejected(self, must_be, fid="a"):
        result = self.install([fid])
        self.assertNotEqual(0, result.returncode)
        has = "an" if must_be == "true" else "no"
        self.assertIn(f"{fid}: field 'root' must be {must_be}: the feature has {has} autoconfig.js",
                      result.stderr)
        self.assertFalse(self.css.exists())

    def test_root_without_a_script_is_rejected(self):
        self.feature("a", {"chrome.css": "#a {}\n"}, root="true")
        self.rejected("false")

    def test_a_script_without_root_is_rejected(self):
        self.feature("a", {"chrome.css": "#a {}\n", "autoconfig.js": "// a\n"})
        self.rejected("true")

    def test_a_script_under_options_counts(self):
        self.feature("a", {"options/mode/x/autoconfig.js": "// x\n"}, root="true", manifest_extra=MODE_OPTION)
        result = self.install(["a"], config_extra='[options.a]\nmode = "x"\n')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("// x", self.cfg.read_text(encoding="utf-8"))

    def test_a_script_under_options_without_root_is_rejected(self):
        self.feature("a", {"options/mode/x/autoconfig.js": "// x\n"}, manifest_extra=MODE_OPTION)
        self.rejected("true")

    def test_a_script_under_an_undeclared_choice_does_not_count(self):
        self.feature("a", {"options/mode/y/autoconfig.js": "// y\n"}, root="true", manifest_extra=MODE_OPTION)
        self.rejected("false")
