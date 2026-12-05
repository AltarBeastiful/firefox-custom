"""Installer command line."""
import argparse
import json
import re
import sys
from datetime import datetime
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .config import ConfigError, feature_search_dirs, pref_line, resolve_features, resolve_options
from .manifest import ManifestError, load_feature, option_value_error, tested_covers
from . import assets as ff_assets
from . import profiles as ff_profiles
from . import system
from . import wizard

BUILTIN_FEATURES = Path(__file__).resolve().parent / "features"
BEGIN = "// BEGIN firefox-custom (managed block, do not edit)"
END = "// END firefox-custom"
CSS_BEGIN = "/* BEGIN firefox-custom (managed block, do not edit) */"
CSS_END = "/* END firefox-custom */"
STYLESHEETS_PREF = 'user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);'
STATE_FILE = "firefox-custom-state.json"
RESTORE_FILE = "firefox-custom-restore.json"   # first-seen state of each file we changed


FEATURE_RE = re.compile(r"^// feature: (\S+)$", re.M)
OPTION_RE = re.compile(r"^// option: (\S+) = (.*)$", re.M)


def feature_section(block: str, fid: str) -> str:
    """The lines of the managed block between a feature's header and the next header."""
    start = block.index(f"// feature: {fid}\n") + 1
    nxt = [m.start() for m in re.finditer(r"^// (?:feature|personal prefs)", block[start:], re.M)]
    return block[start:start + nxt[0]] if nxt else block[start:]


def split_block(text: str, begin: str = BEGIN, end_marker: str = END):
    """Return (before, block or None, after) around the managed block."""
    start = text.find(begin)
    end = text.find(end_marker, start) if start != -1 else -1
    if start == -1 or end == -1:
        return text, None, ""
    end += len(end_marker)
    if text[end:end + 1] == "\n":
        end += 1
    return text[:start], text[start:end], text[end:]


def backup(profile: Path, path: Path) -> Path:
    """Copy a file about to change into a timestamped backup folder."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    root = profile / "firefox-custom-backups"
    folder, n = root / stamp, 1
    while folder.exists():
        n += 1
        folder = root / f"{stamp}-{n}"
    folder.mkdir(parents=True)
    copy = folder / path.name
    copy.write_bytes(path.read_bytes())
    return copy


def fail(message, code: int = 1) -> int:
    print(f"error: {message}", file=sys.stderr)
    return code


def read_journal(profile: Path) -> dict:
    try:
        return json.loads((profile / RESTORE_FILE).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def note_original(profile: Path, path: Path, old: str | None, copy: Path | None) -> None:
    """Remember what `path` was before our first change (None = it did not exist)."""
    journal = read_journal(profile)
    key = path.relative_to(profile).as_posix()
    managed = old is not None and (BEGIN in old or CSS_BEGIN in old)
    if key in journal or managed or (path.name == "customKeys.json" and (profile / STATE_FILE).exists()):
        return
    journal[key] = copy.relative_to(profile).as_posix() if copy else None
    (profile / RESTORE_FILE).write_text(json.dumps(journal, indent=2), encoding="utf-8")


def same_content(current: bytes, original: bytes, name: str) -> bool:
    a, b = current.decode("utf-8", "replace"), original.decode("utf-8", "replace")
    if name.endswith(".json"):
        try:
            return json.loads(a) == json.loads(b)
        except json.JSONDecodeError:
            pass
    return a.strip() == b.strip()


def restore_originals(profile: Path) -> None:
    """Put back files we replaced or deleted, unless the user changed them since."""
    journal = read_journal(profile)
    for key, saved in journal.items():
        path = profile / key
        if saved is None:
            if path.parent != profile and path.parent.is_dir() and not any(path.parent.iterdir()):
                path.parent.rmdir()
            continue
        original = (profile / saved).read_bytes() if (profile / saved).exists() else None
        if original is None:
            continue
        current = path.read_bytes() if path.exists() else None
        if current is None or same_content(current, original, path.name):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(original)
    if journal:
        (profile / RESTORE_FILE).unlink()


def write_managed(profile: Path, path: Path, new_text: str | None, record: bool = False) -> None:
    """Write (or delete, if None) a profile file, backing up first; no-op when unchanged.

    With `record`, the file's state before our first change is remembered for uninstall.
    """
    old = path.read_text(encoding="utf-8") if path.exists() else None
    if new_text == old:
        return
    copy = backup(profile, path) if old is not None else None
    if record:
        note_original(profile, path, old, copy)
    if new_text is None:
        path.unlink()
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(new_text, encoding="utf-8")


def write_user_js(profile: Path, new_text: str | None, record: bool = False) -> None:
    write_managed(profile, profile / "user.js", new_text, record)


def read_text(path: Path):
    return path.read_text(encoding="utf-8") if path.exists() else None


def read_user_js(profile: Path):
    return read_text(profile / "user.js")


def merge_block(old: str | None, lines: list[str], begin: str, end: str) -> str | None:
    """Put `lines` in the managed block of `old` (None result = nothing left)."""
    before, old_block, after = split_block(old or "", begin, end)
    rest = before + after
    if not lines:
        return rest if rest.strip() else None
    block = "\n".join([begin, *lines, end]) + "\n"
    if old_block is not None:
        return before + block + after
    return rest + ("\n" if rest and not rest.endswith("\n") else "") + block


def apply_keys(profile: Path, new_keys: dict, record: bool = False) -> None:
    """Merge custom shortcuts into customKeys.json, remembering what to undo."""
    path, state_path = profile / "customKeys.json", profile / STATE_FILE
    text = read_text(path)
    state = json.loads(read_text(state_path) or "{}")
    if not new_keys and not state:
        return
    data = json.loads(text) if text else {}
    created = state.get("created", text is None)
    for key, (had, prev) in state.get("added", {}).items():
        if had:
            data[key] = prev
        else:
            data.pop(key, None)
    added = {}
    for key, value in new_keys.items():
        added[key] = [key in data, data.get(key)]
        data[key] = value
    new_text = json.dumps(data, indent=2) + "\n" if (data or not created) else None
    write_managed(profile, path, new_text, record)
    if added:
        state_path.write_text(json.dumps({"created": created, "added": added}), encoding="utf-8")
    elif state_path.exists():
        state_path.unlink()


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


@dataclass
class Plan:
    """What an install writes into each profile."""
    pref_lines: list = field(default_factory=list)
    css: list = field(default_factory=list)
    keys: dict = field(default_factory=dict)
    scripts: list = field(default_factory=list)   # (feature id, autoconfig JS)
    assets: list = field(default_factory=list)    # generated asset names (user data directory)

    def add_feature(self, fid: str, folder: Path, manifest: dict, values: dict) -> None:
        self.pref_lines.append(f"// feature: {fid}")
        self.pref_lines += [f"// option: {name} = {v}" for name, v in values.items()]
        self.assets += manifest.get("assets", [])
        for text in payloads(folder, manifest, values, "prefs.js"):
            self.pref_lines += substitute_assets(text).splitlines()
        for text in payloads(folder, manifest, values, "chrome.css"):
            self.css += [f"/* feature: {fid} */", *text.splitlines()]
        for text in payloads(folder, manifest, values, "autoconfig.js"):
            self.scripts.append((fid, text))
        for text in payloads(folder, manifest, values, "keys.json"):
            self.keys.update(json.loads(text))


def run_wizard(args) -> Path | None:
    """Ask the wizard questions and write the config; None if it failed."""
    def choose_profile() -> str:
        if args.all_profiles:
            return "default"
        return ff_profiles.choose_entry(firefox_dir(args), is_customized, sys.stdin)[0]

    path = Path(args.write_config) if args.write_config else wizard.default_config_path()
    features_dir = Path(args.features_dir) if args.features_dir else BUILTIN_FEATURES
    try:
        return wizard.run(args, features_dir, system.current_platform(), choose_profile, path)
    except (ConfigError, ManifestError, ff_profiles.ProfileError) as e:
        fail(e)
        return None


def install(args) -> int:
    if not args.config:
        written = run_wizard(args)
        if written is None:
            return 1
        args.config = str(written)
    try:
        config = tomllib.loads(Path(args.config).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        return fail(f"cannot read config {args.config}: {e}", 2)
    try:
        enabled = [fid for fid, on in resolve_features(config).items() if on]
        option_config = resolve_options(config)
    except ConfigError as e:
        return fail(e)
    features_dir = Path(args.features_dir) if args.features_dir else BUILTIN_FEATURES
    search = feature_search_dirs(config, Path(args.config).resolve(), features_dir)
    loaded = {}
    plan = Plan()
    platform = system.current_platform()
    install_info = system.detect_install(Path(args.install_dir) if args.install_dir else None, platform)
    version = args.firefox_version or (install_info.version() if install_info else None)
    try:
        for fid in enabled:
            folder = next((d / fid for d in search if (d / fid).is_dir()), None)
            if folder is None:
                raise ManifestError(f"unknown feature '{fid}' (looked in {', '.join(map(str, search))})")
            manifest = load_feature(folder).manifest
            if platform not in manifest["platforms"]:
                print(f"skipped feature {fid} (not supported on {platform}; "
                      f"supports {', '.join(manifest['platforms'])})")
                continue
            loaded[fid] = manifest
            if "layout" in manifest:
                print(f"note: feature {fid} is specific to the {manifest['layout']} keyboard layout")
            warn_version(fid, manifest["tested_versions"], version)
            plan.add_feature(fid, folder, manifest, option_values(fid, manifest, option_config.get(fid, {})))
        if loaded and not version:
            print("note: could not determine the Firefox version; tested versions not checked "
                  "(pass --firefox-version)")
        check_relations(loaded)
        prefs = config.get("prefs", {})
        if prefs:
            plan.pref_lines.append("// personal prefs")
            plan.pref_lines += [pref_line(k, v) for k, v in prefs.items()]
    except (ManifestError, ConfigError, json.JSONDecodeError) as e:
        return fail(e)
    if plan.css:
        plan.pref_lines.append(STYLESHEETS_PREF)
    if not refuse_if_running(args):
        return 1
    try:
        targets = pick_profiles(args, config.get("profile"))
    except ff_profiles.ProfileError as e:
        return fail(e)
    for target in targets:
        ff_profiles.report_profile(target, len(targets))
        apply_install(target.path, plan, record=True)
    if targets:
        apply_assets(plan.assets, targets[0].path)
    if targets and config.get("autoconfig", True) and not args.no_autoconfig:
        try:
            apply_autoconfig(install_info, plan.scripts, targets[0].path)
        except system.PrivilegedCommandError as e:
            return fail(e)
    return 0


def option_values(fid: str, manifest: dict, given: dict) -> dict:
    """Option values of a feature: manifest defaults overridden by the config, validated."""
    declared = manifest.get("options", {})
    if not isinstance(given, dict):
        raise ConfigError(f"options for feature {fid} must be a table")
    for name in given:
        if name not in declared:
            known = ", ".join(declared) or "none"
            raise ConfigError(f"feature {fid} has no option '{name}' (options: {known})")
    values = {name: given.get(name, opt["default"]) for name, opt in declared.items()}
    for name, value in values.items():
        problem = option_value_error(declared[name], value)
        if problem:
            raise ConfigError(f"feature {fid}, option '{name}': {problem}")
    return values


def payloads(folder: Path, manifest: dict, values: dict, filename: str) -> list:
    """Texts of one payload kind: the feature's file, then one per enum option choice.

    Number and string options are substituted by name: `{{name}}` becomes the value
    (a string is escaped for a double-quoted JS string, as payloads quote it).
    """
    declared = manifest.get("options", {})
    paths = [folder / filename]
    paths += [folder / "options" / name / values[name] / filename
              for name, opt in declared.items() if opt["type"] == "enum"]
    texts = []
    for path in paths:
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for name, opt in declared.items():
            if opt["type"] == "enum":
                continue
            value = str(values[name])
            if opt["type"] == "string":
                value = json.dumps(value, ensure_ascii=False)[1:-1]
            text = text.replace("{{" + name + "}}", value)
        texts.append(text)
    return texts


def substitute_assets(text: str) -> str:
    """Replace `{{asset:name}}` by the (escaped) path the asset is generated at for this user."""
    for name in ff_assets.ASSETS:
        text = text.replace("{{asset:" + name + "}}", json.dumps(str(ff_assets.asset_path(name)))[1:-1])
    return text


def apply_assets(names: list, backup_profile: Path) -> None:
    ff_assets.apply(names, lambda path: backup(backup_profile, path))


def check_relations(loaded: dict) -> None:
    """Reject enabled features whose requires are missing or whose conflicts are enabled."""
    for fid, manifest in loaded.items():
        for need in manifest["requires"]:
            if need not in loaded:
                raise ManifestError(f"feature {fid} requires {need}, which is not enabled")
        for other in manifest["conflicts"]:
            if other in loaded:
                raise ManifestError(f"feature {fid} conflicts with {other}; enable only one")


def warn_version(fid, tested, version) -> None:
    if version and not tested_covers(tested, version):
        print(f"warning: feature {fid} was tested on Firefox {', '.join(tested)}, "
              f"found {version}; it may not work", file=sys.stderr)


def refuse_if_running(args) -> bool:
    if not system.running_firefox():
        return True
    if args.allow_running:
        print("warning: Firefox is running; it may overwrite changes (continuing)", file=sys.stderr)
        return True
    print("error: Firefox is running; close it first (or pass --allow-running)", file=sys.stderr)
    return False


def apply_autoconfig(install_info, scripts, backup_profile: Path) -> None:
    """Write or remove mozilla.cfg and the loader once per install (root only if needed)."""
    if install_info is None:
        if scripts:
            print("warning: no Firefox install directory found; autoconfig features skipped "
                  "(pass --install-dir)", file=sys.stderr)
        return
    if not install_info.supports_autoconfig:
        if scripts:
            print("warning: snap Firefox does not support autoconfig; "
                  "skipping autoconfig features (profile layer still applied)", file=sys.stderr)
        return
    targets = {install_info.cfg: system.render_cfg(scripts) if scripts else None,
               install_info.loader: system.LOADER if scripts else None}
    for path, text in targets.items():
        if path.exists() and not system.is_ours(path):
            if scripts:
                print(f"warning: {path} exists and is not ours; autoconfig features skipped",
                      file=sys.stderr)
            return
    for path, text in targets.items():
        old = read_text(path)
        if old == text or (old is None and text is None):
            continue
        if old is not None:
            backup(backup_profile, path)
        if text is None:
            system.remove_file(path)
        else:
            system.write_file(path, text)


def apply_install(profile: Path, plan: Plan, record: bool = False) -> None:
    write_user_js(profile, merge_block(read_user_js(profile), plan.pref_lines, BEGIN, END), record)
    css_path = profile / "chrome" / "userChrome.css"
    write_managed(profile, css_path, merge_block(read_text(css_path), plan.css, CSS_BEGIN, CSS_END), record)
    apply_keys(profile, plan.keys, record)


def for_each_profile(args, action) -> int:
    try:
        targets = pick_profiles(args)
    except ff_profiles.ProfileError as e:
        return fail(e)
    for target in targets:
        ff_profiles.report_profile(target, len(targets))
        action(target.path)
    return 0


def uninstall(args) -> int:
    if not refuse_if_running(args):
        return 1
    try:
        targets = pick_profiles(args)
    except ff_profiles.ProfileError as e:
        return fail(e)
    for target in targets:
        ff_profiles.report_profile(target, len(targets))
        uninstall_profile(target.path)
    if not targets:
        return 0
    still_using = other_customized_profiles(args, targets)
    if still_using:
        names = ", ".join(p.name for p in still_using)
        print(f"kept the shared autoconfig and assets: profile {names} still has features installed "
              "(they are removed with the last profile)")
        return 0
    apply_assets([], targets[0].path)
    install_info = system.detect_install(Path(args.install_dir) if args.install_dir else None,
                                         system.current_platform())
    if install_info and install_info.supports_autoconfig:
        try:
            apply_autoconfig(install_info, [], targets[0].path)
        except system.PrivilegedCommandError as e:
            return fail(e)
    return 0


def other_customized_profiles(args, targets) -> list:
    """Profiles from profiles.ini, outside `targets`, that still carry our managed block."""
    try:
        known = ff_profiles.list_profiles(firefox_dir(args))
    except ff_profiles.ProfileError:
        return []
    done = {t.path.resolve() for t in targets}
    return [p for p in known if p.path.is_dir() and p.path.resolve() not in done and is_customized(p)]


def uninstall_profile(profile: Path) -> None:
    apply_install(profile, Plan())
    restore_originals(profile)
    state = profile / STATE_FILE
    if state.exists() and not json.loads(state.read_text(encoding="utf-8")).get("added"):
        state.unlink()


def status(args) -> int:
    install_info = system.detect_install(Path(args.install_dir) if args.install_dir else None,
                                         system.current_platform())
    return for_each_profile(args, lambda path: status_profile(path, install_info))


def status_profile(profile: Path, install_info=None) -> None:
    old = read_user_js(profile)
    _, block, _ = split_block(old or "")
    features = FEATURE_RE.findall(block or "")
    if not features:
        print("no features installed")
    else:
        print("installed features:")
        for fid in features:
            print(f"  {fid}")
            for name, value in OPTION_RE.findall(feature_section(block, fid)):
                print(f"    {name} = {value}")
    if install_info is not None:
        if install_info.kind == "snap":
            print("autoconfig: unavailable (snap)")
        elif system.is_ours(install_info.cfg):
            print(f"autoconfig: installed in {install_info.config_dir} ({install_info.kind})")
        else:
            print(f"autoconfig: not installed ({install_info.kind})")


def docs(args) -> int:
    from . import docs as ff_docs
    features = Path(args.features_dir) if args.features_dir else BUILTIN_FEATURES
    output = Path(args.output) if args.output else Path("docs") / "features"
    try:
        ff_docs.generate(features, output)
        root = BUILTIN_FEATURES.parent
        guide = Path(args.guide_output) if args.guide_output else (None if args.output else Path("docs") / "switching-from-chrome.md")
        if guide:
            ff_docs.generate_guide(
                Path(args.guide_template) if args.guide_template else root / "templates" / "switching-from-chrome.md",
                Path(args.extensions) if args.extensions else root / "data" / "extensions.toml", guide)
    except (ManifestError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"feature catalogue written to {output}")
    if guide:
        print(f"switching guide written to {guide}")
    return 0


def add_profile_options(p) -> None:
    p.add_argument("--profile", help="'default', a profile name, or a profile folder path")
    p.add_argument("--all-profiles", action="store_true", help="act on every profile")
    p.add_argument("--interactive", action="store_true", help="choose the profile from a list")
    p.add_argument("--install-dir", help="Firefox install directory (autoconfig layer)")
    p.add_argument("--firefox-dir", help="Firefox config folder holding profiles.ini (default: per platform)")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="firefox_custom")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("install", help="apply a TOML config to a profile")
    p.add_argument("--config", help="TOML config (default: run the interactive wizard)")
    p.add_argument("--write-config", help="where the wizard writes its config (default: user config dir)")
    add_profile_options(p)
    p.add_argument("--allow-running", action="store_true", help="only warn while Firefox runs")
    p.add_argument("--no-autoconfig", action="store_true", help="profile layer only (no root needed)")
    p.add_argument("--firefox-version", help="Firefox version (default: read from the install directory)")
    p.add_argument("--features-dir", help="feature folders (default: shipped features)")
    p.set_defaults(func=install)
    p = sub.add_parser("docs", help="write the feature catalogue (Markdown) from manifests")
    p.add_argument("--features-dir", help="feature folders (default: shipped features)")
    p.add_argument("--output", help="output folder (default: docs/features)")
    p.add_argument("--guide-output", help="where to write the switching guide (default: docs/switching-from-chrome.md, "
                   "skipped when --output is given alone)")
    p.add_argument("--guide-template", help="guide source with a {{extensions}} placeholder")
    p.add_argument("--extensions", help="extensions TOML (default: the packaged data/extensions.toml)")
    p.set_defaults(func=docs)
    for name, func, helptext in (("uninstall", uninstall, "remove everything installed from a profile"),
                                 ("status", status, "show installed features of a profile")):
        q = sub.add_parser(name, help=helptext)
        add_profile_options(q)
        if name == "uninstall":
            q.add_argument("--allow-running", action="store_true", help="only warn while Firefox runs")
        q.set_defaults(func=func)
    args = parser.parse_args(argv)
    return args.func(args)
