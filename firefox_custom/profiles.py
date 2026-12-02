"""Find and choose Firefox profiles. Never creates anything."""
import configparser
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


class ProfileError(Exception):
    pass


@dataclass
class Profile:
    name: str
    path: Path
    is_default: bool = False


def default_firefox_dir() -> Path:
    """Firefox's per-user config folder (holds profiles.ini) for this platform."""
    home = Path.home()
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")) / "Mozilla" / "Firefox"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Firefox"
    return home / ".mozilla" / "firefox"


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


def select(firefox_dir: Path, value: str) -> list[Profile]:
    """Resolve 'default', a profile name, or a profile folder path."""
    if value == "default":
        profile = default_profile(list_profiles(firefox_dir))
        return [Profile(profile.name, _existing(profile.path, profile.name), True)]
    listing = firefox_dir / "profiles.ini"
    if listing.exists():
        for profile in list_profiles(firefox_dir):
            if profile.name == value:
                return [Profile(profile.name, _existing(profile.path, value), profile.is_default)]
    path = Path(value).expanduser()
    if not path.is_dir() and not path.is_absolute():
        path = firefox_dir / value
    if path.is_dir():
        return [Profile(path.name, path)]
    raise ProfileError(f"no profile named or located at '{value}'")


def select_all(firefox_dir: Path) -> list[Profile]:
    profiles = [p for p in list_profiles(firefox_dir) if p.path.is_dir()]
    if not profiles:
        raise ProfileError(f"no profile folders found for {firefox_dir / 'profiles.ini'}")
    return profiles


def report_profile(profile: Profile, total: int) -> None:
    """Announce which profile is being worked on when there are several."""
    if total > 1:
        print(f"== profile {profile.name} ({profile.path}) ==")


def last_used(profile: Profile) -> str:
    for name in ("prefs.js", "times.json"):
        f = profile.path / name
        if f.exists():
            return datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d")
    return "unknown"


def choose(firefox_dir: Path, is_customized, stdin=None, out=None) -> list[Profile]:
    """Show the profile list (default first, pre-selected) and read a choice."""
    return [choose_entry(firefox_dir, is_customized, stdin, out)[1]]


def choose_entry(firefox_dir: Path, is_customized, stdin=None, out=None):
    """Like choose, but returns (label, profile); the label is 'default' for the first entry."""
    stdin, out = stdin or sys.stdin, out or sys.stdout
    profiles = list_profiles(firefox_dir)
    default = default_profile(profiles)
    entries = [("default", default)] + [(p.name, p) for p in profiles]
    print("Firefox profiles:", file=out)
    for i, (label, p) in enumerate(entries, 1):
        marker = "(default)" if p.is_default and i > 1 else ""
        state = "customized" if is_customized(p) else "not customized"
        folder = p.path.name
        shown = f"default -> {p.name}" if i == 1 else p.name
        print(f"  {i}  {shown}  {folder}  {marker}  last used {last_used(p)}  {state}", file=out)
    print("Choose a profile [1]: ", end="", file=out, flush=True)
    answer = stdin.readline().strip()
    if not answer:
        answer = "1"
    if not answer.isdigit() or not 1 <= int(answer) <= len(entries):
        raise ProfileError(f"invalid choice '{answer}'")
    chosen = entries[int(answer) - 1][1]
    label = entries[int(answer) - 1][0]
    return label, Profile(chosen.name, _existing(chosen.path, chosen.name), chosen.is_default)
