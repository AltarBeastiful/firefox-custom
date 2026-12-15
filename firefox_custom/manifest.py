"""Feature manifest loading and validation."""
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .assets import ASSETS

CATEGORIES = {"tabs", "menus", "address bar", "toolbar", "colors", "keyboard", "new tab", "privacy", "startup"}
PLATFORMS = {"linux", "windows", "macos"}
# Keyboard layouts a feature may be specific to (optional `layout` manifest field).
LAYOUTS = {"azerty"}

# field name -> expected type
REQUIRED = {
    "id": str, "title": str, "description": str, "category": str,
    "platforms": list, "root": bool,
    "tested_versions": list, "requires": list, "conflicts": list,
}


# tested_versions entries: "161" or "161.0" (that major version), "160-165" (inclusive major range)
VERSION_ENTRY = re.compile(r"^\d+(\.\d+)*$|^\d+-\d+$")


def tested_covers(tested: list, version: str) -> bool:
    """True when the Firefox `version` falls inside one of the `tested_versions` entries."""
    try:
        major = int(version.split(".")[0])
    except ValueError:
        return False
    for entry in tested:
        low, _, high = entry.partition("-")
        if int(low.split(".")[0]) <= major <= int(high or low.split(".")[0]):
            return True
    return False


class ManifestError(Exception):
    pass


@dataclass
class Feature:
    id: str
    folder: Path
    manifest: dict


def choice_folder(folder: Path, option: str, choice: str) -> Path:
    """Where the payload files of one enum option choice live."""
    return folder / "options" / option / choice


def load_feature(folder: Path) -> Feature:
    path = folder / "manifest.toml"
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ManifestError(f"{folder.name}: missing manifest.toml")
    except tomllib.TOMLDecodeError as e:
        raise ManifestError(f"{folder.name}: manifest.toml is not valid TOML: {e}")
    for field, typ in REQUIRED.items():
        if field not in data:
            raise ManifestError(f"{folder.name}: manifest is missing required field '{field}'")
        if not isinstance(data[field], typ):
            raise ManifestError(f"{folder.name}: field '{field}' must be of type {typ.__name__}")
    if data["id"] != folder.name:
        raise ManifestError(f"{folder.name}: id '{data['id']}' must match the folder name")
    if data["category"] not in CATEGORIES:
        raise ManifestError(f"{folder.name}: unknown category '{data['category']}'")
    bad = set(data["platforms"]) - PLATFORMS
    if bad:
        raise ManifestError(f"{folder.name}: unknown platform(s) {sorted(bad)}")
    if "layout" in data and data["layout"] not in LAYOUTS:
        raise ManifestError(f"{folder.name}: field 'layout' must be one of {', '.join(sorted(LAYOUTS))}")
    for entry in data["tested_versions"]:
        if not isinstance(entry, str) or not VERSION_ENTRY.match(entry):
            raise ManifestError(f"{folder.name}: tested_versions entry {entry!r} must be a major "
                                "version like \"161\" or \"161.0\", or a range like \"160-165\"")
    assets = data.get("assets", [])
    if not isinstance(assets, list) or any(a not in ASSETS for a in assets):
        raise ManifestError(f"{folder.name}: field 'assets' must list known assets ({', '.join(ASSETS)})")
    if "options" in data and not isinstance(data["options"], dict):
        raise ManifestError(f"{folder.name}: field 'options' must be a table")
    for name, opt in data.get("options", {}).items():
        check_option(folder, name, opt)
    scripts = [folder / "autoconfig.js"]
    scripts += [choice_folder(folder, name, choice) / "autoconfig.js"
                for name, opt in data.get("options", {}).items() if opt["type"] == "enum"
                for choice in opt["choices"]]
    scripted = any(path.exists() for path in scripts)
    for path in (p for p in scripts if p.exists()):
        text = path.read_text(encoding="utf-8")
        for name in data.get("options", {}):
            if "{{" + name + "}}" in text:
                placeholder = "{{" + name + "}}"
                raise ManifestError(f"{folder.name}: {path.relative_to(folder).as_posix()} uses "
                                    f"{placeholder}; a script reads option values from prefs: "
                                    f"firefox-custom.{data['id']}.{name}")
    if data["root"] != scripted:
        raise ManifestError(f"{folder.name}: field 'root' must be {str(scripted).lower()}: "
                            f"the feature has {'an' if scripted else 'no'} autoconfig.js")
    return Feature(id=data["id"], folder=folder, manifest=data)


OPTION_TYPES = {"enum": str, "number": (int, float), "string": str}


def option_value_error(opt: dict, value):
    """Why `value` is not valid for option declaration `opt`, or None."""
    kind = opt["type"]
    ok = isinstance(value, OPTION_TYPES[kind]) and not isinstance(value, bool)
    # nan compares false with everything and the bounds are finite, so this refuses inf and nan too
    if kind == "number" and not (ok and opt["min"] <= value <= opt["max"]):
        shown = str(value).lower() if isinstance(value, bool) else repr(value)
        return f"must be a number from {opt['min']} to {opt['max']}, not {shown}"
    if not ok:
        return f"must be a {kind}"
    if kind == "enum" and value not in opt["choices"]:
        return f"'{value}' is not one of {', '.join(opt['choices'])}"
    if isinstance(value, str) and "\n" in value:
        return "must be a single line"
    if kind == "string" and "pattern" in opt and not re.fullmatch(opt["pattern"], value):
        return f"'{value}' is not valid: {opt.get('pattern_hint') or 'it must match ' + opt['pattern']}"
    return None


def check_option(folder: Path, name: str, opt) -> None:
    where = f"{folder.name}: option '{name}'"
    if not isinstance(opt, dict) or opt.get("type") not in OPTION_TYPES:
        raise ManifestError(f"{where} needs a type of enum, number or string")
    description = opt.get("description")
    if not isinstance(description, str) or not description.strip():
        raise ManifestError(f"{where} needs a 'description'")
    if not isinstance(opt.get("advanced", False), bool):
        raise ManifestError(f"{where}: 'advanced' must be true or false")
    if opt["type"] == "number":
        bounds = [opt.get("min"), opt.get("max")]
        finite = all(isinstance(b, (int, float)) and not isinstance(b, bool)
                     and float("-inf") < b < float("inf") for b in bounds)
        if not finite or bounds[0] > bounds[1]:
            raise ManifestError(f"{where} needs finite numbers 'min' and 'max', min not above max")
    if "pattern" in opt:
        ok = opt["type"] == "string" and isinstance(opt["pattern"], str)
        if ok:
            try:
                re.compile(opt["pattern"])
            except re.error:
                ok = False
        if not ok:
            raise ManifestError(f"{where}: 'pattern' must be a regular expression, on a string option")
    if opt["type"] == "enum":
        choices = opt.get("choices")
        if not isinstance(choices, list) or not choices or not all(isinstance(c, str) for c in choices):
            raise ManifestError(f"{where} needs a non-empty list of 'choices'")
