"""Interactive wizard: choose features, options and root steps; returns the config."""
import sys
import tomllib
from pathlib import Path

from .config import ConfigError, feature_search_dirs, resolve_features, resolve_options
from .manifest import load_feature, option_value_error

EXTENSIONS = Path(__file__).resolve().parent / "data" / "extensions.toml"


def load_extensions() -> list:
    return tomllib.loads(EXTENSIONS.read_text(encoding="utf-8")).get("extension", [])


def ask(prompt: str) -> str:
    print(prompt, end="", flush=True)
    answer = sys.stdin.readline()
    if not answer:
        print()
    return answer.strip()


def available_features(search: list, platform: str) -> list:
    """Manifests of every feature folder found, supported on this platform, by category then id."""
    found = {}
    for base in reversed(search):
        if base.is_dir():
            for folder in sorted(p for p in base.iterdir() if p.is_dir()):
                found[folder.name] = load_feature(folder).manifest
    shown = [m for m in found.values() if platform in m["platforms"]]
    return sorted(shown, key=lambda m: (m["category"], m["id"]))


def show_features(manifests: list, selected: set) -> None:
    print("Features (grouped by category). [x] = enabled:")
    n, category = 0, None
    for m in manifests:
        n += 1
        if m["category"] != category:
            category = m["category"]
            print(f"\n{category}")
        flags = (" (needs root)" if m["root"] else "") + (
            f" (for {m['layout']} keyboards)" if "layout" in m else "")
        print(f"  {n:2}  [{'x' if m['id'] in selected else ' '}] {m['id']}{flags}")
        print(f"        {m['description']}")


def toggle(manifests: list, selected: set, answer: str) -> None:
    ids = [m["id"] for m in manifests]
    for token in answer.replace(",", " ").split():
        if token.isdigit() and 1 <= int(token) <= len(ids):
            token = ids[int(token) - 1]
        if token not in ids:
            raise ConfigError(f"unknown feature '{token}' (use a number or an id from the list)")
        selected.symmetric_difference_update({token})


def ask_option(fid: str, name: str, opt: dict, current):
    """The answer to one option, or `current` (None: not set anywhere) on Enter."""
    if opt["type"] == "enum":
        shown = ", ".join(opt["choices"])
    elif opt["type"] == "number":
        shown = f"{opt['min']} to {opt['max']}"
    else:
        shown = opt["type"]
    print(f"  {fid}: {opt['description']}")
    answer = ask(f"    {name} ({shown}) [{'not set' if current is None else current}]: ")
    if not answer:
        return current
    value = answer
    if opt["type"] == "number":
        for number in (int, float):
            try:
                value = number(answer)
                break
            except ValueError:
                pass
    problem = option_value_error(opt, value)
    if problem:
        raise ConfigError(f"feature {fid}, option '{name}': {problem}")
    return value


def show_root_explanation(root_ids: list) -> None:
    print("\nAutoconfig steps")
    print("  Some features need a file written next to Firefox's program files, which needs")
    print("  root (sudo) access: " + ", ".join(root_ids) + ".")
    print("  They are enabled by default for the full experience. Say no for a profile-only")
    print("  install that writes nothing outside your profile.")


def show_extensions() -> None:
    print("\nRecommended extensions (not installed by this tool)")
    for ext in load_extensions():
        tag = " [optional]" if ext.get("optional") else ""
        print(f"  {ext['name']}{tag}: {ext['description']}")
        print(f"      Firefox: {ext['firefox_url']}")
        print(f"      Chrome equivalent: {ext['chrome_equivalent']}"
              + (f" {ext['chrome_url']}" if ext.get("chrome_url") else ""))
        if ext.get("note"):
            print(f"      {ext['note']}")


NEW_CONFIG = {"extends": "chrome-parity"}


def run(features_dir: Path, platform: str, current: dict, source: Path) -> dict:
    """Ask about features, options and root steps, starting from the `current` config; return the
    new config, which keeps what is not asked and lists only differences from its preset
    (raises ConfigError on bad answers). Relative `feature_dirs` are taken from `source`'s folder.
    """
    for key in ("features", "options"):
        table = current.get(key, {})
        if not isinstance(table, dict) or (key == "options" and
                                           not all(isinstance(t, dict) for t in table.values())):
            raise ConfigError(f"'{key}' in {source} must be a table of tables" if key == "options"
                              else f"'features' in {source} must be a table")
    search = feature_search_dirs(current, source, features_dir)
    manifests = available_features(search, platform)
    on = resolve_features(current)
    selected = {m["id"] for m in manifests if on.get(m["id"])}
    show_features(manifests, selected)
    toggle(manifests, selected, ask("\nToggle features by number or id (space separated), Enter to keep: "))
    chosen = [m for m in manifests if m["id"] in selected]
    values = resolve_options(current)
    asked = {m["id"]: {name: opt for name, opt in m.get("options", {}).items() if not opt.get("advanced")}
             for m in chosen}
    if any(asked.values()):
        print("\nOptions (Enter keeps the value in brackets)")
    answers = {}
    for fid, declared in asked.items():
        now = values.get(fid, {})
        answers[fid] = {name: ask_option(fid, name, opt, now.get(name)) for name, opt in declared.items()}
    root_ids = [m["id"] for m in chosen if m["root"]]
    autoconfig = current.get("autoconfig", True) is not False
    if root_ids:
        show_root_explanation(root_ids)
        default = "Y/n" if autoconfig else "y/N"
        answer = ask(f"Apply the autoconfig steps (needs root)? [{default}]: ").lower()
        if answer:
            autoconfig = answer not in ("n", "no")
    features = dict(current.get("features", {}))
    features.update({m["id"]: m["id"] in selected for m in manifests})
    options = {fid: dict(table) for fid, table in current.get("options", {}).items()}
    for fid, table in answers.items():
        options.setdefault(fid, {}).update({k: v for k, v in table.items() if v is not None})
    return differences(current, features, options, autoconfig)


def differences(current: dict, features: dict, options: dict, autoconfig: bool) -> dict:
    """`current` with these features, options and autoconfig, keeping only what its preset does not say."""
    preset = {"extends": current["extends"]} if "extends" in current else {}
    preset_on, preset_values = resolve_features(preset), resolve_options(preset)
    config = {k: v for k, v in current.items() if k not in ("features", "options", "autoconfig")}
    if not autoconfig:
        config["autoconfig"] = False
    features = {fid: on for fid, on in features.items() if not same(on, preset_on.get(fid, False))}
    if features:
        config["features"] = features
    kept = {}
    for fid, table in options.items():
        given = preset_values.get(fid, {})
        table = {name: v for name, v in table.items() if name not in given or not same(given[name], v)}
        if table:
            kept[fid] = table
    if kept:
        config["options"] = kept
    return config


def same(a, b) -> bool:
    """Equal and of the same type (in TOML, true is not 1 and 2.0 is not 2)."""
    return type(a) is type(b) and a == b
