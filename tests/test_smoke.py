"""Smoke test: the shipped scripts run in a headless copy of the local Firefox.

Skipped without a local Firefox (FIREFOX_INSTALL_DIR overrides where it is looked for).
The copy, its profile and everything Firefox writes live in a temporary folder.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path

from firefox_custom import system
from tests.harness import ROOT, CliTestCase

FEATURES = ROOT / "firefox_custom" / "features"
# The line system.render_cfg puts before each feature's script in mozilla.cfg.
FEATURE_MARK = re.compile(r"^// ===== feature: (\S+) =====$", re.M)

# Keeps the run quiet and off the network (also stops the copy from updating itself).
TEST_PREFS = """user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.aboutwelcome.enabled", false);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("network.proxy.type", 1);
user_pref("network.proxy.http", "127.0.0.1");
user_pref("network.proxy.http_port", 9);
user_pref("network.proxy.ssl", "127.0.0.1");
user_pref("network.proxy.ssl_port", 9);
"""

# Put around the installed scripts in mozilla.cfg. Most scripts act when the first
# window has started, so Firefox quits a little after that, not before.
SMOKE_HARNESS = """const smoke = { errors: [], complete: false, ran: [], pending: [] };
Services.console.registerListener(message => {
  if (!(message instanceof Ci.nsIScriptError) || message.flags & Ci.nsIScriptError.warningFlag) {
    return;
  }
  const stack = String(message.stack);
  if (message.sourceName == "mozilla.cfg" || stack.includes("@mozilla.cfg:")) {
    smoke.errors.push({ line: message.lineNumber, text: message.errorMessage });
  }
});
const quitAfterStartup = win => {
  Services.obs.removeObserver(quitAfterStartup, "browser-delayed-startup-finished");
  win.setTimeout(async () => {
    // A test script that is still working holds the quit back.
    await Promise.allSettled(smoke.pending.splice(0));
    await win.IOUtils.writeUTF8(REPORT, JSON.stringify(smoke));
    Services.startup.quit(Ci.nsIAppStartup.eForceQuit);
  }, 2000);
};
Services.obs.addObserver(quitAfterStartup, "browser-delayed-startup-finished");
"""


def local_firefox() -> Path | None:
    """A Firefox install that still runs once copied elsewhere (not snap or flatpak)."""
    if not sys.platform.startswith("linux"):
        return None
    override = os.environ.get("FIREFOX_INSTALL_DIR")
    candidates = [Path(override)] if override else system.default_install_candidates("linux")
    for path in candidates:
        if (path / "firefox").is_file() and system.detect_install(path, "linux").kind in ("deb", "tarball"):
            return path
    return None


FIREFOX = local_firefox()


def feature_at(cfg_lines: list, line: int) -> str:
    """The feature whose script holds line `line` (from 1) of mozilla.cfg."""
    for text in reversed(cfg_lines[:line]):
        found = FEATURE_MARK.match(text)
        if found:
            return found[1]
    return "?"


class FirefoxCopyCase(CliTestCase):
    """A copy of the local Firefox in the sandbox, installed into and started headless."""

    def setUp(self):
        super().setUp()
        box = self.sandbox
        shutil.copytree(FIREFOX, box.install_dir, dirs_exist_ok=True)
        for name in ("mozilla.cfg", "defaults/pref/autoconfig.js"):
            (box.install_dir / name).unlink(missing_ok=True)

    def install_into_copy(self, config: str, profile: Path | None = None) -> list:
        """Install `config` into a profile of the Firefox copy; the features whose scripts mozilla.cfg holds."""
        box = self.sandbox
        profile = profile or box.profile
        if not (profile / "user.js").exists():
            box.write(f"{profile.name}/user.js", TEST_PREFS)
        result = box.run("install", "--config", str(box.write("config.toml", config)),
                         "--profile", str(profile), "--install-dir", str(box.install_dir))
        self.assertEqual(0, result.returncode, result.stderr)
        cfg = (box.install_dir / "mozilla.cfg").read_text(encoding="utf-8")
        return FEATURE_MARK.findall(cfg)

    def run_firefox(self, profile: Path | None = None) -> list:
        """Start the copy headless; the errors its scripts raised, as "feature: message"."""
        return self.run_firefox_report(profile)[0]

    def run_firefox_report(self, profile: Path | None = None) -> tuple:
        """Start the copy headless with `profile`: the errors its scripts raised, and the probe's report."""
        box = self.sandbox
        profile = profile or box.profile
        cfg = box.install_dir / "mozilla.cfg"
        report = box.root / "smoke-report.json"
        report.unlink(missing_ok=True)
        installed = cfg.read_text(encoding="utf-8")
        # The first line of an autoconfig file is skipped by Firefox: keep ours there.
        mark, scripts = installed.split("\n", 1)
        text = "\n".join([mark, f"const REPORT = {json.dumps(str(report))};",
                          SMOKE_HARNESS + scripts + "smoke.complete = true;\n"])
        cfg.write_text(text, encoding="utf-8")

        tmp = box.root / "tmp"
        tmp.mkdir(exist_ok=True)
        env = dict(os.environ, **box.env, TMPDIR=str(tmp), XDG_CACHE_HOME=str(box.home / ".cache"),
                   XDG_RUNTIME_DIR=str(tmp), DBUS_SESSION_BUS_ADDRESS="disabled:",
                   MOZ_CRASHREPORTER_DISABLE="1")
        for name in ("DISPLAY", "WAYLAND_DISPLAY"):
            env.pop(name, None)
        log = box.root / "firefox.log"
        with log.open("w") as out:
            try:
                subprocess.run([str(box.install_dir / "firefox"), "-headless", "-no-remote",
                                "-profile", str(profile), "about:blank"],
                               env=env, stdout=out, stderr=out, timeout=30)
            except subprocess.TimeoutExpired:
                # mozilla.cfg did not quit it. A killed Firefox leaves its empty update
                # lock, /tmp/MozillaUpdateLock-<install hash>: /tmp is hard-coded there.
                pass
            finally:
                cfg.write_text(installed, encoding="utf-8")  # as install wrote it, for the next install
        self.assertTrue(report.exists(), "Firefox wrote no report (a syntax error in one script keeps "
                        "all of mozilla.cfg from running, or Firefox hung):\n" + log.read_text(errors="replace"))
        result = json.loads(report.read_text(encoding="utf-8"))
        lines = text.split("\n")
        errors = [f"{feature_at(lines, e['line'])}: {e['text']}" for e in result["errors"]]
        self.assertTrue(result["complete"], f"mozilla.cfg stopped before its end: {errors}")
        return errors, result["ran"]


@unittest.skipUnless(FIREFOX, "no local Firefox install to copy")
class SmokeTests(FirefoxCopyCase):
    def test_shipped_scripts_load_without_console_errors(self):
        manifests = [tomllib.loads(p.read_text(encoding="utf-8")) for p in FEATURES.glob("*/manifest.toml")]
        root_features = sorted(m["id"] for m in manifests if m["root"] and "linux" in m["platforms"])
        config = 'extends = "chrome-parity"\n[features]\n' + "".join(f"{fid} = true\n" for fid in root_features)
        self.assertEqual(root_features, sorted(self.install_into_copy(config)))
        self.assertEqual([], self.run_firefox())

    def test_a_script_error_is_reported_with_its_feature(self):
        box = self.sandbox
        box.write("mine/broken/manifest.toml",
                  'id = "broken"\ntitle = "Broken"\ndescription = "Fails."\ncategory = "tabs"\n'
                  'platforms = ["linux"]\nroot = true\ntested_versions = []\nrequires = []\nconflicts = []\n')
        box.write("mine/broken/autoconfig.js",
                  'try { missingAtLoad(); } catch (ex) { Components.utils.reportError(ex); }\n'
                  'Services.obs.addObserver(() => missingAtWindow(), "browser-delayed-startup-finished");\n')
        self.install_into_copy(f'feature_dirs = ["{box.root / "mine"}"]\n[features]\nbroken = true\n')
        errors = self.run_firefox()
        self.assertEqual(2, len(errors), errors)
        self.assertRegex(errors[0], r"^broken: .*missingAtLoad")
        self.assertRegex(errors[1], r"^broken: .*missingAtWindow")


PROBE_MANIFEST = """id = "probe"
title = "Probe"
description = "Says it ran, with its option value."
category = "tabs"
platforms = ["linux"]
root = true
tested_versions = []
requires = []
conflicts = []

[options.word]
type = "string"
description = "What it says."
"""


@unittest.skipUnless(FIREFOX, "no local Firefox install to copy")
class FeatureSwitchSmokeTests(FirefoxCopyCase):
    """Two profiles share the copy's mozilla.cfg; a script runs only where its switch is on."""

    def setUp(self):
        super().setUp()
        box = self.sandbox
        box.write("mine/probe/manifest.toml", PROBE_MANIFEST)
        box.write("mine/probe/autoconfig.js",
                  'smoke.ran.push(Services.prefs.getStringPref("firefox-custom.probe.word"));\n')
        self.a = box.profile
        self.b = box.root / "profile-b"
        self.b.mkdir()

    def install(self, profile: Path, word: str | None) -> None:
        mine = self.sandbox.root / "mine"
        if word is None:
            config = f'feature_dirs = ["{mine}"]\n[features]\nprobe = false\n'
        else:
            config = f'feature_dirs = ["{mine}"]\n[features]\nprobe = true\n[options.probe]\nword = "{word}"\n'
        self.install_into_copy(config, profile)

    def ran(self, profile: Path) -> list:
        errors, ran = self.run_firefox_report(profile)
        self.assertEqual([], errors)
        return ran

    def test_a_script_acts_only_in_the_profiles_that_switch_it_on(self):
        self.install(self.a, "in a")
        self.install(self.b, None)
        self.assertEqual(["in a"], self.ran(self.a))
        self.assertEqual([], self.ran(self.b))

    def test_turning_a_feature_off_stops_its_script_while_another_profile_keeps_it(self):
        self.install(self.a, "in a")
        self.install(self.b, "in b")
        self.install(self.a, None)
        self.assertIn("probe", FEATURE_MARK.findall((self.sandbox.install_dir / "mozilla.cfg").read_text()))
        self.assertEqual([], self.ran(self.a))
        self.assertEqual(["in b"], self.ran(self.b))

    def test_an_option_changed_in_the_config_takes_effect_after_install_and_a_restart(self):
        self.install(self.a, "one")
        self.assertEqual(["one"], self.ran(self.a))
        self.install(self.a, "two")
        self.assertEqual(["two"], self.ran(self.a))

    def test_autoconfig_false_stops_the_script_in_that_profile(self):
        self.install(self.a, "in a")
        mine = self.sandbox.root / "mine"
        self.install_into_copy(f'autoconfig = false\nfeature_dirs = ["{mine}"]\n[features]\nprobe = true\n'
                               f'[options.probe]\nword = "in a"\n', self.a)
        self.assertEqual([], self.ran(self.a))


if __name__ == "__main__":
    unittest.main()
