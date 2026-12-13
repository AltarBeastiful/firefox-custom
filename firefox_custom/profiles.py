"""Find and choose Firefox profiles. Never creates anything."""
import configparser
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import system


class ProfileError(Exception):
    pass


@dataclass
class Profile:
    name: str
    path: Path
    is_default: bool = False


def firefox_dirs() -> list[Path]:
    """The folders Firefox keeps profiles.ini in on this platform, the most usual first.

    On Linux: the legacy folder; the XDG one Firefox 147+ uses for new profiles when the
    legacy one does not exist (toolkit/xre/nsXREDirProvider.cpp, GetLegacyOrXDGHomePath);
    then the snap's and the flatpak's (system.PACKAGED).
    """
    home = Path.home()
    if sys.platform == "win32":
        return [Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")) / "Mozilla" / "Firefox"]
    if sys.platform == "darwin":
        return [home / "Library" / "Application Support" / "Firefox"]
    return [home / ".mozilla" / "firefox", xdg_config_home() / "mozilla" / "firefox",
            system.packaged_home("snap") / "common" / ".mozilla" / "firefox",
            system.packaged_home("flatpak") / ".mozilla" / "firefox",
            system.packaged_home("flatpak") / "config" / "mozilla" / "firefox"]


def xdg_config_home() -> Path:
    """$XDG_CONFIG_HOME when set to an absolute path (Firefox ignores others), else ~/.config."""
    value = os.environ.get("XDG_CONFIG_HOME", "")
    return Path(value) if value and Path(value).is_absolute() else Path.home() / ".config"


def _read_ini(path: Path) -> configparser.ConfigParser:
    ini = configparser.ConfigParser(interpolation=None)
    ini.optionxform = str
    if path.exists():
        ini.read_string(path.read_text(encoding="utf-8"))
    return ini


def _resolve(firefox_dir: Path, value: str, relative: bool = True) -> Path:
    return firefox_dir / value if relative else Path(value)


def list_profiles(firefox_dir: Path) -> list[Profile]:
    """All profiles from profiles.ini; the active default one is flagged."""
    listing = firefox_dir / "profiles.ini"
    if not listing.exists():
        raise ProfileError(f"no profiles.ini in {firefox_dir} (use --firefox-dir or pass a profile path)")
    ini = _read_ini(listing)
    profiles = []
    install_defaults = []
    flagged = None
    def order(section):
        digits = section[len("Profile"):]
        return (0, int(digits)) if section.startswith("Profile") and digits.isdigit() else (1, 0)

    for section in sorted(ini.sections(), key=order):
        if section.startswith("Profile") and ini.has_option(section, "Path"):
            rel = ini.get(section, "IsRelative", fallback="1") == "1"
            path = _resolve(firefox_dir, ini.get(section, "Path"), rel)
            profile = Profile(ini.get(section, "Name", fallback=path.name), path)
            profiles.append(profile)
            if ini.get(section, "Default", fallback="0") == "1":
                flagged = profile
        elif section.startswith("Install") and ini.has_option(section, "Default"):
            install_defaults.append(ini.get(section, "Default"))
    legacy = _read_ini(firefox_dir / "installs.ini")
    install_defaults += [legacy.get(s, "Default") for s in legacy.sections() if legacy.has_option(s, "Default")]
    default = None
    for value in install_defaults:
        for profile in profiles:
            if profile.path in (firefox_dir / value, Path(value)):
                default = default or profile
    default = default or flagged
    if default:
        default.is_default = True
    return profiles


def find_profiles(dirs: list[Path]) -> list[Profile]:
    """The profiles of every folder in `dirs` that has a profiles.ini, in that order.

    Each folder flags its own default; of those, the one used last stays the default.
    """
    found = [list_profiles(d) for d in dirs if (d / "profiles.ini").exists()]
    if not found:
        listed = ", ".join(str(d) for d in dirs)
        raise ProfileError(f"no profiles.ini in {listed} (use --firefox-dir or pass a profile path)")
    profiles = [p for group in found for p in group]
    defaults = [p for p in profiles if p.is_default]
    if len(defaults) > 1:
        kept = max(defaults, key=_last_used_time)  # the first of equals
        for p in defaults:
            p.is_default = p is kept
    return profiles


def default_profile(profiles: list[Profile]) -> Profile:
    for profile in profiles:
        if profile.is_default:
            return profile
    for wanted in ("default-release", "default"):
        for profile in profiles:
            if profile.name == wanted:
                return profile
    raise ProfileError("cannot tell which profile is the default one; pass --profile")


def _existing(path: Path, label: str) -> Path:
    if not path.is_dir():
        raise ProfileError(f"profile '{label}' does not exist at {path} (profiles are never created)")
    return path


def select(dirs: list[Path], value: str) -> list[Profile]:
    """Resolve 'default', a profile name, or a profile folder path."""
    if value == "default":
        profile = default_profile(find_profiles(dirs))
        return [Profile(profile.name, _existing(profile.path, profile.name), True)]
    if any((d / "profiles.ini").exists() for d in dirs):
        named = [p for p in find_profiles(dirs) if p.name == value]
        if len(named) > 1:
            places = ", ".join(str(p.path) for p in named)
            raise ProfileError(f"several profiles are named '{value}' ({places}); pass --profile <its path>")
        if named:
            return [Profile(value, _existing(named[0].path, value), named[0].is_default)]
    path = Path(value).expanduser()
    if not path.is_dir() and not path.is_absolute():
        path = next((d / value for d in dirs if (d / value).is_dir()), path)
    if path.is_dir():
        return [Profile(path.name, path)]
    raise ProfileError(f"no profile named or located at '{value}'")


def select_all(dirs: list[Path]) -> list[Profile]:
    profiles = [p for p in find_profiles(dirs) if p.path.is_dir()]
    if not profiles:
        raise ProfileError(f"no profile folders found for {', '.join(str(d / 'profiles.ini') for d in dirs)}")
    return profiles


def report_profile(profile: Profile, total: int) -> None:
    """Announce which profile is being worked on when there are several."""
    if total > 1:
        print(f"== profile {profile.name} ({profile.path}) ==")


def _last_used_time(profile: Profile) -> float:
    for name in ("prefs.js", "times.json"):
        f = profile.path / name
        if f.exists():
            return f.stat().st_mtime
    return 0.0


def last_platform_dir(profile: Path) -> Path | None:
    """The folder of the Firefox that last ran the profile (compatibility.ini), as written there."""
    ini = profile / "compatibility.ini"
    if not ini.exists():
        return None
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string(ini.read_text(encoding="utf-8", errors="replace"))
    except (OSError, configparser.Error):
        return None
    value = parser.get("Compatibility", "LastPlatformDir", fallback="").strip()
    return Path(value) if value else None


def firefox_label(profile: Profile) -> str:
    """Which Firefox the profile belongs to: deb, tarball, snap, flatpak... or never started."""
    last = last_platform_dir(profile.path)
    return system.install_kind(last, system.current_platform()) if last else "never started"


def _shown_folder(path: Path, several_places: bool) -> str:
    """The profile folder's name, or its path (from ~) when profiles come from several places."""
    if not several_places:
        return path.name
    try:
        return "~/" + path.relative_to(Path.home()).as_posix()
    except ValueError:
        return str(path)


def last_used(profile: Profile) -> str:
    when = _last_used_time(profile)
    return datetime.fromtimestamp(when).strftime("%Y-%m-%d") if when else "unknown"


def choose(dirs: list[Path], is_customized, stdin=None, out=None) -> list[Profile]:
    """Show the profile list (default first, pre-selected) and read a choice."""
    return [choose_entry(dirs, is_customized, stdin, out)[1]]


def choose_entry(dirs: list[Path], is_customized, stdin=None, out=None):
    """Like choose, but returns (label, profile); the label is 'default' for the first entry."""
    stdin, out = stdin or sys.stdin, out or sys.stdout
    profiles = find_profiles(dirs)
    default = default_profile(profiles)
    entries = [("default", default)] + [(p.name, p) for p in profiles]
    several_places = len({p.path.parent for p in profiles}) > 1
    print("Firefox profiles:", file=out)
    for i, (label, p) in enumerate(entries, 1):
        marker = "(default)" if p.is_default and i > 1 else ""
        state = "customized" if is_customized(p) else "not customized"
        folder = _shown_folder(p.path, several_places)
        shown = f"default -> {p.name}" if i == 1 else p.name
        print(f"  {i}  {shown}  {folder}  {marker}  {firefox_label(p)}  last used {last_used(p)}  {state}",
              file=out)
    print("Choose a profile [1]: ", end="", file=out, flush=True)
    answer = stdin.readline().strip()
    if not answer:
        answer = "1"
    if not answer.isdigit() or not 1 <= int(answer) <= len(entries):
        raise ProfileError(f"invalid choice '{answer}'")
    chosen = entries[int(answer) - 1][1]
    label = entries[int(answer) - 1][0]
    return label, Profile(chosen.name, _existing(chosen.path, chosen.name), chosen.is_default)
