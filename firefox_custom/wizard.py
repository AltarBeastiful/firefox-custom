"""Interactive wizard: choose features, options, root steps and profile, then write a config."""
import json
import sys
import tomllib
from pathlib import Path

from .config import ConfigError, feature_search_dirs, resolve_features, resolve_options, user_config_dir
from .manifest import load_feature, option_value_error

EXTENSIONS = Path(__file__).resolve().parent / "data" / "extensions.toml"


def load_extensions() -> list:
    return tomllib.loads(EXTENSIONS.read_text(encoding="utf-8")).get("extension", [])


def default_config_path() -> Path:
    return user_config_dir() / "config.toml"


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


def toml_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return json.dumps(value) if isinstance(value, str) else repr(value)


def render_config(features: dict, options: dict, profile: str, autoconfig: bool) -> str:
    lines = ["# Written by the firefox-custom wizard. Re-run with: install --config <this file>",
             'extends = "chrome-parity"', f"profile = {toml_value(profile)}",
             f"autoconfig = {toml_value(autoconfig)}", "", "[features]"]
    lines += [f'{fid} = {toml_value(on)}' for fid, on in features.items()]
    for fid, values in options.items():
        lines += ["", f"[options.{fid}]"] + [f"{n} = {toml_value(v)}" for n, v in values.items()]
    return "\n".join(lines) + "\n"


def run(args, features_dir: Path, platform: str, choose_profile, config_path: Path):
    """Ask everything, write the config, return its path (raises ConfigError on bad answers)."""
    search = feature_search_dirs({}, Path.cwd(), features_dir)
    manifests = available_features(search, platform)
    preset = {"extends": "chrome-parity"}
    on = resolve_features(preset)
    selected = {m["id"] for m in manifests if on.get(m["id"])}
    show_features(manifests, selected)
    toggle(manifests, selected, ask("\nToggle features by number or id (space separated), Enter to keep: "))
    chosen = [m for m in manifests if m["id"] in selected]
    preset_options = resolve_options(preset)
    asked = {m["id"]: {name: opt for name, opt in m.get("options", {}).items() if not opt.get("advanced")}
             for m in chosen}
    if any(asked.values()):
        print("\nOptions (Enter keeps the value in brackets)")
    options = {}
    for fid, declared in asked.items():
        current = preset_options.get(fid, {})
        answers = {name: ask_option(fid, name, opt, current.get(name)) for name, opt in declared.items()}
        answers = {name: value for name, value in answers.items() if value is not None}
        if answers:
            options[fid] = answers
    root_ids = [m["id"] for m in chosen if m["root"]]
    autoconfig = True
    if root_ids:
        show_root_explanation(root_ids)
        autoconfig = ask("Apply the autoconfig steps (needs root)? [Y/n]: ").lower() not in ("n", "no")
    profile = args.profile or choose_profile()
    text = render_config({m["id"]: m["id"] in selected for m in manifests}, options, profile, autoconfig)
    if config_path.exists():
        config_path.replace(config_path.with_name(config_path.name + ".bak"))
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(text, encoding="utf-8")
    print(f"\nWrote {config_path}")
    show_extensions()
    return config_path
