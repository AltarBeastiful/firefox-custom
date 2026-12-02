"""Config loading: presets (`extends`), per-user config directory, feature folders."""
import json
import os
import sys
import tomllib
from pathlib import Path

BUILTIN_PRESETS = Path(__file__).resolve().parent.parent / "presets"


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


def feature_search_dirs(config: dict, config_path: Path, core: Path) -> list:
    """Where feature folders are looked up, in priority order."""
    dirs = []
    for d in config.get("feature_dirs", []):
        p = Path(d).expanduser()
        dirs.append(p if p.is_absolute() else config_path.parent / p)
    return dirs + [user_config_dir() / "features", core]


def pref_line(key: str, value) -> str:
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, (int, str)):
        text = json.dumps(value)
    else:
        raise ConfigError(f"pref '{key}' must be a string, number or boolean")
    return f"user_pref({json.dumps(key)}, {text});"
