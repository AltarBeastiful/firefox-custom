"""Guard: the CLI under test never reaches real system paths or real sudo."""
import os
from pathlib import Path

from tests.harness import CliTestCase

REAL_DIRS = [Path("/usr/lib/firefox"), Path("/usr/lib/firefox/defaults/pref"),
             Path("/usr/lib/firefox-esr"), Path("/opt/firefox")]


def snapshot():
    snap = {}
    for d in REAL_DIRS:
        if d.is_dir():
            snap[str(d)] = (d.stat().st_mtime_ns, sorted(os.listdir(d)))
    return snap


class IsolationTests(CliTestCase):
    def run_all(self):
        before = snapshot()
        profile = ("--profile", str(self.sandbox.profile))
        results = [self.sandbox.run(cmd, *profile) for cmd in ("install", "status", "uninstall")]
        results.append(self.sandbox.run("install", "--profile", str(self.sandbox.profile), "--all"))
        self.assertEqual(before, snapshot())
        self.assertFalse(self.sandbox.sudo_log.exists(), "sudo was invoked")
        return results

    def test_no_install_dir_never_touches_real_system(self):
        self.run_all()

    def test_default_detection_is_confined_to_sandbox(self):
        result = self.sandbox.run("status", "--profile", str(self.sandbox.profile))
        self.assertNotIn("/usr/lib/firefox", result.stdout + result.stderr)

    def test_default_detection_without_override_still_uses_system_candidates(self):
        from firefox_custom import system
        saved = os.environ.pop("FIREFOX_CUSTOM_INSTALL_DIRS", None)
        try:
            self.assertIn(Path("/usr/lib/firefox"), system.default_install_candidates("linux"))
        finally:
            if saved is not None:
                os.environ["FIREFOX_CUSTOM_INSTALL_DIRS"] = saved

    def test_override_replaces_candidates(self):
        from firefox_custom import system
        os.environ["FIREFOX_CUSTOM_INSTALL_DIRS"] = f"/a{os.pathsep}/b"
        try:
            self.assertEqual([Path("/a"), Path("/b")], system.default_install_candidates("linux"))
        finally:
            del os.environ["FIREFOX_CUSTOM_INSTALL_DIRS"]
