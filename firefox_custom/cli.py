"""Installer command line."""
import argparse
import json
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .config import (ConfigError, config_text, configured_folders, feature_search_dirs, pref_line,
                     profile_config_path, resolve_features, resolve_options, saved_copy, write_config)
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


def firefox_dirs(args) -> list[Path]:
    """The folders to look for profiles.ini in: --firefox-dir, else every usual one."""
    return [Path(args.firefox_dir)] if args.firefox_dir else ff_profiles.firefox_dirs()


def listings(args) -> str:
    """The profiles.ini files looked in, for messages: the one --firefox-dir names, or any."""
    return str(Path(args.firefox_dir) / "profiles.ini") if args.firefox_dir else "any profiles.ini"


def is_customized(profile) -> bool:
    return record.is_customized(profile.path)


class UnreadableConfig(ConfigError):
    pass


@dataclass
class Job:
    """One profile and the config to apply to it."""
    profile: ff_profiles.Profile
    config: dict
    source: Path            # the config file: relative feature_dirs are taken from its folder
    header: str | None      # set when the config is saved as the profile's own
    plan: record.Plan = field(default_factory=record.Plan)
    loaded: dict = field(default_factory=dict)  # feature id -> manifest, for the enabled features
    saved_text: str = ""
    from_wizard: bool = False  # the person has just seen the features it turns on


def pick_profiles(args):
    """Profiles to act on: those named on the command line, else a list on a terminal, else default."""
    named = given_profiles(args)
    if named is not None:
        return named
    if sys.stdin.isatty():
        return ff_profiles.choose(firefox_dirs(args), is_customized)
    return ff_profiles.select(firefox_dirs(args), "default")


def given_profiles(args):
    """The profiles named on the command line (--all-profiles, --profile, --interactive), else None."""
    dirs = firefox_dirs(args)
    if args.all_profiles:
        return ff_profiles.select_all(dirs)
    if args.profile:
        return ff_profiles.select(dirs, args.profile)
    if args.interactive:
        return ff_profiles.choose(dirs, is_customized)
    return None


def read_config(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise UnreadableConfig(f"cannot read config {path}: {e}")


def given_config_jobs(args, targets) -> list:
    """`--config`: that file for the profiles named, else its `profile` key, else the default one."""
    config = read_config(Path(args.config))
    named = config.get("profile")
    if named is not None and not isinstance(named, str):
        raise ConfigError("'profile' must be a profile name or folder path")
    if targets is not None:
        if named is not None:
            print(f"note: ignored profile = {json.dumps(named)} in {args.config}: "
                  "the profiles named on the command line are used")
    elif named is None and sys.stdin.isatty():
        targets = ff_profiles.choose(firefox_dirs(args), is_customized)
    else:
        targets = ff_profiles.select(firefox_dirs(args), named or "default")
    source = Path(args.config).resolve()
    return [Job(t, config, source, f"Copied from {source} by firefox-custom install") for t in targets]


def configured_jobs(args, targets) -> list:
    """Bare `install`: each configured profile with its own config, limited to `targets` if named."""
    if targets is not None and not args.all_profiles:
        return [saved_job(t) for t in targets if profile_config_path(t.path.name).is_file()]
    listed = {p.path.name: p for p in listed_profiles(args)}
    folders = configured_folders()
    for folder in folders:
        if folder not in listed:
            print(f"note: skipped {profile_config_path(folder)}: no profile folder {folder} in "
                  f"{listings(args)} (pass --profile <its path>)")
    jobs = [saved_job(listed[f]) for f in folders if f in listed]
    if folders and not jobs:
        raise ff_profiles.ProfileError("no configured profile is in profiles.ini; pass --profile, "
                                       "or run: firefox-custom configure")
    if jobs and args.all_profiles:
        for name, profile in listed.items():
            if name not in folders:
                print(f"note: profile {profile.name} has no config yet; "
                      f"run: firefox-custom configure --profile {profile.name}")
    return jobs


def saved_job(profile) -> Job:
    path = profile_config_path(profile.path.name)
    config = read_config(path)
    if "profile" in config:
        print(f"note: ignored the profile key in {path}: it is the config of profile folder {profile.path.name}")
    return Job(profile, config, path, None)


def wizard_jobs(args, targets) -> list:
    """Ask for the profile first (unless named), then the wizard's questions."""
    if targets is None:
        targets = ff_profiles.choose(firefox_dirs(args), is_customized, sys.stdin)
    current, source = dict(wizard.NEW_CONFIG), Path.cwd()
    saved = profile_config_path(targets[0].path.name) if len(targets) == 1 else None
    if saved and saved.is_file():  # several targets: none has a config yet
        current, source = saved_copy(read_config(saved), saved), saved
    config = wizard.run(features_dir(args), system.current_platform(), current, source)
    return [Job(t, config, source, "Written by the firefox-custom wizard; change it with: "
                "firefox-custom configure", from_wizard=True) for t in targets]


def features_dir(args) -> Path:
    return Path(args.features_dir) if args.features_dir else BUILTIN_FEATURES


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


def install(args) -> int:
    return apply_configs(args, configure=False)


def configure(args) -> int:
    return apply_configs(args, configure=True)


def apply_configs(args, configure: bool) -> int:
    """Find each profile's config (given, saved, or from the wizard), save it, then install it."""
    if system.running_as_root():
        return fail(ROOT_REFUSAL)
    was_running = system.running_firefox()
    try:
        targets = given_profiles(args)
        if args.config:
            jobs = given_config_jobs(args, targets)
        elif configure:
            jobs = wizard_jobs(args, targets)
        else:
            jobs = configured_jobs(args, targets) or wizard_jobs(args, targets)
        build_plans(jobs, features_dir(args))
    except UnreadableConfig as e:
        return fail(e, 2)
    except (ff_profiles.ProfileError, ConfigError, ManifestError, json.JSONDecodeError) as e:
        return fail(e)
    installs = [record.firefox_install(job.profile.path, install_dir(args)) for job in jobs]
    try:
        check_records(args, [job.profile for job in jobs], installs)
    except record.RecordError as e:
        return fail(e)
    try:
        for job in jobs:
            if job.header:
                path = profile_config_path(job.profile.path.name)
                write_config(path, job.saved_text)
                print(f"Wrote {path}")
    except OSError as e:
        return fail(f"cannot save the config: {e}")
    if not args.config and any(job.header for job in jobs):
        wizard.show_extensions()
    warn_versions(jobs, installs, args.firefox_version)
    failed = None
    for job, firefox in zip(jobs, installs):
        ff_profiles.report_profile(job.profile, len(jobs))
        autoconfig = job.config.get("autoconfig", True) and not args.no_autoconfig
        show_newly_on(job, autoconfig)
        try:
            record.apply(job.profile.path, job.plan, firefox, autoconfig,
                         others=other_profiles(args, job.profile))
        except system.PrivilegedCommandError as e:
            failed = e
            print(f"error: {e}\nthe profile part is installed, but the scripts did not reach "
                  f"mozilla.cfg; run install again to finish", file=sys.stderr)
    # Firefox reads what was written at startup. It may have started during the wizard.
    if was_running or system.running_firefox():
        print("\nFirefox is running: restart it to apply the changes.")
        if any(job.plan.keys for job in jobs):
            print("Keyboard shortcuts were installed: until that restart, do not change shortcuts "
                  "in Firefox,\nor it may overwrite them.")
    return 1 if failed else 0


def show_newly_on(job: Job, autoconfig: bool) -> None:
    """List the features the config's preset turns on that the last install did not have.

    Not after the wizard (the person has just seen them), nor on a first install.
    """
    last = record.inspect(job.profile.path)
    if job.from_wizard or not last or not last.features:
        return
    own = job.config.get("features", {})
    new = [fid for fid in job.loaded if fid not in own and fid not in last.features]
    root = " (needs root)" if autoconfig else " (needs root; switched off: autoconfig is off)"
    if new:
        print(f"preset {job.config.get('extends')} newly turns on:")
        for fid in new:
            print(f"  {fid}{root if job.loaded[fid]['root'] else ''}")


def build_plans(jobs: list, core: Path) -> None:
    """Check each config and turn it into what is written (once per distinct config)."""
    built = {}
    for job in jobs:
        if id(job.config) not in built:
            plan, loaded = build_plan(job.config, job.source, core)
            text = config_text(saved_copy(job.config, job.source), job.header) if job.header else ""
            built[id(job.config)] = plan, loaded, text
        job.plan, job.loaded, job.saved_text = built[id(job.config)]


def build_plan(config: dict, source: Path, core: Path):
    """The plan of a config, and the manifests of the features it enables on this platform."""
    enabled = [fid for fid, on in resolve_features(config).items() if on]
    option_config = resolve_options(config)
    search = feature_search_dirs(config, source, core)
    loaded, folders = {}, {}
    plan = record.Plan()
    platform = system.current_platform()
    for fid in enabled:
        folder = find_feature(search, fid)
        if folder is None:
            raise ManifestError(f"unknown feature '{fid}' (looked in {', '.join(map(str, search))})")
        manifest = load_feature(folder).manifest
        if platform not in manifest["platforms"]:
            print(f"skipped feature {fid} (not supported on {platform}; "
                  f"supports {', '.join(manifest['platforms'])})")
            continue
        loaded[fid], folders[fid] = manifest, folder
    leave_off_preset_conflicts(config, loaded)
    for fid, manifest in loaded.items():
        if "layout" in manifest:
            print(f"note: feature {fid} is specific to the {manifest['layout']} keyboard layout")
        add_feature(plan, fid, folders[fid], manifest,
                    option_values(fid, manifest, option_config.get(fid, {})))
    check_relations(loaded)
    prefs = config.get("prefs", {})
    if prefs:
        plan.pref_lines.append("// personal prefs")
        plan.pref_lines += [pref_line(k, v) for k, v in prefs.items()]
    if plan.css:
        plan.pref_lines.append(STYLESHEETS_PREF)
    return plan, loaded


def leave_off_preset_conflicts(config: dict, loaded: dict) -> None:
    """Drop from `loaded` each feature the preset turns on that conflicts with one the config
    itself turns on, saying so (ADR 0004: a preset upgrade must not fail the install)."""
    own = {fid for fid, on in config.get("features", {}).items() if on and fid in loaded}
    for fid in [f for f in loaded if f not in config.get("features", {})]:
        theirs = loaded[fid]["conflicts"]
        other = next((o for o in sorted(own) if o in theirs or fid in loaded[o]["conflicts"]), None)
        if other:
            del loaded[fid]
            print(f"note: left off {fid} from preset {config.get('extends')}: it conflicts with "
                  f"{other}, which your config turns on")


def install_dir(args) -> Path | None:
    return Path(args.install_dir) if args.install_dir else None


def check_records(args, targets, installs) -> None:
    """Refuse records of a newer format and anything a v0.3.0 install left behind."""
    for target in targets:
        record.inspect(target.path)
    listed = [p.path for p in listed_profiles(args)]
    record.check_old_installs(listed + [t.path for t in targets], installs)


def warn_versions(jobs: list, installs: list, given: str | None) -> None:
    """Warn, once each, about features not tested on the Firefox version their profile uses."""
    said = set()
    for job, firefox in zip(jobs, installs):
        version = given or (firefox.version() if firefox else None)
        if job.loaded and not version and None not in said:
            said.add(None)
            print("note: could not determine the Firefox version; tested versions not checked "
                  "(pass --firefox-version)")
        for fid, manifest in job.loaded.items():
            if (fid, version) not in said:
                said.add((fid, version))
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

    Number and string options are substituted by name: `{{name}}` becomes the value. Not in
    scripts: they read option values from prefs (record.feature_pref).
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
            if opt["type"] != "enum" and filename != "autoconfig.js":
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
        return [p for p in ff_profiles.find_profiles(firefox_dirs(args)) if p.path.is_dir()]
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
        installs = [record.current_firefox(t.path, install_dir(args)) for t in targets]
        check_records(args, targets, installs)
        for target, firefox in zip(targets, installs):
            ff_profiles.report_profile(target, len(targets))
            status_profile(target.path, firefox)
    except UnreadableConfig as e:
        return fail(e, 2)
    except (record.RecordError, ConfigError, ManifestError) as e:
        return fail(e)
    return 0


def status_profile(profile: Path, firefox) -> None:
    """The features the record lists, then what on disk does not match it."""
    found = record.inspect(profile)
    if not found or not found.features:
        print("no features installed")
        print_autoconfig(firefox)
        return
    scripts, mismatched = current_scripts(profile, found.features)
    health = record.check(profile, firefox, scripts)
    print("installed features:")
    for fid, values in found.features.items():
        print(f"  {fid}{root_label(fid, health) if fid in scripts else ''}")
        for name, value in values.items():
            print(f"    {name} = {value}")
    print_autoconfig(firefox)
    print_problems(mismatched + health.problems)


def root_label(fid: str, health: record.Health) -> str:
    if fid in health.running:
        return " (root feature, running)"
    if fid in health.switched_off:
        return " (root feature, switched off: autoconfig is off for this profile)"
    return " (root feature, not running)"


def current_scripts(profile: Path, features: dict):
    """This version's script of each recorded feature that has one, and the problems of the
    recorded features this version does not have or no longer matches (left out of the scripts).

    Features are looked up where the profile's config says.
    """
    path = profile_config_path(profile.name)
    config = read_config(path) if path.is_file() else {}
    search = feature_search_dirs(config, path, BUILTIN_FEATURES)
    plan, problems = record.Plan(), []
    for fid, values in features.items():
        folder = find_feature(search, fid)
        if folder is None:
            problems.append(record.Problem(f"feature {fid} is not in this version",
                                           "run `firefox-custom configure` to drop it"))
            continue
        try:
            manifest = load_feature(folder).manifest
            add_feature(plan, fid, folder, manifest, option_values(fid, manifest, values))
        except (ManifestError, ConfigError) as e:
            problems.append(record.Problem(f"feature {fid} does not match this version ({e})"))
    return dict(plan.scripts), problems


def find_feature(search: list, fid: str) -> Path | None:
    """The folder of feature `fid`: the first of `search` that has one."""
    return next((d / fid for d in search if (d / fid).is_dir()), None)


def print_problems(problems: list) -> None:
    if not problems:
        print("no problems found")
        return
    print("problems:")
    for problem in problems:
        print(f"  {problem.what}\n    fix: {problem.fix}")


def print_autoconfig(firefox) -> None:
    if firefox is not None:
        if not firefox.supports_autoconfig:
            print(f"autoconfig: unavailable ({firefox.kind})")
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
    p.add_argument("--firefox-dir", help="Firefox config folder holding profiles.ini (default: every usual one)")


def add_install_options(p) -> None:
    # Install no longer refuses a running Firefox: still accepted, so old commands work.
    p.add_argument("--allow-running", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--no-autoconfig", action="store_true", help="profile layer only (no root needed)")
    p.add_argument("--firefox-version", help="Firefox version (default: read from the install directory)")
    p.add_argument("--features-dir", help="feature folders (default: shipped features)")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="firefox_custom")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("install", help="apply each configured profile's config (the wizard if none yet)")
    p.add_argument("--config", help="TOML config to apply to the profiles and save as theirs")
    add_profile_options(p)
    add_install_options(p)
    p.set_defaults(func=install)
    p = sub.add_parser("configure", help="change a profile's config with the wizard, then install it")
    p.add_argument("--profile", help="'default', a profile name, or a profile folder path "
                   "(default: choose from a list)")
    p.add_argument("--install-dir", help="Firefox install directory (autoconfig layer)")
    p.add_argument("--firefox-dir", help="Firefox config folder holding profiles.ini (default: every usual one)")
    add_install_options(p)
    p.set_defaults(func=configure, config=None, all_profiles=False, interactive=False)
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
