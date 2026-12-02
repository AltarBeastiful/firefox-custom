"""Firefox install detection, running-process check and the autoconfig layer."""
import configparser
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

CFG_MARK = "// firefox-custom autoconfig (generated, do not edit)"
LOADER = f"""{CFG_MARK}
pref("general.config.filename", "mozilla.cfg");
pref("general.config.obscure_value", 0);
pref("general.config.sandbox_enabled", false);
"""
FIREFOX_NAMES = {"firefox", "firefox-bin", "firefox-esr", "firefox.exe"}
LINUX_CANDIDATES = ["/usr/lib/firefox", "/usr/lib/firefox-esr", "/opt/firefox",
                    "/var/lib/flatpak/app/org.mozilla.firefox/current/active/files/lib/firefox"]


class PrivilegedCommandError(Exception):
    pass


def current_platform() -> str:
    forced = os.environ.get("FIREFOX_CUSTOM_PLATFORM")
    if forced:
        return forced
    return {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")


def running_firefox() -> bool:
    """True when a Firefox process exists (process list overridable for tests)."""
    override = os.environ.get("FIREFOX_CUSTOM_PROCESS_LIST")
    if override is not None:
        names = Path(override).read_text(encoding="utf-8").split()
    elif Path("/proc").is_dir():
        names = []
        for comm in Path("/proc").glob("[0-9]*/comm"):
            try:
                names.append(comm.read_text(encoding="utf-8").strip())
            except OSError:
                pass
    else:
        cmd = ["tasklist", "/fo", "csv", "/nh"] if sys.platform == "win32" else ["ps", "-A", "-o", "comm="]
        try:
            out = subprocess.run(cmd, capture_output=True, text=True).stdout
        except OSError:
            return False
        names = [Path(line.split(",")[0].strip('"')).name for line in out.splitlines() if line.strip()]
    return any(n.lower() in FIREFOX_NAMES for n in names)


@dataclass
class Install:
    path: Path
    kind: str            # deb, tarball, flatpak, snap, macos, windows
    config_dir: Path     # where mozilla.cfg lives

    @property
    def cfg(self) -> Path:
        return self.config_dir / "mozilla.cfg"

    @property
    def loader(self) -> Path:
        return self.config_dir / "defaults" / "pref" / "autoconfig.js"

    @property
    def supports_autoconfig(self) -> bool:
        return self.kind != "snap"

    def version(self):
        for ini in (self.path / "application.ini", self.config_dir / "application.ini"):
            if ini.exists():
                parser = configparser.ConfigParser(interpolation=None)
                parser.read(ini, encoding="utf-8")
                return parser.get("App", "Version", fallback=None)
        return None


def default_install_candidates(platform: str) -> list:
    """Where Firefox is normally installed on `platform`.

    On Linux, FIREFOX_CUSTOM_INSTALL_DIRS (os.pathsep-separated, may be empty) replaces
    the list; the test harness uses it so detection never reaches the real system.
    Windows and macOS already have ProgramFiles / FIREFOX_CUSTOM_APPLICATIONS overrides.
    """
    if platform == "windows":
        roots = (os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        return [Path(root) / "Mozilla Firefox" for root in roots]
    if platform == "macos":
        return [Path(os.environ.get("FIREFOX_CUSTOM_APPLICATIONS", "/Applications")) / "Firefox.app"]
    override = os.environ.get("FIREFOX_CUSTOM_INSTALL_DIRS")
    if override is not None:
        return [Path(c) for c in override.split(os.pathsep) if c]
    return [Path(c) for c in LINUX_CANDIDATES]


def detect_install(path: Path | None, platform: str) -> Install | None:
    if path is None:
        found = [c for c in default_install_candidates(platform) if c.is_dir()]
        if not found:
            return None
        path = found[0]
    posix = path.as_posix().lower()
    if "/snap/" in posix + "/" or posix.startswith("snap/"):
        kind = "snap"
    elif "flatpak" in posix or "org.mozilla.firefox" in posix:
        kind = "flatpak"
    elif platform == "macos" or posix.endswith(".app"):
        kind = "macos"
    elif platform == "windows":
        kind = "windows"
    elif "/usr/lib/" in posix + "/":
        kind = "deb"
    else:
        kind = "tarball"
    config_dir = path / "Contents" / "Resources" if kind == "macos" and path.suffix == ".app" else path
    return Install(path, kind, config_dir)


def _sudo():
    return [os.environ.get("FIREFOX_CUSTOM_SUDO", "sudo")]


def _run_root(cmd) -> None:
    print(f"using sudo: {' '.join(cmd)}")
    if subprocess.run(_sudo() + cmd).returncode != 0:
        raise PrivilegedCommandError(f"command failed: {' '.join(cmd)}")


def write_file(dest: Path, text: str) -> None:
    """Write a file in the install directory, using sudo only if it is not writable."""
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
        dest.chmod(0o644)
    except PermissionError:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / dest.name
            src.write_text(text, encoding="utf-8")
            _run_root(["mkdir", "-p", str(dest.parent)])
            _run_root(["install", "-m", "644", str(src), str(dest)])


def remove_file(dest: Path) -> None:
    try:
        dest.unlink()
    except PermissionError:
        _run_root(["rm", "-f", str(dest)])


def is_ours(path: Path) -> bool:
    try:
        return path.read_text(encoding="utf-8").startswith(CFG_MARK)
    except OSError:
        return False


def render_cfg(scripts: list) -> str:
    parts = [CFG_MARK]
    for fid, js in scripts:
        parts += [f"// ===== feature: {fid} =====", js.rstrip("\n")]
    return "\n".join(parts) + "\n"
