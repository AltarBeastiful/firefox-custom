"""Firefox install detection, running-process check and the autoconfig layer."""
import configparser
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

CFG_MARK = "// firefox-custom autoconfig (generated, do not edit)"
CFG_FORMAT = 1
CFG_FORMAT_LINE = f"// firefox-custom format {CFG_FORMAT}"
CFG_FORMAT_RE = re.compile(r"^// firefox-custom format \d+$", re.M)
LOADER = f"""{CFG_MARK}
pref("general.config.filename", "mozilla.cfg");
pref("general.config.obscure_value", 0);
pref("general.config.sandbox_enabled", false);
"""
FIREFOX_NAMES = {"firefox", "firefox-bin", "firefox-esr", "firefox.exe"}
LINUX_CANDIDATES = ["/usr/lib/firefox", "/usr/lib/firefox-esr", "/opt/firefox"]
# Root features run only where autoconfig has been tried; snap and flatpak get profile features.
NO_AUTOCONFIG = ("snap", "flatpak")
# Packaged Firefox: its per-user folder (from HOME), which holds its profiles, and where its
# Firefox runs from as compatibility.ini records it.
# - snap: canonical/firefox-snap snapcraft.yaml sets HOME=$SNAP_USER_COMMON (~/snap/firefox/common)
#   and MOZ_LEGACY_HOME=1, so profiles stay in that HOME's .mozilla/firefox.
# - flatpak: Mozilla's python/mozbuild/mozbuild/repackaging/flatpak.py persists .mozilla and its
#   launcher runs /app/lib/firefox/firefox; flatpak sets XDG_CONFIG_HOME to ~/.var/app/<id>/config,
#   where Firefox 147+ puts new profiles when there is no legacy folder.
PACKAGED = {
    "snap": (Path("snap", "firefox"), Path("/snap/firefox/current/usr/lib/firefox")),
    "flatpak": (Path(".var", "app", "org.mozilla.firefox"), Path("/app/lib/firefox")),
}


def packaged_home(kind: str) -> Path:
    """The snap's or flatpak's per-user folder."""
    return Path.home() / PACKAGED[kind][0]


def packaged_install_dir(profile: Path) -> Path | None:
    """Where the snap or flatpak Firefox runs from, when `profile` is in its per-user folder."""
    for kind, (_, runs_from) in PACKAGED.items():
        if profile.absolute().is_relative_to(packaged_home(kind)):
            return runs_from
    return None


class PrivilegedCommandError(Exception):
    pass


def warn(message: str) -> None:
    print(f"warning: {message}", file=sys.stderr)


def running_as_root() -> bool:
    """True when run by root (FIREFOX_CUSTOM_EUID overrides the user id, for tests)."""
    forced = os.environ.get("FIREFOX_CUSTOM_EUID")
    if forced is not None:
        return forced == "0"
    return hasattr(os, "geteuid") and os.geteuid() == 0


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
    kind: str            # deb, rpm, tarball, flatpak, snap, macos, windows
    config_dir: Path     # where mozilla.cfg lives

    @property
    def cfg(self) -> Path:
        return self.config_dir / "mozilla.cfg"

    @property
    def loader(self) -> Path:
        return self.config_dir / "defaults" / "pref" / "autoconfig.js"

    @property
    def supports_autoconfig(self) -> bool:
        return self.kind not in NO_AUTOCONFIG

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


def install_kind(path: Path, platform: str) -> str:
    """deb, rpm, tarball, snap, flatpak, macos or windows, from where Firefox is installed."""
    posix = path.as_posix().lower()
    if "/snap/" in posix + "/" or posix.startswith("snap/"):
        return "snap"
    flatpak_inside = PACKAGED["flatpak"][1].as_posix()
    if "/flatpak/app/org.mozilla.firefox/" in posix or (posix + "/").startswith(flatpak_inside + "/"):
        return "flatpak"
    if platform == "macos" or posix.endswith(".app"):
        return "macos"
    if platform == "windows":
        return "windows"
    if "/usr/lib/" in posix + "/":
        return "deb"
    if "/usr/lib64/" in posix + "/":
        return "rpm"
    return "tarball"


def detect_install(path: Path | None, platform: str) -> Install | None:
    if path is None:
        found = [c for c in default_install_candidates(platform) if c.is_dir()]
        if not found:
            return None
        path = found[0]
    kind = install_kind(path, platform)
    config_dir = path / "Contents" / "Resources" if kind == "macos" and path.suffix == ".app" else path
    return Install(path, kind, config_dir)


def _sudo():
    return [os.environ.get("FIREFOX_CUSTOM_SUDO", "sudo")]


def _run_root(cmd) -> None:
    print(f"using sudo: {' '.join(cmd)}")
    try:
        code = subprocess.run(_sudo() + cmd).returncode
    except OSError:
        raise PrivilegedCommandError(f"cannot run {' '.join(cmd)}: sudo is not available; "
                                     "run from an administrator terminal")
    if code != 0:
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


def has_format_line(path: Path) -> bool:
    try:
        return CFG_FORMAT_RE.search(path.read_text(encoding="utf-8")) is not None
    except OSError:
        return False


FEATURE_HEADER = "// ===== feature: {} ====="
FEATURE_HEADER_RE = re.compile("^" + re.escape(FEATURE_HEADER).replace(r"\{\}", "(.+)") + "$")


def cfg_scripts(text: str) -> list:
    """The (feature id, script) pairs of a mozilla.cfg written by render_cfg, in file order."""
    scripts = []
    for line in text.splitlines():
        m = FEATURE_HEADER_RE.match(line)
        if m:
            scripts.append((m[1], []))
        elif scripts:
            scripts[-1][1].append(line)
    return [(fid, "\n".join(lines)) for fid, lines in scripts]


def merge_scripts(kept: list, new: list) -> list:
    """`kept` with each feature of `new` replaced in place, or appended when absent."""
    merged = dict(kept)
    merged.update(new)
    return list(merged.items())


def render_cfg(scripts: list) -> str:
    """mozilla.cfg: Firefox skips its first line, so the mark comes first, then the format."""
    parts = [CFG_MARK, CFG_FORMAT_LINE]
    for fid, js in scripts:
        parts += [FEATURE_HEADER.format(fid), js.rstrip("\n")]
    return "\n".join(parts) + "\n"
