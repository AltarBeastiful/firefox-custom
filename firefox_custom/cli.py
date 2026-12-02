"""Installer command line."""
import argparse
import re
import sys
from datetime import datetime
import tomllib
from pathlib import Path

from .manifest import ManifestError, load_feature
from . import profiles as ff_profiles

BUILTIN_FEATURES = Path(__file__).resolve().parent.parent / "features"
BEGIN = "// BEGIN firefox-custom (managed block, do not edit)"
END = "// END firefox-custom"


FEATURE_RE = re.compile(r"^// feature: (\S+)$", re.M)


def split_block(text: str):
    """Return (before, block or None, after) around the managed block."""
    start = text.find(BEGIN)
    end = text.find(END, start) if start != -1 else -1
    if start == -1 or end == -1:
        return text, None, ""
    end += len(END)
    if text[end:end + 1] == "\n":
        end += 1
    return text[:start], text[start:end], text[end:]


def backup(profile: Path, path: Path) -> None:
    """Copy a file about to change into a timestamped backup folder."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    root = profile / "firefox-custom-backups"
    folder, n = root / stamp, 1
    while folder.exists():
        n += 1
        folder = root / f"{stamp}-{n}"
    folder.mkdir(parents=True)
    (folder / path.name).write_bytes(path.read_bytes())


def write_user_js(profile: Path, new_text: str | None) -> None:
    """Write (or delete, if None) user.js, backing up first; no-op when unchanged."""
    path = profile / "user.js"
    old = path.read_text(encoding="utf-8") if path.exists() else None
    if new_text == old:
        return
    if old is not None:
        backup(profile, path)
    if new_text is None:
        path.unlink()
    else:
        path.write_text(new_text, encoding="utf-8")


def read_user_js(profile: Path):
    path = profile / "user.js"
    return path.read_text(encoding="utf-8") if path.exists() else None


def firefox_dir(args) -> Path:
    return Path(args.firefox_dir) if args.firefox_dir else ff_profiles.default_firefox_dir()


def is_customized(profile) -> bool:
    _, block, _ = split_block(read_user_js(profile.path) or "")
    return block is not None


def pick_profiles(args, configured=None):
    """Profiles to act on: --all-profiles, --profile, interactive list, config, else default."""
    ffdir = firefox_dir(args)
    if args.all_profiles:
        return ff_profiles.select_all(ffdir)
    if args.profile:
        return ff_profiles.select(ffdir, args.profile)
    if args.interactive or (configured is None and sys.stdin.isatty()):
        return ff_profiles.choose(ffdir, is_customized)
    return ff_profiles.select(ffdir, configured or "default")


def report_profile(profile, total: int) -> None:
    if total > 1:
        print(f"== profile {profile.name} ({profile.path}) ==")


def install(args) -> int:
    try:
        config = tomllib.loads(Path(args.config).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        print(f"error: cannot read config {args.config}: {e}", file=sys.stderr)
        return 2
    enabled = [fid for fid, on in config.get("features", {}).items() if on]
    features_dir = Path(args.features_dir) if args.features_dir else BUILTIN_FEATURES
    pref_lines = []
    installed = []
    try:
        for fid in enabled:
            folder = features_dir / fid
            if not folder.is_dir():
                raise ManifestError(f"unknown feature '{fid}' (no folder {folder})")
            feature = load_feature(folder)
            prefs = folder / "prefs.js"
            if prefs.exists():
                installed.append(fid)
                pref_lines += [f"// feature: {fid}"]
                pref_lines += prefs.read_text(encoding="utf-8").splitlines()
    except ManifestError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    try:
        targets = pick_profiles(args, config.get("profile"))
    except ff_profiles.ProfileError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    for target in targets:
        report_profile(target, len(targets))
        apply_install(target.path, pref_lines)
    return 0


def apply_install(profile: Path, pref_lines) -> None:
    old = read_user_js(profile)
    before, old_block, after = split_block(old or "")
    rest = before + after
    if pref_lines:
        block = "\n".join([BEGIN, *pref_lines, END]) + "\n"
        if old_block is not None:
            new = before + block + after
        else:
            new = rest + ("\n" if rest and not rest.endswith("\n") else "") + block
    else:
        new = rest if rest.strip() else None
    write_user_js(profile, new)


def for_each_profile(args, action) -> int:
    try:
        targets = pick_profiles(args)
    except ff_profiles.ProfileError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    for target in targets:
        report_profile(target, len(targets))
        action(target.path)
    return 0


def uninstall(args) -> int:
    return for_each_profile(args, uninstall_profile)


def uninstall_profile(profile: Path) -> None:
    old = read_user_js(profile)
    if old is None:
        return
    before, block, after = split_block(old)
    if block is None:
        return
    rest = before + after
    write_user_js(profile, rest if rest.strip() else None)


def status(args) -> int:
    return for_each_profile(args, status_profile)


def status_profile(profile: Path) -> None:
    old = read_user_js(profile)
    _, block, _ = split_block(old or "")
    features = FEATURE_RE.findall(block or "")
    if not features:
        print("no features installed")
    else:
        print("installed features:")
        for fid in features:
            print(f"  {fid}")


def add_profile_options(p) -> None:
    p.add_argument("--profile", help="'default', a profile name, or a profile folder path")
    p.add_argument("--all-profiles", action="store_true", help="act on every profile")
    p.add_argument("--interactive", action="store_true", help="choose the profile from a list")
    p.add_argument("--firefox-dir", help="Firefox config folder holding profiles.ini (default: per platform)")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="firefox_custom")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("install", help="apply a TOML config to a profile")
    p.add_argument("--config", required=True)
    add_profile_options(p)
    p.add_argument("--install-dir", help="Firefox install directory (autoconfig layer)")
    p.add_argument("--features-dir", help="feature folders (default: shipped features)")
    p.set_defaults(func=install)
    for name, func, helptext in (("uninstall", uninstall, "remove everything installed from a profile"),
                                 ("status", status, "show installed features of a profile")):
        q = sub.add_parser(name, help=helptext)
        add_profile_options(q)
        q.set_defaults(func=func)
    args = parser.parse_args(argv)
    return args.func(args)
