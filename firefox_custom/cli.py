"""Installer command line."""
import argparse
import json
import sys
import tomllib
from pathlib import Path

from .config import ConfigError, feature_search_dirs, pref_line, resolve_features, resolve_options
from .manifest import ManifestError, choice_folder, load_feature, option_value_error, tested_covers
from . import assets as ff_assets
from . import record
from . import profiles as ff_profiles
from . import system
from . import wizard

BUILTIN_FEATURES = Path(__file__).resolve().parent / "features"
STYLESHEETS_PREF = 'user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);'
ROOT_REFUSAL = ("do not run firefox-custom as root (or with sudo): it asks for sudo itself, "
                "only for the files next to Firefox")


def fail(message, code: int = 1) -> int:
    print(f"error: {message}", file=sys.stderr)
    return code


def firefox_dir(args) -> Path:
    return Path(args.firefox_dir) if args.firefox_dir else ff_profiles.default_firefox_dir()


def is_customized(profile) -> bool:
    return record.is_customized(profile.path)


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


def check_profiles(args) -> None:
    """Raise ProfileError now if the wizard could not end on a profile to install to."""
    ffdir = firefox_dir(args)
    if args.all_profiles:
        ff_profiles.select_all(ffdir)
    else:
        ff_profiles.select(ffdir, args.profile or "default")


def add_feature(plan: record.Plan, fid: str, folder: Path, manifest: dict, values: dict) -> None:
    """Add one feature's payloads, with its option values, to `plan`."""
    plan.features[fid] = values
    plan.pref_lines.append(f"// feature: {fid}")
    plan.pref_lines += [f"// option: {name} = {v}" for name, v in values.items()]
    plan.assets += manifest.get("assets", [])
    for text in payloads(folder, manifest, values, "prefs.js"):
        plan.pref_lines += substitute_assets(text).splitlines()
    for text in payloads(folder, manifest, values, "chrome.css"):
        plan.css += [f"/* feature: {fid} */", *text.splitlines()]
    for text in payloads(folder, manifest, values, "autoconfig.js"):
        plan.scripts.append((fid, text))
    for text in payloads(folder, manifest, values, "keys.json"):
        plan.keys.update(json.loads(text))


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
    if system.running_as_root():
        return fail(ROOT_REFUSAL)
    was_running = system.running_firefox()
    if not refuse_if_running(args):
        return 1
    if not args.config:
        try:
            check_profiles(args)
        except ff_profiles.ProfileError as e:
            return fail(e)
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
    plan = record.Plan()
    platform = system.current_platform()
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
            add_feature(plan, fid, folder, manifest, option_values(fid, manifest, option_config.get(fid, {})))
        check_relations(loaded)
        prefs = config.get("prefs", {})
        if prefs:
            plan.pref_lines.append("// personal prefs")
            plan.pref_lines += [pref_line(k, v) for k, v in prefs.items()]
    except (ManifestError, ConfigError, json.JSONDecodeError) as e:
        return fail(e)
    if plan.css:
        plan.pref_lines.append(STYLESHEETS_PREF)
    if not was_running and not refuse_if_running(args):  # Firefox may have started meanwhile
        return 1
    try:
        targets = pick_profiles(args, config.get("profile"))
    except ff_profiles.ProfileError as e:
        return fail(e)
    installs = [record.firefox_install(t.path, install_dir(args)) for t in targets]
    try:
        check_records(args, targets, installs)
    except record.RecordError as e:
        return fail(e)
    warn_versions(loaded, installs, args.firefox_version)
    autoconfig = config.get("autoconfig", True) and not args.no_autoconfig
    failed = None
    for target, firefox in zip(targets, installs):
        ff_profiles.report_profile(target, len(targets))
        try:
            record.apply(target.path, plan, firefox, autoconfig, others=other_profiles(args, target))
        except system.PrivilegedCommandError as e:
            failed = e
            print(f"error: {e}\nthe profile part is installed, but the scripts did not reach "
                  f"mozilla.cfg; run install again to finish", file=sys.stderr)
    return 1 if failed else 0


def install_dir(args) -> Path | None:
    return Path(args.install_dir) if args.install_dir else None


def check_records(args, targets, installs) -> None:
    """Refuse records of a newer format and anything a v0.3.0 install left behind."""
    for target in targets:
        record.inspect(target.path)
    listed = [p.path for p in listed_profiles(args)]
    record.check_old_installs(listed + [t.path for t in targets], installs)


def warn_versions(loaded: dict, installs: list, given: str | None) -> None:
    """Warn about features not tested on the Firefox version(s) the profiles use."""
    versions = [given] if given else list(dict.fromkeys(i.version() if i else None for i in installs))
    for version in versions:
        if loaded and not version:
            print("note: could not determine the Firefox version; tested versions not checked "
                  "(pass --firefox-version)")
        for fid, manifest in loaded.items():
            warn_version(fid, manifest["tested_versions"], version)


def option_values(fid: str, manifest: dict, given: dict) -> dict:
    """Option values of a feature: each set by the config or its preset, validated."""
    declared = manifest.get("options", {})
    if not isinstance(given, dict):
        raise ConfigError(f"options for feature {fid} must be a table")
    for name in given:
        if name not in declared:
            known = ", ".join(declared) or "none"
            raise ConfigError(f"feature {fid} has no option '{name}' (options: {known})")
    for name in declared:
        if name not in given:
            raise ConfigError(f"feature {fid}, option '{name}' is not set: add it under "
                              f"[options.{fid}] in your config or preset")
    values = {name: given[name] for name in declared}
    for name, value in values.items():
        problem = option_value_error(declared[name], value)
        if problem:
            raise ConfigError(f"feature {fid}, option '{name}': {problem}")
    return values


def payloads(folder: Path, manifest: dict, values: dict, filename: str) -> list:
    """Texts of one payload kind: the feature's file, then one per enum option choice.

    Number and string options are substituted by name: `{{name}}` becomes the value.
    """
    declared = manifest.get("options", {})
    paths = [folder / filename]
    paths += [choice_folder(folder, name, values[name]) / filename
              for name, opt in declared.items() if opt["type"] == "enum"]
    texts = []
    for path in paths:
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for name, opt in declared.items():
            if opt["type"] != "enum":
                text = text.replace("{{" + name + "}}", str(values[name]))
        texts.append(text)
    return texts


def substitute_assets(text: str) -> str:
    """Replace `{{asset:name}}` by the (escaped) path the asset is generated at for this user."""
    for name in ff_assets.ASSETS:
        text = text.replace("{{asset:" + name + "}}", json.dumps(str(ff_assets.asset_path(name)))[1:-1])
    return text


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


def uninstall(args) -> int:
    if system.running_as_root():
        return fail(ROOT_REFUSAL)
    running = system.running_firefox()
    if not refuse_if_running(args):
        return 1
    try:
        targets = pick_profiles(args)
    except ff_profiles.ProfileError as e:
        return fail(e)
    try:
        installs = [recorded_firefox(t.path, args) for t in targets]
        check_records(args, targets, installs)
    except record.RecordError as e:
        return fail(e)
    failed = False
    for target, firefox in zip(targets, installs):
        ff_profiles.report_profile(target, len(targets))
        try:
            record.remove(target.path, firefox, others=other_profiles(args, target),
                          clean_prefs=not running)
        except system.PrivilegedCommandError as e:
            failed = True
            fail(e)
    still_using = other_customized_profiles(args, targets)
    if targets and still_using:
        names = ", ".join(p.name for p in still_using)
        print(f"kept the shared autoconfig and assets: profile {names} still has features installed "
              "(they are removed with the last profile)")
    return 1 if failed else 0


def recorded_firefox(profile: Path, args):
    """The Firefox install the profile's scripts went to: --install-dir, else the record's."""
    found = record.inspect(profile)
    if args.install_dir or found is None or found.firefox is None:
        return record.firefox_install(profile, install_dir(args))
    return found.firefox


def listed_profiles(args) -> list:
    """This OS user's profiles: those in profiles.ini whose folder exists."""
    try:
        return [p for p in ff_profiles.list_profiles(firefox_dir(args)) if p.path.is_dir()]
    except ff_profiles.ProfileError:
        return []


def other_profiles(args, target) -> list:
    """The folders of this OS user's profiles other than `target`: they share its shared files."""
    return [p.path for p in listed_profiles(args) if p.path.resolve() != target.path.resolve()]


def other_customized_profiles(args, targets) -> list:
    """Profiles from profiles.ini, outside `targets`, that still have features installed."""
    done = {t.path.resolve() for t in targets}
    return [p for p in listed_profiles(args) if p.path.resolve() not in done and is_customized(p)]


def status(args) -> int:
    try:
        targets = pick_profiles(args)
    except ff_profiles.ProfileError as e:
        return fail(e)
    try:
        check_records(args, targets, [record.firefox_install(t.path, install_dir(args)) for t in targets])
        for target in targets:
            ff_profiles.report_profile(target, len(targets))
            status_profile(target.path, recorded_firefox(target.path, args))
    except record.RecordError as e:
        return fail(e)
    return 0


def status_profile(profile: Path, firefox) -> None:
    found = record.inspect(profile)
    if not found or not found.features:
        print("no features installed")
    else:
        print("installed features:")
        for fid, values in found.features.items():
            print(f"  {fid}")
            for name, value in values.items():
                print(f"    {name} = {value}")
    if firefox is not None:
        if firefox.kind == "snap":
            print("autoconfig: unavailable (snap)")
        elif system.is_ours(firefox.cfg):
            print(f"autoconfig: installed in {firefox.config_dir} ({firefox.kind})")
        else:
            print(f"autoconfig: not installed ({firefox.kind})")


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
