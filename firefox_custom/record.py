"""What is installed into a profile: apply, remove and inspect, through the profile's record.

The record (`firefox-custom.json` in the profile) says what was installed and how to undo it:
the features and their option values, the files we changed as they were before, the Firefox
install, and whether the scripts reached its `mozilla.cfg`. Choosing the features is done
elsewhere and handed in as a Plan.
"""
import hashlib
import json
import os
import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from . import __version__
from . import assets as ff_assets
from . import profiles as ff_profiles
from . import system

FORMAT = 1
RECORD_NAME = "firefox-custom.json"
BACKUPS = "firefox-custom-backups"
BEGIN = "// BEGIN firefox-custom (managed block, do not edit)"
END = "// END firefox-custom"
CSS_BEGIN = "/* BEGIN firefox-custom (managed block, do not edit) */"
CSS_END = "/* END firefox-custom */"
PREF_NAME_RE = re.compile(r'^\s*user_pref\(\s*"((?:[^"\\]|\\.)*)"\s*,', re.M)
MANAGED_BLOCKS = {"user.js": (BEGIN, END), "chrome/userChrome.css": (CSS_BEGIN, CSS_END)}
OLD_VERSION_ADVICE = "run `uvx firefox-custom@0.3.0 uninstall --all-profiles` first"


class RecordError(Exception):
    """A record or an install this version cannot work with; nothing was written."""


@dataclass
class Plan:
    """What an install writes into a profile."""
    features: dict = field(default_factory=dict)    # feature id -> option values
    pref_lines: list = field(default_factory=list)
    css: list = field(default_factory=list)
    keys: dict = field(default_factory=dict)
    scripts: list = field(default_factory=list)     # (feature id, autoconfig JS)
    assets: list = field(default_factory=list)      # generated asset names (user data directory)


@dataclass
class Record:
    """What `inspect` reports about a profile."""
    version: str
    features: dict
    firefox: system.Install | None
    scripts_in_cfg: bool


# ---- reading the record

def _record_path(profile: Path) -> Path:
    return profile / RECORD_NAME


def _load(profile: Path) -> dict | None:
    path = _record_path(profile)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise RecordError(f"cannot read {path}: {e}")
    fmt = data.get("format") if isinstance(data, dict) else None
    if not isinstance(fmt, int):
        raise RecordError(f"{path} has no format number")
    if fmt > FORMAT:
        raise RecordError(f"{path} was written by a newer firefox-custom (record format {fmt}, "
                          f"this version reads {FORMAT}); upgrade firefox-custom")
    return data


def _firefox_of(data: dict) -> system.Install | None:
    ff = data.get("firefox")
    if not ff:
        return None
    return system.Install(Path(ff["path"]), ff["kind"], Path(ff["config_dir"]))


def inspect(profile: Path) -> Record | None:
    """The profile's record, or None when nothing is installed."""
    data = _load(profile)
    if data is None:
        return None
    return Record(data.get("version", "?"), data.get("features", {}), _firefox_of(data),
                  data.get("scripts_in_cfg", False))


def is_customized(profile: Path) -> bool:
    """True when the profile's record lists features (a record kept only to clean prefs.js does not)."""
    try:
        data = _load(profile)
    except RecordError:
        return True
    return bool(data and data.get("features"))


@dataclass
class Problem:
    """Something on disk that does not match the record, and what to run about it."""
    what: str
    fix: str = "run `firefox-custom install`"


@dataclass
class Health:
    """What `check` finds on disk for a profile."""
    running: list[str] = field(default_factory=list)       # root features whose script runs in it
    switched_off: list[str] = field(default_factory=list)  # root features it left off (no autoconfig)
    problems: list[Problem] = field(default_factory=list)


def check(profile: Path, firefox: system.Install | None, scripts: dict) -> Health:
    """Compare the profile's record with the files on disk.

    `firefox` is the Firefox install the profile runs with; `scripts` maps each recorded
    feature with a script to this version's text of it.
    """
    data = _load(profile) or {}
    health = Health()
    for name, written in data.get("blocks", {}).items():
        on_disk = _block_hash(profile, name)
        if on_disk != written:
            health.problems.append(Problem(f"the managed block of {profile / name} was "
                                           f"{'removed' if on_disk is None else 'edited'} by hand"))
    switched_on = [fid for fid in data.get("switched_on", []) if fid in scripts]
    if "switched_on" in data:   # records written before feature switches do not say
        health.switched_off = [fid for fid in scripts if fid not in switched_on]
    if not switched_on:
        return health
    stopped = _why_scripts_cannot_run(firefox, data)
    if stopped is not None:
        health.problems.append(stopped)
        return health
    _, user_block, _ = split_block(_read_text(profile / "user.js") or "")
    cfg_now = dict(system.cfg_scripts(_read_text(firefox.cfg) or ""))
    for fid in switched_on:
        if fid not in cfg_now:
            health.problems.append(Problem(f"the script of {fid} is not in {firefox.cfg}; "
                                           "it is not running"))
            continue
        if cfg_now[fid].rstrip("\n") != _behind_switch(fid, scripts[fid]):
            health.problems.append(Problem(f"the script of {fid} in {firefox.cfg} "
                                           "differs from this version's"))
        if _switch_line(fid, True) in (user_block or ""):
            health.running.append(fid)
    return health


def _block_hash(profile: Path, name: str) -> str | None:
    """A hash of the managed block of a profile file, None when it has none."""
    path = profile / name
    text = _read_text(path) if path.is_file() else None
    _, block, _ = split_block(text or "", *MANAGED_BLOCKS[name])
    if block is None:
        return None
    return hashlib.sha256(block.replace("\r\n", "\n").strip().encode("utf-8")).hexdigest()


def _block_hashes(profile: Path) -> dict:
    """The hash of each managed block the profile's files hold (one that cannot be read is left out)."""
    hashes = {}
    for name in MANAGED_BLOCKS:
        try:
            found = _block_hash(profile, name)
        except OSError:
            continue
        if found is not None:
            hashes[name] = found
    return hashes


def _why_scripts_cannot_run(firefox: system.Install | None, data: dict) -> Problem | None:
    """Why Firefox does not load our mozilla.cfg for the profile, or None when it does."""
    if firefox is None:
        return Problem("no Firefox install found; root features are not running",
                       "run `firefox-custom install --install-dir <Firefox folder>`")
    if not firefox.supports_autoconfig:
        return Problem(f"{firefox.kind} Firefox gets the profile features only; root features are not running",
                       "use Firefox from mozilla.org or your distribution's package to run them")
    if not data.get("scripts_in_cfg"):
        return Problem(f"the scripts of the root features did not reach {firefox.cfg} "
                       "(the step that writes next to Firefox failed); root features are not running")
    for path in (firefox.cfg, firefox.loader):
        if not path.exists():
            return Problem(f"{path} is missing (a Firefox update removes it); "
                           "root features are not running")
        if not system.is_ours(path):
            return Problem(f"{path} was not written by firefox-custom; root features are not running",
                           f"move {path} away, then run `firefox-custom install`")
    return None


# ---- which Firefox install a profile uses

def firefox_install(profile: Path, install_dir: Path | None = None) -> system.Install | None:
    """`install_dir`, else the profile's last Firefox (compatibility.ini), else the snap or
    flatpak whose folder holds the profile, else the usual places."""
    platform = system.current_platform()
    if install_dir is not None:
        return system.detect_install(install_dir, platform)
    last = _last_platform_dir(profile)
    if last is not None:
        return system.detect_install(last, platform)
    packaged = system.packaged_install_dir(profile)
    if packaged is not None:
        return system.detect_install(packaged, platform)
    return system.detect_install(None, platform)


def current_firefox(profile: Path, install_dir: Path | None = None) -> system.Install | None:
    """The Firefox install the profile runs with: `install_dir`, else its last Firefox
    (compatibility.ini), else the one its record names, else the usual places."""
    if install_dir is None and _last_platform_dir(profile) is None:
        found = inspect(profile)
        if found is not None and found.firefox is not None:
            return found.firefox
    return firefox_install(profile, install_dir)


def _last_platform_dir(profile: Path) -> Path | None:
    path = ff_profiles.last_platform_dir(profile)
    if path is None:
        return None
    # A snap or flatpak path is enough to know autoconfig is unavailable, even once that
    # revision is gone (the flatpak's /app is only there inside it).
    if path.is_dir() or system.install_kind(path, system.current_platform()) in system.NO_AUTOCONFIG:
        return path
    return None


# ---- v0.3.0 installs

def old_installs(profiles: list, installs: list) -> list:
    """What a v0.3.0 install left: profiles with a managed block and no record, old mozilla.cfg files."""
    found, seen = [], set()
    for profile in profiles:
        key = profile.resolve()
        if key in seen:
            continue
        seen.add(key)
        user_js = _read_text(profile / "user.js") or ""
        if BEGIN in user_js and not _record_path(profile).exists():
            found.append(f"profile {profile}: a managed block in user.js and no {RECORD_NAME}")
    for install in installs:
        if install is None or install.cfg in seen:
            continue
        seen.add(install.cfg)
        if system.is_ours(install.cfg) and not system.has_format_line(install.cfg):
            found.append(f"{install.cfg}: no format line")
    return found


def check_old_installs(profiles: list, installs: list) -> None:
    found = old_installs(profiles, installs)
    if found:
        listing = "\n".join(f"  {line}" for line in found)
        raise RecordError(f"found an install made by firefox-custom 0.3.0:\n{listing}\n{OLD_VERSION_ADVICE}")


# ---- writing files

def _read_text(path: Path) -> str | None:
    return path.read_text(encoding="utf-8") if path.exists() else None


def _write_atomic(path: Path, data: bytes) -> None:
    """Write through a temporary file and a rename, so the file is never half written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.firefox-custom-tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def backup(profile: Path, path: Path) -> Path:
    """Copy a file about to change into a timestamped backup folder of the profile."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    root = profile / BACKUPS
    folder, n = root / stamp, 1
    while folder.exists():
        n += 1
        folder = root / f"{stamp}-{n}"
    folder.mkdir(parents=True)
    copy = folder / path.name
    copy.write_bytes(path.read_bytes())
    return copy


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


def _merge_block(old: str | None, lines: list, begin: str, end: str) -> str | None:
    """Put `lines` in the managed block of `old` (None result = nothing left)."""
    before, old_block, after = split_block(old or "", begin, end)
    rest = before + after
    if not lines:
        return rest if rest.strip() else None
    block = "\n".join([begin, *lines, end]) + "\n"
    if old_block is not None:
        return before + block + after
    return rest + ("\n" if rest and not rest.endswith("\n") else "") + block


class _Profile:
    """One profile being changed, with the restore part of its record in hand."""

    def __init__(self, profile: Path, data: dict):
        self.path = profile
        self.restore = data.setdefault("restore", {})
        self.files = self.restore.setdefault("files", {})   # each file we changed, as first seen

    def note_original(self, path: Path, old: str | None, copy: Path | None) -> None:
        key = path.relative_to(self.path).as_posix()
        if key in self.files or (path.name == "customKeys.json" and self.restore.get("keys")):
            return
        self.files[key] = copy.relative_to(self.path).as_posix() if copy else None

    def write(self, path: Path, new_text: str | None) -> None:
        """Write (or delete, if None) a profile file, backing up first; no-op when unchanged."""
        old = _read_text(path)
        if new_text == old:
            return
        copy = backup(self.path, path) if old is not None else None
        self.note_original(path, old, copy)
        if new_text is None:
            path.unlink()
        else:
            _write_atomic(path, new_text.encode("utf-8"))

    def apply_files(self, plan: Plan) -> None:
        user_js = self.path / "user.js"
        self.write(user_js, _merge_block(_read_text(user_js), plan.pref_lines, BEGIN, END))
        css = self.path / "chrome" / "userChrome.css"
        self.write(css, _merge_block(_read_text(css), plan.css, CSS_BEGIN, CSS_END))
        self.apply_keys(plan.keys)
        self.note_prefs(plan.pref_lines)

    def apply_keys(self, new_keys: dict) -> None:
        """Merge custom shortcuts into customKeys.json, remembering what to undo."""
        path = self.path / "customKeys.json"
        text = _read_text(path)
        keys_restore = self.restore.get("keys") or {}
        if not new_keys and not keys_restore:
            return
        data = json.loads(text) if text else {}
        created = keys_restore.get("created", text is None)
        for key, (had, prev) in keys_restore.get("added", {}).items():
            if had:
                data[key] = prev
            else:
                data.pop(key, None)
        added = {}
        for key, value in new_keys.items():
            added[key] = [key in data, data.get(key)]
            data[key] = value
        self.write(path, json.dumps(data, indent=2) + "\n" if (data or not created) else None)
        if added:
            self.restore["keys"] = {"created": created, "added": added}
        else:
            self.restore.pop("keys", None)

    def note_prefs(self, pref_lines: list) -> None:
        """Remember, for each pref name we set, its line in prefs.js before we first set it."""
        prefs = self.restore.setdefault("prefs", {})
        current = _prefs_js_lines(_read_text(self.path / "prefs.js") or "")
        for name in PREF_NAME_RE.findall("\n".join(pref_lines)):
            if name not in prefs:
                prefs[name] = current.get(name)

    def restore_originals(self) -> None:
        """Put back files we replaced or deleted, unless the user changed them since."""
        for key, saved in self.files.items():
            path = self.path / key
            if saved is None:
                if path.parent != self.path and path.parent.is_dir() and not any(path.parent.iterdir()):
                    path.parent.rmdir()
                continue
            saved_path = self.path / saved
            if not saved_path.exists():
                continue
            original = saved_path.read_bytes()
            current = path.read_bytes() if path.exists() else None
            if current is None or _same_content(current, original, path.name):
                _write_atomic(path, original)

    def clean_prefs_js(self) -> None:
        """Take our pref names out of prefs.js, putting back the lines they had before."""
        prefs = self.restore.get("prefs", {})
        path = self.path / "prefs.js"
        text = _read_text(path)
        if not prefs or text is None:
            return
        kept = [line for line in text.splitlines()
                if (m := PREF_NAME_RE.match(line)) is None or m[1] not in prefs]
        kept += [line for line in prefs.values() if line]
        new_text = "\n".join(kept) + "\n"
        if new_text != text:
            backup(self.path, path)
            _write_atomic(path, new_text.encode("utf-8"))


def _prefs_js_lines(text: str) -> dict:
    lines = {}
    for line in text.splitlines():
        m = PREF_NAME_RE.match(line)
        if m:
            lines[m[1]] = line
    return lines


def _same_content(current: bytes, original: bytes, name: str) -> bool:
    a, b = current.decode("utf-8", "replace"), original.decode("utf-8", "replace")
    if name.endswith(".json"):
        try:
            return json.loads(a) == json.loads(b)
        except json.JSONDecodeError:
            pass
    return a.strip() == b.strip()


def _save(profile: Path, data: dict) -> None:
    text = json.dumps(data, indent=2, sort_keys=True) + "\n"
    if _read_text(_record_path(profile)) != text:
        _write_atomic(_record_path(profile), text.encode("utf-8"))


# ---- shared files (mozilla.cfg, its loader, generated assets)
#
# They are shared by the profiles of this OS user (`others` below: the profiles listed in its
# profiles.ini, the one being changed left out). An install adds to them and never takes away
# what another profile may use; they are removed with the last customized profile.

def _wanted_by(others: list) -> list:
    """Asset names the records of `others` still want (all of them, for a record we cannot read)."""
    names = []
    for other in others:
        try:
            data = _load(other)
        except RecordError:
            data = {"features": True, "assets": list(ff_assets.ASSETS)}
        if data and data.get("features"):
            names += data.get("assets", [])
    return names


def _apply_shared_assets(names: list, others: list, profile: Path) -> None:
    """Generate the assets `names` and those `others` want; remove the rest of ours."""
    wanted = list(dict.fromkeys([*names, *_wanted_by(others)]))
    ff_assets.apply(wanted, lambda path: backup(profile, path))


def _add_scripts(firefox: system.Install | None, scripts: list, profile: Path) -> bool:
    """Add or replace `scripts` in mozilla.cfg, keeping the others; True when they are in it."""
    if not scripts:
        return True
    if firefox is None:
        system.warn("no Firefox install directory found; root features skipped (pass --install-dir)")
        return False
    if not firefox.supports_autoconfig:
        system.warn(f"{firefox.kind} Firefox gets the profile features only: root features skipped "
                    "(they run with Firefox from mozilla.org or your distribution's package)")
        return False
    for path in (firefox.cfg, firefox.loader):
        if path.exists() and not system.is_ours(path):
            system.warn(f"{path} exists and is not ours; root features skipped")
            return False
    kept = system.cfg_scripts(_read_text(firefox.cfg) or "")
    switched = [(fid, _behind_switch(fid, js)) for fid, js in scripts]
    targets = {firefox.cfg: system.render_cfg(system.merge_scripts(kept, switched)),
               firefox.loader: system.LOADER}
    for path, text in targets.items():
        old = _read_text(path)
        if old == text:
            continue
        if old is not None:
            backup(profile, path)
        system.write_file(path, text)
    return True


def _remove_scripts(firefox: system.Install, profile: Path) -> None:
    """Remove mozilla.cfg and its loader, when they are ours."""
    if not firefox.supports_autoconfig:
        return
    for path in (firefox.cfg, firefox.loader):
        if path.exists() and system.is_ours(path):
            backup(profile, path)
            system.remove_file(path)


# ---- feature switches

def feature_pref(fid: str, name: str = "enabled") -> str:
    """A pref a root feature's script reads: its feature switch, or one of its option values."""
    return f"firefox-custom.{fid}.{name}"


def _switch_lines(plan: Plan, autoconfig: bool, switched_on: list) -> list:
    """The switch of each feature with a script, and its option values when it is on.

    The switches are false without `autoconfig`. A switch turned on by an earlier install and
    not in `plan` gets an explicit false: Firefox keeps a line removed from user.js in prefs.js.
    """
    switches = {fid: autoconfig for fid, _ in plan.scripts}
    for fid in switched_on:
        switches.setdefault(fid, False)
    lines = ["// feature switches and option values"] if switches else []
    for fid, on in switches.items():
        lines.append(_switch_line(fid, on))
        if on:
            lines += [f"user_pref({json.dumps(feature_pref(fid, name))}, {json.dumps(str(value))});"
                      for name, value in plan.features.get(fid, {}).items()]
    return lines


def _switch_line(fid: str, on: bool) -> str:
    return f"user_pref({json.dumps(feature_pref(fid))}, {'true' if on else 'false'});"


def _behind_switch(fid: str, js: str) -> str:
    """A script that runs only where its feature switch is true."""
    return (f"if (Services.prefs.getBoolPref({json.dumps(feature_pref(fid))}, false)) {{\n"
            f"{js.rstrip(chr(10))}\n}}")


# ---- the three operations

def apply(profile: Path, plan: Plan, firefox: system.Install | None, autoconfig: bool = True,
          others: list = ()) -> Record:
    """Install `plan` into `profile`, adding its scripts (only with `autoconfig`) and assets.

    `others` are the other profiles of this OS user: the assets their records want are kept.
    Profile files are written first and the record last, also when a step fails: if writing
    mozilla.cfg fails (system.PrivilegedCommandError, raised once the record is written), the
    record says the scripts are not in mozilla.cfg and a later apply finishes the job.
    """
    data = _load(profile) or {}
    changing = _Profile(profile, data)
    was_on = data.get("switched_on", [])
    switches = _switch_lines(plan, autoconfig, was_on)
    # Until user.js holds their false lines, the switches turned on before stay listed.
    switched_on = was_on
    in_cfg = False
    try:
        changing.apply_files(replace(plan, pref_lines=[*plan.pref_lines, *switches]))
        switched_on = list(dict.fromkeys(fid for fid, _ in plan.scripts)) if autoconfig else []
        _apply_shared_assets(plan.assets, others, profile)
        in_cfg = not plan.scripts
        if autoconfig:
            in_cfg = _add_scripts(firefox, plan.scripts, profile)
    finally:
        # What the managed blocks hold now, so `check` sees a block edited by hand.
        data["blocks"] = _block_hashes(profile)
        # Saved even when a step failed, so a re-run knows this profile and finishes the job.
        data.update({
            "format": FORMAT,
            "version": __version__,
            "features": plan.features,
            "assets": plan.assets,
            "firefox": firefox and {"path": str(firefox.path), "kind": firefox.kind,
                                    "config_dir": str(firefox.config_dir)},
            "scripts_in_cfg": in_cfg,
            "switched_on": switched_on,
        })
        _save(profile, data)
    found = inspect(profile)
    assert found is not None
    return found


def remove(profile: Path, firefox: system.Install | None, others: list = (), clean_prefs: bool = True) -> None:
    """Undo what was installed into `profile`.

    `others` are the other profiles of this OS user. Assets no record of theirs wants are
    removed; mozilla.cfg and its loader go once none of them is customized, from `firefox` and
    from the Firefox install each of them last ran with.
    Our pref names are taken out of prefs.js only with `clean_prefs` (Firefox must be closed);
    otherwise a record with no features keeps what is needed to do it on a later remove.
    """
    data = _load(profile) or {}
    changing = _Profile(profile, data)
    changing.apply_files(Plan())
    changing.restore_originals()
    prefs = changing.restore.get("prefs")
    if clean_prefs:
        changing.clean_prefs_js()
    elif prefs:
        system.warn("Firefox is running: its prefs.js still holds the prefs firefox-custom set; "
                    "run uninstall again with Firefox closed to remove them")
        _save(profile, {"format": FORMAT, "version": __version__, "features": {}, "firefox": None,
                        "scripts_in_cfg": True, "restore": {"prefs": prefs}})
    if (clean_prefs or not prefs) and _record_path(profile).exists():
        _record_path(profile).unlink()
    _apply_shared_assets([], others, profile)
    if not any(is_customized(o) for o in others):
        installs = {}
        for install in [firefox, *(firefox_install(o) for o in others)]:
            if install is not None:
                installs.setdefault(install.cfg, install)
        for install in installs.values():
            _remove_scripts(install, profile)
