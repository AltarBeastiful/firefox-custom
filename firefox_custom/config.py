"""Config loading: presets (`extends`), per-user config directory, feature folders."""
import datetime
import json
import os
import re
import sys
import tomllib
from pathlib import Path

BUILTIN_PRESETS = Path(__file__).resolve().parent / "presets"


class ConfigError(Exception):
    pass


def user_config_dir() -> Path:
    """Per-user directory for private features and presets (FIREFOX_CUSTOM_CONFIG_DIR overrides)."""
    override = os.environ.get("FIREFOX_CUSTOM_CONFIG_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "firefox-custom"


def profiles_config_dir() -> Path:
    """Where each configured profile's config lives, one file per profile folder name."""
    return user_config_dir() / "profiles"


def profile_config_path(folder_name: str) -> Path:
    return profiles_config_dir() / f"{folder_name}.toml"


def configured_folders() -> list:
    """Folder names of the profiles that have a config, sorted."""
    folder = profiles_config_dir()
    return sorted(p.stem for p in folder.glob("*.toml") if p.is_file()) if folder.is_dir() else []


def saved_copy(data: dict, source: Path) -> dict:
    """`data` as a profile's own config: no `profile` key, `feature_dirs` absolute (from `source`'s folder)."""
    copy = {key: value for key, value in data.items() if key != "profile"}
    if "feature_dirs" in copy:
        copy["feature_dirs"] = [os.path.normpath(p) for p in feature_dirs(data, source)]
    return copy


def config_text(data: dict, header: str) -> str:
    return f"# {header}\n" + dump_toml(data)


def write_config(path: Path, text: str) -> None:
    """Write a config's text at `path`, keeping the previous file as `.bak`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.replace(path.with_name(path.name + ".bak"))
    path.write_text(text, encoding="utf-8")


_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")


def _toml_key(key: str) -> str:
    return key if _BARE_KEY.fullmatch(key) else _toml_string(key)


def _toml_string(text: str) -> str:
    return json.dumps(text, ensure_ascii=False).replace("\x7f", "\\u007f")


def toml_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return _toml_string(value)
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, list) and not any(isinstance(v, dict) for v in value):
        return "[" + ", ".join(toml_value(v) for v in value) + "]"
    raise ConfigError(f"cannot save the value {value!r} in a config")


def dump_toml(data: dict) -> str:
    """TOML text of a config: top-level values, then each table (nested as [a.b])."""
    lines = []

    def table(path: tuple, values: dict) -> None:
        plain = {k: v for k, v in values.items() if not isinstance(v, dict)}
        if path and (plain or not values):
            lines.extend(["", "[" + ".".join(_toml_key(k) for k in path) + "]"])
        lines.extend(f"{_toml_key(k)} = {toml_value(v)}" for k, v in plain.items())
        for key, value in values.items():
            if isinstance(value, dict):
                table((*path, key), value)

    table((), data)
    return "\n".join(lines).lstrip("\n") + "\n"


def _read(path: Path, what: str) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"cannot read {what} {path}: {e}")


def _find_preset(name: str) -> Path:
    for base in (user_config_dir() / "presets", BUILTIN_PRESETS):
        path = base / f"{name}.toml"
        if path.is_file():
            return path
    raise ConfigError(f"unknown preset '{name}' (looked in {user_config_dir() / 'presets'} "
                      f"and {BUILTIN_PRESETS})")


def resolve_features(data: dict, chain=()) -> dict:
    """Feature on/off table of a config or preset, with its `extends` preset underneath."""
    return _resolve(data, chain, "features")


def resolve_options(data: dict) -> dict:
    """Option values per feature ({feature: {option: value}}), presets underneath."""
    return _resolve(data, (), "options")


def _resolve(data: dict, chain: tuple, table: str) -> dict:
    merged = {}
    name = data.get("extends")
    if name is not None:
        if not isinstance(name, str):
            raise ConfigError("'extends' must be a preset name")
        if name in chain:
            raise ConfigError(f"preset cycle: {' -> '.join((*chain, name))}")
        merge_table(merged, _resolve(_read(_find_preset(name), f"preset '{name}'"), (*chain, name), table))
    merge_table(merged, data.get(table, {}))
    return merged


def merge_table(base: dict, over: dict) -> None:
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            base[key] = {**base[key], **value}
        else:
            base[key] = value


def feature_dirs(config: dict, config_path: Path) -> list:
    """The config's `feature_dirs`, relative ones taken from the config file's folder."""
    dirs = config.get("feature_dirs", [])
    if not isinstance(dirs, list) or not all(isinstance(d, str) for d in dirs):
        raise ConfigError("'feature_dirs' must be a list of folder paths")
    found = []
    for d in dirs:
        p = Path(d).expanduser()
        found.append(p if p.is_absolute() else config_path.parent / p)
    return found


def feature_search_dirs(config: dict, config_path: Path, core: Path) -> list:
    """Where feature folders are looked up, in priority order."""
    return feature_dirs(config, config_path) + [user_config_dir() / "features", core]


def pref_line(key: str, value) -> str:
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, (int, str)):
        text = json.dumps(value)
    else:
        raise ConfigError(f"pref '{key}' must be a string, number or boolean")
    return f"user_pref({json.dumps(key)}, {text});"
