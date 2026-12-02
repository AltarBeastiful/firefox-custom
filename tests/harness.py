"""Test harness: runs the installer CLI against a sandbox (temp profile + fake Firefox dir)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = Path(__file__).resolve().parent / "golden"

PROFILES_INI = """[Install4F96D1932A9F858E]
Default=Profiles/abc.default-release
Locked=1

[Profile1]
Name=work
IsRelative=1
Path=Profiles/work.profile

[Profile0]
Name=default-release
IsRelative=1
Path=Profiles/abc.default-release
Default=1

[General]
StartWithLastProfile=1
Version=2
"""


class Sandbox:
    def __init__(self, tmp: Path):
        self.root = tmp
        self.profile = tmp / "profile"
        self.install_dir = tmp / "firefox"
        self.profile.mkdir()
        self.install_dir.mkdir()
        self.data_dir = tmp / "data"  # user data directory (generated assets)
        self.home = tmp / "home"  # keeps the real ~/.mozilla out of every test
        self.home.mkdir()
        self.sudo_log = tmp / "forbidden-sudo.log"
        forbidden_sudo = self.write("forbidden-sudo.sh", f'#!/bin/sh\necho "$@" >> "{self.sudo_log}"\nexit 1\n')
        forbidden_sudo.chmod(0o755)
        # Everything that could reach the real system is redirected into the sandbox:
        # default install detection (never /usr/lib/firefox, /opt, flatpak...), sudo (fails
        # loudly and leaves a marker), HOME, config/data dirs, process list.
        self.env: dict[str, str] = {
            "FIREFOX_CUSTOM_DATA_DIR": str(self.data_dir),
            "FIREFOX_CUSTOM_CONFIG_DIR": str(tmp / "config"),
            "FIREFOX_CUSTOM_INSTALL_DIRS": str(tmp / "no-default-firefox"),
            "FIREFOX_CUSTOM_APPLICATIONS": str(tmp / "Applications"),
            "FIREFOX_CUSTOM_SUDO": str(forbidden_sudo),
            "HOME": str(self.home),
            "XDG_DATA_HOME": str(self.home / ".local" / "share"),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "APPDATA": str(self.home / "AppData" / "Roaming"),
            "LOCALAPPDATA": str(self.home / "AppData" / "Local"),
            "ProgramFiles": str(tmp / "ProgramFiles"),
            "ProgramFiles(x86)": str(tmp / "ProgramFilesX86"),
        }
        self.processes = self.write("processes.txt", "")  # fake running-process list

    def set_running(self, *names: str) -> None:
        self.processes.write_text("\n".join(names) + "\n", encoding="utf-8")

    def write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def run(self, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
        env = dict(os.environ, FIREFOX_CUSTOM_PROCESS_LIST=str(self.processes),
                   FIREFOX_CUSTOM_PLATFORM="linux")
        env.update(self.env)
        return subprocess.run(
            [sys.executable, "-m", "firefox_custom", *args],
            cwd=ROOT, env=env, capture_output=True, text=True,
            input=stdin if stdin is not None else "",
        )


class CliTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.sandbox = Sandbox(Path(self._tmp.name))

    def tearDown(self):
        log = self.sandbox.sudo_log
        if log.exists():
            self.fail(f"test invoked sudo (forbidden): {log.read_text(encoding='utf-8')}")

    def assert_golden(self, actual_path: Path, golden_name: str):
        expected = (GOLDEN / golden_name).read_text(encoding="utf-8")
        expected = expected.replace("{DATA_DIR}", json.dumps(str(self.sandbox.data_dir))[1:-1])
        self.assertEqual(expected, actual_path.read_text(encoding="utf-8"))
