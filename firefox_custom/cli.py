"""Installer command line."""
import argparse
import sys
import tomllib
from pathlib import Path

from .manifest import ManifestError, load_feature

BUILTIN_FEATURES = Path(__file__).resolve().parent.parent / "features"
BEGIN = "// BEGIN firefox-custom (managed block, do not edit)"
END = "// END firefox-custom"


def install(args) -> int:
    try:
        config = tomllib.loads(Path(args.config).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        print(f"error: cannot read config {args.config}: {e}", file=sys.stderr)
        return 2
    enabled = [fid for fid, on in config.get("features", {}).items() if on]
    features_dir = Path(args.features_dir) if args.features_dir else BUILTIN_FEATURES
    pref_lines = []
    try:
        for fid in enabled:
            folder = features_dir / fid
            if not folder.is_dir():
                raise ManifestError(f"unknown feature '{fid}' (no folder {folder})")
            feature = load_feature(folder)
            prefs = folder / "prefs.js"
            if prefs.exists():
                pref_lines += prefs.read_text(encoding="utf-8").splitlines()
    except ManifestError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if pref_lines:
        profile = Path(args.profile)
        (profile / "user.js").write_text(
            "\n".join([BEGIN, *pref_lines, END]) + "\n", encoding="utf-8")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="firefox_custom")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("install", help="apply a TOML config to a profile")
    p.add_argument("--config", required=True)
    p.add_argument("--profile", required=True, help="profile directory")
    p.add_argument("--install-dir", help="Firefox install directory (autoconfig layer)")
    p.add_argument("--features-dir", help="feature folders (default: shipped features)")
    p.set_defaults(func=install)
    args = parser.parse_args(argv)
    return args.func(args)
